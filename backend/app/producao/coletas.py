"""Fila de pedidos de coleta compartilhada pela API e pelo operador."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, UsuarioAtual, exige_papel
from app.producao.schemas import ColetaBradesco

router = APIRouter(prefix="/coletas")
GestorDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]
_leitura = exige_papel("gestor", "administrativo")

_SELECAO = """
    SELECT c.id, c.situacao, u.nome AS pedido_por_nome,
           c.criado_em, c.iniciado_em, c.concluido_em,
           c.resumo - 'codigo' - 'pendencias_avisadas' AS resumo
      FROM coletas_bradesco c
      LEFT JOIN usuarios u ON (u.tenant_id, u.id) = (c.tenant_id, c.pedido_por)
"""


def travar_fila(db: Session, tenant: UUID) -> None:
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('coletas_bradesco:' || :t, 0))"),
        {"t": str(tenant)},
    )


@router.post("", status_code=201, responses={409: {"model": ColetaBradesco}})
def pedir_coleta(db: DbDep, usuario: GestorDep, response: Response) -> ColetaBradesco:
    travar_fila(db, usuario.tenant_id)
    existente = (
        db.execute(text(_SELECAO + " WHERE c.situacao IN ('pendente', 'rodando')"))
        .mappings()
        .one_or_none()
    )
    if existente is not None:
        response.status_code = 409
        return ColetaBradesco.model_validate(existente)
    criada = (
        db.execute(
            text("""
            INSERT INTO coletas_bradesco (tenant_id, pedido_por) VALUES (:tenant, :usuario)
            RETURNING id, situacao, criado_em, iniciado_em, concluido_em, resumo
        """),
            {"tenant": usuario.tenant_id, "usuario": usuario.id},
        )
        .mappings()
        .one()
    )
    return ColetaBradesco.model_validate({**criada, "pedido_por_nome": usuario.nome})


@router.get("/ultima", dependencies=[Depends(_leitura)])
def ultima_coleta(db: DbDep) -> ColetaBradesco | None:
    ultima = (
        db.execute(text(_SELECAO + " ORDER BY c.criado_em DESC NULLS LAST, c.id DESC LIMIT 1"))
        .mappings()
        .one_or_none()
    )
    return ColetaBradesco.model_validate(ultima) if ultima is not None else None
