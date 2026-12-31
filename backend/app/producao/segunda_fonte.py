"""Grava e resume a leitura independente de um mês."""

import hashlib
import json
import logging
from calendar import monthrange
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

Situacao = Literal["confere", "explicada", "sem_explicacao", "sem_prova"]
TipoItem = Literal["mes", "dia", "corretora", "apolice"]

COBERTURA = {
    "bradesco": ("corretora", {"producao", "itens"}),
    "justos": ("apolice", {"emissoes"}),
    "youse": (
        "dia",
        {
            "vendas_realizadas",
            "premio_emitido",
            "premio_liquido",
            "vendas_novas",
            "renovacoes",
            "cancelamentos_qtd",
            "cancelamento_valor",
        },
    ),
}


class ItemSegundaFonte(BaseModel):
    item_tipo: TipoItem
    item: str
    medida: str
    dia: date | None = None
    valor_crm: int | None = None
    valor_fonte: int | None = None
    situacao: Situacao
    motivo: str | None = None
    precisao_reais: bool = False
    ambigua_no_pdf: bool = False
    fonte_tem_centavos: bool = False


class ResumoSegundaFonte(BaseModel):
    nome: str | None = None
    situacao: Situacao = "sem_prova"
    motivo: str | None = "segunda_fonte_ausente"
    lida_em: datetime | None = None
    itens: int = 0
    sem_explicacao: int = 0
    precisao_reais: bool = False
    total: Decimal | None = None  # o que a segunda fonte diz da medida principal; nulo sem prova
    decidiu: bool = False  # o nao_bate no CRM veio dela, não da primeira fonte


def gravar(
    db: Session,
    *,
    tenant: UUID,
    seguradora: str,
    fonte: str,
    mes: date,
    corte: date,
    base: str,
    lida_em: datetime,
    itens: Sequence[ItemSegundaFonte],
) -> None:
    """Substitui a leitura na transação do chamador."""
    # Savepoint: a recusa do banco não pode abortar a coleta que chamou.
    with db.begin_nested():
        db.execute(
            text(
                "SELECT trocar_conferencia_segunda_fonte("
                ":tenant, :seguradora, :fonte, :mes, :corte, :base, :lida_em,"
                " CAST(:itens AS jsonb))"
            ),
            {
                "tenant": tenant,
                "seguradora": seguradora,
                "fonte": fonte,
                "mes": mes,
                "corte": corte,
                "base": base,
                "lida_em": lida_em,
                "itens": json.dumps([i.model_dump(mode="json") for i in itens]),
            },
        )


def _cobre_periodo(
    seguradora: str, mes: date, corte: date | None, itens: list[ItemSegundaFonte]
) -> bool:
    nivel, medidas = COBERTURA[seguradora]
    totais = {i.medida for i in itens if i.item_tipo == "mes"}
    if not medidas <= totais:
        return False
    if seguradora == "justos" and any(
        i.item_tipo == "mes" and i.medida == "emissoes" and i.valor_crm == i.valor_fonte == 0
        for i in itens
    ):
        return True  # Uma leitura completa pode ter zero apólices.
    if nivel != "dia":
        return any(i.item_tipo == nivel for i in itens)
    if corte is None or corte < mes:
        return False
    por_dia: dict[str, set[str]] = {}
    for item in itens:
        if item.item_tipo == "dia":
            por_dia.setdefault(item.item, set()).add(item.medida)
    ultimo = min(corte, mes.replace(day=monthrange(mes.year, mes.month)[1]))
    return all(
        medidas <= por_dia.get(mes.replace(day=dia).isoformat(), set())
        for dia in range(1, ultimo.day + 1)
    )


def ler(
    db: Session,
    tenant: UUID,
    seguradora: str,
    mes: date,
    *,
    base: str | None,
    corte: date | None,
    sem_prova: str | None = None,
) -> tuple[ResumoSegundaFonte, list[ItemSegundaFonte]]:
    rows = (
        db.execute(
            text(
                "SELECT * FROM conferencia_segunda_fonte"
                " WHERE tenant_id = :t AND seguradora = :s AND mes = :m"
                " ORDER BY item_tipo, item, medida, fonte"
            ),
            {"t": tenant, "s": seguradora, "m": mes},
        )
        .mappings()
        .all()
    )
    if not rows:
        return ResumoSegundaFonte(motivo=sem_prova or "segunda_fonte_ausente"), []
    resumo = ResumoSegundaFonte(nome=rows[0]["fonte"], lida_em=rows[0]["lida_em"], itens=len(rows))
    if any(row["corte"] != corte for row in rows):
        resumo.motivo = "corte_diferente"
        return resumo, []
    if any(row["base"] != base for row in rows):
        resumo.motivo = "conferencia_antiga"
        return resumo, []

    itens = [ItemSegundaFonte.model_validate(row) for row in rows]
    resumo.precisao_reais = any(i.precisao_reais for i in itens)
    resumo.sem_explicacao = sum(i.situacao == "sem_explicacao" for i in itens)
    for situacao in ("sem_explicacao", "sem_prova"):
        item = next((i for i in itens if i.situacao == situacao), None)
        if item:
            resumo.situacao, resumo.motivo = item.situacao, item.motivo
            break
    else:
        explicada = next((i for i in itens if i.situacao == "explicada"), None)
        resumo.situacao = "confere" if not explicada else "explicada"
        resumo.motivo = explicada.motivo if explicada else None

    if resumo.situacao != "sem_explicacao" and (
        seguradora != "justos" or resumo.situacao != "sem_prova"
    ):
        if not _cobre_periodo(seguradora, mes, corte, itens):
            resumo.situacao, resumo.motivo = "sem_prova", "periodo_incompleto"
        elif sem_prova:
            resumo.situacao, resumo.motivo = "sem_prova", sem_prova
    return resumo, itens


