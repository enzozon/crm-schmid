"""Migração 0129 (spec 067): sobe, desce e recusa descer com dados."""

import os
import uuid

import pytest
from sqlalchemy import Engine

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from tests.test_bradesco_consulta_rls import TABELAS, contar, semear
from tests.test_cadastro_db import _alembic
from tests.test_suhai_producao_rls import linhas


def test_migracao_sobe_desce_e_recusa_com_dados(
    owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    def existem() -> list[bool]:
        return [
            linhas(owner_engine, f"SELECT to_regclass('{t}')")[0][0] is not None for t in TABELAS
        ]

    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    try:
        assert _alembic("downgrade", "0128").returncode == 0  # vazia: desce sem confirmar
        assert not any(existem())
        assert _alembic("upgrade", "head").returncode == 0
        semear(owner_engine, tenant)
        recusa = _alembic("downgrade", "0128")
        assert recusa.returncode != 0 and "0129 recusado" in recusa.stderr
        assert contar(owner_engine) == [1, 1]
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        assert _alembic("downgrade", "0128").returncode == 0
        assert not any(existem())
    finally:
        sobe = _alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
    assert all(existem())
