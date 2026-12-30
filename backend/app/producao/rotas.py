"""API de produção, com a identidade e as permissões da sessão do CRM."""

import csv
from datetime import date, timedelta
from io import StringIO
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.auth.deps import DbDep, UsuarioAtual, exige_papel
from app.exportacoes import auditar_exportacao
from app.ezze.rotas import router as ezze_router
from app.mapfre_producao.rotas import router as mapfre_router
from app.producao import bradesco_fontes as bf
from app.producao import consultas as q
from app.producao import indicadores as i
from app.producao import schemas as s
from app.producao.bradesco_conferencia import router as bradesco_conferencia_router
from app.producao.coletas import router as coletas_router
from app.producao.conferencia import router as conferencia_router
from app.producao.fechamento import router as fechamento_router
from app.producao.importacoes import erros_producao
from app.producao.importacoes import router as importacoes_router
from app.producao.regioes.calculo import FiltrosRegioes, calcular_regioes
from app.producao.regioes.mapa import abrir
from app.producao.regioes.planilha import planilha_regioes
from app.producao.youse import GestorDep
from app.producao.youse import router as youse_router
from app.producao.youse_conferencia import router as youse_conferencia_router
from app.settings import get_settings
from app.suhai_producao.rotas import router as suhai_router

_interno = exige_papel("gestor", "administrativo", "comercial")
InternoDep = Annotated[UsuarioAtual, Depends(_interno)]
router = APIRouter(
    prefix="/producao",
    tags=["producao"],
    dependencies=[Depends(_interno)],
    responses={401: {}, 403: {}},
)
router.include_router(importacoes_router)
router.include_router(coletas_router)
router.include_router(youse_router)
router.include_router(bradesco_conferencia_router)
router.include_router(youse_conferencia_router)
router.include_router(fechamento_router)
router.include_router(suhai_router)
router.include_router(mapfre_router)
router.include_router(conferencia_router)
router.include_router(ezze_router)


class Filtros(BaseModel):
    referencia: date | None = None
    competencia_pa: date | None = None
    periodo: s.PeriodoProducao = "mes"
    produto: s.ProdutoProducao | None = None
    busca: str | None = Field(default=None, max_length=200)


class FiltrosLista(Filtros):
    ordem: str = Field(default="total:desc", max_length=40)


class FiltrosComparativo(BaseModel):
    referencia: date | None = None
    produto: s.ProdutoProducao | None = None
    busca: str | None = Field(default=None, max_length=200)
    modo: s.ModoComparativo = "proporcional"


def escopo(usuario: UsuarioAtual) -> s.EscopoProducao:
    return "carteira" if usuario.papel == "comercial" else "grupo"


@router.get("/bradesco/fontes")
def fontes_bradesco(
    db: DbDep,
    usuario: GestorDep,
    mes: Annotated[str | None, Query(pattern=r"^[0-9]{4}-[0-9]{2}-01$")] = None,
) -> s.FontesBradesco:
    atual = bf.hoje().replace(day=1)
    try:
        pedido = date.fromisoformat(mes) if mes else (atual - timedelta(days=1)).replace(day=1)
    except ValueError:
        raise HTTPException(422, detail="Mês inválido") from None
    if pedido > atual:
        raise HTTPException(422, detail="Mês futuro")
    return bf.fontes(db, pedido)


@router.get("/referencias")
def referencias(db: DbDep) -> s.ReferenciasProducao:
    return q.referencias(db)


@router.get("/visao-geral")
def visao(
    db: DbDep,
    usuario: InternoDep,
    filtros: Annotated[Filtros, Query()],
) -> s.VisaoGeralProducao:
    f = filtros
    return i.visao(
        db, f.periodo, f.referencia, f.competencia_pa, f.produto, f.busca, escopo(usuario)
    )


@router.get("/evolucao", responses={404: {}})
def evolucao(
    db: DbDep,
    produto: s.ProdutoProducao | None = None,
    corretor_id: UUID | None = None,
) -> s.EvolucaoProducao:
    return i.evolucao(db, produto, corretor_id)


@router.get("/corretoras")
def corretoras(db: DbDep, filtros: Annotated[FiltrosLista, Query()]) -> s.ListaCorretorasProducao:
    f = filtros
    return q.tabela(db, f.referencia, f.competencia_pa, f.periodo, f.produto, f.busca, f.ordem)


def celula(valor: object) -> object:
    if isinstance(valor, float):
        return f"{valor:.2f}".replace(".", ",")
    if isinstance(valor, str) and valor.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + valor
    return valor


def csv_resposta(nome: str, rows: list[list[object]]) -> Response:
    saida = StringIO(newline="")
    escritor = csv.writer(saida, delimiter=";")
    escritor.writerows([celula(v) for v in row] for row in rows)
    return Response(
        saida.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{nome}.csv"'},
    )


CSV_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/csv": {"schema": {"type": "string"}}}}
}


