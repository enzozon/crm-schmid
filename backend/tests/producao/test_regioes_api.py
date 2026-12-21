import json
from io import BytesIO
from uuid import UUID

import pytest
from openpyxl import load_workbook
from sqlalchemy import Engine, text

from app.cli import main
from tests.conftest import novo_cliente
from tests.producao.test_regioes_calculo import DOC
from tests.producao.test_regioes_calculo import dados as dados
from tests.test_producao_api import entrar
from tests.test_producao_db import Pessoa
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import equipe as equipe

URL = "/producao/regioes"


def test_corretor_recebe_403(
    owner_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, UUID]
) -> None:
    p = Pessoa(
        owner_engine, equipe["gestor"].tenant, "teste@exemplo.test", "corretor", corretores["x"]
    )
    with novo_cliente() as c:
        for url in [URL, URL + ".xlsx"]:
            assert c.get(url).status_code == 401
        entrar(c, p)
        for url in [URL, URL + ".xlsx"]:
            assert c.get(url).status_code == 403


@pytest.mark.parametrize("papel", ["gestor_t2", "comercial"])
def test_tenants_isolados(dados: dict[str, Pessoa], papel: str) -> None:
    with novo_cliente() as c:
        entrar(c, dados[papel])
        for params in [{}, {"responsavel_id": str(dados["comercial_b"].id)}]:
            r = c.get(URL, params=params)
            assert r.status_code == 200
            assert "Beta" not in r.text and "Inativo" not in r.text
            if params or papel == "gestor_t2":
                assert not r.json()["corretores"]
            x = c.get(URL + ".xlsx", params=params)
            assert x.status_code == 200
            for sheet in load_workbook(BytesIO(x.content)):
                for row in sheet.values:
                    assert "Beta" not in str(row) and "Inativo" not in str(row)


def test_xlsx_formato(dados: dict[str, Pessoa]) -> None:
    with novo_cliente() as c:
        entrar(c, dados["gestor"])
        assert c.get(URL, params={"divisao": "invalida"}).status_code == 422
        r = c.get(URL + ".xlsx")
        assert "producao-regioes-2026-11-20-mes.xlsx" in r.headers["content-disposition"]
        w = load_workbook(BytesIO(r.content))
        assert w.sheetnames == ["Resumo", "Regiões", "Corretores", "Sem localização"]
        formatos = set()
        for sheet in w:
            assert sheet.auto_filter.ref and sheet.freeze_panes == "A2"
            for row in sheet.rows:
                for cell in row:
                    assert not DOC.search(str(cell.value)) and cell.data_type != "f"
                    formatos.add(cell.number_format)
        assert {'"R$" #,##0.00', "0.0%"} <= formatos
        assert len(w["Regiões"].conditional_formatting) > 0


def test_cli_regioes_cobertura(
    dados: dict[str, Pessoa], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["regioes-cobertura", "--tenant", str(dados["gestor"].tenant)]) == 0
    assert json.loads(capsys.readouterr().out) == dict(
        total=8, no_es=7, nao_vinculados=1, localizados=6, fora_es=1, sem_municipio=1
    )


def test_totais_http(dados: dict[str, Pessoa]) -> None:
    with novo_cliente() as c:
        entrar(c, dados["administrativo"])
        for periodo in ("mes", "ano"):
            for produto in ("auto", "residencial", "demais_re", None):
                params = {"periodo": periodo, "referencia": "2026-11-20"}
                if produto:
                    params["produto"] = produto
                visao = c.get("/producao/visao-geral", params=params)
                regioes = c.get(URL, params={**params, "divisao": "intermediaria"})
                assert visao.status_code == regioes.status_code == 200
                resposta = regioes.json()
                assert len(resposta["regioes"]) == 4
                assert resposta["kpis"]["total"] == visao.json()["kpis"]["realizado"]
                faixas = resposta["faixas"]
                sem = faixas["sem_localizacao"]
                soma = sum(r["realizado"] for r in resposta["regioes"])
                soma += faixas["fora_es"]["realizado"] + sem["nao_vinculado"] + sem["sem_municipio"]
                assert (
                    soma + faixas["diferenca_nao_discriminada"]
                    == resposta["kpis"]["total"]["valor"]
                )


def test_total_sem_linhas(dados: dict[str, Pessoa]) -> None:
    with novo_cliente() as c:
        entrar(c, dados["gestor_t2"])
        visao = c.get("/producao/visao-geral")
        regioes = c.get(URL)
        assert regioes.json()["kpis"]["total"] == visao.json()["kpis"]["realizado"] is None


def test_xlsx_nome_literal(dados: dict[str, Pessoa], owner_engine: Engine) -> None:
    with owner_engine.begin() as db:
        db.execute(text("UPDATE corretores SET nome='=1+1' WHERE nome='Gama'"))
    with novo_cliente() as c:
        entrar(c, dados["gestor"])
        aba = load_workbook(BytesIO(c.get(URL + ".xlsx").content))["Corretores"]
        assert next(cell for cell in aba["B"] if cell.value == "=1+1").data_type == "s"


@pytest.mark.xfail(strict=True, raises=KeyError, reason="Falta cobertura_cresc em KpisRegioes")
@pytest.mark.parametrize("oficial", [False, True])
def test_cobertura_kpis(dados: dict[str, Pessoa], owner_engine: Engine, oficial: bool) -> None:
    if oficial:
        with owner_engine.begin() as db:
            db.execute(
                text("UPDATE producao_grupo SET pct_cresc_real=5 WHERE tenant_id=:t"),
                {"t": dados["gestor"].tenant},
            )
    with novo_cliente() as c:
        entrar(c, dados["gestor"])
        resposta = c.get(URL, params={"produto": "auto"})
        assert resposta.status_code == 200
        kpis = resposta.json()["kpis"]
        if oficial:
            assert kpis["cresc_total"] == 5
            assert kpis["cobertura_cresc"] is None
        else:
            assert kpis["cobertura_cresc"] == {"com_base": 3, "total": 7}
