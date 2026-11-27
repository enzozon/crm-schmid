"""Conexão do app como crm_app (DATABASE_URL), sujeita a RLS.

O inquilino vale só dentro da transação (set_config(..., true) = SET LOCAL): ao devolver a
conexão ao pool, o valor some e a próxima transação não o herda.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session

from app.settings import Settings


def sqlalchemy_url(url: str) -> str:
    """postgresql://... usa o driver psycopg 3 (o padrão do SQLAlchemy seria psycopg2)."""
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


# Papel efetivo: nome, superusuário, BYPASSRLS e se é (ou herda) o dono do schema public.
ROLE_CHECK_SQL = (
    "SELECT r.rolname, r.rolsuper, r.rolbypassrls, pg_has_role(current_user, n.nspowner, 'MEMBER')"
    " FROM pg_roles r, pg_namespace n WHERE r.rolname = current_user AND n.nspname = 'public'"
)


def _recusa_papel_privilegiado(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(ROLE_CHECK_SQL)
        rolname, superuser, bypassrls, dono_public = cursor.fetchone()
    finally:
        cursor.close()
        dbapi_connection.rollback()
    if superuser or bypassrls or dono_public:
        raise RuntimeError(
            f"Conexão do app recusada: papel {rolname!r} é privilegiado "
            "(superusuário, BYPASSRLS ou dono do schema public); use o papel crm_app"
        )


def make_app_engine(url: str, **kwargs: Any) -> Engine:
    """Engine do app: recusa papel privilegiado e esconde parâmetros SQL em erros (LGPD)."""
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True, **kwargs)
    event.listen(engine, "connect", _recusa_papel_privilegiado)
    return engine


@lru_cache
def get_engine() -> Engine:
    url = Settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL não definida")
    return make_app_engine(url, pool_pre_ping=True)


@contextmanager
def tenant_session(tenant_id: uuid.UUID, engine: Engine | None = None) -> Iterator[Session]:
    """Abre uma transação com app.tenant = tenant_id; commit ao sair, rollback em erro."""
    with Session(engine or get_engine()) as session, session.begin():
        session.execute(
            text("SELECT set_config('app.tenant', :tenant, true)"),
            {"tenant": str(tenant_id)},
        )
        yield session


def sessao_db() -> Iterator[Session]:
    """Uma transação por requisição: commit no fim, rollback em qualquer exceção."""
    with Session(get_engine()) as session:
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
