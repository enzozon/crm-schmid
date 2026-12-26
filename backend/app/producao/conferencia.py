"""Conferência de valores (spec 062): por seguradora, se o CRM e as Metas mostram o que está no
portal, e quanto falta.

Não faz conta nova: resume as linhas que o fechamento mensal já monta, com a mesma visibilidade.
O que não se sabe sai nulo, com motivo.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, UsuarioAtual
from app.base_corretores.dias_uteis import proxima_visita
from app.justos.rotas import hoje_sp
from app.producao import bradesco_conferencia
from app.producao.consultas import SEM_VINCULO
from app.producao.fechamento import (
    ACUMULADO_BRADESCO,
    InternoDep,
    Mes,
    _bradesco,
    _editor,
    _justos,
    _Linha,
    _valor,
    _youse,
)

router = APIRouter(prefix="/conferencia")

Estado = Literal["bate", "nao_bate", "falta_conferir", "fora"]
CONFERIDAS = ("justos", "bradesco", "youse")
# Medidas que não provam nem desmentem o valor do mês: a comissão só o editor vê, e as outras não
# existem em nenhum arquivo da seguradora.
SEM_SEGUNDA_FONTE = ("fora_do_arquivo", "indicador_fora_dos_relatorios")


class SeguradoraConferencia(BaseModel):
    seguradora: str
    nome: str
    estado: Estado
    valor: Decimal | None = None
    portal: Decimal | None = None
    crm: Decimal | None = None
    metas: Decimal | None = None
    motivo_metas: str | None = None  # por que `metas` é nulo ou ainda não vale como prova
    onde: Literal["crm", "metas"] | None = None
    falta: Decimal | None = None  # portal menos CRM, ou CRM menos Metas; negativa se sobra
    motivo: str | None = None
    dados_de: datetime | None = None
    dados_ate: date | None = None  # último dia que a leitura do mês cobre
    nao_enviado_metas: bool = False
    acao: Literal["atualizar_metas", "ler_portal"] | None = None


class ConferenciaValores(BaseModel):
    mes: date
    percentual: Decimal | None
    conferido_em: datetime | None
    valor_total: Decimal | None
    valor_batendo: Decimal | None
    seguradoras: list[SeguradoraConferencia]


class CorretoraConferencia(BaseModel):
    corretor_id: UUID | None
    nome: str
    portal: Decimal | None = None
    crm: Decimal | None = None
    metas: Decimal | None = None
    falta: Decimal


class DetalheConferencia(SeguradoraConferencia):
    corretoras: list[CorretoraConferencia] | None
    corretoras_batem: int | None = None
    motivo_sem_corretoras: str | None = None


@dataclass
class _Leitura:
    """O que o fechamento montou de uma seguradora, reduzido ao que decide o estado."""

    linhas: list[_Linha]
    cabeca: _Linha  # a linha cujo valor é o da seguradora
    dados_ate: date | None
    completo: bool
    vai_para_metas: bool = True


def _proximo_mes(mes: date) -> date:
    return (mes + timedelta(days=32)).replace(day=1)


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


def _medidas_justos(m: dict[str, Any]) -> dict[str, int]:
    return {
        "emitida": m["premium_cents"],
        "cancelada": -m["adjustment_cents"],
        "liquida": m["premium_cents"] + m["adjustment_cents"],
        "emissoes": m["documents"],
        "movimento": m["movement_cents"],
        "linhas": m["movement_rows"],
    }


def _ler_justos(db: Session, tenant: UUID, mes: date, editor: bool) -> _Leitura:
    linhas = [li for li in _justos(db, tenant, mes, editor) if li.medida != "comissao"]
    posicao = db.execute(text(POSICAO_JUSTOS), {"t": tenant, "m": mes}).first()
    valores = _medidas_justos(posicao.mes) if posicao else {}
    for li in linhas:
        if li.medida in valores and (li.antiga or li.crm is None):
            # A conferência gravada é de outra posição: vale o que o CRM mostra agora, sem prova.
            li.situacao, li.motivo = "sem_prova", "conferencia_antiga" if li.antiga else li.motivo
            li.portal = li.segundo_calculo = None
            li.crm = _valor(valores[li.medida], li.medida)
            li.metas_divergem = None not in (li.crm, li.metas) and li.crm != li.metas
    ate = min(posicao.fim, posicao.lida) if posicao else None
    return _Leitura(
        linhas,
        next(li for li in linhas if li.medida == "liquida"),
        ate,
        # A leitura feita no próprio último dia ainda não viu o dia inteiro.
        posicao is None or min(posicao.lida, posicao.fim + timedelta(1)) >= _proximo_mes(mes),
    )


def _ler_bradesco(db: Session, usuario: UsuarioAtual, mes: date, editor: bool) -> _Leitura:
    todas, ate = _bradesco(db, usuario, mes, editor)
    linhas = [li for li in todas if (li.medida, li.periodo) == ("producao", "mes")]
    segmentos = [li for li in linhas if li.produto in bradesco_conferencia.SEGMENTOS]
    total = next((li for li in linhas if li.produto == "total"), None)
    if total is None:
        total = _Linha("producao", "sem_prova", "sem_arquivo", periodo="mes", produto="total")
        linhas.append(total)
    metas = [li.metas for li in segmentos if li.metas is not None]
    total.metas = sum(metas, Decimal(0)) if segmentos and len(metas) == len(segmentos) else None
    total.sem_metas = next((li.sem_metas for li in segmentos if li.sem_metas), None)
    # Terminou sem corte no último dia útil: o acumulado que existe não é o do mês inteiro.
    seguinte = proxima_visita(ate, 1)
    return _Leitura(linhas, total, ate, seguinte is None or seguinte >= _proximo_mes(mes))


def _ler_youse(db: Session, usuario: UsuarioAtual, mes: date) -> _Leitura:
    linhas, ate = _youse(db, usuario, mes)
    return _Leitura(
        linhas,
        next(li for li in linhas if li.medida == "premio_emitido"),
        ate,
        ate is None or ate + timedelta(1) >= _proximo_mes(mes),
        vai_para_metas=False,
    )


def _resumir(codigo: str, nome: str, mes: date, lido: _Leitura) -> SeguradoraConferencia:
    c = lido.cabeca
    linhas = [li for li in lido.linhas if li.motivo not in SEM_SEGUNDA_FONTE]
    linhas.sort(key=lambda li: li is not c)  # o motivo da medida principal vem primeiro
    nao_enviado = codigo == "justos" and c.sem_metas == "sem_valor_nas_metas"
    item = SeguradoraConferencia(
        seguradora=codigo,
        nome=nome,
        estado="bate",
        valor=c.crm,
        portal=c.portal if c.portal is not None and c.situacao != "diverge" else c.segundo_calculo,
        crm=c.crm,
        metas=c.metas,
        motivo_metas=c.sem_metas,
        dados_de=c.dados_de,
        dados_ate=lido.dados_ate,
        nao_enviado_metas=nao_enviado,
    )
    if codigo == "bradesco":
        item.portal = None  # o arquivo não traz outro total do mês com que comparar
    no_crm = next((li for li in linhas if li.situacao == "diverge"), None)
    nas_metas = next(
        (li for li in linhas if li.metas_divergem or li.sem_metas == "acumulado_de_dia_anterior"),
        None,
    )
    sem_prova = next((li for li in linhas if li.situacao != "confere"), None)
    if c.crm is None:
        item.estado, item.motivo = "fora", "sem_dado"
    elif not lido.completo and mes < hoje_sp().replace(day=1):
        item.estado, item.motivo = "fora", "mes_incompleto"
    elif no_crm:
        item.estado, item.onde, item.motivo = "nao_bate", "crm", no_crm.motivo
        if item.portal is not None:
            item.valor, item.falta = item.portal, item.portal - c.crm or None
    elif nas_metas:
        item.estado, item.onde = "nao_bate", "metas"
        # Com o valor escondido, só o motivo conta que as Metas divergem.
        item.motivo = (
            "metas_diferente_e_mais_de_um_comercial"
            if nas_metas.sem_metas == "mais_de_um_comercial"
            else nas_metas.sem_metas or "metas_diferente"
        )
        if c.metas is not None:
            item.falta = c.crm - c.metas or None
    elif sem_prova:
        item.estado, item.motivo = "falta_conferir", sem_prova.motivo
    elif lido.vai_para_metas and c.sem_metas and not nao_enviado:
        item.estado, item.motivo = "falta_conferir", c.sem_metas
    return item


# Quem tem meta ou produção e nenhuma conferência: aparece, sem valor.
OUTRAS = """
SELECT s.codigo, s.nome FROM seguradoras s
 WHERE s.codigo <> ALL (:conferidas) AND (
       EXISTS (SELECT 1 FROM metas_vigencias v
                WHERE v.tenant_id = :t AND v.seguradora_codigo = s.codigo
                  AND v.active_from < :fim AND (v.active_until IS NULL OR v.active_until >= :m))
    OR EXISTS (SELECT 1 FROM metas_vendas v
                WHERE v.tenant_id = :t AND v.seguradora_codigo = s.codigo
                  AND v.data >= :m AND v.data < :fim)
    OR EXISTS (SELECT 1 FROM metas_acumulados a
                WHERE a.tenant_id = :t AND a.seguradora_codigo = s.codigo
                  AND a.data >= :m AND a.data < :fim)
    OR EXISTS (SELECT 1 FROM importacoes_producao i
                WHERE i.tenant_id = :t AND i.seguradora = s.codigo AND i.situacao = 'ativo')
    OR s.codigo = 'ezze' AND EXISTS (SELECT 1 FROM ezze_apolices e WHERE e.tenant_id = :t))
 ORDER BY s.ordem NULLS LAST, s.codigo
