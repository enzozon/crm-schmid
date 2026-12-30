"""Bradesco: PDF do Mapa (segunda fonte) contra o BI publicado (spec 066, parte 3).

Só grava a leitura: não publica nem muda a Produção. A falha nunca derruba quem chamou.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.producao import segunda_fonte
from app.producao.importadores import LoteNormalizado
from app.producao.importadores.normalizacao import nome_normalizado
from app.producao.segunda_fonte import ItemSegundaFonte, Situacao

logger = logging.getLogger(__name__)

FONTE = "mapa_pdf"
_SEPARADOR = " · "
NAO_GRAVADA = "A comparação deste PDF com o BI não foi gravada."


@dataclass
class _Lado:
    """Uma ponta, num período. Dinheiro em reais; `ambiguas` são chaves de nome repetidas."""

    grupo: dict[str, Decimal] = field(default_factory=dict)
    valores: dict[tuple[str, str, str], Decimal] = field(default_factory=dict)
    ambiguas: set[str] = field(default_factory=set)

    def so_reais(self) -> bool:
        dinheiro = [
            v for (c, _, m), v in self.valores.items() if m == "producao" and c not in self.ambiguas
        ]
        if "producao" in self.grupo:
            dinheiro.append(self.grupo["producao"])
        return all(v == v.to_integral_value() for v in dinheiro)


def _medidas(realizado: Decimal | None, itens: int | None) -> dict[str, Decimal]:
    saida = {} if realizado is None else {"producao": realizado}
    if itens is not None:
        saida["itens"] = Decimal(itens)
    return saida


def _lado(
    grupo: Iterable[tuple[Decimal | None, int | None]],
    linhas: Iterable[tuple[int, str, str, Decimal | None, int | None]],
) -> _Lado:
    """`grupo`: o total do grupo. `linhas`: bloco da corretora, nome, produto, realizado, itens."""
    lado = _Lado()
    for realizado, itens in grupo:
        lado.grupo = _medidas(realizado, itens)
    blocos: dict[str, int] = {}
    for bloco, nome, produto, realizado, itens in linhas:
        chave = nome_normalizado(nome)
        if blocos.setdefault(chave, bloco) != bloco:
            lado.ambiguas.add(chave)
        for medida, valor in _medidas(realizado, itens).items():
            lado.valores[chave, produto, medida] = valor
    return lado


def _do_lote(lote: LoteNormalizado, periodo: str) -> _Lado:
    return _lado(
        [
            (g.realizado, g.itens)
            for g in lote.grupo
            if (g.periodo, g.produto) == (periodo, "total")
        ],
        [
            (li.linha_origem_corretor, li.nome_origem, li.produto, li.realizado, li.itens)
            for li in lote.producao
            if li.periodo == periodo
        ],
    )


def _do_bi(db: Session, tenant: UUID, importacao: UUID, periodo: str) -> _Lado:
    p = {"t": tenant, "i": importacao, "p": periodo}
    grupo = db.execute(
        text(
            "SELECT realizado, itens FROM producao_grupo WHERE tenant_id = :t"
            " AND importacao_id = :i AND periodo::text = :p AND produto::text = 'total'"
        ),
        p,
    ).all()
    linhas = db.execute(
        text(
            "SELECT coalesce(linha_origem_corretor, linha_origem), nome_origem, produto::text,"
            " realizado, itens FROM producao_corretor WHERE tenant_id = :t"
            " AND importacao_id = :i AND periodo::text = :p"
        ),
        p,
    ).all()
    return _lado([(g.realizado, g.itens) for g in grupo], [tuple(li) for li in linhas])


def _inteiro(medida: str, valor: Decimal | None) -> int | None:
    if valor is None:
        return None
    return int((valor * (100 if medida == "producao" else 1)).to_integral_value(ROUND_HALF_UP))


def _item(
    tipo: str, item: str, medida: str, pdf: Decimal | None, bi: Decimal | None, reais: bool
) -> ItemSegundaFonte:
    arredonda = reais and medida == "producao"
    a, b = pdf, bi
    if arredonda and a is not None and b is not None:
        a, b = a.quantize(Decimal(1), ROUND_HALF_UP), b.quantize(Decimal(1), ROUND_HALF_UP)
    situacao: Situacao = "confere" if a is not None and a == b else "sem_explicacao"
    return ItemSegundaFonte.model_validate(
        {
            "item_tipo": tipo,
            "item": item,
            "medida": medida,
            "valor_crm": _inteiro(medida, bi),
            "valor_fonte": _inteiro(medida, pdf),
            "situacao": situacao,
            "motivo": None if situacao == "confere" else "diferente",
            "precisao_reais": arredonda,
        }
    )


def _comparar(pdf: _Lado, bi: _Lado | None, mes: date) -> list[ItemSegundaFonte]:
    """Todos os itens dos dois lados. Sem BI do corte, fica só o que o PDF diz."""
    outro = bi or _Lado()
    # Regra 6: só arredonda quando exatamente uma das pontas mostra reais inteiros.
    reais = bi is not None and pdf.so_reais() != bi.so_reais()
    itens = [
        _item("mes", mes.isoformat(), m, pdf.grupo.get(m), outro.grupo.get(m), reais)
        for m in sorted(pdf.grupo.keys() | outro.grupo.keys())
    ]
    ambiguas = pdf.ambiguas | outro.ambiguas
    for chave, produto, medida in sorted(pdf.valores.keys() | outro.valores.keys()):
        k = (chave, produto, medida)
        item = _item(
            "corretora",
            f"{chave}{_SEPARADOR}{produto}",
            medida,
            None if chave in pdf.ambiguas else pdf.valores.get(k),
            None if chave in outro.ambiguas else outro.valores.get(k),
            reais,
        )
        if chave in ambiguas:
            item.situacao, item.motivo = "sem_prova", "nome_ambiguo"
            item.ambigua_no_pdf = chave in pdf.ambiguas
        itens.append(item)
    if bi is None:
        for item in itens:
            if item.motivo != "nome_ambiguo":
                item.situacao, item.motivo = "sem_prova", "primeira_fonte_ausente"
    return itens


def _bi_do_corte(db: Session, tenant: UUID, corte: date) -> UUID | None:
    """O BI que o CRM mostra no mês, se for deste corte (mesma escolha da conferência)."""
    atual = db.execute(
        text(
            "SELECT id, fonte::text AS fonte, referencia FROM importacoes_producao"
            " WHERE tenant_id = :t AND seguradora = 'bradesco' AND situacao = 'ativo'"
            " AND fonte IN ('mapa_pdf', 'bi_xlsx') AND referencia >= :m"
            " AND referencia < CAST(:m AS date) + interval '1 month'"
            " ORDER BY referencia DESC, fonte = 'bi_xlsx' DESC LIMIT 1"
        ),
        {"t": tenant, "m": corte.replace(day=1)},
    ).first()
    if atual is None or atual.fonte != "bi_xlsx" or atual.referencia != corte:
        return None
    ident: UUID = atual.id
    return ident


def _gravar(
    db: Session,
    tenant: UUID,
    corte: date,
    base: str,
    lida_em: datetime,
    itens: list[ItemSegundaFonte],
) -> None:
    segunda_fonte.gravar(
        db,
        tenant=tenant,
        seguradora="bradesco",
        fonte=FONTE,
        mes=corte.replace(day=1),
        corte=corte,
        base=base,
        lida_em=lida_em,
        itens=itens,
    )


def _aviso_do_ano(pdf: _Lado, bi: _Lado) -> list[str]:
    """O acumulado é só informado: divergência conhecida (spec 008) não decide o mês."""
    reais = pdf.so_reais() != bi.so_reais()
    diferentes = {
        chave
        for chave, produto, medida in pdf.valores.keys() | bi.valores.keys()
        if chave not in pdf.ambiguas | bi.ambiguas
        and _item(
            "corretora",
            chave,
            medida,
            pdf.valores.get((chave, produto, medida)),
            bi.valores.get((chave, produto, medida)),
            reais,
        ).motivo
    }
    grupo = any(
        _item("mes", "ano", m, pdf.grupo.get(m), bi.grupo.get(m), reais).motivo
        for m in pdf.grupo.keys() | bi.grupo.keys()
    )
    if not diferentes and not grupo:
        return []
    return [
        f"Acumulado do ano: PDF e BI diferem em {len(diferentes)} corretora(s)"
        f"{' e no total do grupo' if grupo else ''}. Não altera a conferência do mês."
    ]


def comparar_pdf(db: Session, tenant: UUID, lote: LoteNormalizado, sha: str) -> list[str]:
    """Na carga do PDF, já na prévia: compara com o BI e grava. Devolve avisos."""
    corte = lote.referencia
    # O banco não sabe quantas corretoras existem: leitura parcial para aqui.
    completa = (
        lote.estrutura_completa
        and isinstance(lote.total_confere, dict)
        and all(ok for (periodo, _), ok in lote.total_confere.items() if periodo == "mes")
    )
    if corte is None or not completa:
        return [NAO_GRAVADA]
    try:
        with db.begin_nested():
            pdf = _do_lote(lote, "mes")
            bi = _bi_do_corte(db, tenant, corte)
            _gravar(
                db,
                tenant,
                corte,
                str(bi) if bi else f"pdf:{sha}",
                datetime.now(UTC),
                _comparar(pdf, _do_bi(db, tenant, bi, "mes") if bi else None, corte.replace(day=1)),
            )
            return _aviso_do_ano(_do_lote(lote, "ano"), _do_bi(db, tenant, bi, "ano")) if bi else []
    except Exception:  # regra 12; sem detalhe no log: pode trazer nome ou valor
        logger.warning("Falha ao comparar o PDF do Bradesco")
        return [NAO_GRAVADA]


def _guardado(linhas: Iterable[Any]) -> _Lado:
    """O que o PDF disse, refeito da leitura gravada."""
    lado = _Lado()
    for li in linhas:
        chave, _, produto = li.item.rpartition(_SEPARADOR)
        if li.ambigua_no_pdf:
            lado.ambiguas.add(chave)  # o valor não vale; a chave tem de continuar na lista
            lado.valores[chave, produto, li.medida] = Decimal(0)
            continue
        if li.valor_fonte is None:
            continue
        valor = Decimal(li.valor_fonte) / (100 if li.medida == "producao" else 1)
        if li.item_tipo == "mes":
            lado.grupo[li.medida] = valor
        else:
            lado.valores[chave, produto, li.medida] = valor
    return lado


def recomparar(db: Session, importacao: UUID) -> None:
    """Depois de publicar um BI: compara de novo com o PDF guardado do mesmo corte.

    shortcut: a leitura do resultado é só do gestor (RLS); BI confirmado à mão pelo administrativo
    não recompara e o mês fica `conferencia_antiga`. Exige função de leitura no banco para mudar.
    """
    try:
        with db.begin_nested():
            novo = db.execute(
                text(
                    "SELECT tenant_id, fonte::text AS fonte, referencia"
                    " FROM importacoes_producao WHERE id = :i"
                ),
                {"i": importacao},
            ).one()
            if novo.fonte != "bi_xlsx":
                return
            linhas = db.execute(
                text(
                    "SELECT item_tipo, item, medida, valor_fonte, ambigua_no_pdf, lida_em"
                    " FROM conferencia_segunda_fonte WHERE tenant_id = :t"
                    " AND seguradora = 'bradesco' AND fonte = :f AND mes = :m AND corte = :c"
                ),
                {
                    "t": novo.tenant_id,
                    "f": FONTE,
                    "m": novo.referencia.replace(day=1),
                    "c": novo.referencia,
                },
            ).all()
            bi = _bi_do_corte(db, novo.tenant_id, novo.referencia) if linhas else None
            if bi is None:
                return
            _gravar(
                db,
                novo.tenant_id,
                novo.referencia,
                str(bi),
                linhas[0].lida_em,
                _comparar(
                    _guardado(linhas),
                    _do_bi(db, novo.tenant_id, bi, "mes"),
                    novo.referencia.replace(day=1),
                ),
            )
    except Exception:  # regra 12; sem detalhe no log: pode trazer nome ou valor
        logger.warning("Falha ao comparar de novo o PDF do Bradesco")
