"""Spec 059, parte 4: units da coleta da Youse em deploy/local, lidas como texto."""

import re
from pathlib import Path

from app.producao import youse_coleta

LOCAL = Path(__file__).resolve().parents[2] / "deploy" / "local"


def _ler(nome: str) -> str:
    return (LOCAL / nome).read_text()


def _segundos(unit: str, chave: str) -> int:
    achou = re.search(rf"^{chave}=(\d+)min$", unit, re.MULTILINE)
    assert achou, chave
    return int(achou[1]) * 60


def test_horarios_encerramento_e_prazos() -> None:
    service, timer = _ler("crm-youse-coleta.service"), _ler("crm-youse-coleta.timer")
    assert re.findall(r"^OnCalendar=(.+)$", timer, re.MULTILINE) == [
        "Mon..Fri *-*-* 11:45:00",
        "Mon..Fri *-*-* 15:45:00",
    ]
    assert "Persistent=false" in timer  # recuperar horário gastaria uma das 2 tentativas
    assert "KillMode=mixed" in service
    assert not re.search(r"^(Restart|StartLimit\w+)=", service, re.MULTILINE)
    assert _segundos(service, "TimeoutStopSec") > youse_coleta.ENCERRAR_S
    pior = 30 + youse_coleta.ESPERA_CHROME_S  # 30 s do pg_isready
    pior += 2 * (youse_coleta.PRAZO_COLETOR_S + youse_coleta.ENCERRAR_S)
    assert _segundos(service, "TimeoutStartSec") > pior


def test_instalada_desligada() -> None:
    instalador = _ler("instalar.sh")
    assert "crm-youse-coleta.service crm-youse-coleta.timer" in instalador
    habilitadas = re.search(r"systemctl --user enable (?:.*\\\n)*.*", instalador)
    assert habilitadas and "youse-coleta" not in habilitadas[0]
    assert not re.search(r"systemctl --user (disable|stop)", instalador)
