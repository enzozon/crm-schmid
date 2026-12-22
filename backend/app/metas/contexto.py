import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.engine import Result
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, exige_papel

router = APIRouter(
    prefix="/metas",
    tags=["metas"],
    dependencies=[Depends(exige_papel("gestor", "administrativo", "comercial"))],
    responses={401: {}, 403: {}, 404: {}, 409: {}, 422: {}},
)


@dataclass
class Contexto:
    db: Session
    tenant: UUID
    usuario: UUID
    codigo: str | None
    editor: bool
    hoje: date

    def sql(self, consulta: str, **params: Any) -> Result[*tuple[Any, ...]]:
        return self.db.execute(text(consulta), params)

    def comercial(self) -> None:
        if self.codigo is None:
            raise HTTPException(403, "Exige código comercial ativo")

    def exige_editor(self) -> None:
        if not self.editor:
            raise HTTPException(403, "Exige editor de metas")

    def titular(self, usuario: UUID) -> None:
        if not self.editor and usuario != self.usuario:
            raise HTTPException(403, "Operação restrita ao titular")
        if not self.sql(
            "SELECT 1 FROM metas_usuarios WHERE usuario_id=:u AND comercial_ativo", u=usuario
        ).first():
            raise HTTPException(404, "Titular não encontrado")

    def aberto(self, dia: date) -> None:
        if dia < self.hoje.replace(day=1):
            raise HTTPException(409, "Competência fechada")


def contexto(db: DbDep) -> Contexto:
    t, u, c, e, h = db.execute(
        text("""SELECT app_current_tenant(),app_current_usuario(),
        app_current_codigo_comercial(),app_current_editor_metas(),
        (CURRENT_TIMESTAMP AT TIME ZONE 'America/Sao_Paulo')::date""")
    ).one()
    if not e and c is None:
        raise HTTPException(403, "Sem acesso às metas")
    return Contexto(db, t, u, c, e, h)


Ctx = Annotated[Contexto, Depends(contexto)]


def travar(
    ctx: Contexto, grupo: str, chaves: set[tuple[str, str]], titular: UUID | None = None
) -> None:
    """Primeiro estabiliza os IDs de venda, depois trava as competências antigas e novas.
    O namespace das vendas é por seguradora no tenant, mesmo entre titulares diferentes; o das
    competências é do titular (quem chama, salvo quando o editor age sobre outro).
    """
    prefixo = [grupo, str(ctx.tenant)]
    if grupo == "competencia":
        prefixo.append(str(titular or ctx.usuario))
    ordenadas = [json.dumps([*prefixo, a, b]) for a, b in sorted(chaves)]
    ctx.sql(
        """SELECT pg_advisory_xact_lock(hashtextextended(chave,0))
        FROM unnest(CAST(:chaves AS text[])) WITH ORDINALITY AS lote(chave,posicao)
        ORDER BY posicao""",
        chaves=ordenadas,
    ).all()


@contextmanager
def escrita() -> Iterator[None]:
    try:
        yield
    except IntegrityError as exc:
        estado = getattr(exc.orig, "sqlstate", None)
        raise HTTPException(
            409 if estado == "23505" else 422,
            "Conflito de registro" if estado == "23505" else "Registro inválido",
        ) from None
