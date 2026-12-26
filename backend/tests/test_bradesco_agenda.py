"""Spec 016, regra 7: agenda da coleta do Bradesco em deploy/local, lida como texto."""

import re
from pathlib import Path

LOCAL = Path(__file__).resolve().parents[2] / "deploy" / "local"


def test_virada_do_mes_tem_fim_de_semana_e_1830() -> None:
    timer = (LOCAL / "crm-bradesco.timer").read_text()
    assert re.findall(r"^OnCalendar=(.+)$", timer, re.MULTILINE) == [
        "Mon..Fri *-*-* 09:00",
        "Mon..Fri *-*-* 14:00",
        "Sat,Sun *-*-01..05,28..31 09:00",
        "Sat,Sun *-*-01..05,28..31 14:00",
        "*-*-01..05,28..31 18:30",  # o último: o CRM pode sair do ar às 19h
    ]
