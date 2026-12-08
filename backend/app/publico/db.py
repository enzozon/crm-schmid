"""Conexão do portal público como crm_publico (PUBLICO_DATABASE_URL), separada do crm_app."""

from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session

from app.db import Papel, _papel, sqlalchemy_url
from app.publico.config import get_publico_settings


def confere_papel_publico(papel: Papel) -> None:
    if (
        papel.rolname != "crm_publico"
        or papel.superuser
        or papel.bypassrls
        or papel.dono_public
        or papel.membro_app
        or papel.membro_owner
        or papel.membro_auth
        or papel.createdb
        or papel.createrole
    ):
        raise RuntimeError(f"Conexão do portal recusada: papel {papel.rolname!r}; use crm_publico")


def _recusa_fora_do_publico(dbapi_connection: Any, _record: Any) -> None:
    confere_papel_publico(_papel(dbapi_connection))


def make_publico_engine(url: str, **kwargs: Any) -> Engine:
    """Pool pequeno e sem overflow: esgotado, a rota responde 503 em 5 s (handler do main)."""
    opcoes: dict[str, Any] = {
        "pool_size": 3,
        "max_overflow": 0,
        "pool_timeout": 5,
        "pool_pre_ping": True,
    }
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True, **(opcoes | kwargs))
    event.listen(engine, "connect", _recusa_fora_do_publico)
    return engine


@lru_cache
def get_publico_engine() -> Engine | None:
    url = get_publico_settings().publico_database_url
    return make_publico_engine(url) if url else None


def sessao_publico() -> Iterator[Session]:
    """Uma transação por requisição; sem PUBLICO_DATABASE_URL o portal fica fora (503)."""
    engine = get_publico_engine()
    if engine is None:
        raise HTTPException(503, detail="portal_indisponivel")
    with Session(engine) as session:
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
