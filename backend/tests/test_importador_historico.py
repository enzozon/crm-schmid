import json
from datetime import UTC, datetime
from pathlib import Path

from openpyxl import Workbook

from app.cadastros.importador import _mapa
from app.cadastros.importador_planilha import ler_linhas
from tests.test_cadastro_db import cnpj_ficticio

FIXTURES = Path(__file__).parent / "fixtures" / "importador_historico"
FORMS = FIXTURES / "forms_ficticio.csv"
MAPA = FIXTURES / "mapa_ficticio.json"


def test_csv_cabecalhos_normalizados_e_linha_rejeitada() -> None:
    colunas, _ = _mapa(MAPA)
    linha, erro = ler_linhas(b"\xef\xbb\xbf" + FORMS.read_bytes(), FORMS, colunas)
    assert linha.numero == 2
    assert linha.enviado_em == datetime(2026, 12, 8, 13, tzinfo=UTC)
    assert linha.campos["email"] == "contato@exemplo.test"
    assert linha.campos["logradouro"] == "Rua Fictícia"
    assert linha.termo == "Consentimento fictício"
    assert linha.documentos == [
        ("comprovante_bancario", "https://drive.google.com/open?id=ficticio")
    ]
    assert linha.seguradoras == ["Excelsior", "Bradesco", "Nome sem catálogo"]
    assert erro.rejeicao == "cnpj_invalido"


def test_xlsx_cnpj_numerico_e_mapa_de_colunas(tmp_path: Path) -> None:
    planilha = tmp_path / "forms.xlsx"
    mapa = tmp_path / "mapa.json"
    mapa.write_text(json.dumps({"colunas": {"cnpj": "Identificador"}, "mapa_seguradoras": {}}))
    cnpj = cnpj_ficticio("012345678901")
    livro = Workbook()
    aba = livro.worksheets[0]
    aba.append(
        [
            "CARIMBO DE  DATA/HORA!",
            "Razao social",
            "Identificador",
            "Quais seguradoras deseja cadastrar?",
            "Produção da corretora no último ano",
            "Optante pelo Simples? Se sim, informar a alíquota.",
        ]
    )
    aba.append(
        [
            datetime(2026, 12, 8, 13),
            "Corretora inventada",
            int(cnpj),
            "Excelsior",
            "1.234,56",
            "Sim, 2,5%",
        ]
    )
    aba.append(["2026-12-08T16:00:00+00:00", "Outra inventada", f"{int(cnpj):.12e}", "Excelsior"])
    livro.save(planilha)
    colunas, _ = _mapa(mapa)
    primeira, segunda = ler_linhas(planilha.read_bytes(), planilha, colunas)
    assert primeira.cnpj == segunda.cnpj == cnpj
    assert primeira.enviado_em == segunda.enviado_em
    assert primeira.campos["producao_ano"] == "1234.56"
    assert primeira.campos["aliquota_iss"] == "2.5"
