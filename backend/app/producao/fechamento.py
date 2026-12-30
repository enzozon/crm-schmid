"""Fechamento mensal (spec 053, #577): portal, CRM e Metas lado a lado e a marca de conferido.

Não confere nada de novo: lê o que cada conferência já concluiu e só acrescenta o valor das Metas.
Quem vê o quê é a RLS que decide; aqui só não se monta a linha que a pessoa não pode ver. A marca é
registro: nenhuma publicação a lê.
"""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, UsuarioAtual, exige_papel
from app.justos.conferencia import MEDIDAS as MEDIDAS_JUSTOS
from app.justos.rotas import hoje_sp
from app.producao import bradesco_conferencia, segunda_fonte, youse_conferencia
from app.producao.segunda_fonte import ResumoSegundaFonte

router = APIRouter(prefix="/fechamento")
InternoDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor", "administrativo", "comercial"))]

Seguradora = Literal["justos", "bradesco", "youse"]
Situacao = Literal["confere", "diverge", "parcial", "sem_prova"]
CENTAVO = Decimal("0.01")
QUANTIDADES = {
    *("emissoes", "linhas", "premio_aceito_parcelas", "apolices_ativas", "vendas_realizadas"),
    *("cotacoes_realizadas", "renovacoes", "cancelamentos_qtd"),
}


def _primeiro_dia(valor: date) -> date:
    if valor.day != 1:
        raise ValueError("Use o primeiro dia do mês")
    return valor


Mes = Annotated[date, AfterValidator(_primeiro_dia)]


class MedidaFechamento(BaseModel):
    medida: str
    periodo: Literal["mes", "ano"] | None = None
    produto: str | None = None
    unidade: Literal["reais", "quantidade"]
    portal: Decimal | None = None
    crm: Decimal | None = None
    metas: Decimal | None = None
    segundo_calculo: Decimal | None = None
    situacao: Situacao
    motivo: str | None = None
    # O que a conferência tinha apontado, quando `motivo` fala das Metas ou de coleta nova.
    motivo_conferencia: str | None = None
    dados_de: datetime | None = None  # hora da coleta que alimentou a conferência


class MarcaFechamento(BaseModel):
    por: str | None
    em: datetime
    mudou: bool  # a conferência ou as Metas mudaram depois da marca
    # Há coleta que a conferência ainda não leu. Não quer dizer que os números mudaram.
    coleta_nova: Literal["depois_da_marca", "antes_da_marca"] | None = None


class SeguradoraFechamento(BaseModel):
    seguradora: Seguradora
    dados_ate: date | None = None
    estado: Literal["bate", "nao_bate", "falta_conferir", "fora"]
    motivo: str | None = None
    medidas: list[MedidaFechamento]
    segunda_fonte: ResumoSegundaFonte
    marca: MarcaFechamento | None = None
    versao: str  # do que está na tela: volta ao marcar


class FechamentoMensal(BaseModel):
    mes: date
    pode_marcar: bool
    seguradoras: list[SeguradoraFechamento]


class NovaMarca(BaseModel):
    seguradora: Seguradora
    mes: Mes
    versao: str = Field(pattern=r"^[0-9a-f]{64}$")


@dataclass
class _Linha:
    """A medida como a conferência a deixou, antes de olhar as Metas."""

    medida: str
    situacao: Situacao
    motivo: str | None
    portal: Decimal | None = None
    crm: Decimal | None = None
    segundo_calculo: Decimal | None = None
    metas: Decimal | None = None
    # Por que não há valor das Metas, ou por que ele não pode ser comparado.
    sem_metas: str | None = "fora_das_metas"
    metas_divergem: bool = False
    previa_nao_confere: bool = False
    antiga: bool = False  # conferência de uma coleta que já não é a atual
    posicao: UUID | None = None  # a leitura da Justos que foi conferida
    dados_de: datetime | None = None
    periodo: Literal["mes", "ano"] | None = None
    produto: str | None = None

    def final(self) -> MedidaFechamento:
        situacao, motivo = self.situacao, self.motivo
        if situacao not in ("diverge", "sem_prova"):
            if self.metas_divergem:
                situacao, motivo = "diverge", "metas_diferente"
            elif self.antiga:
                situacao, motivo = "sem_prova", "conferencia_antiga"
            elif self.sem_metas:
                situacao, motivo = "sem_prova", self.sem_metas
        if self.sem_metas == "mais_de_um_comercial":
            # Sem o valor na tela, só o motivo conta que as Metas divergem. O da conferência segue
            # em motivo_conferencia.
            motivo = (
                "metas_diferente_e_mais_de_um_comercial" if self.metas_divergem else self.sem_metas
            )
        return MedidaFechamento(
            medida=self.medida,
            periodo=self.periodo,
            produto=self.produto,
            unidade="quantidade" if self.medida in QUANTIDADES else "reais",
            portal=self.portal,
            crm=self.crm,
            metas=self.metas,
            segundo_calculo=self.segundo_calculo,
            situacao=situacao,
            motivo=motivo,
            motivo_conferencia=self.motivo if self.motivo != motivo else None,
            dados_de=self.dados_de,
        )


