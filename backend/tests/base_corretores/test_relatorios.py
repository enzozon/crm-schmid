"""Relatórios xlsx da base de corretores (spec 010, "Relatórios"). Só dados fictícios."""

import uuid
from collections import Counter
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


def preparar(
    owner_engine: Engine,
    tenant: uuid.UUID,
    parcial: bool,
    saida: Path | None = None,
    registros: list[RegistroFonte] = REGISTROS,
    carga: bool = True,
) -> Counter[str]:
    """Cruza e, com saida, gera o xlsx do cruzamento na mesma transação."""
    if carga:
        carregar(owner_engine, tenant)
    with owner_engine.begin() as conn:
        resultado = cruzar(conn, tenant, "Mapfre", registros, parcial, fonte="csv")
        if saida:
            codigos = {r.codigo for r in registros}
            gerar_cruzamento_xlsx(conn, tenant, "Mapfre", saida, resultado, codigos, parcial)
    assert len(resultado.ausentes) == resultado.contagem["ausentes"]
    return resultado.contagem


def linhas_ausentes(saida: Path, parcial: bool) -> int:
    return int(load_workbook(saida)["Conferir no portal" if parcial else "Só na base"].max_row) - 1


def test_codigo_sem_cnpj_na_segunda_carga_nao_esconde_ausente(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, parcial=False)  # 100 -> ALFA por CNPJ
    sem_cnpj = [RegistroFonte("100", "ALFA NA SEGURADORA", None, None, None)]
    saida = tmp_path / "a.xlsx"
    c = preparar(owner_engine, tenant, False, saida, sem_cnpj, carga=False)
    assert linhas_ausentes(saida, False) == c["ausentes"] == 1
    wb = load_workbook(saida)
    motivos = [r[2] for r in wb["Divergência de status"].iter_rows(min_row=2, values_only=True)]
    assert "ausente_na_fonte" in motivos


def test_codigo_reusado_para_outro_corretor_nao_esconde_ausente(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, True, registros=[REGISTROS[0]])  # 100 -> ALFA
    saida = tmp_path / "b.xlsx"
    movido = [RegistroFonte("100", "ZETA NA SEGURADORA", ZETA, None, None)]
    c = preparar(owner_engine, tenant, True, saida, movido, carga=False)
    assert linhas_ausentes(saida, True) == c["conferir_no_portal"] == c["ausentes"] == 1


def cabecalhos(caminho: Path) -> dict[str, list[object]]:
    wb = load_workbook(caminho)
    return {ws.title: [c.value for c in ws[1]] for ws in wb.worksheets}


def test_cruzamento_tem_6_abas_com_cabecalhos(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    saida = tmp_path / "sub" / "cruzamento.xlsx"
    preparar(owner_engine, tenant, parcial=True, saida=saida)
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
    saida = tmp_path / "c.xlsx"
    c = preparar(owner_engine, tenant, False, saida, REGISTROS[1:])  # sem ALFA (cadastrado)
    wb = load_workbook(saida)
    assert wb["Só na base"].max_row - 1 == c["ausentes"] == 1
    motivos = {r[2] for r in wb["Divergência de status"].iter_rows(min_row=2, values_only=True)}
    assert motivos == {"ausente_na_fonte", "cadastrado_na_fonte"}


def test_segundo_arquivo_so_tem_os_proprios_codigos(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    preparar(owner_engine, tenant, parcial=True, saida=tmp_path / "1.xlsx")
    segundo = [RegistroFonte("700", "ZETA DE NOVO", ZETA, None, None)]
    saida = tmp_path / "2.xlsx"
    c = preparar(owner_engine, tenant, True, saida, segundo, carga=False)
    wb = load_workbook(saida)
    assert [r[0] for r in wb["Casadas"].iter_rows(min_row=2, values_only=True)] == ["700"]
    assert wb["Revisar"].max_row == 1 and wb["Só na seguradora"].max_row == 1
    assert wb["Conferir no portal"].max_row - 1 == c["conferir_no_portal"] == 1  # ALFA
    resumo = {r[0]: r[1] for r in wb["Resumo"].iter_rows(min_row=2, values_only=True)}
    assert resumo["Registros na fonte"] == c["registros"] == 1
    assert resumo["Cobertura (%)"] == 100.0


def test_nome_da_fonte_nunca_vira_formula(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    formula = '=HYPERLINK("x")'
    regs = [
        RegistroFonte("100", formula, ALFA, None, None),
        RegistroFonte("300", "=GAMA CORRETORA", None, None, None),
        RegistroFonte("400", formula + "\x07", None, None, None),  # controle ilegal no XML
    ]
    saida = tmp_path / "f.xlsx"
    preparar(owner_engine, tenant, True, saida, regs)
    wb = load_workbook(saida)
    for aba, valor in (
        ("Casadas", formula), ("Revisar", "=GAMA CORRETORA"), ("Só na seguradora", formula),
    ):  # fmt: skip
        celula = wb[aba]["B2"]
        assert (celula.value, celula.data_type) == (valor, "s"), aba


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
