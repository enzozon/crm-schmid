"""S10: exportar a base e a produção grava quem, com que filtros e quantas linhas."""

import json
import uuid
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.base_corretores.test_api import clientes as clientes
from tests.conftest import novo_cliente
from tests.fixtures.base_corretores.gerar_planilha import ALFA
from tests.producao.test_regioes_calculo import dados as dados
from tests.test_cadastro_db import _alembic
from tests.test_producao_api import entrar
from tests.test_producao_db import Pessoa
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import entrar as entrar_db
from tests.test_producao_db import equipe as equipe


def _registros(owner_engine: Engine, tabela: str) -> list[tuple[uuid.UUID, dict[str, object]]]:
    with owner_engine.connect() as conn:
        linhas = conn.execute(
            text(f"SELECT usuario_id, detalhe FROM {tabela} WHERE acao = 'exportar' ORDER BY id")
        )
        return [(r.usuario_id, r.detalhe) for r in linhas]


def test_base_grava_usuario_filtros_e_linhas(
    clientes: dict[str, TestClient], owner_engine: Engine
) -> None:
    url = "/base-corretores/exportar.xlsx"
    ana = clientes["ana"]
    assert clientes["corretor"].get(url).status_code == 403
    assert ana.get("/base-corretores").status_code == 200  # ver na tela não é exportar
    assert _registros(owner_engine, "auditoria_revisao") == []

    todas = ana.get(url)
    filtros = {"busca": ALFA, "seguradora": "mapfre", "situacao": "cadastrado"}
    assert ana.get(url, params=filtros).status_code == 200
    assert ana.get(url, params={"seguradora": ALFA}).status_code == 200

    registros = _registros(owner_engine, "auditoria_revisao")
    assert {str(u) for u, _ in registros} == {ana.get("/auth/me").json()["id"]}
    detalhes = [d for _, d in registros]
    total = load_workbook(BytesIO(todas.content))["BASE DIGITAL"].max_row - 1
    assert detalhes[0] == {"alvo": "base", "filtros": {}, "linhas": total}
    assert detalhes[1] == {
        "alvo": "base",
        "filtros": {"busca": True, "seguradora": "mapfre", "situacao": ["cadastrado"]},
        "linhas": 1,
    }
    assert detalhes[2]["filtros"] == {"seguradora": "desconhecida"}
    assert ALFA not in json.dumps(detalhes)


def test_producao_grava_usuario_filtros_e_linhas(
    dados: dict[str, Pessoa], owner_engine: Engine
) -> None:
    with novo_cliente() as c:
        entrar(c, dados["comercial"])
        lista = c.get("/producao/corretoras").json()
        regioes = c.get("/producao/regioes").json()
        comparativo = c.get("/producao/comparativo").json()
        assert _registros(owner_engine, "auditoria_producao") == []
        params = {"produto": "auto", "ordem": "nome:asc"}
        for url in ("corretoras.csv", "regioes.xlsx", "comparativo.csv"):
            assert c.get(f"/producao/{url}").status_code == 200, url
        assert c.get("/producao/corretoras.csv", params={**params, "busca": "Fulano"}).is_success
    registros = _registros(owner_engine, "auditoria_producao")
    assert {u for u, _ in registros} == {dados["comercial"].id}
    detalhes = [d for _, d in registros]
    assert [(d["alvo"], d["linhas"]) for d in detalhes[:3]] == [
        ("corretoras", len(lista["itens"])),
        ("regioes", len(regioes["corretores"])),
        ("comparativo", len(comparativo["linhas"])),
    ]
    assert detalhes[3]["filtros"] == {"periodo": "mes", "produto": "auto", "busca": True}


@pytest.mark.parametrize("quem", ["sem_sessao", "corretor"])
def test_funcao_recusa_quem_nao_e_interno(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
    quem: str,
) -> None:
    tenant = equipe["gestor"].tenant
    with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
        if quem == "corretor":
            entrar_db(
                conn, Pessoa(owner_engine, tenant, "c@exemplo.test", "corretor", corretores["x"])
            )
        conn.execute(text("SELECT exportacao_auditar('base', '{}', 1)"))
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_sem_registro_o_arquivo_nao_sai(
    clientes: dict[str, TestClient], owner_engine: Engine
) -> None:
    funcao = "exportacao_auditar(text, jsonb, integer)"
    with owner_engine.begin() as conn:
        conn.execute(text(f"REVOKE EXECUTE ON FUNCTION {funcao} FROM crm_app"))
    try:
        for url in ("/base-corretores/exportar.xlsx", "/producao/corretoras.csv"):
            r = clientes["ana"].get(url)
            assert r.is_error, url
            assert "content-disposition" not in r.headers
            assert r.headers["content-type"] == "application/json"
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text(f"GRANT EXECUTE ON FUNCTION {funcao} TO crm_app"))


def test_descida_da_0080_com_registro(
    owner_engine: Engine,
    tenant: uuid.UUID,
    gestor: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO auditoria_producao (tenant_id, usuario_id, acao, detalhe)"
                " VALUES (:t, :u, 'exportar', '{}')"
            ),
            {"t": tenant, "u": gestor},
        )
    try:
        recusa = _alembic("downgrade", "0079")
        assert recusa.returncode != 0 and "CRM_PERMITIR_DOWNGRADE_COM_DADOS" in recusa.stderr
        assert len(_registros(owner_engine, "auditoria_producao")) == 1
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        desce = _alembic("downgrade", "0079")
        assert desce.returncode == 0, desce.stderr
        assert _registros(owner_engine, "auditoria_producao") == []
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