def _valor(centavos: int | None, medida: str) -> Decimal | None:
    if centavos is None:
        return None
    return Decimal(centavos) if medida in QUANTIDADES else Decimal(centavos).scaleb(-2)


# A posição vigente do mês, que é o que o CRM mostra: a do titular publicado, ou a mais nova.
POSICAO_JUSTOS = """
SELECT i.id, i.fim, CAST(i.gerado_em AT TIME ZONE 'America/Sao_Paulo' AS date) AS lida, m.mes
  FROM justos_renda_importacoes i
 CROSS JOIN LATERAL jsonb_array_elements(i.payload->'months') AS m(mes)
 WHERE i.tenant_id = :t AND i.ativa AND CAST(m.mes->>'month' AS date) = :m
 ORDER BY i.usuario_id = (
          SELECT o.usuario_id FROM justos_renda_competencias c
            JOIN justos_renda_importacoes o ON (o.tenant_id, o.id) = (c.tenant_id, c.importacao_id)
           WHERE c.tenant_id = :t AND c.competencia = :m) DESC NULLS LAST,
          i.gerado_em DESC, i.id
 LIMIT 1
"""


CONFERENCIAS = """
SELECT c.medida, c.situacao, c.motivo, c.portal, c.arquivo, c.banco, c.conferida_em,
       c.importacao_id, justos_conferencia_antiga(c.mes, c.medida) AS antiga
  FROM conferencias c
 WHERE c.tenant_id = :t AND c.seguradora = 'justos' AND c.mes = :m
"""
# O que vale nas Metas é a posição publicada para a competência, não a vigente.
METAS_JUSTOS = """
SELECT i.id IS NOT NULL AS visivel, m.mes
  FROM justos_renda_competencias c
  LEFT JOIN justos_renda_importacoes i ON i.tenant_id = c.tenant_id AND i.id = c.importacao_id
  LEFT JOIN LATERAL jsonb_array_elements(i.payload->'months') AS m(mes)
       ON CAST(m.mes->>'month' AS date) = c.competencia
 WHERE c.tenant_id = :t AND c.competencia = :m
"""
# A política da 0082 esconde a competência de quem não edita nem está ativo nas Metas.
LE_COMPETENCIA = "SELECT app_current_editor_metas() OR app_current_codigo_comercial() IS NOT NULL"
# Motivos de quem não pode ler o valor das Metas: não dá para dizer que ele mudou.
METAS_OCULTAS = ("metas_de_outro_titular", "sem_leitura_das_metas")


