"""Migrações rodam como crm_owner: MIGRATION_DATABASE_URL, senão DATABASE_URL.

Sem autogenerate: as migrações são escritas à mão (SQL explícito de RLS).
"""

import os
from logging.config import fileConfig

from sqlalchemy import create_engine, pool

from alembic import context
from app.db import sqlalchemy_url

if context.config.config_file_name:
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)


def database_url() -> str:
    url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Defina MIGRATION_DATABASE_URL (ou DATABASE_URL) para migrar")
    return sqlalchemy_url(url)


def run_migrations_offline() -> None:
    context.configure(url=database_url(), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