# A base que o CRM mostra hoje, por seguradora: (base, corte). A da Justos é a POSICAO_JUSTOS.
_BASE_ATUAL = {
    "bradesco": "SELECT id, referencia FROM importacoes_producao"
    " WHERE tenant_id = :t AND seguradora = 'bradesco' AND situacao = 'ativo'"
    " AND fonte IN ('mapa_pdf', 'bi_xlsx') AND date_trunc('month', referencia) = :m"
    " ORDER BY referencia DESC, fonte = 'bi_xlsx' DESC LIMIT 1",  # a regra do fechamento
    "youse": "SELECT coleta_id, periodo_fim FROM producao_youse_mensal"
    " WHERE tenant_id = :t AND competencia = :m AND situacao = 'ativo'",
}


def sem_explicacao(db: Session) -> list[tuple[UUID, str, date, int, str]]:
    """(tenant, seguradora, mês, itens, impressão do conjunto) do que está sem explicação na base
    atual. Leitura de outra base ou de outro corte fica fora, como na tela.

    Cruza todos os tenants: é para o timer de avisos (crm_owner). Não usa a conferência inteira,
    que exige sessão de gestor.
    """
    from app.producao.fechamento import POSICAO_JUSTOS  # tardio: o fechamento importa este módulo

    achados = db.execute(
        text(
            "SELECT DISTINCT tenant_id, seguradora, mes FROM conferencia_segunda_fonte"
            " WHERE situacao = 'sem_explicacao' ORDER BY 1, 2, 3"
        )
    ).all()
    saida = []
    for tenant, seguradora, mes in achados:
        try:
            with db.begin_nested():
                achado = _conjunto_atual(db, tenant, seguradora, mes, POSICAO_JUSTOS)
        except Exception as erro:  # noqa: BLE001 — um mês ruim não cala os outros
            log.warning("segunda fonte: %s ilegível (%s)", seguradora, type(erro).__name__)
            continue
        if achado:
            saida.append((tenant, seguradora, mes, *achado))
    return saida


def _conjunto_atual(
    db: Session, tenant: UUID, seguradora: str, mes: date, posicao_justos: str
) -> tuple[int, str] | None:
    p = {"t": tenant, "m": mes}
    base: str | None = None
    corte: date | None = None
    if seguradora == "justos":
        posicao = db.execute(text(posicao_justos), p).first()
        if posicao:
            base, corte = str(posicao.id), min(posicao.fim, posicao.lida)
    else:
        atual = db.execute(text(_BASE_ATUAL[seguradora]), p).first()
        if atual:
            base, corte = str(atual[0]), atual[1]
    resumo, itens = ler(db, tenant, seguradora, mes, base=base, corte=corte)
    if resumo.situacao != "sem_explicacao":
        return None
    conjunto = [
        [i.item_tipo, i.item, i.medida, i.valor_crm, i.valor_fonte]
        for i in itens
        if i.situacao == "sem_explicacao"
    ]
    return resumo.sem_explicacao, hashlib.sha256(json.dumps(conjunto).encode()).hexdigest()


class Diferenca(BaseModel):
    tipo: TipoItem
    dia: date | None = None
    corretora: str | None = None
    medida: str
    crm: int | None = None
    segunda_fonte: int | None = None
    diferenca: int | None = None
    motivo: str
    situacao: Situacao
    quantidade: int | None = None


def detalhar_itens(itens: list[ItemSegundaFonte]) -> list[Diferenca]:
    saida: list[Diferenca] = []
    apolices: dict[tuple[date | None, str, str, Situacao], int] = {}
    for item in itens:
        if item.motivo is None:
            continue
        if item.item_tipo == "apolice":
            chave = (item.dia, item.medida, item.motivo, item.situacao)
            apolices[chave] = apolices.get(chave, 0) + 1
            continue
        crm, fonte = item.valor_crm, item.valor_fonte
        saida.append(
            Diferenca(
                tipo=item.item_tipo,
                dia=date.fromisoformat(item.item) if item.item_tipo == "dia" else None,
                corretora=item.item if item.item_tipo == "corretora" else None,
                medida=item.medida,
                crm=crm,
                segunda_fonte=fonte,
                diferenca=fonte - crm if fonte is not None and crm is not None else None,
                motivo=item.motivo,
                situacao=item.situacao,
            )
        )
    saida.extend(
        Diferenca(
            tipo="apolice",
            dia=dia,
            medida=medida,
            motivo=motivo,
            situacao=situacao,
            quantidade=quantidade,
        )
        for (dia, medida, motivo, situacao), quantidade in apolices.items()
    )
    return saida
