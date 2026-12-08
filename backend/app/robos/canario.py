"""uv run python -m app.robos.canario  (spec 017j, regra 13; timer crm-robo-canario, desabilitado)

Canário do robô Excelsior: abre a página (fora de APP_ENV=production, só a página falsa local) e
confere se os seletores que o robô usa existem. Não digita nada, não clica em nada e aborta
qualquer requisição que não seja GET: nunca prepara de verdade e nunca finaliza.
Grava o resultado (robo_registrar_canario). Em falha, o banco cancela a fila sem intenção de
clique e o servidor e o worker passam a recusar disparos até um canário verde.

D-F4b-2/3 (provisórias): dias úteis às 08:00, um resultado global por seguradora.
Pendente: issue automática no GitHub (spec 016, regra 7b).
"""

import logging
import os
import sys
from collections.abc import Callable

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Route, sync_playwright
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.db import sqlalchemy_url
from app.robos.excelsior import TEXTOS, TIMEOUT_MS
from app.robos.previa import UrlRecusada, pode_requisitar, validar_url
from app.settings import get_settings

log = logging.getLogger(__name__)

ETAPA1 = (*(s for etapa, _, s in TEXTOS if etapa == 1), "#proximo1")
ETAPAS_2_3 = (
    *(s for etapa, _, s in TEXTOS if etapa == 2),
    ".seguradora-option",
    "#simplesNacionalSim",
    "#simplesNacionalNao",
    "#especialidades",
    "#proximo2",
    "#termos",
    "#finalizar",
    "#modoAtualizar",
)

Verificar = Callable[[], list[str]]


def seletores_faltando(page: Page, seletores: tuple[str, ...]) -> list[str]:
    return [s for s in seletores if page.locator(s).count() == 0]


def verificar_no_navegador(url: str, app_env: str) -> Verificar:
    validar_url(url, app_env)

    def verificar() -> list[str]:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            try:
                contexto = navegador.new_context()
                contexto.set_default_timeout(TIMEOUT_MS)

                def guarda(route: Route) -> None:
                    pedido = route.request
                    if pedido.method == "GET" and pode_requisitar(pedido.url, app_env):
                        route.continue_()
                    else:
                        route.abort()

                contexto.route("**/*", guarda)
                page = contexto.new_page()
                page.goto(url)
                return seletores_faltando(page, ETAPA1 + ETAPAS_2_3)
            finally:
                navegador.close()

    return verificar


def rodar(engine: Engine, verificar: Verificar, seguradora: str = "excelsior") -> str:
    """'ok' ou 'falha'; o resultado vai para o banco."""
    erro: str | None = None
    try:
        faltando = verificar()
    except PlaywrightError as falha:
        faltando, erro = list(ETAPA1 + ETAPAS_2_3), f"página não abriu ({type(falha).__name__})"
    etapa1_ok = not any(s in faltando for s in ETAPA1)
    fixtures_ok = not any(s in faltando for s in ETAPAS_2_3)
    situacao = "ok" if etapa1_ok and fixtures_ok else "falha"
    with Session(engine) as s, s.begin():
        s.execute(
            text("SELECT robo_registrar_canario(:seg, :sit, :e1, :fx, :falhos, :erro)"),
            {
                "seg": seguradora,
                "sit": situacao,
                "e1": etapa1_ok,
                "fx": fixtures_ok,
                "falhos": faltando,
                "erro": erro,
            },
        )
    log.info("canário %s: %s (%d seletores faltando)", seguradora, situacao, len(faltando))
    return situacao


def main() -> int:
    settings = get_settings()
    if not settings.migration_database_url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    try:
        verificar = verificar_no_navegador(os.environ.get("EXCELSIOR_URL", ""), settings.app_env)
    except UrlRecusada as erro:
        print(f"EXCELSIOR_URL recusada: {erro}", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(settings.migration_database_url), hide_parameters=True)
    try:
        return 0 if rodar(engine, verificar) == "ok" else 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
