from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

RECUSAS_ROBO = {
    "robo_indisponivel",
    "status_invalido",
    "sem_aceite",
    "ja_na_fila",
    "robo_pausado",
    "robo_parado",
}


def recusa_robo(erro: DBAPIError) -> str | None:
    codigo = getattr(getattr(erro.orig, "diag", None), "message_primary", None)
    if getattr(erro.orig, "sqlstate", None) == "P0001" and codigo in RECUSAS_ROBO:
        return str(codigo)
    return None


def enfileirar(db: Session, par: UUID) -> UUID:
    with db.begin_nested():
        return UUID(
            str(db.execute(text("SELECT cadastro_disparar_robo(:id)"), {"id": par}).scalar_one())
        )