def _justos(db: Session, tenant: UUID, mes: date, editor: bool) -> list[_Linha]:
    p = {"t": tenant, "m": mes}
    lidas = {r.medida: r for r in db.execute(text(CONFERENCIAS), p)}
    publicada = db.execute(text(METAS_JUSTOS), p).first()
    metas: dict[str, int | None] = {}
    sem_metas = "sem_valor_nas_metas"
    if not db.execute(text(LE_COMPETENCIA)).scalar_one():
        sem_metas = "sem_leitura_das_metas"
    elif publicada and not publicada.visivel:
        sem_metas = "metas_de_outro_titular"
    elif publicada and publicada.mes is None:
        sem_metas = "mes_fora_da_posicao"
    elif publicada:
        m = publicada.mes
        metas = {
            "emitida": m["premium_cents"],
            "cancelada": -m["adjustment_cents"],
            "liquida": m["premium_cents"] + m["adjustment_cents"],
            "emissoes": m["documents"],
            "movimento": m["movement_cents"],
            "linhas": m["movement_rows"],
            "comissao": m["commission_panel_cents"],
        }
    linhas = []
    for medida in MEDIDAS_JUSTOS:
        if medida == "comissao" and not editor:
            continue
        r = lidas.get(medida)
        linha = _Linha(medida, "sem_prova", "sem_conferencia")
        linha.metas = _valor(metas.get(medida), medida)
        linha.sem_metas = sem_metas if linha.metas is None else None
        if r:
            linha.situacao, linha.motivo = r.situacao, r.motivo
            linha.portal, linha.crm = _valor(r.portal, medida), _valor(r.banco, medida)
            linha.segundo_calculo = _valor(r.arquivo, medida)
            linha.antiga, linha.dados_de = r.antiga, r.conferida_em
            linha.posicao = r.importacao_id
        # Sem folga: as Metas guardam uma cópia da posição, então 1 centavo já é outra posição.
        linha.metas_divergem = None not in (linha.crm, linha.metas) and linha.crm != linha.metas
        linhas.append(linha)
    return linhas


# O último corte do mês é o que o relatório das Metas soma (metas/relatorio.py), venha da coleta ou
# da mão do comercial, que é quem recebeu a leitura do mês ou, sem leitura, o vinculado.
ACUMULADO_BRADESCO = """
WITH dono AS (
    SELECT coalesce(
        (SELECT usuario_id FROM metas_leituras_coleta
          WHERE tenant_id = :t AND seguradora_codigo = 'bradesco' AND usuario_id IS NOT NULL
            AND data >= :m AND data < CAST(:m AS date) + interval '1 month'
          ORDER BY situacao = 'aplicada' DESC, data DESC, em DESC LIMIT 1),
        (SELECT usuario_id FROM metas_coleta_vinculos
          WHERE tenant_id = :t AND seguradora_codigo = 'bradesco')) AS id
)
SELECT a.data, a.produtos, dono.id AS dono,
       EXISTS (SELECT 1 FROM (
                SELECT usuario_id, data FROM metas_acumulados
                 WHERE tenant_id = :t AND seguradora_codigo = 'bradesco'
                UNION ALL
                SELECT usuario_id, data FROM metas_vendas
                 WHERE tenant_id = :t AND seguradora_codigo = 'bradesco') o
                WHERE o.usuario_id <> dono.id
                  AND o.data >= :m AND o.data < CAST(:m AS date) + interval '1 month') AS outro,
       EXISTS (SELECT 1 FROM metas_vendas v
                WHERE v.tenant_id = :t AND v.usuario_id = dono.id
                  AND v.seguradora_codigo = 'bradesco'
                  AND v.data >= :m AND v.data < CAST(:m AS date) + interval '1 month') AS vendas
  FROM dono LEFT JOIN LATERAL (
       SELECT data, produtos FROM metas_acumulados
        WHERE tenant_id = :t AND usuario_id = dono.id AND seguradora_codigo = 'bradesco'
          AND data >= :m AND data < CAST(:m AS date) + interval '1 month'
        ORDER BY data DESC LIMIT 1) a ON true
"""


def _por_metas_bradesco(
    linha: _Linha, nome: str, acumulado: Any, referencia: date | None, leitura: Any
) -> None:
    """O lado das Metas, no produto `nome`. `leitura`: o que a spec 058 concluiu, se for BI."""
    if acumulado.dono is None:
        linha.sem_metas = "sem_vinculo"
    elif acumulado.vendas:
        linha.sem_metas = "vendas_individuais"  # as Metas somam as vendas ao acumulado
    elif acumulado.data is None:
        linha.sem_metas = (leitura and leitura.motivo) or "acumulado_ausente"
        linha.metas_divergem = leitura is not None and leitura.situacao == "diverge"
    else:
        centavos = acumulado.produtos.get(nome)
        linha.metas = _valor(centavos, linha.medida)
        linha.sem_metas = "produto_fora_do_acumulado" if centavos is None else None
        if linha.metas is None or linha.crm is None or abs(linha.metas - linha.crm) <= CENTAVO:
            pass
        elif referencia and acumulado.data < referencia:
            linha.sem_metas = "acumulado_de_dia_anterior"  # o CRM andou, as Metas ainda não
        else:
            linha.metas_divergem = True
    if acumulado.dono and acumulado.outro:
        # Esconde o valor, mas a divergência do dono continua travando. Somar contaria duas vezes a
        # leitura que trocou de comercial.
        linha.metas, linha.sem_metas = None, "mais_de_um_comercial"


