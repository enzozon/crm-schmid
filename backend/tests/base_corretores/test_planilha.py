from datetime import date
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from app.base_corretores.normalizacao import Documento
from app.base_corretores.planilha import ErroPlanilha, ler_planilha, mapear_status
from tests.fixtures.base_corretores.gerar_planilha import ALFA, CPF, NOME_ALFA

FIXTURE = Path(__file__).parent.parent / "fixtures" / "base_corretores" / "planilha_ficticia.xlsx"


def test_le_cabecalho_linha_2_e_ignora_vazias() -> None:
    linhas, contatos = ler_planilha(FIXTURE)
    assert [ln.linha for ln in linhas] == [3, 4, 5, 6, 7, 8, 9, 10]
    alfa = linhas[0]
    assert alfa.nome == NOME_ALFA
    assert alfa.documento == Documento("pj", ALFA, None)
    assert alfa.susep == "123456"
    assert alfa.ultima_visita == date(2026, 5, 4)
    assert alfa.intervalo_dias == 30
    assert alfa.status["Mapfre"] == "Cadastrado"
    assert (linhas[1].nome, linhas[1].grupo) == ("BETA CORRETORA", "ALFA")
    assert linhas[3].documento.motivo == "sem_documento"
    assert linhas[7].documento == Documento("pf", CPF, None)
    assert linhas[6].ilegiveis == {"ultima_visita": "ontem fictício", "intervalo_dias": "trinta"}
    assert alfa.ilegiveis == {}
    # CONTATOS não tem cabeçalho: a linha 1 já é dado; linhas com 1 e 2 colunas
    assert contatos == [
        ("Alfa Corretora de Seguros Ltda", "27999990000", "Contato Fictício Um"),
        ("Corretora Inexistente Fictícia", "(27) 3333-0000", "Contato Fictício Dois"),
        ("Corretora Só Nome Fictícia", None, None),
        ("GAMA CORRETORA", "27988887777", None),
    ]


def test_status_vazio_vira_nao_verificado() -> None:
    linhas, _ = ler_planilha(FIXTURE)
    assert linhas[1].status["Bradesco"] == ""
    assert mapear_status("") == "nao_verificado"
    assert mapear_status(None) == "nao_verificado"
    assert mapear_status(" não  APROVADO ") == "nao_aprovado"
    assert mapear_status("Outra Assessoria") == "outra_assessoria"
    assert mapear_status("Filial Digital") == "filial"  # Q40
    assert mapear_status("Pausado") == "sem_cadastro"
    assert mapear_status("Em transferência") == "sem_cadastro"
    assert mapear_status("Status Fictício") is None


def test_coluna_faltando_levanta_sem_valores(tmp_path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "OFICIAL"
    ws.append(["titulo"])
    ws.append(["Corretoras", "CNPJ"])
    ws.append(["NOME FICTICIO SECRETO", 1.0])
    wb.create_sheet("CONTATOS")
    wb.create_sheet("CORRETORES PARA INATIVAR").append(["Corretor", "Cnpj"])
    wb.save(tmp_path / "x.xlsx")
    with pytest.raises(ErroPlanilha, match="CIDADE") as erro:
        ler_planilha(tmp_path / "x.xlsx")
    assert "SECRETO" not in str(erro.value)


def copia_com_inativar(tmp_path: Path, linha: list[object]) -> Path:
    wb = load_workbook(FIXTURE)
    wb["CORRETORES PARA INATIVAR"].append(linha)
    wb.save(tmp_path / "copia.xlsx")
    return tmp_path / "copia.xlsx"


def test_aba_inativar_so_com_cias_e_ignorada(tmp_path: Path) -> None:
    linhas, _ = ler_planilha(copia_com_inativar(tmp_path, [None, None, None, "Zurich"]))
    assert len(linhas) == 8


@pytest.mark.parametrize("linha", [["CORRETOR FICTICIO SECRETO"], [None, "12345678000199"]])
def test_aba_inativar_preenchida_recusa_sem_valores(tmp_path: Path, linha: list[object]) -> None:
    with pytest.raises(ErroPlanilha, match="CORRETORES PARA INATIVAR") as erro:
        ler_planilha(copia_com_inativar(tmp_path, linha))
    assert "SECRETO" not in str(erro.value) and "12345678000199" not in str(erro.value)
