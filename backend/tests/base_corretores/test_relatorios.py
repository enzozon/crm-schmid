"""Relatórios xlsx da base de corretores (spec 010, "Relatórios"). Só dados fictícios."""

import uuid
from datetime import date
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import Engine

from app.base_corretores.cruzamento import cruzar
from app.base_corretores.matcher import RegistroFonte
from app.base_corretores.planilha import SEGURADORAS
from app.base_corretores.relatorios import (
    gerar_base_digital_xlsx,
    gerar_carga_xlsx,
    gerar_conferencia_xlsx,
    gerar_cruzamento_xlsx,
)
from tests.base_corretores.test_importador_db import carregar
from tests.fixtures.base_corretores.gerar_planilha import ALFA, ZETA

REGISTROS = [
    RegistroFonte("100", "ALFA NA SEGURADORA", ALFA, None, None),
    RegistroFonte("200", "ZETA NA SEGURADORA", ZETA, None, None),
    RegistroFonte("300", "GAMA CORRETORA", None, None, None),
    RegistroFonte("400", "OMEGA FICTICIA XYZ", None, None, None),
]


def preparar(owner_engine: Engine, tenant: uuid.UUID, parcial: bool) -> None:
    carregar(owner_engine, tenant)
    with owner_engine.begin() as conn:
        cruzar(conn, tenant, "Mapfre", REGISTROS, parcial, fonte="csv")


def cabecalhos(caminho: Path) -> dict[str, list[object]]:
    wb = load_workbook(caminho)
    return {ws.title: [c.value for c in ws[1]] for ws in wb.worksheets}


def test_cruzamento_tem_6_abas_com_cabecalhos(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, parcial=True)
    saida = tmp_path / "sub" / "cruzamento.xlsx"
    with owner_engine.begin() as conn:
        gerar_cruzamento_xlsx(conn, tenant, "Mapfre", saida, parcial=True)
    assert cabecalhos(saida) == {
        "Casadas": [
            "Código", "Nome na seguradora", "Corretora", "CNPJ", "Método",
            "Status planilha", "Status verificado",
        ],
        "Revisar": [
            "Código", "Nome na seguradora", "Pré-aprovar", "Candidato 1", "Score 1",
            "Candidato 2", "Score 2", "Candidato 3", "Score 3",
        ],
        "Só na seguradora": ["Código", "Nome na seguradora"],
        "Conferir no portal": ["Corretora", "CNPJ", "Status planilha"],
        "Divergência de status": [
            "Corretora", "CNPJ", "Motivo", "Status planilha", "Status verificado", "Código",
        ],
        "Resumo": ["Indicador", "Valor"],
    }  # fmt: skip
    wb = load_workbook(saida)
    assert wb["Casadas"].max_row == 3  # ALFA e ZETA
    assert wb["Revisar"]["A2"].value == "300" and wb["Revisar"]["C2"].value == "sim"
    assert wb["Só na seguradora"]["A2"].value == "400"
    assert wb["Divergência de status"]["C2"].value == "cadastrado_na_fonte"
    resumo = {r[0]: r[1] for r in wb["Resumo"].iter_rows(min_row=2, values_only=True)}
    assert resumo["Registros na fonte"] == 4 and resumo["Cobertura (%)"] == 50.0


def test_cruzamento_completo_usa_so_na_base(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, parcial=False)
    saida = tmp_path / "c.xlsx"
    with owner_engine.begin() as conn:
        gerar_cruzamento_xlsx(conn, tenant, "Mapfre", saida)
    assert "Só na base" in load_workbook(saida).sheetnames


def test_conferencia_base_digital_e_carga(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, parcial=True)
    conf, digital, carga = tmp_path / "conf.xlsx", tmp_path / "bd.xlsx", tmp_path / "carga.xlsx"
    with owner_engine.begin() as conn:
        gerar_conferencia_xlsx(conn, tenant, conf, hoje=date(2026, 12, 1))
        gerar_base_digital_xlsx(conn, tenant, digital)
        gerar_carga_xlsx(conn, tenant, carga)
    cab = cabecalhos(conf)
    assert list(cab) == ["Matriz", "Vínculos", "KPIs", "Ações"]
    assert cab["Matriz"] == ["Corretora", "CNPJ", "Cidade", *SEGURADORAS]
    assert cab["Ações"] == ["Ação", "Corretora", "CNPJ", "Detalhe"]
    wb = load_workbook(conf)
    mapfre = 3 + SEGURADORAS.index("Mapfre") + 1
    por_cnpj = {r[1]: r for r in wb["Matriz"].iter_rows(min_row=2, values_only=True)}
    assert por_cnpj[ALFA][mapfre - 1] == "confere"
    assert por_cnpj[ZETA][mapfre - 1] == "diverge"
    assert por_cnpj[ALFA][3] == "não verificado"  # Bradesco
    kpis = {r[0]: r[1] for r in wb["KPIs"].iter_rows(min_row=2, values_only=True)}
    assert kpis["Corretoras"] == 5 and kpis["Divergências — Mapfre"] == 1
    assert "Conferir status" in {r[0] for r in wb["Ações"].iter_rows(min_row=2, values_only=True)}
    bd = load_workbook(digital)
    assert bd.sheetnames == ["BASE DIGITAL"]
    linhas = {r[1]: r for r in bd["BASE DIGITAL"].iter_rows(min_row=2, values_only=True)}
    assert linhas[ZETA][3 + SEGURADORAS.index("Mapfre")] == "Cadastrado"  # verificado vence
    assert load_workbook(carga).sheetnames == ["Resumo"]
