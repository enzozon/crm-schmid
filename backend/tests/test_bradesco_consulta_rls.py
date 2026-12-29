"""Tabelas da Consulta Expressa do Bradesco (spec 067, parte 2): RLS e regras. Só dado fictício."""

import os
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from tests.conftest import criar_inquilino, criar_sessao, criar_usuario
from tests.test_carteira_db import contexto
from tests.test_suhai_producao_rls import inserir, linhas, sqlstate

TABELAS = ("bradesco_consulta_leituras", "bradesco_consulta_linhas")


def leitura(tenant: uuid.UUID, **mudar: Any) -> dict[str, Any]:
    return {
        "id": uuid.uuid4(),
        "tenant_id": tenant,
        "mes": "2026-11-01",
        "lida_em": "2026-12-28T08:00:00-03:00",
        "lida_de": "2026-11-01",
        "lida_ate": "2026-11-30",
        "parcial": False,
        "resumo": "{}",
    } | mudar


def linha(tenant: uuid.UUID, leitura_id: uuid.UUID, **mudar: Any) -> dict[str, Any]:
    return {
        "tenant_id": tenant,
        "leitura_id": leitura_id,
        "corretor_codigo": "111",
        "corretor_nome": "Corretora Teste",
        "cia": "1",
        "ramo": "Auto",
        "apolice": "100",
        "item": 0,
        "endosso": 0,
        "emissao": "2026-11-15",
        "liquido": "-10.00",
        "total": "-10.73",
    } | mudar


def semear(engine: Engine, tenant: uuid.UUID) -> uuid.UUID:
    nova = leitura(tenant)
    inserir(engine, "bradesco_consulta_leituras", nova)
    inserir(engine, "bradesco_consulta_linhas", linha(tenant, nova["id"]))
    id_: uuid.UUID = nova["id"]
    return id_


def contar(engine: Engine) -> list[int]:
    return [linhas(engine, f"SELECT count(*) FROM {t}")[0][0] for t in TABELAS]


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
    semear(owner_engine, tenant)
    gestora = criar_usuario(owner_engine, tenant, "gestora@exemplo.test", "gestor")
    sessao = criar_sessao(owner_engine, tenant, gestora)
    for tabela in TABELAS:
        for sql in (
            f"INSERT INTO {tabela} (tenant_id) VALUES (:t)",
            f"UPDATE {tabela} SET tenant_id = :t",
            f"DELETE FROM {tabela} WHERE tenant_id = :t",
        ):
            with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
                contexto(conn, tenant, sessao)
                conn.execute(text(sql), {"t": tenant})
            assert sqlstate(erro) == "42501", sql
    assert contar(owner_engine) == [1, 1]


@pytest.mark.parametrize(
    "mudar",
    [
        {"mes": "2026-11-02"},
        {"lida_de": "2026-10-31"},
        {"lida_ate": "2026-12-01"},
        {"lida_de": "2026-11-20", "lida_ate": "2026-11-10"},
        {"resumo": "[]"},
    ],
)
def test_regras_da_leitura(owner_engine: Engine, tenant: uuid.UUID, mudar: dict[str, Any]) -> None:
    with pytest.raises(DBAPIError) as erro:
        inserir(owner_engine, "bradesco_consulta_leituras", leitura(tenant, **mudar))
    assert sqlstate(erro) == "23514"


def test_uma_vigente_por_mes(owner_engine: Engine, tenant: uuid.UUID) -> None:
    semear(owner_engine, tenant)
    antiga = leitura(tenant, substituida_em="2026-12-28T09:00:00-03:00")
    inserir(owner_engine, "bradesco_consulta_leituras", antiga)
    with pytest.raises(DBAPIError) as erro:
        inserir(owner_engine, "bradesco_consulta_leituras", leitura(tenant))
    assert sqlstate(erro) == "23505"


@pytest.mark.parametrize(
    "mudar", [{"corretor_codigo": "0111"}, {"corretor_codigo": "A1"}, {"fora": "outro"}]
)
def test_regras_da_linha(owner_engine: Engine, tenant: uuid.UUID, mudar: dict[str, Any]) -> None:
    leitura_id = semear(owner_engine, tenant)
    with pytest.raises(DBAPIError) as erro:
        nova = linha(tenant, leitura_id, **({"apolice": "200"} | mudar))
        inserir(owner_engine, "bradesco_consulta_linhas", nova)
    assert sqlstate(erro) == "23514"


def test_linha_so_liga_a_leitura_do_mesmo_tenant(owner_engine: Engine, tenant: uuid.UUID) -> None:
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    de_outro = semear(owner_engine, outro)
    with pytest.raises(DBAPIError) as erro:
        inserir(owner_engine, "bradesco_consulta_linhas", linha(tenant, de_outro))
    assert sqlstate(erro) == "23503"
