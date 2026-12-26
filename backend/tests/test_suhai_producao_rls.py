"""Tabelas da produção da Suhai (spec 061, parte 2): RLS, regras e migração. Só dado fictício."""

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
from tests.test_carteira_db import contexto, inserir_corretor

TABELAS = ("suhai_coletas", "suhai_totais")


def linhas(engine: Engine, sql: str, **params: Any) -> list[Any]:
    with engine.begin() as conn:
        return list(conn.execute(text(sql), params).all())


def inserir(engine: Engine, tabela: str, valores: dict[str, Any]) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                f"INSERT INTO {tabela} ({', '.join(valores)})"
                f" VALUES ({', '.join(':' + c for c in valores)})"
            ),
            valores,
        )


def coleta(tenant: uuid.UUID, **mudar: Any) -> dict[str, Any]:
    return {
        "id": uuid.uuid4(),
        "tenant_id": tenant,
        "tipo": "coleta",
        "sha256": uuid.uuid4().hex * 2,
        "coletada_em": "2026-12-28T08:20:00-03:00",
        "periodo_ini": "2026-11-01",
        "periodo_fim": "2026-12-31",
        "situacao": "ok",
        "contagens": "{}",
    } | mudar


def total(tenant: uuid.UUID, coleta_id: uuid.UUID, **mudar: Any) -> dict[str, Any]:
    return {
        "tenant_id": tenant,
        "coleta_id": coleta_id,
        "mes": "2026-11-01",
        "documento": "endosso",
        "corretor_codigo": "9001",
        "quantidade": -1,
        "valor_centavos": -12345,
    } | mudar


def semear(engine: Engine, tenant: uuid.UUID) -> uuid.UUID:
    """Uma linha em cada tabela, com valor negativo."""
    c = coleta(tenant)
    inserir(engine, "suhai_coletas", c)
    inserir(engine, "suhai_totais", total(tenant, c["id"]))
    id_: uuid.UUID = c["id"]
    return id_


def criar_corretor(
    engine: Engine, tenant: uuid.UUID, responsavel: uuid.UUID, base: str
) -> uuid.UUID:
    with engine.begin() as conn:
        return inserir_corretor(conn, tenant, responsavel, base)


def contar(engine: Engine) -> list[int]:
    return [linhas(engine, f"SELECT count(*) FROM {t}")[0][0] for t in TABELAS]


def sqlstate(erro: pytest.ExceptionInfo[DBAPIError]) -> str | None:
    return getattr(erro.value.orig, "sqlstate", None)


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

    assert ve(tenant, "gestor") == [1, 1]
    for de, papel in ((tenant, "comercial"), (tenant, "administrativo"), (outro, "gestor")):
        assert ve(de, papel) == [0, 0], papel
    assert contar(app_engine) == [0, 0]  # sem sessão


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
        "SELECT r, p FROM unnest(ARRAY['crm_app', 'crm_auth', 'crm_publico', 'crm_robo']) r,"
        " unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) p"
        " WHERE has_table_privilege(r, :t, p)",
        t=tabela,
    )
    assert [tuple(a) for a in acessos] == [("crm_app", "SELECT")]


def test_nem_o_gestor_escreve(owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID) -> None:
    coleta_id = semear(owner_engine, tenant)
    gestora = criar_usuario(owner_engine, tenant, "gestora@exemplo.test", "gestor")
    sessao = criar_sessao(owner_engine, tenant, gestora)
    for sql in (
        "INSERT INTO suhai_coletas (tenant_id, tipo, sha256, coletada_em, periodo_ini,"
        " periodo_fim, situacao, contagens)"
        " VALUES (:t, 'coleta', repeat('a', 64), now(), '2026-11-01', '2026-11-30', 'ok', '{}')",
        "INSERT INTO suhai_totais (tenant_id, coleta_id, mes, documento, corretor_codigo,"
        " quantidade, valor_centavos) VALUES (:t, :c, '2026-11-01', 'apolice', '9002', 1, 1)",
        "UPDATE suhai_coletas SET contagens = '{}' WHERE tenant_id = :t",
        "UPDATE suhai_totais SET valor_centavos = 0 WHERE tenant_id = :t",
        "DELETE FROM suhai_totais WHERE tenant_id = :t",
        "DELETE FROM suhai_coletas WHERE tenant_id = :t",
    ):
        params = {"t": tenant} | ({"c": coleta_id} if ":c" in sql else {})
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, tenant, sessao)
            conn.execute(text(sql), params)
        assert sqlstate(erro) == "42501", sql
    assert contar(owner_engine) == [1, 1]