"""


def _titular(db: Session, usuario: UsuarioAtual) -> bool:
    return bool(
        db.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM justos_renda_importacoes"
                " WHERE tenant_id = :t AND usuario_id = :u AND ativa)"
            ),
            {"t": usuario.tenant_id, "u": usuario.id},
        ).scalar_one()
    )


def _montar(
    db: Session, usuario: UsuarioAtual, mes: date, so: str | None = None
) -> list[SeguradoraConferencia]:
    """As seguradoras que a pessoa pode ver, ou só a pedida."""
    editor, gestor = _editor(db), usuario.papel == "gestor"
    saida = []
    if so in (None, "justos") and (editor or _titular(db, usuario)):
        lido = _ler_justos(db, usuario.tenant_id, mes, editor)
        saida.append(_resumir("justos", "Justos", mes, lido))
    if so in (None, "bradesco") and gestor:
        lido = _ler_bradesco(db, usuario, mes, editor)
        saida.append(_resumir("bradesco", "Bradesco", mes, lido))
    if so in (None, "youse") and gestor:
        saida.append(_resumir("youse", "Youse", mes, _ler_youse(db, usuario, mes)))
    if so not in CONFERIDAS and (editor or gestor):
        p = {"t": usuario.tenant_id, "m": mes, "fim": _proximo_mes(mes)}
        saida += [
            SeguradoraConferencia(
                seguradora=r.codigo, nome=r.nome, estado="fora", motivo="sem_dado"
            )
            for r in db.execute(text(OUTRAS), p | {"conferidas": list(CONFERIDAS)})
            if so in (None, r.codigo)
        ]
    return saida


def _uma(db: Session, usuario: UsuarioAtual, codigo: str, mes: date) -> SeguradoraConferencia:
    achadas = _montar(db, usuario, mes, codigo)
    if achadas:
        return achadas[0]
    if codigo in CONFERIDAS:
        raise HTTPException(403, "Sem acesso a esta seguradora")
    raise HTTPException(404, "Seguradora sem conferência")


def percentual(batendo: Decimal, total: Decimal) -> Decimal | None:
    """Uma casa, para baixo: 100 só quando tudo bate. Fora de 0 a 100 não é percentual."""
    if total <= 0 or not 0 <= batendo <= total:
        return None
    return (100 * batendo / total).quantize(Decimal("0.1"), ROUND_DOWN)


@router.get("")
def consultar(db: DbDep, usuario: InternoDep, mes: Mes) -> ConferenciaValores:
    seguradoras = _montar(db, usuario, mes)
    contam = [s for s in seguradoras if s.estado != "fora" and s.valor is not None]
    total = sum((s.valor or Decimal(0) for s in contam), Decimal(0))
    batendo = sum((s.valor or Decimal(0) for s in contam if s.estado == "bate"), Decimal(0))
    return ConferenciaValores(
        mes=mes,
        percentual=percentual(batendo, total),
        conferido_em=min((s.dados_de for s in contam if s.dados_de), default=None),
        valor_total=total if contam else None,
        valor_batendo=batendo if contam else None,
        seguradoras=seguradoras,
    )


# As duas importações do Bradesco: a que o CRM mostra e a que alimentou as Metas. A ligação com o
# cadastro pode ter mudado entre elas, então casa pela origem e só depois agrupa pela corretora.
CORRETORAS_BRADESCO = """
WITH nova AS (
    SELECT id FROM importacoes_producao
     WHERE tenant_id = :t AND seguradora = 'bradesco' AND situacao = 'ativo'
       AND fonte IN ('bi_xlsx', 'mapa_pdf') AND referencia = :ate
     ORDER BY fonte = 'bi_xlsx' DESC LIMIT 1
), usada AS (
    SELECT importacao_producao_id AS id FROM metas_acumulados
     WHERE tenant_id = :t AND usuario_id = :dono AND seguradora_codigo = 'bradesco'
       AND data = :data
), origem AS (
    SELECT p.chave_origem, max(CAST(p.corretor_id AS text)) AS corretor,
           coalesce(sum(p.realizado) FILTER (WHERE p.importacao_id = nova.id), 0) AS crm,
           coalesce(sum(p.realizado) FILTER (WHERE p.importacao_id = usada.id), 0) AS metas
      FROM producao_corretor p, nova, usada
     WHERE p.tenant_id = :t AND p.importacao_id IN (nova.id, usada.id)
       AND p.periodo = 'mes' AND p.produto = 'total'
     GROUP BY p.chave_origem
)
SELECT c.id AS corretor_id, c.nome, sum(o.crm) AS crm, sum(o.metas) AS metas
  FROM origem o LEFT JOIN corretores c ON c.tenant_id = :t AND c.id = CAST(o.corretor AS uuid)
 GROUP BY c.id, c.nome
