"""Etapa 'finalizar' do robô Excelsior (spec 017j, F4b). Roda no mesmo worker da F4a.

Para cada execução 'finalizar' (criada por "Confirmar envio" do gestor):
1. ao reivindicar, lease vencida com intenção gravada vira envio_indeterminado (nunca reenvia);
   sem intenção, 'abortada' e o par fica em pronto_para_envio;
2. reivindica a pendente (uma tentativa só: finalizar nunca é refeita sozinha);
3. recheca no banco, ANTES de abrir o navegador: status, envio real, canário, prazo, hash e
   pausa (pausado: volta à fila com a mesma confirmação, nunca vira falha);
4. refaz as 3 etapas (rotina da F4a, que confere o modo "cadastro novo");
5. barreira: recalcula o hash com a prévia lida da página e grava a intenção de clique em
   COMMIT próprio (robo_svc_intencao); recusa = não clica;
6. clica em "Finalizar" e lê o protocolo (regex configurável); sem protocolo claro, o par
   vai para envio_indeterminado e espera a reconciliação humana.

O log leva só ids, situação e motivo: nunca dados do pedido.
"""

import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.robos import batimento, historico
from app.robos import excelsior as base
from app.robos.batimento import codigo_sql, sem_acesso
from app.robos.campos import CampoComErro, diagnostico_campos, ler_campos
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
    # quem reivindicou: as funções robo_svc_* só atendem o dono da trava viva
    dono: uuid.UUID | None = field(default=None, compare=False)
    pedido_id: uuid.UUID | None = field(default=None, compare=False)


Barreira = Callable[[list[dict[str, Any]]], None]
Finalizar = Callable[[dict[str, Any], Barreira], str]

_REIVINDICAR = """
    SELECT id, tenant_id, par_id, previa_execucao_id, aprovada_hash, pedido_id
      FROM robo_svc_reivindicar(:seguradora, 'finalizar', :dono, :lease)
"""


def reivindicar(
    engine: Engine,
    dono: uuid.UUID,
    lease: int = base.LEASE_SEGUNDOS,
    seguradora: str = "excelsior",
) -> Finalizacao | None:
    """Também encerra as vencidas: com intenção gravada, envio_indeterminado; sem, abortada."""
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
        dono,
        linha.pedido_id,
    )


