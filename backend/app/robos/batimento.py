"""Batimento dos processos de operação. A consulta ao timer só ocorre no próprio serviço."""

import os
import subprocess
from datetime import UTC, datetime

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session


def proxima_do_timer(timer: str) -> datetime | None:
    try:
        consulta = subprocess.run(
            ["systemctl", "--user", "show", timer, "-p", "NextElapseUSecRealtime", "--value"],
            capture_output=True,
            text=True,
            check=True,
            timeout=3,
            env={**os.environ, "TZ": "UTC", "LC_ALL": "C", "SYSTEMD_COLORS": "0"},
        )
        return datetime.strptime(consulta.stdout.strip(), "%a %Y-%m-%d %H:%M:%S UTC").replace(
            tzinfo=UTC
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def bater(
    engine: Engine,
    robo: str,
    resultado: str,
    proxima: datetime | None = None,
    etapa: str = "ciclo",
) -> None:
    with Session(engine) as db, db.begin():
        db.execute(
            text("SELECT robo_bater(:robo,:resultado,:proxima,:etapa)"),
            {"robo": robo, "resultado": resultado, "proxima": proxima, "etapa": etapa},
        )