"""


def _corretoras(
    db: Session, tenant: UUID, mes: date, item: SeguradoraConferencia
) -> tuple[list[CorretoraConferencia] | None, int | None, str | None]:
    """As que têm diferença, quantas batem e, sem lista, por quê."""
    if item.estado == "bate":
        return [], None, None
    if item.estado != "nao_bate":
        return None, None, item.motivo
    if item.seguradora != "bradesco" or item.onde != "metas" or item.falta is None:
        return None, None, "origem_sem_corretora"  # nada guardado divide esta diferença
    acumulado = db.execute(text(ACUMULADO_BRADESCO), {"t": tenant, "m": mes}).one()
    linhas = db.execute(
        text(CORRETORAS_BRADESCO),
        {"t": tenant, "ate": item.dados_ate, "dono": acumulado.dono, "data": acumulado.data},
    ).all()
    com = [
        CorretoraConferencia(
            corretor_id=r.corretor_id,
            nome=r.nome or SEM_VINCULO,
            crm=r.crm,
            metas=r.metas,
            falta=r.crm - r.metas,
        )
        for r in linhas
        if r.crm != r.metas
    ]
    if sum((c.falta for c in com), Decimal(0)) != item.falta:
        return None, None, "soma_nao_fecha"
    com.sort(key=lambda c: (-abs(c.falta), c.nome))
    return com, len(linhas) - len(com), None


@router.get("/{seguradora}", responses={404: {}})
def detalhar(seguradora: str, db: DbDep, usuario: InternoDep, mes: Mes) -> DetalheConferencia:
    item = _uma(db, usuario, seguradora, mes)
    corretoras, batem, motivo = _corretoras(db, usuario.tenant_id, mes, item)
    return DetalheConferencia(
        **dict(item),
        corretoras=corretoras,
        corretoras_batem=batem,
        motivo_sem_corretoras=motivo,
    )
