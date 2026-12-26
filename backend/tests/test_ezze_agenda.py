"""Spec 060, parte 5: units da coleta da Ezze em deploy/local, lidas como texto."""

import re
import subprocess
import sys
from pathlib import Path

from app.ezze import gravar, leitura

BACKEND = Path(__file__).resolve().parents[1]
LOCAL = BACKEND.parent / "deploy" / "local"


def _ler(nome: str) -> str:
    return (LOCAL / nome).read_text()


def _horas(unit: str, chave: str) -> int:
    achou = re.search(rf"^{chave}=(\d+)h$", unit, re.MULTILINE)
    assert achou, chave
    return int(achou[1]) * 3600


def test_horario() -> None:
    timer = _ler("crm-ezze-coleta.timer")
    assert re.findall(r"^OnCalendar=(.+)$", timer, re.MULTILINE) == ["Mon..Fri *-*-* 12:30:00"]
    assert "Persistent=false" in timer


def test_leitor_sem_credencial_e_gravador_sempre_depois() -> None:
    service = _ler("crm-ezze-coleta.service")
    assert not re.search(r"^EnvironmentFile|secrets|DATABASE_URL=|postgres", service, re.MULTILINE)
    assert "OnSuccess=crm-ezze-gravar.service" in service
    assert "OnFailure=crm-ezze-gravar.service" in service
    assert "KillMode=mixed" in service
    assert not re.search(r"^Restart=", service, re.MULTILINE)
    # a marca da rodada vem antes do leitor; as conhecidas são as que o gravador escreve
    assert f"ezze-coleta/{gravar.MARCA}" in service.split("ExecStart=")[0]
    assert gravar.CONHECIDAS.relative_to(Path.home()).as_posix() in service


def test_prazo_cobre_o_teto_com_as_esperas_da_trava() -> None:
    ritmo = leitura.TETO * leitura.PAUSA_S
    blocos = -(-ritmo // leitura.ULTIMO_PASSO_S)
    pior = ritmo + blocos * (600 + leitura.ENTRE_BLOCOS_S + leitura.FECHAR_S + leitura.ASSENTAR_S)
    assert _horas(_ler("crm-ezze-coleta.service"), "TimeoutStartSec") > pior


def test_gravador_usa_o_env_do_robo_e_so_o_pacote_da_rodada() -> None:
    service = _ler("crm-ezze-gravar.service")
    assert "EnvironmentFile=%h/.config/secrets/crm-robo.env" in service
    assert 'ezze-gravar --rodada --tenant "$CRM_TENANT"' in service


def test_instalada_desligada() -> None:
    instalador = _ler("instalar.sh")
    assert "crm-ezze-coleta.service crm-ezze-coleta.timer crm-ezze-gravar.service" in instalador
    habilitadas = re.search(r"systemctl --user enable (?:.*\\\n)*.*", instalador)
    assert habilitadas and "ezze" not in habilitadas[0]
    assert not re.search(r"systemctl --user (disable|stop)", instalador)


def test_leitor_carrega_sem_ambiente() -> None:
    subprocess.run(
        [sys.executable, "-c", "import app.ezze.leitura"],
        cwd=BACKEND,
        env={"HOME": str(Path.home()), "PYTHONDONTWRITEBYTECODE": "1"},
        check=True,
    )
