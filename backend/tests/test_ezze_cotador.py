"""Cotador Auto da Ezze: tabelas, gravador e junção com o Portal (spec 060, #664).

PostgreSQL com RLS, só dado fictício.
"""

import os
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from tests.conftest import criar_inquilino, criar_sessao, criar_usuario
from tests.test_cadastro_db import _alembic
from tests.test_carteira_db import contexto

TABELAS = ("ezze_cotador_leituras", "ezze_cotador_apolices", "ezze_fora")


def linhas(engine: Engine, sql: str, **params: Any) -> list[Any]:
    with engine.begin() as conn:
        return list(conn.execute(text(sql), params).all())


def totais(engine: Engine) -> list[int]:
    return [linhas(engine, f"SELECT count(*) FROM {t}")[0][0] for t in TABELAS]


def semear(engine: Engine, tenant: uuid.UUID) -> None:
    """Uma linha em cada tabela, sem passar pelo gravador."""
    with engine.begin() as conn:
        p = {"t": tenant, "l": uuid.uuid4()}
        for sql in (
            "INSERT INTO ezze_cotador_leituras (id, tenant_id, contagens) VALUES (:l, :t, '{}')",
            "INSERT INTO ezze_cotador_apolices (tenant_id, numero, leitura_id, emissao, situacao,"
            " valor_centavos, corretor_codigo)"
            " VALUES (:t, '1', :l, '2026-12-01', 'Emitida', 1, 'C1')",
            "INSERT INTO ezze_fora (tenant_id, numero, leitura_id, motivo)"
            " VALUES (:t, '1', :l, 'motivo fictício')",
        ):
            conn.execute(text(sql), p)


# --- tabelas ---


def test_so_o_gestor_do_tenant_le(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID
) -> None:
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    semear(owner_engine, tenant)

    def ve(de: uuid.UUID, papel: str) -> list[int]:
        email = f"{uuid.uuid4().hex}@exemplo.test"
        sessao = criar_sessao(owner_engine, de, criar_usuario(owner_engine, de, email, papel))
        with app_engine.begin() as conn:
            contexto(conn, de, sessao)
            return [conn.scalar(text(f"SELECT count(*) FROM {t}")) or 0 for t in TABELAS]

    assert ve(tenant, "gestor") == [1, 1, 1]
    for de, papel in ((tenant, "comercial"), (tenant, "administrativo"), (outro, "gestor")):
        assert ve(de, papel) == [0, 0, 0], papel
    with app_engine.begin() as conn:  # sem sessão
        assert conn.scalar(text("SELECT count(*) FROM ezze_cotador_apolices")) == 0


@pytest.mark.parametrize("tabela", TABELAS)
def test_rls_forcada_e_escrita_so_do_dono(owner_engine: Engine, tabela: str) -> None:
    [rls] = linhas(
        owner_engine,
        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)",
        t=tabela,
    )
    assert tuple(rls) == (True, True)
    acessos = linhas(
        owner_engine,
        "SELECT r, p FROM unnest(ARRAY['crm_app', 'crm_auth', 'crm_publico']) r,"
        " unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) p"
        " WHERE has_table_privilege(r, :t, p)",
        t=tabela,
    )
    assert [tuple(a) for a in acessos] == [("crm_app", "SELECT")]


def test_gestor_nao_escreve(owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID) -> None:
    semear(owner_engine, tenant)
    gestora = criar_usuario(owner_engine, tenant, "gestora@exemplo.test", "gestor")
    sessao = criar_sessao(owner_engine, tenant, gestora)
    for sql in ("UPDATE ezze_cotador_apolices SET situacao = 'x'", "DELETE FROM ezze_fora"):
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, tenant, sessao)
            conn.execute(text(sql))
        assert getattr(erro.value.orig, "sqlstate", None) == "42501"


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
        assert recusa.returncode != 0 and "0130 recusado" in recusa.stderr
        assert totais(owner_engine) == [1, 1, 1]
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        assert _alembic("downgrade", "0128").returncode == 0
        assert not any(existem())
    finally:
        sobe = _alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
    assert all(existem())