def _bradesco(
    db: Session, usuario: UsuarioAtual, mes: date, editor: bool
) -> tuple[list[_Linha], date | None]:
    # shortcut: confere todas as importações para usar as do mês; filtrar lá quando pesar
    do_mes = [
        i
        for i in bradesco_conferencia.conferencia(db, usuario)
        if i.referencia.replace(day=1) == mes
    ]
    # A última posição do mês; no mesmo dia vale o BI, que é o que vai para as Metas.
    # A mesma escolha está em SQL em segunda_fonte._BASE_ATUAL: mude as duas juntas.
    producao = max(
        (i for i in do_mes if i.fonte != "premio_aceito_xls"),
        key=lambda i: (i.referencia, i.fonte == "bi_xlsx"),
        default=None,
    )
    premio = max(
        (i for i in do_mes if i.fonte == "premio_aceito_xls"),
        key=lambda i: i.referencia,
        default=None,
    )
    acumulado = (
        db.execute(text(ACUMULADO_BRADESCO), {"t": usuario.tenant_id, "m": mes}).one()
        if editor
        else None
    )
    linhas: list[_Linha] = []
    for imp, medida in ((producao, "producao"), (premio, "premio_aceito")):
        if imp is None:
            if medida == "premio_aceito":
                linhas.append(_Linha(medida, "sem_prova", "sem_arquivo"))
                continue
            # As mesmas linhas para todos: elas entram na impressão que cada um compara.
            for produto, nome in bradesco_conferencia.SEGMENTOS.items():
                linha = _Linha(medida, "sem_prova", "sem_arquivo", periodo="mes", produto=produto)
                if acumulado:
                    _por_metas_bradesco(linha, nome, acumulado, None, None)
                linhas.append(linha)
            continue
        metas = {(m.periodo, m.produto): m for m in imp.medidas if m.medida == "metas"}
        for m in imp.medidas:
            if m.medida in ("metas", "comissao", "cancelamento"):
                continue
            linha = _Linha(
                m.medida,
                m.situacao,
                m.motivo,
                portal=m.guardado,
                crm=m.publicado,
                segundo_calculo=m.refeito,
                dados_de=imp.confirmado_em,
                posicao=imp.importacao_id,
                periodo=m.periodo,
                produto=m.produto,
            )
            nome_nas_metas = bradesco_conferencia.SEGMENTOS.get(m.produto) if m.produto else None
            if m.periodo == "mes" and nome_nas_metas:
                if acumulado is None:
                    linha.sem_metas = "sem_acesso_metas"
                else:
                    leitura = metas.get((m.periodo, m.produto))
                    _por_metas_bradesco(linha, nome_nas_metas, acumulado, imp.referencia, leitura)
            linhas.append(linha)
    # Nenhum arquivo do Bradesco traz as duas (spec 058); a comissão só o editor vê.
    fora = ["cancelamento", *(["comissao"] if editor else [])]
    linhas += [_Linha(m, "sem_prova", "fora_do_arquivo") for m in fora]
    return linhas, producao.referencia if producao else None


def _youse(db: Session, usuario: UsuarioAtual, mes: date) -> tuple[list[_Linha], date | None]:
    # shortcut: relê todos os meses para usar um; filtrar lá quando pesar
    meses = youse_conferencia.conferencia(db, usuario)
    do_mes = next((m for m in meses if m.competencia == mes), None)
    if do_mes is None:
        return [_Linha("premio_emitido", "sem_prova", "sem_arquivo")], None
    # O publicado é o próprio indicador lido do portal, sem conta do CRM no meio.
    linhas = [
        _Linha(
            m.medida,
            m.situacao,
            m.motivo,
            portal=m.publicado,
            crm=m.publicado,
            segundo_calculo=m.refeito,
            dados_de=do_mes.coletado_em,
            posicao=do_mes._coleta_id,
            previa_nao_confere=do_mes.previa_nao_confere,
        )
        for m in do_mes.medidas
    ]
    return linhas, do_mes.periodo_fim


