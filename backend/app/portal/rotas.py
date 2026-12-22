"""/portal: o corretor externo vê só a própria produção (spec 010).

Toda leitura passa pelas funções portal_* do banco, que fixam o escopo pela sessão
(app_current_corretor). Nenhuma rota recebe corretor_id. Sem vínculo, sem lote ou com lote
alheio, a resposta é o mesmo 200 vazio (regra 17).
"""

from calendar import isleap
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import seguranca
from app.auth.deps import (
    DbDep,
    UsuarioAtual,
    erros_de_negocio,
    exige_papel,
    fixar_identidade,
    token_do_cookie,
)
from app.auth.rotas import termo_pendente
from app.producao import schemas as s
from app.producao.indicadores import variacao

CorretorDep = Annotated[UsuarioAtual, Depends(exige_papel("corretor"))]
router = APIRouter(prefix="/portal", tags=["portal"], responses={401: {}, 403: {}})

Seguradora = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,39}$")]
Rota = Literal["referencias", "producao", "evolucao", "comparativo", "parcelas"]
POR_PAGINA = 50


def _termo_aceito(usuario: CorretorDep, db: DbDep) -> UsuarioAtual:
    if termo_pendente(db, usuario):
        raise HTTPException(403, detail="termo_pendente")
    return usuario


PortalDep = Annotated[UsuarioAtual, Depends(_termo_aceito)]


def _ip(request: Request) -> str | None:
    return seguranca.truncar_ip(seguranca.ip_cliente(request))


def consumir_cota(
    db: Session,
    request: Request,
    usuario: UsuarioAtual,
    rota: Rota,
    seguradora: str | None = None,
    referencia: date | None = None,
) -> None:
    """Regra 15: conta (e audita) numa transação confirmada antes da leitura; o rollback da
    leitura não devolve a cota. O commit apaga os SET LOCAL: refixa a identidade."""
    ok = db.execute(
        text("SELECT portal_cota_consumir(:r, :ip, :s, :ref)"),
        {"r": rota, "ip": _ip(request), "s": seguradora, "ref": referencia},
    ).scalar_one()
    db.commit()
    token = token_do_cookie(request) or ""
    fixar_identidade(db, usuario.tenant_id, usuario.id, seguranca.hash_token(token), usuario.papel)
    db.execute(text("SET LOCAL statement_timeout = '2s'"))
    if not ok:
        raise HTTPException(
            429, detail="Muitas consultas; tente mais tarde", headers={"Retry-After": "60"}
        )


def _linhas(db: Session, sql: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute(text(sql), params).mappings()]


# --- termo ---


class TermoOut(BaseModel):
    versao: str
    texto: str
    aceito: bool


class AceiteTermoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    versao: Annotated[str, Field(min_length=1, max_length=100)]


@router.get("/termo")
def termo(usuario: CorretorDep, db: DbDep) -> TermoOut:
    linha = (
        db.execute(
            text(
                "SELECT t.versao, t.texto, EXISTS (SELECT 1 FROM aceites_termo a"
                "  WHERE a.usuario_id = :u AND a.versao = t.versao) AS aceito"
                " FROM termos_uso t ORDER BY t.publicado_em DESC, t.versao DESC LIMIT 1"
            ),
            {"u": usuario.id},
        )
        .mappings()
        .one()
    )
    return TermoOut.model_validate(dict(linha))


@router.post("/termo/aceite", status_code=204, responses={409: {}})
def aceitar_termo(dados: AceiteTermoIn, request: Request, _usuario: CorretorDep, db: DbDep) -> None:
    with erros_de_negocio():
        db.execute(
            text("SELECT portal_aceitar_termo(:v, :ip)"), {"v": dados.versao, "ip": _ip(request)}
        )


# --- referências ---


class RefPortal(BaseModel):
    referencia: date


class CompetenciaPortal(BaseModel):
    competencia: date


class SeguradoraReferencias(BaseModel):
    codigo: str
    mapa: list[RefPortal]
    premio: list[CompetenciaPortal]


class ReferenciasPortal(BaseModel):
    seguradoras: list[SeguradoraReferencias]


