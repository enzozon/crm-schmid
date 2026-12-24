"""Etapa 'finalizar' do robô Excelsior (spec 017j, F4b). Roda no mesmo worker da F4a.

Para cada execução 'finalizar' (criada por "Confirmar envio" do gestor):
1. recuperador: lease vencida com intenção gravada vira envio_indeterminado (nunca reenvia);
   sem intenção, 'abortada' e o par fica em pronto_para_envio;
2. reivindica a pendente (uma tentativa só: finalizar nunca é refeita sozinha);
3. recheca no banco, ANTES de abrir o navegador: status, envio real, canário, prazo, hash e
   pausa (pausado: volta à fila com a mesma confirmação, nunca vira falha);
4. refaz as 3 etapas (rotina da F4a, que confere o modo "cadastro novo");
5. barreira: recalcula o hash com a prévia lida da página e grava a intenção de clique em
   COMMIT próprio (robo_registrar_intencao_clique); recusa = não clica;
6. clica em "Finalizar" e lê o protocolo (regex configurável); sem protocolo claro, o par
   vai para envio_indeterminado e espera a reconciliação humana.

O log leva só ids, situação e motivo: nunca dados do pedido.
"""

import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.robos import batimento, historico
from app.robos import excelsior as base
from app.robos.campos import diagnostico_campos, ler_campos
from app.robos.diagnostico import Falha
from app.robos.previa import previa_sha256, validar_url

log = logging.getLogger(__name__)

PROTOCOLO_MS = 30_000
# D-F4b-4 (provisória): o site ainda não foi visto depois do clique; a regex vem de
# valores_fixos.protocolo_regex e o grupo 1 é o protocolo
PROTOCOLO_PADRAO = r"[Pp]rotocolo:?\s*([A-Za-z0-9./-]{4,60})"

# "pendente": o robô foi pausado antes do clique e a execução voltou à fila
SEM_FALHA = ("enviado", "lease_perdida", "pendente")


class Indeterminado(Exception):
    """Depois do clique, sem confirmação clara do site."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


@dataclass(frozen=True)
class Finalizacao:
    id: uuid.UUID
    tenant_id: uuid.UUID
    par_id: uuid.UUID
    previa_execucao_id: uuid.UUID
    aprovada_hash: bytes


Barreira = Callable[[list[dict[str, Any]]], None]
Finalizar = Callable[[dict[str, Any], Barreira], str]

_RECUPERAR = """
    WITH vencidas AS (
        SELECT id FROM robo_execucoes
         WHERE etapa = 'finalizar' AND situacao = 'rodando' AND trava_ate < now()
           FOR UPDATE SKIP LOCKED
    ), sem_intencao AS (
        UPDATE robo_execucoes e
           SET situacao = 'abortada', motivo = 'lease_vencida', trava_dono = NULL,
               trava_ate = NULL, concluido_em = now()
          FROM vencidas v
         WHERE e.id = v.id AND e.intencao_clique_em IS NULL
        RETURNING e.id
    )
    SELECT v.id FROM vencidas v WHERE v.id NOT IN (SELECT id FROM sem_intencao)
"""
_REIVINDICAR = """
    UPDATE robo_execucoes
       SET situacao = 'rodando', trava_dono = :dono,
           trava_ate = now() + make_interval(secs => :lease),
           tentativas = tentativas + 1, iniciado_em = now()
     WHERE id = (SELECT e.id FROM robo_execucoes e
                   JOIN pedido_seguradoras s ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
                  WHERE e.etapa = 'finalizar' AND e.situacao = 'pendente'
                    AND s.seguradora = :seguradora
                    AND NOT robo_em_pausa(s.tenant_id, s.seguradora)
                  ORDER BY e.criado_em, e.id
                  LIMIT 1
                    FOR UPDATE OF e SKIP LOCKED)
    RETURNING id, tenant_id, par_id, previa_execucao_id, aprovada_hash
