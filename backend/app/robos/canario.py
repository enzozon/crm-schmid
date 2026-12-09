"""uv run python -m app.robos.canario  (spec 017j, regra 13; timer crm-robo-canario, desabilitado)

Canário do robô Excelsior: abre a página (fora de APP_ENV=production, só a página falsa local) e
confere se os seletores que o robô usa existem. Não digita nada, não clica em nada e aborta
qualquer requisição que não seja GET: nunca prepara de verdade e nunca finaliza.
Grava o resultado (robo_registrar_canario). Em falha, o banco cancela a fila sem intenção de
clique e o servidor e o worker passam a recusar disparos até um canário verde.

D-F4b-2: dias úteis às 08:00 (timer), pulando os feriados de dias_uteis.
D-F4b-3: uma execução por tenant com a seguradora habilitada (linha em seguradora_config);
a falha só cancela a fila e bloqueia os disparos do próprio tenant.
Pendente: issue automática no GitHub (spec 016, regra 7b).
"""

import logging
import os
import sys
import uuid
from collections.abc import Callable
from datetime import date

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Route, sync_playwright
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.base_corretores.dias_uteis import feriados
from app.db import sqlalchemy_url
from app.robos.excelsior import DINAMICOS, TEXTOS, TIMEOUT_MS
from app.robos.previa import UrlRecusada, pode_requisitar, validar_url
from app.settings import get_settings

log = logging.getLogger(__name__)

# só o que existe no carregamento (os DINAMICOS aparecem depois da consulta do documento)
ETAPA1 = ("#documento", "#btnProximo")
ETAPAS_2_3 = (
    *(s for etapa, _, s in TEXTOS if etapa > 1 and s not in DINAMICOS),
    "#seguradorasDisplay",
    ".seguradora-option",
    'input[name="conheceu[]"]',
    "#semRedeSocial",
    "#simplesNacionalSim",
    "#simplesNacionalNao",
    "#especialidadeAccordion",
    "#termos",
    "#btnFinalizar",
    "#btnSair",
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


def rodar(
    engine: Engine, verificar: Verificar, tenant: uuid.UUID, seguradora: str = "excelsior"
) -> str:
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
            text("SELECT robo_registrar_canario(:t, :seg, :sit, :e1, :fx, :falhos, :erro)"),
            {
                "t": tenant,
                "seg": seguradora,
                "sit": situacao,
                "e1": etapa1_ok,
                "fx": fixtures_ok,
                "falhos": faltando,
                "erro": erro,
            },
        )
    log.info(
        "canário %s tenant %s: %s (%d seletores faltando)",
        seguradora,
        tenant,
        situacao,
        len(faltando),
    )
    return situacao


def tenants_habilitados(engine: Engine, seguradora: str = "excelsior") -> list[uuid.UUID]:
    with Session(engine) as s:
        return list(
            s.execute(
                text("SELECT tenant_id FROM seguradora_config WHERE seguradora = :s ORDER BY 1"),
                {"s": seguradora},
            ).scalars()
        )


def dia_util(dia: date) -> bool:
    return dia.weekday() < 5 and dia not in feriados(dia.year)


def rodar_todos(
    engine: Engine, verificar: Verificar, seguradora: str = "excelsior"
) -> dict[uuid.UUID, str]:
    """Uma execução por tenant habilitado; a falha de um não impede os outros."""
    return {
        t: rodar(engine, verificar, t, seguradora) for t in tenants_habilitados(engine, seguradora)
    }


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
    if not dia_util(date.today()):
        log.info("canário: hoje não é dia útil")
        return 0
    engine = create_engine(sqlalchemy_url(settings.migration_database_url), hide_parameters=True)
    try:
        return 0 if all(v == "ok" for v in rodar_todos(engine, verificar).values()) else 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
