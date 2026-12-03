import uuid
from io import BytesIO

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.base_corretores.exportar_excel import gerar
from app.base_corretores.schemas import CorretoraBase
from tests.base_corretores.test_api import clientes as clientes
from tests.fixtures.base_corretores.gerar_planilha import ALFA


def test_exportar_com_filtros_e_permissoes(clientes: dict[str, TestClient]) -> None:
    url = "/base-corretores/exportar.xlsx"
    assert clientes["corretor"].get(url).status_code == 403
    for papel in ("gestor", "adm", "ana"):
        r = clientes[papel].get(
            url,
            params={"busca": ALFA[:8], "seguradora": "mapfre", "situacao": "cadastrado"},
        )
        assert r.status_code == 200
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["content-disposition"].startswith('attachment; filename="base-digital-')
    aba = load_workbook(BytesIO(r.content))["BASE DIGITAL"]
    assert aba.freeze_panes == "A2"
    assert aba.auto_filter.ref == "A1:Q2"
    assert aba.max_row == 2
    cabecalho = [c.value for c in aba[1]]
    assert cabecalho[:4] == ["CORRETORA", "CNPJ", "CIDADE", "SUSEP"]
    assert cabecalho[4:] == [
        s["nome"] for s in clientes["ana"].get("/base-corretores/seguradoras").json()
    ]
    assert aba["B2"].value == f"{ALFA[:2]}.{ALFA[2:5]}.{ALFA[5:8]}/{ALFA[8:12]}-{ALFA[12:]}"
    assert aba["D2"].value == "123456"
    assert aba.column_dimensions["A"].width > len(str(aba["A2"].value))
    mapfre = cabecalho.index("Mapfre") + 1
    assert aba.cell(1, mapfre).fill.fgColor.rgb == "FFFF002D"
    assert aba.cell(2, mapfre).value == "Cadastrado"
    assert aba.cell(2, mapfre).fill.fgColor.rgb == "FF11734B"
    assert aba.cell(2, mapfre).font.color.rgb == "FFFFFFFF"
    lista = clientes["ana"].get("/base-corretores", params={"por_pagina": 1}).json()
    completa = clientes["ana"].get(url, params={"por_pagina": 1})
    assert load_workbook(BytesIO(completa.content))["BASE DIGITAL"].max_row == lista["total"] + 1


def test_exportar_conserva_texto_literal() -> None:
    corretora = CorretoraBase(
        id=uuid.uuid4(),
        razao_social="=1+1",
        nome_fantasia=None,
        documento="+1",
        cidade="-1",
        susep="@1",
        uf=None,
        susep_alerta=None,
        vinculos={},
    )
    aba = load_workbook(BytesIO(gerar([corretora], [])))["BASE DIGITAL"]
    assert [(c.value, c.data_type) for c in aba[2]] == [
        ("=1+1", "s"),
        ("+1", "s"),
        ("-1", "s"),
        ("@1", "s"),
    ]
