from datetime import date
from pathlib import Path

import pytest
from openpyxl import Workbook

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
    assert contatos[0] == ("Alfa Corretora de Seguros Ltda", "27999990000", "Contato Fictício Um")
    assert len(contatos) == 2


def test_status_vazio_vira_nao_verificado() -> None:
    linhas, _ = ler_planilha(FIXTURE)
    assert linhas[1].status["Bradesco"] == ""
    assert mapear_status("") == "nao_verificado"
    assert mapear_status(None) == "nao_verificado"
    assert mapear_status(" não  APROVADO ") == "nao_aprovado"
    assert mapear_status("Outra Assessoria") == "outra_assessoria"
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
    wb.save(tmp_path / "x.xlsx")
    with pytest.raises(ErroPlanilha, match="CIDADE") as erro:
        ler_planilha(tmp_path / "x.xlsx")
    assert "SECRETO" not in str(erro.value)
