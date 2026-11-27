"""Prova o isolamento por inquilino em rls_probe conectando como crm_app."""

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.db import tenant_session

TENANT_A = uuid.UUID("00000000-0000-4000-8000-00000000000a")
TENANT_B = uuid.UUID("00000000-0000-4000-8000-00000000000b")


@pytest.fixture
def probe_rows(owner_engine: Engine) -> Iterator[None]:
    """Linhas fictícias de A e B, gravadas como crm_owner (FORCE RLS vale até para o dono)."""
    with owner_engine.begin() as conn:
        conn.execute(text("TRUNCATE rls_probe"))
        for tenant, valores in ((TENANT_A, ["a1", "a2"]), (TENANT_B, ["b1"])):
            conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant)})
            for valor in valores:
                conn.execute(
                    text("INSERT INTO rls_probe (tenant_id, valor) VALUES (:t, :v)"),
                    {"t": tenant, "v": valor},
                )
    yield
    with owner_engine.begin() as conn:
        conn.execute(text("TRUNCATE rls_probe"))


pytestmark = pytest.mark.usefixtures("probe_rows")

COUNT = text("SELECT count(*) FROM rls_probe")


def test_app_role_is_not_privileged(app_engine: Engine) -> None:
    with app_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles "
                "WHERE rolname = current_user"
            )
        ).one()
    assert tuple(row) == ("crm_app", False, False)


def test_sem_tenant_ve_zero_linhas(app_engine: Engine) -> None:
    with app_engine.connect() as conn:
        assert conn.execute(COUNT).scalar_one() == 0


@pytest.mark.parametrize("valor", ["", "nao-e-uuid"])
def test_tenant_vazio_ou_invalido_falha_fechado(app_engine: Engine, valor: str) -> None:
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant', :v, true)"), {"v": valor})
        assert conn.execute(COUNT).scalar_one() == 0
        with pytest.raises(DBAPIError, match="row-level security"):
            conn.execute(
                text("INSERT INTO rls_probe (tenant_id, valor) VALUES (:t, 'x')"),
                {"t": TENANT_A},
            )


def test_tenant_a_ve_so_linhas_de_a(app_engine: Engine) -> None:
    with tenant_session(TENANT_A, app_engine) as session:
        rows = session.execute(text("SELECT tenant_id, valor FROM rls_probe ORDER BY valor")).all()
    assert [(r.tenant_id, r.valor) for r in rows] == [(TENANT_A, "a1"), (TENANT_A, "a2")]


def test_tenant_a_insere_em_a_mas_nao_em_b(app_engine: Engine) -> None:
    with tenant_session(TENANT_A, app_engine) as session:
        session.execute(
            text("INSERT INTO rls_probe (tenant_id, valor) VALUES (:t, 'a3')"), {"t": TENANT_A}
        )
        assert session.execute(COUNT).scalar_one() == 3

    with (
        pytest.raises(DBAPIError, match="row-level security"),
        tenant_session(TENANT_A, app_engine) as session,
    ):
        session.execute(
            text("INSERT INTO rls_probe (tenant_id, valor) VALUES (:t, 'b2')"), {"t": TENANT_B}
        )


def test_tenant_a_nao_move_linha_para_b(app_engine: Engine) -> None:
    with (
        pytest.raises(DBAPIError, match="row-level security"),
        tenant_session(TENANT_A, app_engine) as session,
    ):
        session.execute(text("UPDATE rls_probe SET tenant_id = :t"), {"t": TENANT_B})


def test_conexao_do_pool_nao_herda_tenant(app_engine: Engine) -> None:
    with tenant_session(TENANT_A, app_engine) as session:
        pid_a = session.execute(text("SELECT pg_backend_pid()")).scalar_one()
        assert session.execute(COUNT).scalar_one() == 2

    with app_engine.connect() as conn:
        assert conn.execute(text("SELECT pg_backend_pid()")).scalar_one() == pid_a
        assert conn.execute(COUNT).scalar_one() == 0


@pytest.mark.parametrize(
    "ddl",
    [
        "CREATE TABLE rls_intrusa (id int)",
        "ALTER TABLE rls_probe DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE rls_probe NO FORCE ROW LEVEL SECURITY",
    ],
)
def test_app_nao_tem_ddl(app_engine: Engine, ddl: str) -> None:
    with app_engine.begin() as conn, pytest.raises(DBAPIError, match="permission denied|owner"):
        conn.execute(text(ddl))


def test_app_nao_desliga_row_security(app_engine: Engine) -> None:
    with app_engine.begin() as conn:
        conn.execute(text("SET LOCAL row_security = off"))
        with pytest.raises(DBAPIError, match="row-level security"):
            conn.execute(COUNT)
