import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine

from app.db import sqlalchemy_url


def _engine(var: str, **kwargs: object) -> Engine:
    url = os.environ.get(var)
    if not url:
        pytest.skip(f"{var} não definida (testes de banco)")
    return create_engine(sqlalchemy_url(url), **kwargs)


@pytest.fixture(scope="session")
def owner_engine() -> Iterator[Engine]:
    engine = _engine("MIGRATION_DATABASE_URL")
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_engine() -> Iterator[Engine]:
    # pool de 1 conexão: toda transação reusa a mesma conexão física
    engine = _engine("DATABASE_URL", pool_size=1, max_overflow=0)
    yield engine
    engine.dispose()