@router.get("/corretoras.csv", response_class=Response, responses=CSV_RESPONSE)
def corretoras_csv(db: DbDep, filtros: Annotated[FiltrosLista, Query()]) -> Response:
    tabela = corretoras(db, filtros)
    auditar_exportacao(
        db, "corretoras", filtros.model_dump(mode="json", exclude={"ordem"}), len(tabela.itens)
    )
    rows: list[list[object]] = [
        [
            "Referência",
            tabela.referencia,
            "Período",
            tabela.periodo,
            "Competência PA",
            tabela.competencia_pa,
        ],
        [
            "Corretora",
            "Documento",
            "Auto",
            "Residencial",
            "Demais RE",
            "Total",
            "Itens",
            "% Real/Obj",
            "% do objetivo do grupo",
            "Prêmio aceito",
            "Status",
            "Fonte",
            "Nome no Bradesco",
            "Prêmio aceito no ano",
        ],
    ]
    rows.extend(
        [
            r.nome,
            r.documento_mascarado,
            r.auto,
            r.residencial,
            r.demais_re,
            r.total,
            r.itens,
            r.pct_real_obj,
            r.pct_obj_grupo_bi,
            r.premio_aceito,
            r.status,
            r.fonte_pel,
            r.nome_bradesco,
            r.premio_aceito_ano,
        ]
        for r in tabela.itens
    )
    return csv_resposta("corretoras", rows)


@router.get("/corretoras/{corretor_id}", responses={404: {}})
def ficha(
    corretor_id: UUID,
    db: DbDep,
    referencia: date | None = None,
    periodo: s.PeriodoProducao = "mes",
    competencia_pa: date | None = None,
) -> s.FichaCorretoraProducao:
    return i.ficha(db, corretor_id, referencia, periodo, competencia_pa)


@router.post("/corretoras/{corretor_id}/parcelas/consulta", responses={404: {}, 422: {}})
def consultar_parcelas(
    corretor_id: UUID,
    dados: s.ConsultaParcelasRequest,
    db: DbDep,
) -> s.ConsultaParcelasResponse:
    if dados.competencia.day != 1:
        raise HTTPException(422, "A competência deve ser o primeiro dia do mês")
    limite = 50
    with erros_producao():
        rows = q.linhas(
            db,
            "SELECT * FROM producao_parcelas_ler(:id, :comp, :busca, :lim, :off, true)",
            id=corretor_id,
            comp=dados.competencia,
            busca=dados.busca,
            lim=limite,
            off=(dados.pagina - 1) * limite,
        )
    r = rows[0]
    return s.ConsultaParcelasResponse(
        itens=[s.ParcelaAceita.model_validate(row) for row in rows if row["id"] is not None],
        total=r["total"],
        pagina=dados.pagina,
        por_pagina=limite,
        resumo=s.ConsultaParcelasResponseResumo(
            parcelas=r["total"],
            apolices=r["apolices"],
            premio_total=r["premio_total"],
        ),
    )


@router.get("/comparativo", responses={409: {}})
def comparativo(
    db: DbDep,
    usuario: InternoDep,
    filtros: Annotated[FiltrosComparativo, Query()],
) -> s.ComparativoProducao:
    f = filtros
    return i.comparativo(db, f.referencia, f.modo, f.produto, f.busca, escopo(usuario))


@router.get("/comparativo.csv", response_class=Response, responses={**CSV_RESPONSE, 409: {}})
def comparativo_csv(
    db: DbDep,
    usuario: InternoDep,
    filtros: Annotated[FiltrosComparativo, Query()],
) -> Response:
    dados = comparativo(db, usuario, filtros)
    auditar_exportacao(db, "comparativo", filtros.model_dump(mode="json"), len(dados.linhas))
    rows: list[list[object]] = [
        ["Referência", dados.referencia, "Modo", dados.modo],
        [
            "Corretora",
            "Ano anterior cheio",
            "Base",
            "Atual",
            "Diferença",
            "Variação %",
            "Base estimada",
            "Base indisponível",
            "Status",
            "Nome no Bradesco",
        ],
    ]
    if not dados.linhas:
        return csv_resposta("comparativo", rows[1:])
    rows.extend(
        [
            r.nome,
            r.valor_anterior_cheio,
            r.valor_base,
            r.valor_atual,
            r.diferenca,
            r.variacao_pct,
            "Sim" if r.base_estimada else "Não",
            "Sim" if r.base_indisponivel else "Não",
            r.status,
            r.nome_bradesco,
        ]
        for r in dados.linhas
    )
    return csv_resposta("comparativo", rows)


@router.get("/regioes")
def regioes(
    db: DbDep, usuario: InternoDep, filtros: Annotated[FiltrosRegioes, Query()]
) -> s.RegioesProducao:
    return calcular_regioes(db, usuario, filtros)


@router.post("/regioes/mapa")
def abrir_mapa(db: DbDep, resposta: Response) -> s.AberturaMapa:
    """Conta uma abertura do Google Maps e só então entrega a chave (spec 049)."""
    resposta.headers["Cache-Control"] = "no-store"
    return abrir(db, get_settings().google_maps_browser_key)


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/regioes.xlsx", response_class=Response, responses={200: {"content": {XLSX: {}}}})
def regioes_xlsx(
    db: DbDep, usuario: InternoDep, filtros: Annotated[FiltrosRegioes, Query()]
) -> Response:
    dados = calcular_regioes(db, usuario, filtros)
    auditar_exportacao(db, "regioes", filtros.model_dump(mode="json"), len(dados.corretores))
    nome = f"producao-regioes-{dados.referencia or 'sem-referencia'}-{dados.periodo}.xlsx"
    return Response(
        planilha_regioes(dados),
        media_type=XLSX,
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )
