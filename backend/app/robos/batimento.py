"""Batimento dos processos de operação. A consulta ao timer só ocorre no próprio serviço."""

import logging
import os
import re
import subprocess
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from functools import lru_cache, wraps
from pathlib import Path
from typing import cast
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.robos.catalogo import Robo

log = logging.getLogger(__name__)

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

# Os robôs que passam ao crm_robo (spec 057). Os outros serviços seguem com o dono do banco.
ROBOS_SVC = frozenset(
    "excelsior canario mapfre suhai bradesco_cadastro zurich youse metlife".split()
)


def codigo_sql(erro: BaseException) -> str:
    """Código curto para log e decisão: o da função robo_svc_*, o SQLSTATE ou o tipo do erro.
    Nunca a mensagem inteira, que pode citar valores."""
    origem = getattr(erro, "orig", None)
    estado = getattr(origem, "sqlstate", None)
    mensagem = getattr(getattr(origem, "diag", None), "message_primary", None)
    if estado == "P0001" and re.fullmatch(r"[a-z0-9_]{1,60}", mensagem or ""):
        return str(mensagem)
    return str(estado or type(erro).__name__)


def sem_acesso(erro: BaseException) -> bool:
    """Permissão negada ou função que não existe: tentar de novo não resolve."""
    return codigo_sql(erro) in ("42501", "42883")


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
    funcao = "robo_svc_bater" if robo in ROBOS_SVC else "robo_bater"
    db.execute(
        text(f"SELECT {funcao}(:robo,:resultado,:proxima,:etapa,:versao)"),
        {
            "robo": robo,
            "resultado": resultado,
            "proxima": proxima,
            "etapa": etapa,
            "versao": VERSAO,
        },
    )


# --- durante a execução (spec 047, regra 13) ---


# prazos só da batida: banco fora ou linha travada não seguram o robô
PRAZO_CONEXAO_S = 2
PRAZO_TRAVA_MS = 2_000
PRAZO_SQL_MS = 3_000


@lru_cache(maxsize=1)  # um robô por processo; sem pool, não guarda conexão aberta
def _conexao_curta(engine: Engine) -> Engine:
    return create_engine(
        engine.url,
        poolclass=NullPool,
        connect_args={"connect_timeout": PRAZO_CONEXAO_S},
        hide_parameters=True,
    )


def presenca(engine: Engine, robo: str) -> None:
    """Diz que o robô está vivo sem mexer no resultado do ciclo (só a batida do ciclo o troca)."""
    with _conexao_curta(engine).begin() as conn:
        conn.execute(
            text(
                "SELECT set_config('lock_timeout', :trava, true),"
                " set_config('statement_timeout', :sql, true)"
            ),
            {"trava": str(PRAZO_TRAVA_MS), "sql": str(PRAZO_SQL_MS)},
        )
        conn.execute(
            text("SELECT robo_svc_bater(:robo, NULL, NULL, 'ciclo', :versao)"),
            {"robo": robo, "versao": VERSAO},
        )


_BATER: ContextVar[Callable[[], None] | None] = ContextVar("batimento_bater", default=None)


def passo() -> None:
    """Bate o ponto do robô em execução. Só o próprio trabalho chama: travado, ele não bate."""
    f = _BATER.get()
    if f is not None:
        f()


class Passos(list[str]):
    """Etapas do trabalho: anotar uma etapa bate o ponto."""

    def append(self, nome: str) -> None:
        super().append(nome)
        passo()

    def anotar(self, nome: str) -> None:
        """Só anota. Entre a intenção de envio e a confirmação nada pode atrasar o robô."""
        super().append(nome)


def durante[**P, R](robo: Robo) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Dentro da função decorada, cada passo() bate o ponto do robô. A função recebe a engine como
    primeiro argumento ou pelo nome `engine`."""

    def decorar(funcao: Callable[P, R]) -> Callable[P, R]:
        @wraps(funcao)
        def executar(*args: P.args, **kwargs: P.kwargs) -> R:
            def f() -> None:
                try:
                    presenca(cast(Engine, args[0] if args else kwargs["engine"]), robo)
                except Exception as erro:  # noqa: BLE001 — o ponto nunca muda o preparo nem o envio
                    log.warning("robô %s: batimento falhou (%s)", robo, codigo_sql(erro))

            marca = _BATER.set(f)
            try:
                return funcao(*args, **kwargs)
            finally:
                _BATER.reset(marca)

        return executar

    return decorar
