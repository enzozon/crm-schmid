import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.alertas import schemas as s
from app.auth.deps import DbDep, UsuarioAtual, exige_papel

_interno = exige_papel("gestor", "administrativo", "comercial")
InternoDep = Annotated[UsuarioAtual, Depends(_interno)]
GestorDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]
EdicaoDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor", "comercial"))]
router = APIRouter(
    prefix="/alertas",
    tags=["alertas"],
    dependencies=[Depends(_interno)],
    responses={401: {}, 403: {}},
)

_JOINS = """
FROM alertas_comerciais a
JOIN corretores c ON (c.tenant_id, c.id) = (a.tenant_id, a.corretor_id)
LEFT JOIN usuarios u ON (u.tenant_id, u.id) = (c.tenant_id, c.responsavel_id)
"""
_CAMPOS = """
SELECT a.id, a.tipo, a.urgencia, a.competencia, a.vencimento, a.marco_dias,
       a.valor_atual, a.valor_referencia, a.limiar_aplicado, a.situacao, a.motivo,
       a.acao, a.gerado_em,
       CASE WHEN a.tipo IN ('queda_mes_ano_anterior', 'queda_acumulado_ano')
            THEN (a.valor_atual - a.valor_referencia) / nullif(a.valor_referencia, 0)
       END AS variacao,
       jsonb_build_object('id', c.id, 'nome', c.nome) AS corretor,
       CASE WHEN u.id IS NOT NULL THEN jsonb_build_object('id', u.id, 'nome', u.nome)
       END AS responsavel
"""
_LIMIAR = """
SELECT tipo, ativo, limiar, base_minima, janela_meses, marcos_dias, atualizado_em, atualizado_por
"""


@contextmanager
def erros_alertas() -> Iterator[None]:
    try:
        yield
    except DBAPIError as erro:
        codigo = getattr(erro.orig, "sqlstate", None)
        if codigo in {"AL403", "AL404", "AL409", "AL422"}:
            diagnostico = getattr(erro.orig, "diag", None)
            detalhe = getattr(diagnostico, "message_primary", "Operação recusada")
            raise HTTPException(int(codigo[2:]), detalhe) from erro
        if codigo in {"23502", "23514", "22003"}:
            raise HTTPException(422, "Configuração ou situação inválida") from erro
        raise


@router.get("")
def listar(
    db: DbDep, usuario: InternoDep, filtros: Annotated[s.Filtros, Query()]
) -> s.ListaAlertas:
    if filtros.responsavel_id is not None and usuario.papel == "comercial":
        raise HTTPException(403, "Filtro disponível apenas para gestão")
    params = filtros.model_dump(exclude_none=True)
    colunas = {
        "situacao": "a.situacao",
        "tipo": "a.tipo",
        "urgencia": "a.urgencia",
        "competencia": "a.competencia",
        "responsavel_id": "c.responsavel_id",
    }
    where = " WHERE true" + "".join(
        f" AND {coluna} = :{campo}" for campo, coluna in colunas.items() if campo in params
    )
    total = db.execute(text("SELECT count(*)" + _JOINS + where), params).scalar_one()
    itens = db.execute(
        text(
            _CAMPOS
            + _JOINS
            + where
            + " ORDER BY a.urgencia DESC, a.vencimento ASC NULLS LAST, a.competencia DESC,"
            " a.gerado_em DESC, a.id LIMIT :limite OFFSET :offset"
        ),
        params,
    ).mappings()
    return s.ListaAlertas(
        itens=[s.AlertaComercial.model_validate(row) for row in itens], total=total
    )


@router.get("/resumo")
def resumo(db: DbDep) -> s.ResumoAlertas:
    rows = db.execute(
        text("""
        SELECT tipo, count(*) AS abertos, count(*) FILTER (WHERE urgencia = 'alta') AS altos
        FROM alertas_comerciais WHERE situacao = 'aberto' GROUP BY tipo
    """)
    )
    por_tipo = {}
    altos = 0
    for tipo, abertos, urgentes in rows:
        por_tipo[tipo] = abertos
        altos += urgentes
    return s.ResumoAlertas(por_tipo=por_tipo, urgencia_alta=altos)


@router.get("/limiares")
def limiares(db: DbDep) -> list[s.Limiar]:
    rows = db.execute(text(_LIMIAR + " FROM alertas_limiares ORDER BY tipo")).mappings()
    return [s.Limiar.model_validate(row) for row in rows]


@router.put("/limiares/{tipo}", responses={409: {}, 422: {}})
def atualizar_limiar(
    tipo: s.Tipo, dados: s.AlterarLimiar, db: DbDep, _gestor: GestorDep
) -> s.Limiar:
    with erros_alertas():
        row = (
            db.execute(
                text(
                    _LIMIAR + " FROM alertas_atualizar_limiar(CAST(:tipo AS tipo_alerta),"
                    " CAST(:config AS jsonb))"
                ),
                {
                    "tipo": tipo,
                    "config": json.dumps(dados.model_dump(mode="json", exclude_unset=True)),
                },
            )
            .mappings()
            .one()
        )
    return s.Limiar.model_validate(row)


@router.post("/recalcular", responses={409: {}, 422: {}})
def recalcular(
    db: DbDep, _gestor: GestorDep, dados: s.Recalcular | None = None
) -> s.ResultadoCalculo:
    with erros_alertas():
        row = (
            db.execute(
                text("SELECT * FROM alertas_gerar(:competencia)"),
                {"competencia": dados.competencia if dados else None},
            )
            .mappings()
            .one()
        )
    return s.ResultadoCalculo.model_validate(row)


@router.patch("/{id}", responses={404: {}, 409: {}})
def atualizar(
    id: UUID, dados: s.AlterarSituacao, db: DbDep, _editor: EdicaoDep
) -> s.AlertaComercial:
    with erros_alertas():
        db.execute(
            text(
                "SELECT alerta_atualizar(:id, CAST(:situacao AS situacao_alerta), :acao, :motivo)"
            ),
            {"id": id, **dados.model_dump()},
        )
    row = db.execute(text(_CAMPOS + _JOINS + " WHERE a.id = :id"), {"id": id}).mappings().one()
    return s.AlertaComercial.model_validate(row)
