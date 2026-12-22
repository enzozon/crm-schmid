"""Batimento dos processos de operação. A consulta ao timer só ocorre no próprio serviço."""

import os
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.robos.catalogo import Robo

LIMITES: dict[Robo, timedelta] = {
    "excelsior": timedelta(minutes=5),
    "mapfre": timedelta(minutes=5),
    "suhai": timedelta(minutes=5),
    "bradesco_cadastro": timedelta(minutes=5),
    "zurich": timedelta(minutes=5),
    "metlife": timedelta(minutes=5),
    "youse": timedelta(minutes=5),
    "bradesco": timedelta(hours=26),
    "canario": timedelta(hours=26),
    "backup": timedelta(hours=26),
}


def versao_do_release(arquivo: Path) -> str | None:
    """Identifica o release que forneceu o módulo, inclusive ao iniciar pelo link current."""
    for pasta in arquivo.resolve().parents:
        release = pasta.parent
        if (
            pasta.name == "backend"
            and release.parent.name == "releases"
            and re.fullmatch(r"[a-f0-9]{40}", release.name)
        ):
            try:
                modificado = release.stat().st_mtime
            except OSError:
                return None
            dia = datetime.fromtimestamp(modificado, ZoneInfo("America/Sao_Paulo")).date()
            return f"{dia.isoformat()} {release.name[:7]}"
    return None


VERSAO = versao_do_release(Path(__file__))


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
        registrar_batimento(db, robo, resultado, proxima, etapa)


def registrar_batimento(
    db: Session,
    robo: str,
    resultado: str,
    proxima: datetime | None = None,
    etapa: str = "ciclo",
) -> None:
    db.execute(
        text("SELECT robo_bater(:robo,:resultado,:proxima,:etapa,:versao)"),
        {
            "robo": robo,
            "resultado": resultado,
            "proxima": proxima,
            "etapa": etapa,
            "versao": VERSAO,
        },
    )
