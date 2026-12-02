"""Spec 012 (#42): auditorias só por função; IP/seguradora normalizados; expurgo só do operador."""

import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.conftest import criar_usuario
from tests.test_portal_db import Mundo, como, mundo  # noqa: F401 (fixture)

BACKEND = Path(__file__).resolve().parents[1]
AUDITORIAS = (
    "auditoria_auth",
    "auditoria_dados_bancarios",
    "auditoria_producao",
    "auditoria_portal",
)
INTERNAS = ("auditoria_ip(text)", "auditoria_expurgar()", "auth_auditar(uuid, uuid, text, text)")
PAPEIS = ("crm_app", "crm_auth", "public")


def _papeis(owner_engine: Engine) -> list[str]:
    with owner_engine.connect() as conn:
        existentes = set(conn.execute(text("SELECT rolname FROM pg_roles")).scalars())
    return [p for p in PAPEIS if p == "public" or p in existentes]


def _algum_privilegio(owner_engine: Engine, papel: str) -> list[str]:
    achados = []
    with owner_engine.connect() as conn:
        for tabela in AUDITORIAS:
            sql = (
                "SELECT has_table_privilege(:p, :t,"
                " 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')"
                " OR has_any_column_privilege(:p, :t, 'SELECT,INSERT,UPDATE,REFERENCES')"
                " OR has_sequence_privilege(:p, :t || '_id_seq', 'USAGE,SELECT,UPDATE')"
            )
            if conn.execute(text(sql), {"p": papel, "t": tabela}).scalar_one():
                achados.append(tabela)
        for funcao in INTERNAS:
            sql = "SELECT has_function_privilege(:p, :f, 'EXECUTE')"
            if conn.execute(text(sql), {"p": papel, "f": f"public.{funcao}"}).scalar_one():
                achados.append(funcao)
    return achados


def test_acl_efetiva_sem_dml_nem_leitura(owner_engine: Engine) -> None:
    for papel in _papeis(owner_engine):
        assert _algum_privilegio(owner_engine, papel) == [], papel


def test_crm_app_nao_insere_em_auditoria_auth(app_engine: Engine, tenant: uuid.UUID) -> None:
    with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO auditoria_auth (tenant_id, evento) VALUES (:t, 'forjado')"),
            {"t": tenant},
        )
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("10.1.2.3", "10.1.2.0/24"),
        ("10.1.2.0/24", "10.1.2.0/24"),
        ("2001:db8:1:2::1", "2001:db8:1::/48"),
        ("fulano@exemplo.test", None),
        ("12345678909", None),
        ("x" * 100, None),
        (None, None),
    ],
)
def test_auditoria_ip_normaliza(
    owner_engine: Engine, entrada: str | None, esperado: str | None
) -> None:
    with owner_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT auditoria_ip(:i)"), {"i": entrada}).scalar_one() == esperado
        )


def test_auth_auditar_nao_persiste_texto_arbitrario(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    usuario = criar_usuario(owner_engine, tenant, "fulano@exemplo.test", "comercial")
    with owner_engine.begin() as conn:
        for ip in ("fulano@exemplo.test", "10.9.8.7"):
            conn.execute(
                text("SELECT auth_auditar(:t, :u, 'teste', :ip)"),
                {"t": tenant, "u": usuario, "ip": ip},
            )
        ips = conn.execute(
            text("SELECT ip_truncado FROM auditoria_auth WHERE evento = 'teste' ORDER BY id")
        ).scalars()
        assert list(ips) == [None, "10.9.8.0/24"]


def test_portal_grava_so_seguradora_cadastrada(
    app_engine: Engine,
    owner_engine: Engine,
    mundo: Mundo,  # noqa: F811
) -> None:
    for seguradora in ("fulano@exemplo.test", "bradesco"):
        with app_engine.begin() as conn:
            como(conn, mundo, "a")
            conn.execute(
                text("SELECT portal_cota_consumir('producao', '10.0.0.0/24', :s)"),
                {"s": seguradora},
            )
    with owner_engine.connect() as conn:
        gravadas = conn.execute(
            text("SELECT seguradora FROM auditoria_portal WHERE usuario_id = :u ORDER BY id"),
            {"u": mundo.usuarios["a"]},
        ).scalars()
        assert list(gravadas) == [None, "bradesco"]


def test_expurgo_de_5_anos_so_pelo_operador(
    owner_engine: Engine, auth_engine: Engine, tenant: uuid.UUID
) -> None:
    with owner_engine.begin() as conn:
        for idade in ("6 years", "4 years"):
            conn.execute(
                text(
                    "INSERT INTO auditoria_auth (tenant_id, evento, em)"
                    " VALUES (:t, 'antigo', now() - CAST(:i AS interval))"
                ),
                {"t": tenant, "i": idade},
            )
            conn.execute(
                text(
                    "INSERT INTO auditoria_producao (tenant_id, acao, criado_em)"
                    " VALUES (:t, 'anonimizar', now() - CAST(:i AS interval))"
                ),
                {"t": tenant, "i": idade},
            )
    with auth_engine.begin() as conn:  # login chama auth_limpar: não mexe mais na auditoria
        conn.execute(text("SELECT auth_limpar()"))
    contar = (
        "SELECT (SELECT count(*) FROM auditoria_auth WHERE evento = 'antigo')"
        " + (SELECT count(*) FROM auditoria_producao WHERE tenant_id = :t)"
    )
    with owner_engine.begin() as conn:
        assert conn.execute(text(contar), {"t": tenant}).scalar_one() == 4
        assert conn.execute(text("SELECT auditoria_expurgar()")).scalar_one() >= 2
        assert conn.execute(text(contar), {"t": tenant}).scalar_one() == 2


def _alembic(*args: str) -> None:
    subprocess.run(["alembic", *args], cwd=BACKEND, check=True, capture_output=True)


def test_downgrade_devolve_grant_original_e_upgrade_reaplica(owner_engine: Engine) -> None:
    privilegio = "SELECT has_table_privilege('crm_app', 'auditoria_auth', 'INSERT')"
    _alembic("downgrade", "0007")
    try:
        with owner_engine.connect() as conn:
            assert conn.execute(text(privilegio)).scalar_one() is True
            assert (
                conn.execute(text("SELECT to_regprocedure('auditoria_expurgar()')")).scalar_one()
                is None
            )
    finally:
        _alembic("upgrade", "head")
    with owner_engine.connect() as conn:
        assert conn.execute(text(privilegio)).scalar_one() is False
