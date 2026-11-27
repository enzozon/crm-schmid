"""Conexão do app como crm_app (DATABASE_URL), sujeita a RLS.

O inquilino vale só dentro da transação (set_config(..., true) = SET LOCAL): ao devolver a
conexão ao pool, o valor some e a próxima transação não o herda.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.settings import Settings


def sqlalchemy_url(url: str) -> str:
    """postgresql://... usa o driver psycopg 3 (o padrão do SQLAlchemy seria psycopg2)."""
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


@lru_cache
def get_engine() -> Engine:
    url = Settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL não definida")
    return create_engine(sqlalchemy_url(url), pool_pre_ping=True)


@contextmanager
def tenant_session(tenant_id: uuid.UUID, engine: Engine | None = None) -> Iterator[Session]:
    """Abre uma transação com app.tenant = tenant_id; commit ao sair, rollback em erro."""
    with Session(engine or get_engine()) as session, session.begin():
        session.execute(
            text("SELECT set_config('app.tenant', :tenant, true)"),
            {"tenant": str(tenant_id)},
        )
        yield session