@pytest.mark.parametrize(
    ("mudar", "aceita"),
    [
        ({"situacao": "falha", "falha": "portal_vazio"}, True),
        ({"tipo": "canario"}, True),
        ({"tipo": "canario", "situacao": "falha", "falha": "portal_vazio"}, True),
        ({"sha256": "a" * 63}, False),
        ({"sha256": "A" * 64}, False),
        ({"situacao": "falha"}, False),
        ({"falha": "portal_vazio"}, False),
        ({"situacao": "falha", "falha": "Texto livre 123"}, False),
        ({"tipo": "outro"}, False),
        ({"situacao": "incompleta"}, False),
        ({"periodo_fim": "2026-10-31"}, False),
        ({"contagens": "[]"}, False),
    ],
)
def test_regras_da_coleta(
    owner_engine: Engine, tenant: uuid.UUID, mudar: dict[str, Any], aceita: bool
) -> None:
    if aceita:
        inserir(owner_engine, "suhai_coletas", coleta(tenant, **mudar))
        return
    with pytest.raises(DBAPIError) as erro:
        inserir(owner_engine, "suhai_coletas", coleta(tenant, **mudar))
    assert sqlstate(erro) == "23514"


def test_sha256_unico_por_tenant(owner_engine: Engine, tenant: uuid.UUID) -> None:
    sha = "a" * 64
    inserir(owner_engine, "suhai_coletas", coleta(tenant, sha256=sha))
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    inserir(owner_engine, "suhai_coletas", coleta(outro, sha256=sha))
    with pytest.raises(DBAPIError) as erro:
        inserir(owner_engine, "suhai_coletas", coleta(tenant, sha256=sha))
    assert sqlstate(erro) == "23505"


def test_mudanca_vira_linha_na_coleta_seguinte(owner_engine: Engine, tenant: uuid.UUID) -> None:
    semear(owner_engine, tenant)
    depois = coleta(tenant)
    inserir(owner_engine, "suhai_coletas", depois)
    zerado = total(tenant, depois["id"], quantidade=0, valor_centavos=0)
    inserir(owner_engine, "suhai_totais", zerado)
    with pytest.raises(DBAPIError) as erro:
        inserir(owner_engine, "suhai_totais", zerado)
    assert sqlstate(erro) == "23505"
    valores = linhas(owner_engine, "SELECT valor_centavos FROM suhai_totais ORDER BY 1")
    assert [v for (v,) in valores] == [-12345, 0]


@pytest.mark.parametrize(
    "mudar",
    [
        {"mes": "2026-11-02"},
        {"documento": "proposta"},
        {"corretor_codigo": "pf-0123456789ab"},
        {"pf_codigo": "00000000000"},  # CPF nunca entra
    ],
)
def test_regras_do_total(owner_engine: Engine, tenant: uuid.UUID, mudar: dict[str, Any]) -> None:
    coleta_id = semear(owner_engine, tenant)
    with pytest.raises(DBAPIError) as erro:
        inserir(
            owner_engine,
            "suhai_totais",
            total(tenant, coleta_id, **({"corretor_codigo": "9002"} | mudar)),
        )
    assert sqlstate(erro) == "23514"


def test_total_so_liga_a_coleta_e_corretor_do_mesmo_tenant(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    coleta_id = semear(owner_engine, tenant)
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    de_outro = semear(owner_engine, outro)
    daqui, de_la = (
        criar_corretor(
            owner_engine, t, criar_usuario(owner_engine, t, f"{base}@exemplo.test"), base
        )
        for t, base in ((tenant, "100000001"), (outro, "200000002"))
    )
    novo = {"corretor_codigo": "9002", "pf_codigo": "pf-0123456789ab"}
    for errado in (
        total(tenant, de_outro, **novo),
        total(tenant, coleta_id, corretor_id=de_la, **novo),
    ):
        with pytest.raises(DBAPIError) as erro:
            inserir(owner_engine, "suhai_totais", errado)
        assert sqlstate(erro) == "23503"
    inserir(owner_engine, "suhai_totais", total(tenant, coleta_id, corretor_id=daqui, **novo))


def test_migracao_sobe_desce_e_recusa_com_dados(
    owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    def existem() -> list[bool]:
        return [
            linhas(owner_engine, f"SELECT to_regclass('{t}')")[0][0] is not None for t in TABELAS
        ]

    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    try:
        assert _alembic("downgrade", "0119").returncode == 0  # vazia: desce sem confirmar
        assert not any(existem())
        assert _alembic("upgrade", "head").returncode == 0
        semear(owner_engine, tenant)
        recusa = _alembic("downgrade", "0119")
        assert recusa.returncode != 0 and "0121 recusado" in recusa.stderr
        assert contar(owner_engine) == [1, 1]
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        assert _alembic("downgrade", "0119").returncode == 0
        assert not any(existem())
    finally:
        sobe = _alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
    assert all(existem())
