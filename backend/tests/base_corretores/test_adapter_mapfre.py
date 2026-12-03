from pathlib import Path

import pytest

from app.base_corretores.adapters.mapfre_csv import ler
from app.base_corretores.matcher import RegistroFonte

FIXTURE = Path(__file__).parent.parent / "fixtures" / "base_corretores" / "mapfre_ficticio.csv"


def test_mapfre_csv_limpa_bom_e_zwsp() -> None:
    regs = ler(FIXTURE)
    assert regs[0] == RegistroFonte("32185", "PQUATRO CORRETORA DE SEGUROS L", None, None, 30)
    assert len(regs) == 3


def test_linha_malformada_levanta_com_numero(tmp_path: Path) -> None:
    csv = tmp_path / "x.csv"
    csv.write_text("Hierarquia;a\n\u200b1 - OK;1\n\u200bsem separador;2\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="linha 3") as exc:
        ler(csv)
    assert "separador" not in str(exc.value)
