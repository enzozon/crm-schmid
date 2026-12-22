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
import time
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Route, sync_playwright
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.base_corretores.dias_uteis import feriados
from app.db import sqlalchemy_url
from app.robos import configurar_logs, historico
from app.robos.batimento import VERSAO, bater, proxima_do_timer
from app.robos.excelsior import DINAMICOS, ESPERA_PAGINA_MS, TEXTOS, TIMEOUT_MS
from app.robos.previa import UrlRecusada, pode_requisitar, validar_url
from app.robos.suhai import CANARIO_MAX_RETENTATIVAS, AgendaCanario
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
                page.goto(url, timeout=ESPERA_PAGINA_MS)
                return seletores_faltando(page, ETAPA1 + ETAPAS_2_3)
            finally:
                navegador.close()

    return verificar


def rodar(
    engine: Engine, verificar: Verificar, tenant: uuid.UUID, seguradora: str = "excelsior"
) -> str:
    """'ok' ou 'falha'; o resultado vai para o banco."""
    with Session(engine) as db, db.begin():
        return _verificar(db, verificar, tenant, seguradora)


def _verificar(db: Session, verificar: Verificar, tenant: uuid.UUID, seguradora: str) -> str:
    erro: str | None = None
    try:
        faltando = verificar()
    except PlaywrightError as falha:
        faltando, erro = list(ETAPA1 + ETAPAS_2_3), f"página não abriu ({type(falha).__name__})"
    etapa1_ok = not any(s in faltando for s in ETAPA1)
    fixtures_ok = not any(s in faltando for s in ETAPAS_2_3)
    situacao = "ok" if etapa1_ok and fixtures_ok else "falha"
    db.execute(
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


def registrar(
    engine: Engine,
    iniciada_em: datetime,
    resultados: list[str],
    tenant: uuid.UUID | None = None,
) -> None:
    """Rodada no histórico (spec 031), sem print; tenant None é global (timer, todos os tenants).
    Nenhum tenant verificado não é rodada."""
    if not resultados:
        return
    verdes = sum(v == "ok" for v in resultados)
    motivo = None if verdes == len(resultados) else "canario_falhou"
    historico.registrar_rodada(
        engine,
        "canario",
        iniciada_em,
        "ok" if motivo is None else "erro",
        f"canário: {verdes} de {len(resultados)} ok",
        motivo,
        tenant=tenant,
    )


def consumir_pedido(engine: Engine, verificar: Verificar) -> bool:
    inicio = datetime.now(UTC)
    # O lock cobre a verificação de leitura. Se o processo cair, o pedido volta à fila.
    with Session(engine) as db, db.begin():
        db.execute(
            text("""
            UPDATE robo_pedidos SET situacao='expirado', resultado='pedido_expirado',
                concluido_em=criado_em+interval '15 minutes'
            WHERE situacao='pendente' AND criado_em < now()-interval '15 minutes'
        """)
        )
        pedido = db.execute(
            text("""
            SELECT id,tenant_id FROM robo_pedidos WHERE situacao='pendente'
            ORDER BY criado_em,id LIMIT 1 FOR UPDATE SKIP LOCKED
        """)
        ).one_or_none()
        if pedido is None:
            return False
        db.execute(
            text("UPDATE robo_pedidos SET situacao='rodando', iniciado_em=now() WHERE id=:id"),
            {"id": pedido.id},
        )
        resultado = _verificar(db, verificar, pedido.tenant_id, "excelsior")
        db.execute(
            text(
                "UPDATE robo_pedidos SET situacao=:situacao, resultado=:resultado, "
                "concluido_em=clock_timestamp() WHERE id=:id"
            ),
            {
                "id": pedido.id,
                "situacao": "concluido" if resultado == "ok" else "erro",
                "resultado": "ok" if resultado == "ok" else "erro",
            },
        )
        db.execute(
            text("""SELECT robo_bater('canario',:resultado,
            (SELECT proxima_em FROM robo_batimentos WHERE robo='canario'), 'ciclo', :versao)"""),
            {"resultado": "ok" if resultado == "ok" else "erro", "versao": VERSAO},
        )
    registrar(engine, inicio, [resultado], pedido.tenant_id)
    return True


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
    configurar_logs()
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
        agenda = AgendaCanario()
        for tentativa in range(CANARIO_MAX_RETENTATIVAS + 1):
            inicio = datetime.now(UTC)
            resultados = list(rodar_todos(engine, verificar).values())
            registrar(engine, inicio, resultados)
            ok = all(v == "ok" for v in resultados)
            if ok or tentativa == CANARIO_MAX_RETENTATIVAS:
                bater(
                    engine,
                    "canario",
                    "ok" if ok else "erro",
                    proxima_do_timer("crm-robo-canario.timer"),
                )
                return 0 if ok else 1
            agenda.registrar(ok, time.monotonic(), date.today())
            espera = max(0.0, agenda.proximo - time.monotonic())
            bater(engine, "canario", "erro", datetime.now(UTC) + timedelta(seconds=espera))
            time.sleep(espera)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
