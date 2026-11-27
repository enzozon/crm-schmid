import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine

from app.db import make_app_engine, sqlalchemy_url


def db_url(var: str) -> str:
    url = os.environ.get(var)
    if not url:
        pytest.skip(f"{var} não definida (testes de banco)")
    return url


@pytest.fixture(scope="session")
def migration_url() -> str:
    return db_url("MIGRATION_DATABASE_URL")


@pytest.fixture(scope="session")
def owner_engine(migration_url: str) -> Iterator[Engine]:
    engine = create_engine(sqlalchemy_url(migration_url))
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_engine() -> Iterator[Engine]:
    # pool de 1 conexão: toda transação reusa a mesma conexão física
    engine = make_app_engine(db_url("DATABASE_URL"), pool_size=1, max_overflow=0)
    yield engine
    engine.dispose()
