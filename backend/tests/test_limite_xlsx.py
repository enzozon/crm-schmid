"""xlsx acima do limite descompactado é recusado com mensagem própria de tamanho."""

from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from openpyxl import Workbook

from app.base_corretores.planilha import ler_planilha
from app.base_corretores.revisao import aplicar_revisao_xlsx
from app.cadastros import importador_planilha
from app.producao.importacoes import gravar_previa
from app.producao.importadores import ErroImportacao, bi_xlsx


@pytest.fixture
def grande(monkeypatch: pytest.MonkeyPatch) -> bytes:
    monkeypatch.setattr(bi_xlsx, "MAX_DESCOMPACTADO", 100)
    saida = BytesIO()
    Workbook().save(saida)
    return saida.getvalue()


def test_bi_diz_que_e_o_tamanho(grande: bytes) -> None:
    with pytest.raises(HTTPException) as erro:
        gravar_previa(None, uuid4(), "bi.xlsx", grande, None)  # type: ignore[arg-type]
    assert erro.value.status_code == 422 and "grande demais" in erro.value.detail


def test_linha_de_comando_usa_o_mesmo_limite(grande: bytes, tmp_path: Path) -> None:
    arquivo = tmp_path / "grande.xlsx"
    arquivo.write_bytes(grande)
    gestor = uuid4()
    conn = MagicMock()
    conn.execute.return_value.one.return_value = (gestor, "gestor")
    for abrir in (
        lambda: list(importador_planilha._registros(grande, ".xlsx")),
        lambda: ler_planilha(arquivo),
        lambda: aplicar_revisao_xlsx(conn, uuid4(), gestor, arquivo),
    ):
        with pytest.raises(ErroImportacao, match="grande demais"):
            abrir()
