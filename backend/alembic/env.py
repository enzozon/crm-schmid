"""Migrações rodam como crm_owner via MIGRATION_DATABASE_URL (sem fallback para DATABASE_URL).

Sem autogenerate: as migrações são escritas à mão (SQL explícito de RLS).
"""

import logging
import os

from sqlalchemy import Connection, create_engine, pool, text

from alembic import context
from app.db import ROLE_CHECK_SQL, sqlalchemy_url
from app.logs import configurar_logs

# Mesma política da API (spec 012): JSON mascarado, SQLAlchemy sem payload, exceção sem valores.
configurar_logs(os.environ.get("APP_ENV", "development"))


def database_url() -> str:
    url = os.environ.get("MIGRATION_DATABASE_URL")
    if not url:
        raise RuntimeError("Defina MIGRATION_DATABASE_URL (papel crm_owner) para migrar")
    return sqlalchemy_url(url)


def exige_papel_de_migracao(connection: Connection) -> None:
    rolname, _, _, dono_public = connection.execute(text(ROLE_CHECK_SQL)).one()
    if rolname == "crm_app" or not dono_public:
        raise RuntimeError(
            f"Migração recusada: papel {rolname!r} não é o dono do schema public "
            "(use MIGRATION_DATABASE_URL com crm_owner, nunca crm_app)"
        )
    connection.rollback()


def run_migrations_offline() -> None:
    context.configure(url=database_url(), literal_binds=True)
    with context.begin_transaction():
        context.execute("SET lock_timeout = '5s'")
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url(), poolclass=pool.NullPool, hide_parameters=True)
    with engine.connect() as connection:
        exige_papel_de_migracao(connection)
        # A sessão conserva o limite entre as transações de revisões distintas.
        connection.execute(text("SET lock_timeout = '5s'"))
        connection.commit()
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()


try:
    if context.is_offline_mode():
        run_migrations_offline()
    else:
        run_migrations_online()
except Exception as erro:
    if type(erro) is RuntimeError:  # recusa escrita por nós (env.py ou migração), sem dado do banco
        raise
    # O texto do driver (DETAIL/CONTEXT/SQL) pode trazer linhas e valores: só classe e frames.
    logging.getLogger("alembic.env").exception("Falha na migração")
    raise RuntimeError("Migração falhou; veja o log JSON (classe, SQLSTATE e frames)") from None