def motivo_recusa(engine: Engine, execucao: Finalizacao) -> str | None:
    with Session(engine) as s:
        motivo: str | None = s.execute(
            text("SELECT robo_svc_motivo_finalizar(:id, :dono)"),
            {"id": execucao.id, "dono": execucao.dono},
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
    """Fim antes do clique (o par fica como está). False = lease perdida ou intenção gravada."""

    def gravar(diag: str | None) -> None:
        with Session(engine) as s, s.begin():
            s.execute(
                text("SELECT robo_svc_abortar(:id, :dono, :s, :m, CAST(:diag AS jsonb))"),
                {"id": execucao.id, "dono": dono, "s": situacao, "m": motivo, "diag": diag},
            )

    try:
        base.com_diagnostico(gravar, diagnostico, execucao.id)
    except DBAPIError as erro:
        if codigo_sql(erro) not in ("lease_perdida", "intencao_registrada"):
            raise
        return False
    return True


def devolver_a_fila(engine: Engine, execucao: Finalizacao, dono: uuid.UUID) -> bool:
    """Robô pausado antes do clique: a confirmação volta a esperar. False = lease perdida.

    Só a Youse passa com a intenção já gravada: o cadastro existe lá e falta anexar.
    """
    try:
        with Session(engine) as s, s.begin():
            s.execute(
                text("SELECT robo_svc_devolver(:id, :dono)"), {"id": execucao.id, "dono": dono}
            )
        return True
    except DBAPIError as erro:
        codigo = codigo_sql(erro)
        if codigo not in ("lease_perdida", "intencao_registrada"):
            raise
    if codigo == "lease_perdida":
        return False
    # shortcut: só o crm_owner passa daqui; a parte 11 da spec 057 (Youse) precisa resolver isto
    with Session(engine) as s, s.begin():
        linha = s.execute(
            text(
                "UPDATE robo_execucoes SET situacao = 'pendente', motivo = NULL,"
                " trava_dono = NULL, trava_ate = NULL, iniciado_em = NULL,"
                " tentativas = greatest(tentativas - 1, 0)"
                " WHERE id = :id AND trava_dono = :dono AND situacao = 'rodando'"
                " AND provedor_rascunho_id IS NOT NULL RETURNING 1"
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
    """COMMIT próprio antes do clique. Qualquer recusa ou erro de banco = não clica. Falta de
    permissão sobe como erro: o defeito é do banco, não do pedido."""
    try:
        with Session(engine) as s, s.begin():
            s.execute(
                text("SELECT robo_svc_intencao(:id, :dono, :h)"),
                {"id": execucao.id, "dono": dono, "h": hash_previa},
            )
    except DBAPIError as erro:
        if sem_acesso(erro):
            raise
        raise base.Parada("abortada", _codigo(erro)) from None


def concluir(engine: Engine, execucao: Finalizacao, dono: uuid.UUID, protocolo: str) -> None:
    with Session(engine) as s, s.begin():
        s.execute(
            text("SELECT robo_svc_concluir_envio(:id, :dono, :p)"),
            {"id": execucao.id, "dono": dono, "p": protocolo},
        )


def indeterminado(engine: Engine, execucao: Finalizacao, motivo: str) -> None:
    with Session(engine) as s, s.begin():
        s.execute(
            text("SELECT robo_svc_indeterminado(:id, :dono, :m)"),
            {"id": execucao.id, "dono": execucao.dono, "m": motivo},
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
        situacao, motivo, campos = _processar(engine, finalizar, dono, execucao)
    finally:
        base._FALHAS.reset(marca)
    registrar_rodada_envio(
        engine, execucao, "excelsior", inicio, situacao, desfecho=(motivo, campos)
    )
    if situacao not in SEM_FALHA:
        base.diagnosticar_falhas(engine, execucao.id, falhas)
    return situacao


Desfecho = tuple[str | None, list[CampoComErro]]


def _processar(
    engine: Engine, finalizar: Finalizar, dono: uuid.UUID, execucao: Finalizacao
) -> tuple[str, str | None, list[CampoComErro]]:
    """(situação, motivo, campos com erro)."""
    motivo = motivo_recusa(engine, execucao)  # antes de abrir o navegador
    if motivo is not None:
        return _fim_antes(engine, execucao, dono, "abortada", motivo), motivo, []
    snap, dados_sha256, status = base.snapshot(
        engine, base.Execucao(execucao.id, execucao.tenant_id, execucao.par_id, dono)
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
            return _indeterminado(engine, execucao, parada.motivo), parada.motivo, []
        situacao = "abortada" if parada.situacao == "bloqueado" else parada.situacao
        return (
            _fim_antes(engine, execucao, dono, situacao, parada.motivo, parada=parada),
            parada.motivo,
            parada.campos_com_erro("excelsior"),
        )
    except Indeterminado as erro:
        return _indeterminado(engine, execucao, erro.motivo), erro.motivo, []
    except Exception as erro:  # noqa: BLE001 — depois do clique nada pode virar "não enviado"
        log.warning("robô %s: falha na finalização (%s)", execucao.id, codigo_sql(erro))
        if clicou:
            return _indeterminado(engine, execucao, "erro_pos_clique"), "erro_pos_clique", []
        if sem_acesso(erro):
            raise  # sem intenção gravada: a trava vence e a execução vira 'abortada'
        motivo = base._motivo_pagina(erro) if isinstance(erro, PlaywrightError) else "tela"
        return _fim_antes(engine, execucao, dono, "abortada", motivo), motivo, []
    # se a gravação falhar aqui, a lease vence e o recuperador marca envio_indeterminado
    concluir(engine, execucao, dono, protocolo)
    log.info("robô %s: enviado", execucao.id)
    return "enviado", None, []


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
    try:
        indeterminado(engine, execucao, motivo)
    except DBAPIError as erro:
        if codigo_sql(erro) != "lease_perdida":
            raise
        # a próxima busca na fila marca envio_indeterminado; nunca volta para envio
        log.warning("robô %s: lease perdida depois da intenção (%s)", execucao.id, motivo)
        return "lease_perdida"
    log.warning("robô %s: envio_indeterminado (%s)", execucao.id, motivo)
    return "envio_indeterminado"


def registrar_rodada_envio(
    engine: Engine,
    execucao: Finalizacao,
    robo: str,
    inicio: datetime,
    situacao: str,
    *,
    desfecho: Desfecho | None = None,
) -> None:
    """Sem `desfecho`, lê motivo e campos da execução: SQL direto, só do crm_owner, até a troca de
    cada robô (spec 057, partes 8 a 12)."""
    if situacao == "pendente":
        return  # robô pausado: nada aconteceu, a execução voltou à fila
    motivo = None
    campos: list[CampoComErro] = []
    if situacao not in SEM_FALHA and desfecho is not None:
        motivo, campos = desfecho
    elif situacao not in SEM_FALHA:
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
        pedido_id=execucao.pedido_id,
        execucao=execucao.id,
        dono=execucao.dono,
    )