@router.get("/referencias", responses={429: {}})
def referencias(request: Request, usuario: PortalDep, db: DbDep) -> ReferenciasPortal:
    consumir_cota(db, request, usuario, "referencias")
    blocos: dict[str, SeguradoraReferencias] = {}
    for r in _linhas(db, "SELECT seguradora, fonte, referencia FROM portal_referencias()"):
        bloco = blocos.setdefault(
            r["seguradora"], SeguradoraReferencias(codigo=r["seguradora"], mapa=[], premio=[])
        )
        if r["fonte"] == "premio_aceito_xls":
            bloco.premio.append(CompetenciaPortal(competencia=r["referencia"]))
        elif all(m.referencia != r["referencia"] for m in bloco.mapa):  # Mapa e BI: uma só
            bloco.mapa.append(RefPortal(referencia=r["referencia"]))
    return ReferenciasPortal(seguradoras=list(blocos.values()))


# --- produção (ficha) ---


class CorretorPortal(BaseModel):
    nome: str


class KpiProdutoPortal(BaseModel):
    produto: str
    realizado: Decimal | None
    objetivo: Decimal | None
    pct_real_obj: Decimal | None
    itens: int | None


class ProducaoPortal(BaseModel):
    seguradora: str
    referencia: date | None
    periodo: s.PeriodoProducao
    corretor: CorretorPortal | None
    kpis: list[KpiProdutoPortal]


@router.get("/producao", responses={429: {}})
def producao(
    request: Request,
    usuario: PortalDep,
    db: DbDep,
    seguradora: Seguradora,
    referencia: date | None = None,
    periodo: s.PeriodoProducao = "mes",
) -> ProducaoPortal:
    consumir_cota(db, request, usuario, "producao", seguradora, referencia)
    rows = _linhas(
        db,
        "SELECT nome, referencia, produto::text AS produto, realizado, objetivo, pct_real_obj,"
        " itens FROM portal_ficha(:s, :ref, CAST(:p AS periodo_producao))",
        s=seguradora,
        ref=referencia,
        p=periodo,
    )
    return ProducaoPortal(
        seguradora=seguradora,
        referencia=rows[0]["referencia"] if rows else None,
        periodo=periodo,
        corretor=CorretorPortal(nome=rows[0]["nome"]) if rows else None,
        kpis=[KpiProdutoPortal.model_validate(r) for r in rows],
    )


# --- evolução ---


class EvolucaoPontoPortal(BaseModel):
    competencia: date
    auto: Decimal
    re: Decimal


class EvolucaoPortal(BaseModel):
    serie: list[EvolucaoPontoPortal]


@router.get("/evolucao", responses={429: {}})
def evolucao(
    request: Request,
    usuario: PortalDep,
    db: DbDep,
    seguradora: Seguradora,
    produto: s.ProdutoProducao | None = None,
) -> EvolucaoPortal:
    consumir_cota(db, request, usuario, "evolucao", seguradora)
    rows = _linhas(
        db,
        "SELECT competencia, auto, re FROM portal_evolucao(:s, CAST(:p AS produto_producao))",
        s=seguradora,
        p=produto,
    )
    return EvolucaoPortal(serie=[EvolucaoPontoPortal.model_validate(r) for r in rows])


# --- comparativo ---


class ComparativoPortal(BaseModel):
    seguradora: str
    referencia: date
    ano_atual: int
    ano_anterior: int
    modo: s.ModoComparativo
    produto: str
    valor_atual: float | None
    valor_base: float | None
    variacao_pct: float | None
    base_estimada: bool
    rotulo_base: Literal["base estimada"] | None