def _impressao(linhas: Iterable[tuple[Any, ...]]) -> str:
    def simples(v: Any) -> str | None:
        return f"{v.normalize():f}" if isinstance(v, Decimal) else v

    corpo = json.dumps([[simples(v) for v in linha] for linha in linhas])
    return hashlib.sha256(corpo.encode()).hexdigest()


def _partes(linhas: list[_Linha]) -> dict[str, str]:
    """Uma impressão por parte, só do que qualquer pessoa que leia a parte vê igual (0116)."""

    def chave(li: _Linha) -> tuple[Any, ...]:
        return (li.medida, li.periodo, li.produto)

    def conferencia(li: _Linha) -> tuple[Any, ...]:
        return (*chave(li), li.situacao, li.motivo, li.portal, li.crm, li.segundo_calculo)

    comuns = [li for li in linhas if li.medida != "comissao"]
    return {
        "crm": _impressao(conferencia(li) for li in comuns),
        "metas": _impressao(
            (*chave(li), li.metas, li.metas_divergem, li.sem_metas) for li in comuns
        ),
        "comissao": _impressao(
            (*conferencia(li), li.metas) for li in linhas if li.medida == "comissao"
        ),
    }


MARCAS = """
SELECT m.parte, m.impressao, m.marcada_em, u.nome
  FROM conferencia_marcas m
  LEFT JOIN usuarios u ON (u.tenant_id, u.id) = (m.tenant_id, m.usuario_id)
 WHERE m.tenant_id = :t AND m.seguradora = :s AND m.mes = :m
   AND m.marcada_em = (SELECT max(x.marcada_em) FROM conferencia_marcas x
        WHERE (x.tenant_id, x.seguradora, x.mes) = (m.tenant_id, m.seguradora, m.mes))
"""


def _coleta_nova(
    db: Session, mes: date, linhas: list[_Linha], marcada_em: datetime
) -> Literal["depois_da_marca", "antes_da_marca"] | None:
    antiga = next((li.medida for li in linhas if li.antiga), None)
    if antiga is None:
        return None
    depois = db.execute(
        text("SELECT justos_conferencia_antiga(:m, :n, :d)"),
        {"m": mes, "n": antiga, "d": marcada_em},
    ).scalar_one()
    return "depois_da_marca" if depois else "antes_da_marca"


def _ler_segunda(
    db: Session, tenant: UUID, seguradora: str, mes: date,
    linhas: list[_Linha], ate: date | None, base: str | None,
) -> tuple[ResumoSegundaFonte, list[segunda_fonte.ItemSegundaFonte]]:  # fmt: skip
    sem_prova = "sem_segunda_fonte" if seguradora == "justos" else None
    if seguradora == "youse":
        if any(li.previa_nao_confere for li in linhas):
            return ResumoSegundaFonte(situacao="sem_explicacao", motivo="previa_nao_confere"), []
        if any(li.motivo == "sem_segunda_fonte" for li in linhas):
            return ResumoSegundaFonte(motivo="sem_segunda_fonte"), []
    return segunda_fonte.ler(db, tenant, seguradora, mes, base=base, corte=ate, sem_prova=sem_prova)


def _montar(
    db: Session, tenant: UUID, seguradora: Seguradora, mes: date,
    linhas: list[_Linha], dados_ate: date | None, editor: bool,
) -> tuple[SeguradoraFechamento, dict[str, str]]:  # fmt: skip
    from app.producao.conferencia import (
        _aplicar_segunda,
        _leitura_bradesco,
        _leitura_youse,
        _ler_justos,
        _resumir,
    )

    if seguradora == "justos":
        lido = _ler_justos(db, tenant, mes, editor, linhas)
    elif seguradora == "bradesco":
        lido = _leitura_bradesco(linhas, dados_ate, mes)
    else:
        lido = _leitura_youse(linhas, dados_ate, mes)
    estado_mes = _resumir(seguradora, seguradora, mes, lido)

    partes = _partes(linhas)
    medidas = [li.final() for li in linhas]
    resumo, itens = _ler_segunda(db, tenant, seguradora, mes, linhas, lido.dados_ate, lido.base)
    _aplicar_segunda(estado_mes, lido, resumo, itens)
    if resumo.situacao == "sem_explicacao":
        partes["crm"] = _impressao(
            [
                (partes["crm"], resumo.motivo),
                *(
                    tuple(i.model_dump(mode="json").values())
                    for i in itens
                    if i.situacao == "sem_explicacao"
                ),
            ]
        )
    marca = None
    gravadas = db.execute(text(MARCAS), {"t": tenant, "s": seguradora, "m": mes}).all()
    if gravadas:
        ocultas = {"metas"} if any(li.sem_metas in METAS_OCULTAS for li in linhas) else ()
        marca = MarcaFechamento(
            por=gravadas[0].nome,
            em=gravadas[0].marcada_em,
            mudou=any(g.impressao != partes[g.parte] for g in gravadas if g.parte not in ocultas),
            coleta_nova=_coleta_nova(db, mes, linhas, gravadas[0].marcada_em),
        )
    # A versão leva também a situação final, que muda com uma coleta nova ainda não conferida.
    versao = _impressao([*partes.items(), *((m.situacao, m.motivo) for m in medidas)])
    return (
        SeguradoraFechamento(
            seguradora=seguradora,
            dados_ate=dados_ate,
            estado=estado_mes.estado,
            motivo=estado_mes.motivo,
            medidas=medidas,
            segunda_fonte=resumo,
            marca=marca,
            versao=versao,
        ),
        partes,
    )


