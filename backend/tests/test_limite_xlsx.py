"""xlsx acima do limite descompactado é recusado com mensagem própria de tamanho."""

from io import BytesIO
from uuid import uuid4

import pytest
from fastapi import HTTPException
from openpyxl import Workbook

from app.producao.importacoes import gravar_previa
from app.producao.importadores import bi_xlsx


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
