"""Permissões da produção MAPFRE com dados fictícios."""

import os
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from tests.conftest import criar_inquilino, criar_sessao, criar_usuario
from tests.test_cadastro_db import _alembic
from tests.test_carteira_db import contexto, inserir_corretor

RELATORIO = """
INSERT INTO mapfre_relatorios (tenant_id, mes, sha256, lancamentos, total_centavos, publicado_por)
VALUES (:t, '2026-01-01', repeat('a', 64), 1, -100, :u) RETURNING id
"""
TOTAL = """
INSERT INTO mapfre_totais
(tenant_id, relatorio_id, corretor_codigo, corretor_nome, lancamentos, valor_centavos)
VALUES (:t, :r, :codigo, 'Corretora fictícia', 1, -100)
"""
TABELAS = ("mapfre_relatorios", "mapfre_totais")


def test_permissoes(owner_engine: Engine, app_engine: Engine, tenant: UUID) -> None:
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    gestor = criar_usuario(owner_engine, tenant, "gestor@exemplo.test", "gestor")
    sessao = criar_sessao(owner_engine, tenant, gestor)
    with app_engine.begin() as conn:
        contexto(conn, tenant, sessao)
        relatorio = conn.scalar(text(RELATORIO), {"t": tenant, "u": gestor})
        conn.execute(text(TOTAL), {"t": tenant, "r": relatorio, "codigo": "001"})
        for tabela in TABELAS:
            assert conn.scalar(text(f"SELECT count(*) FROM {tabela}")) == 1
            assert tuple(
                conn.execute(
                    text(
                        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                        "WHERE oid = to_regclass(:t)"
                    ),
                    {"t": tabela},
                ).one()
            ) == (True, True)
        conn.execute(text("UPDATE mapfre_relatorios SET substituido_em = now()"))
    for sql in (
        "UPDATE mapfre_relatorios SET total_centavos = 0",
        "UPDATE mapfre_totais SET valor_centavos = 0",
        "DELETE FROM mapfre_totais",
        "DELETE FROM mapfre_relatorios",
    ):
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, tenant, sessao)
            conn.execute(text(sql))
        assert getattr(erro.value.orig, "sqlstate", None) == "42501"

    responsavel = criar_usuario(owner_engine, tenant, "dono@exemplo.test", "comercial")
    with owner_engine.begin() as conn:
        corretor = inserir_corretor(conn, tenant, responsavel, "100000001")
    for t, papel in (
        (tenant, "administrativo"),
        (tenant, "comercial"),
        (tenant, "corretor"),
        (outro, "gestor"),
    ):
        u = criar_usuario(
            owner_engine,
            t,
            f"{papel}@teste.test",
            papel,
            corretor_id=corretor if papel == "corretor" else None,
        )
        s = criar_sessao(owner_engine, t, u)
        with app_engine.begin() as conn:
            contexto(conn, t, s)
            for tabela in TABELAS:
                assert conn.scalar(text(f"SELECT count(*) FROM {tabela}")) == 0
            assert (
                conn.execute(text("UPDATE mapfre_relatorios SET substituido_em = now()")).rowcount
                == 0
            )
        for sql in (RELATORIO, TOTAL):
            with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
                contexto(conn, t, s)
                conn.execute(text(sql), {"t": tenant, "u": gestor, "r": relatorio, "codigo": "002"})
            assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_migracao(owner_engine: Engine, tenant: UUID, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    try:
        desce = _alembic("downgrade", "0124")
        assert desce.returncode == 0, desce.stderr
        sobe = _alembic("upgrade", "0127")
        assert sobe.returncode == 0, sobe.stderr
        gestor = criar_usuario(owner_engine, tenant, "gestor@exemplo.test", "gestor")
        with owner_engine.begin() as conn:
            conn.execute(text(RELATORIO), {"t": tenant, "u": gestor})
        recusa = _alembic("downgrade", "0124")
        assert recusa.returncode and "0127 recusado" in recusa.stderr
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        assert _alembic("downgrade", "0124").returncode == 0
    finally:
        sobe = _alembic("upgrade", "0127")
        assert sobe.returncode == 0, sobe.stderr