def _editor(db: Session) -> bool:
    return bool(db.execute(text("SELECT app_current_editor_metas()")).scalar_one())


def _ler(
    db: Session, usuario: UsuarioAtual, mes: date, editor: bool, so: Seguradora | None = None
) -> list[tuple[SeguradoraFechamento, dict[str, str]]]:
    titular = db.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM justos_renda_importacoes"
            " WHERE tenant_id = :t AND usuario_id = :u AND ativa)"
        ),
        {"t": usuario.tenant_id, "u": usuario.id},
    ).scalar_one()
    gestor = usuario.papel == "gestor"
    saida = []

    def juntar(seguradora: Seguradora, linhas: list[_Linha], ate: date | None) -> None:
        saida.append(_montar(db, usuario.tenant_id, seguradora, mes, linhas, ate, editor))

    if (editor or titular) and so in (None, "justos"):
        juntar("justos", _justos(db, usuario.tenant_id, mes, editor), None)
    if gestor and so in (None, "bradesco"):
        juntar("bradesco", *_bradesco(db, usuario, mes, editor))
    if gestor and so in (None, "youse"):
        juntar("youse", *_youse(db, usuario, mes))
    return saida


@router.get("")
def consultar(db: DbDep, usuario: InternoDep, mes: Mes | None = None) -> FechamentoMensal:
    """O mês pedido, ou o anterior. Só as seguradoras e as linhas que a pessoa pode ver."""
    mes = mes or (hoje_sp().replace(day=1) - timedelta(days=1)).replace(day=1)
    editor = _editor(db)
    return FechamentoMensal(
        mes=mes,
        pode_marcar=editor,
        seguradoras=[s for s, _ in _ler(db, usuario, mes, editor)],
    )


@router.post("/marcas", responses={409: {}})
def marcar(dados: NovaMarca, db: DbDep, usuario: InternoDep) -> SeguradoraFechamento:
    if not _editor(db):
        raise HTTPException(403, "Só quem edita as Metas marca o mês como conferido")
    if dados.mes >= hoje_sp().replace(day=1):
        raise HTTPException(409, "Este mês ainda não terminou: só dá para marcar mês encerrado")
    lidas = _ler(db, usuario, dados.mes, True, dados.seguradora)
    if not lidas:
        raise HTTPException(403, "Sem acesso a esta seguradora")
    [(atual, partes)] = lidas
    if atual.segunda_fonte.situacao == "sem_explicacao" or any(
        m.situacao == "diverge" for m in atual.medidas
    ):
        raise HTTPException(409, "Há medida que diverge: o mês não pode ser marcado como conferido")
    if atual.versao != dados.versao:
        raise HTTPException(409, "Os números mudaram. Confira de novo antes de marcar")
    db.execute(
        text(
            "INSERT INTO conferencia_marcas (seguradora, mes, parte, impressao)"
            " VALUES (:s, :m, :p, :i)"
        ),
        [
            {"s": dados.seguradora, "m": dados.mes, "p": parte, "i": impressao}
            for parte, impressao in partes.items()
        ],
    )
    [(marcada, _)] = _ler(db, usuario, dados.mes, True, dados.seguradora)
    return marcada