"""


def recuperar(engine: Engine) -> int:
    """Leases vencidas; devolve quantas viraram envio_indeterminado."""
    with Session(engine) as s, s.begin():
        clicadas = list(s.execute(text(_RECUPERAR)).scalars())
        for execucao in clicadas:
            s.execute(
                text("SELECT robo_marcar_indeterminado(:id, 'lease_vencida')"), {"id": execucao}
            )
    for execucao in clicadas:
        log.warning("robô %s: lease vencida depois do clique: envio_indeterminado", execucao)
    return len(clicadas)


def reivindicar(
    engine: Engine,
    dono: uuid.UUID,
    lease: int = base.LEASE_SEGUNDOS,
    seguradora: str = "excelsior",
) -> Finalizacao | None:
    recuperar(engine)
    with Session(engine) as s, s.begin():
        linha = s.execute(
            text(_REIVINDICAR), {"dono": dono, "lease": lease, "seguradora": seguradora}
        ).one_or_none()
    if linha is None:
        return None
    return Finalizacao(
        linha.id,
        linha.tenant_id,
        linha.par_id,
        linha.previa_execucao_id,
        bytes(linha.aprovada_hash),
    )


def motivo_recusa(engine: Engine, execucao: Finalizacao) -> str | None:
    with Session(engine) as s:
        motivo: str | None = s.execute(
            text("SELECT robo_motivo_finalizar(:t, :p, :h)"),
            {
                "t": execucao.tenant_id,
                "p": execucao.previa_execucao_id,
                "h": execucao.aprovada_hash,
            },
        ).scalar_one()
    return motivo


def abortar(
    engine: Engine,
    execucao: Finalizacao,
    dono: uuid.UUID,
    situacao: str,
    motivo: str,
    *,
    diagnostico: str | None = None,
) -> bool:
    """Fim antes do clique (o par fica como está). False = lease perdida."""
    with Session(engine) as s, s.begin():
        linha = s.execute(
            text(
                "UPDATE robo_execucoes SET situacao = :s, motivo = :m, trava_dono = NULL,"
                " trava_ate = NULL, concluido_em = now(),"
                " diagnostico = coalesce(CAST(:diag AS jsonb), diagnostico)"
                " WHERE id = :id AND trava_dono = :dono AND situacao = 'rodando'"
                " AND intencao_clique_em IS NULL RETURNING 1"
            ),
            {"id": execucao.id, "dono": dono, "s": situacao, "m": motivo, "diag": diagnostico},
        ).first()
    return linha is not None


def devolver_a_fila(engine: Engine, execucao: Finalizacao, dono: uuid.UUID) -> bool:
    """Robô pausado antes do clique: a confirmação volta a esperar. False = lease perdida.

    Só a Youse passa com a intenção já gravada: o cadastro existe lá e falta anexar.
    """
    with Session(engine) as s, s.begin():
        linha = s.execute(
            text(
                "UPDATE robo_execucoes SET situacao = 'pendente', motivo = NULL,"
                " trava_dono = NULL, trava_ate = NULL, iniciado_em = NULL,"
                " tentativas = greatest(tentativas - 1, 0)"
                " WHERE id = :id AND trava_dono = :dono AND situacao = 'rodando'"
                " AND (intencao_clique_em IS NULL OR provedor_rascunho_id IS NOT NULL)"
                " RETURNING 1"
            ),
            {"id": execucao.id, "dono": dono},
        ).first()
    return linha is not None


def _codigo(erro: DBAPIError) -> str:
    diag = getattr(erro.orig, "diag", None)
    codigo = getattr(diag, "message_primary", None)
    if getattr(erro.orig, "sqlstate", None) == "P0001" and isinstance(codigo, str):
        return codigo
    return "barreira_falhou"


def registrar_intencao(
    engine: Engine, execucao: Finalizacao, dono: uuid.UUID, hash_previa: bytes
) -> None:
    """COMMIT próprio antes do clique. Qualquer recusa ou erro de banco = não clica."""
    try:
        with Session(engine) as s, s.begin():
            s.execute(
                text("SELECT robo_registrar_intencao_clique(:id, :dono, :h)"),
                {"id": execucao.id, "dono": dono, "h": hash_previa},
            )
    except DBAPIError as erro:
        raise base.Parada("abortada", _codigo(erro)) from None


def concluir(engine: Engine, execucao: Finalizacao, dono: uuid.UUID, protocolo: str) -> None:
    with Session(engine) as s, s.begin():
        s.execute(
            text("SELECT robo_concluir_finalizacao(:id, :dono, :p)"),
            {"id": execucao.id, "dono": dono, "p": protocolo},
        )


def indeterminado(engine: Engine, execucao: Finalizacao, motivo: str) -> None:
    with Session(engine) as s, s.begin():
        s.execute(
            text("SELECT robo_marcar_indeterminado(:id, :m)"), {"id": execucao.id, "m": motivo}
        )


# --- página ---


def ler_protocolo(page: Page, padrao: str, timeout_ms: int | None = None) -> str:
    regex = re.compile(padrao)
    try:
        page.wait_for_function(
            "p => new RegExp(p).test(document.body.innerText)",
            arg=padrao,
            timeout=PROTOCOLO_MS if timeout_ms is None else timeout_ms,
        )
    except PlaywrightError:
        raise Indeterminado("sem_protocolo") from None
    achado = regex.search(page.inner_text("body"))
    if achado is None or not achado.group(1):
        raise Indeterminado("sem_protocolo")
    return achado.group(1)


def finalizar_pagina(
    page: Page,
    snap: dict[str, Any],
    barreira: Barreira,
    passos: batimento.Passos | None = None,
    recarregar: base.Recarregar | None = None,
) -> str:
    passos = passos if passos is not None else batimento.Passos()
    previa = base.preencher_pagina(page, snap, passos, recarregar=recarregar)
    passos.append("barreira")
    barreira(previa)
    passos.anotar("finalizar")  # intenção gravada: daqui até o protocolo não bate o ponto
    page.click("#btnFinalizar")
    passos.anotar("protocolo")
    padrao = (snap["config"]["valores_fixos"] or {}).get("protocolo_regex") or PROTOCOLO_PADRAO
    return ler_protocolo(page, str(padrao))


def finalizar_no_navegador(url: str, app_env: str) -> Finalizar:
    validar_url(url, app_env)

    def finalizar(snap: dict[str, Any], barreira: Barreira) -> str:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            try:
                contexto = navegador.new_context(service_workers="block")
                contexto.set_default_timeout(base.TIMEOUT_MS)
                base.instalar_guarda(contexto, url, app_env)
                page = contexto.new_page()
                passos = batimento.Passos()
                try:
                    passos.append("abrir")
                    base.abrir_pagina(page, url, situacao="abortada")
                    return finalizar_pagina(
                        page,
                        snap,
                        barreira,
                        passos,
                        lambda timeout: base.recarregar_etapa1(page, url, timeout),
                    )
                except (base.Parada, Indeterminado, PlaywrightError) as erro:
                    motivo = getattr(erro, "motivo", None) or (
                        base._motivo_pagina(erro) if isinstance(erro, PlaywrightError) else None
                    )
                    base.guardar_retrato(page, snap, passos[-1], motivo, erro)
                    raise
                finally:  # print do fim do envio para o histórico (spec 031)
                    historico.fotografar_final(page)
            finally:
                navegador.close()

    return finalizar


# --- ciclo ---


@batimento.durante("excelsior")
def processar_um(engine: Engine, finalizar: Finalizar, dono: uuid.UUID | None = None) -> str | None:
    """Situação final, 'lease_perdida' ou None (nada na fila)."""
    dono = dono or uuid.uuid4()
    execucao = reivindicar(engine, dono)
    if execucao is None:
        return None
    inicio = datetime.now(UTC)
    falhas: list[Falha] = []
    marca = base._FALHAS.set(falhas)
    try:
        situacao = _processar(engine, finalizar, dono, execucao)
    finally:
        base._FALHAS.reset(marca)
    registrar_rodada_envio(engine, execucao, "excelsior", inicio, situacao)
    if situacao not in SEM_FALHA:
        base.diagnosticar_falhas(engine, execucao.id, falhas)
    return situacao


def _processar(engine: Engine, finalizar: Finalizar, dono: uuid.UUID, execucao: Finalizacao) -> str:
    motivo = motivo_recusa(engine, execucao)  # antes de abrir o navegador
    if motivo is not None:
        return _fim_antes(engine, execucao, dono, "abortada", motivo)
    snap, dados_sha256, status = base.snapshot(
        engine, base.Execucao(execucao.id, execucao.tenant_id, execucao.par_id)
    )
    clicou = False

    def barreira(previa: list[dict[str, Any]]) -> None:
        nonlocal clicou
        if previa_sha256(dados_sha256, previa) != execucao.aprovada_hash:
            raise base.Parada("abortada", "hash_divergente")
        registrar_intencao(engine, execucao, dono, execucao.aprovada_hash)
        clicou = True  # daqui em diante, qualquer falha é envio_indeterminado

    try:
        base.conferir_antes(snap, status)
        protocolo = finalizar(snap, barreira)
    except base.Parada as parada:
        if clicou:
            return _indeterminado(engine, execucao, parada.motivo)
        situacao = "abortada" if parada.situacao == "bloqueado" else parada.situacao
        return _fim_antes(engine, execucao, dono, situacao, parada.motivo, parada=parada)
    except Indeterminado as erro:
        return _indeterminado(engine, execucao, erro.motivo)
    except Exception as erro:  # noqa: BLE001 — depois do clique nada pode virar "não enviado"
        log.warning("robô %s: falha na finalização (%s)", execucao.id, type(erro).__name__)
        if clicou:
            return _indeterminado(engine, execucao, "erro_pos_clique")
        motivo = base._motivo_pagina(erro) if isinstance(erro, PlaywrightError) else "tela"
        return _fim_antes(engine, execucao, dono, "abortada", motivo)
    # se a gravação falhar aqui, a lease vence e o recuperador marca envio_indeterminado
    concluir(engine, execucao, dono, protocolo)
    log.info("robô %s: enviado", execucao.id)
    return "enviado"


def _fim_antes(
    engine: Engine,
    execucao: Finalizacao,
    dono: uuid.UUID,
    situacao: str,
    motivo: str,
    *,
    robo: str = "excelsior",
    parada: base.Parada | None = None,
) -> str:
    if motivo == "robo_pausado":
        if not devolver_a_fila(engine, execucao, dono):
            log.warning("robô %s: lease perdida, resultado descartado", execucao.id)
            return "lease_perdida"
        log.info("robô %s: pausado, de volta à fila sem clicar", execucao.id)
        return "pendente"
    diagnostico = diagnostico_campos(robo, motivo, parada.campos_com_erro(robo)) if parada else None
    if not abortar(engine, execucao, dono, situacao, motivo, diagnostico=diagnostico):
        log.warning("robô %s: lease perdida, resultado descartado", execucao.id)
        return "lease_perdida"
    log.info("robô %s: %s (%s), sem clicar", execucao.id, situacao, motivo)
    return situacao


def _indeterminado(engine: Engine, execucao: Finalizacao, motivo: str) -> str:
    indeterminado(engine, execucao, motivo)
    log.warning("robô %s: envio_indeterminado (%s)", execucao.id, motivo)
    return "envio_indeterminado"


def registrar_rodada_envio(
    engine: Engine,
    execucao: Finalizacao,
    robo: str,
    inicio: datetime,
    situacao: str,
) -> None:
    if situacao == "pendente":
        return  # robô pausado: nada aconteceu, a execução voltou à fila
    motivo = None
    campos = []
    if situacao not in SEM_FALHA:
        try:
            with Session(engine) as db:
                linha = db.execute(
                    text("SELECT motivo, diagnostico FROM robo_execucoes WHERE id = :id"),
                    {"id": execucao.id},
                ).one_or_none()
            if linha:
                motivo = linha.motivo
                campos = ler_campos(linha.diagnostico)
        except Exception as erro:  # noqa: BLE001 — histórico não altera o envio
            log.warning("histórico %s: diagnóstico não lido (%s)", robo, type(erro).__name__)
    historico.registrar_execucao(
        engine,
        execucao.tenant_id,
        robo,
        inicio,
        "envio",
        situacao,
        motivo,
        campos,
        par_id=execucao.par_id,
    )