def base_do_comparativo(
    rows: list[dict[str, Any]], ref: date, modo: s.ModoComparativo, produto: str
) -> tuple[float | None, float | None, bool]:
    """(atual, base, estimada) só com as linhas do próprio corretor (regra 21).
    ano_cheio: a maior referência entre 30 e 31/12 do ano anterior. proporcional: crescimento
    oficial do Mapa quando houver; senão o último snapshot do ano anterior x fração
    do ano decorrida."""
    do_produto = [r for r in rows if r["produto"] == produto and r["realizado"] is not None]
    atual = next((r for r in do_produto if r["referencia"] == ref), None)
    anteriores = sorted(
        (r for r in do_produto if r["referencia"].year == ref.year - 1),
        key=lambda r: r["referencia"],
    )
    valor_atual = float(atual["realizado"]) if atual else None
    if modo == "ano_cheio":
        fechado = [r for r in anteriores if r["referencia"] >= date(ref.year - 1, 12, 30)]
        cheio = fechado[-1] if fechado else None
        return valor_atual, float(cheio["realizado"]) if cheio else None, False
    crescimento = atual["pct_cresc_real"] if atual else None
    if valor_atual is not None and crescimento is not None and crescimento > -100:
        return valor_atual, valor_atual / (1 + float(crescimento) / 100), False
    if anteriores:
        fator = ref.timetuple().tm_yday / (366 if isleap(ref.year) else 365)
        return valor_atual, float(anteriores[-1]["realizado"]) * fator, True
    return valor_atual, None, False


@router.get("/comparativo", responses={429: {}})
def comparativo(
    request: Request,
    usuario: PortalDep,
    db: DbDep,
    seguradora: Seguradora,
    referencia: date,
    modo: s.ModoComparativo = "proporcional",
    produto: s.ProdutoProducao | None = None,
) -> ComparativoPortal:
    consumir_cota(db, request, usuario, "comparativo", seguradora, referencia)
    rows = _linhas(
        db,
        "SELECT referencia, produto::text AS produto, realizado, pct_cresc_real"
        " FROM portal_comparativo(:s, :ref)",
        s=seguradora,
        ref=referencia,
    )
    alvo = produto or "total"
    atual, base, estimada = base_do_comparativo(rows, referencia, modo, alvo)
    return ComparativoPortal(
        seguradora=seguradora,
        referencia=referencia,
        ano_atual=referencia.year,
        ano_anterior=referencia.year - 1,
        modo=modo,
        produto=alvo,
        valor_atual=atual,
        valor_base=base,
        variacao_pct=variacao(atual, base),
        base_estimada=estimada,
        rotulo_base="base estimada" if estimada else None,
    )


# --- parcelas do Prêmio Aceito ---


class ConsultaParcelasPortalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seguradora: Seguradora
    competencia: date
    busca: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=60)] | None
    ) = None
    pagina: Annotated[int, Field(ge=1, le=200)] = 1


class ParcelaPortal(BaseModel):
    apolice: str | None
    parcela: str | None
    produto: str
    premio: Decimal
    segurado: str | None


class ConsultaParcelasPortalOut(BaseModel):
    itens: list[ParcelaPortal]
    total: int
    pagina: int
    por_pagina: int


@router.post("/parcelas/consulta", responses={422: {}, 429: {}})
def parcelas(
    dados: ConsultaParcelasPortalIn, request: Request, usuario: PortalDep, db: DbDep
) -> ConsultaParcelasPortalOut:
    if dados.competencia.day != 1:
        raise HTTPException(422, "A competência deve ser o primeiro dia do mês")
    consumir_cota(db, request, usuario, "parcelas", dados.seguradora, dados.competencia)
    filtros = {"s": dados.seguradora, "c": dados.competencia, "b": dados.busca}
    with erros_de_negocio():
        rows = _linhas(
            db,
            "SELECT apolice, parcela, produto::text AS produto, premio, segurado, total"
            " FROM portal_parcelas(:s, :c, :b, :p)",
            **filtros,
            p=dados.pagina,
        )
        total = rows[0]["total"] if rows else 0
        if not rows and dados.pagina > 1:
            contagem = _linhas(
                db, "SELECT total FROM portal_parcelas(:s, :c, :b, 1) LIMIT 1", **filtros
            )
            total = contagem[0]["total"] if contagem else 0
    return ConsultaParcelasPortalOut(
        itens=[ParcelaPortal.model_validate(r) for r in rows],
        total=total,
        pagina=dados.pagina,
        por_pagina=POR_PAGINA,
    )
