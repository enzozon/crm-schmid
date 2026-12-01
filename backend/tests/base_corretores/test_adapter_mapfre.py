from pathlib import Path

from app.base_corretores.adapters.mapfre_csv import ler
from app.base_corretores.matcher import RegistroFonte

FIXTURE = Path(__file__).parent.parent / "fixtures" / "base_corretores" / "mapfre_ficticio.csv"


def test_mapfre_csv_limpa_bom_e_zwsp() -> None:
    regs = ler(FIXTURE)
    assert regs[0] == RegistroFonte("32185", "PQUATRO CORRETORA DE SEGUROS L", None, None, 30)
    assert len(regs) == 3
