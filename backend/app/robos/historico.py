"""Histórico dos robôs (spec 031): as 3 últimas rodadas por robô e tenant, com até 5 prints.

Rodada é um ciclo que fez algo (processou, coletou, fez backup ou falhou); ciclo vazio não
registra. Os prints vão para $CRM_RAIZ/robo-historico/<robo>/<id>/<n>.png; o banco só guarda os
nomes. Prévia e envio não copiam os prints da prévia (têm dado pessoal): só o print final
mascarado (fotografar_final). registrar_rodada nunca derruba o robô: erro aqui vira log sem dado
pessoal.
"""

import json
import logging
import re
import shutil
import uuid
from collections.abc import Sequence
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.robos.catalogo import CATALOGO
from app.robos.previa import raiz_estado

if TYPE_CHECKING:  # a API importa este módulo sem carregar o navegador
    from playwright.sync_api import Page

log = logging.getLogger(__name__)

Resultado = Literal["ok", "parcial", "erro"]
MAX_PRINTS = 5
# (quando, PNG) do print final da execução em curso; registrar_execucao consome
_PRINT_FINAL: ContextVar[tuple[datetime, bytes] | None] = ContextVar("print_final", default=None)

# código -> (título, explicação "por quê", ação sugerida). O catálogo da tela de erros já cobre
# os códigos de parada dos robôs; aqui entram os que só existem no histórico.
MOTIVOS: dict[str, tuple[str, str, str]] = {
    codigo: (guia.titulo, guia.o_que_aconteceu, guia.como_corrigir)
    for codigo, guia in CATALOGO.items()
} | {
    "token": (
        "Login pediu token",
        "O portal do Bradesco pediu o token do celular; o robô não digita token.",
        "Faça login no Chrome do Bradesco com o token; a coleta tenta de novo em 15 min.",
    ),
    "captcha": (
        "Login pediu captcha",
        "O portal mostrou um captcha no login; robô nunca resolve captcha.",
        "Faça login no Chrome do Bradesco resolvendo o captcha.",
    ),
    "senha": (
        "Senha recusada",
        "O portal recusou a senha salva no Chrome do Bradesco.",
        "Confira a senha salva no Chrome do Bradesco e faça login manualmente.",
    ),
    "sessao_meia": (
        "Sessão pela metade",
        "O login passou, mas a área logada não abriu inteira (sessão meia-aberta no portal).",
        "Saia e entre de novo no Chrome do Bradesco; se repetir, feche o Chrome e abra outra vez.",
    ),
    "desconhecido": (
        "Login não passou",
        "O relogin automático não passou e o portal não disse o porquê.",
        "Faça login no Chrome do Bradesco; veja os prints desta rodada.",
    ),
    "lease_perdida": (
        "Execução tomada por outra",
        "A execução passou do prazo e outra rodada assumiu; o resultado desta foi descartado.",
        "Nada a fazer se a próxima rodada concluir; se repetir, veja se o computador está lento.",
    ),
    "backup_falhou": (
        "Backup falhou",
        "O backup diário não terminou (banco, disco ou cópia para o Google Drive).",
        "Veja o journal do crm-backup.service e rode o backup de novo.",
    ),
}


def motivo_info(robo: str, motivo: str | None) -> tuple[str, str, str] | None:
    if motivo is None:
        return None
    return MOTIVOS.get(f"{robo}.{motivo}") or MOTIVOS.get(motivo)


def resultado_de(robo: str, motivo: str | None) -> Resultado:
    """Sem motivo é ok; problema de dado ou bloqueio é parcial (o robô fez a parte dele)."""
    if motivo is None:
        return "ok"
    guia = CATALOGO.get(f"{robo}.{motivo}") or CATALOGO.get(motivo)
    return "parcial" if guia and guia.tipo != "tecnico" else "erro"


def pasta_rodada(robo: str, rodada: uuid.UUID) -> Path:
    """robo vem do CHECK do banco e rodada é uuid: nenhum caminho vem do usuário."""
    return raiz_estado() / "robo-historico" / robo / str(rodada)


def fotografar_final(page: "Page") -> None:
    """Único print que a prévia e o envio levam ao histórico, com campos e imagens cobertos.
    Chame com a página ainda aberta; nunca levanta."""
    try:
        png = page.screenshot(mask=[page.locator("input, textarea, select, img")])
    except Exception as erro:  # noqa: BLE001 — histórico nunca derruba o robô
        log.warning("histórico: print final não tirado (%s)", type(erro).__name__)
        return
    _PRINT_FINAL.set((datetime.now(UTC), png))


def _sem_dado_pessoal(texto: str) -> str:
    texto = re.sub(r"[\w.%+-]+@[\w.-]+", "<e-mail>", texto)
    return re.sub(r"\d[\d ./()-]{4,}\d", "<número>", texto)[:300]


def registrar_rodada(
    engine: Engine,
    robo: str,
    iniciada_em: datetime,
    resultado: Resultado,
    resumo: str,
    motivo: str | None = None,
    detalhe: dict[str, Any] | None = None,
    prints: Sequence[Path | bytes] = (),
    *,
    tenant: uuid.UUID | None,
) -> uuid.UUID | None:
    """Copia os PNGs (arquivo ou bytes; os 5 últimos), grava e poda; nunca levanta.
    tenant None é rodada global (backup, canário): todos os tenants veem, então vai sem print."""
    if tenant is None:
        prints = ()
    rodada = uuid.uuid4()
    pasta = pasta_rodada(robo, rodada)
    nomes: list[str] = []
    try:
        for origem in [p for p in prints if isinstance(p, bytes) or p.is_file()][-MAX_PRINTS:]:
            pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
            nome = f"{len(nomes) + 1}.png"
            if isinstance(origem, bytes):
                (pasta / nome).write_bytes(origem)
            else:
                shutil.copyfile(origem, pasta / nome)
            (pasta / nome).chmod(0o600)
            nomes.append(nome)
    except OSError as erro:  # falha no print: rodada sem print
        log.warning("histórico %s: prints não copiados (%s)", robo, type(erro).__name__)
        shutil.rmtree(pasta, ignore_errors=True)
        nomes = []
    try:
        with Session(engine) as db, db.begin():
            podadas = db.execute(
                text(
                    "SELECT robo, id FROM robo_registrar_rodada(:id, :tenant, :robo, :ini, :res,"
                    " :resumo, :motivo, CAST(:detalhe AS jsonb), :prints)"
                ),
                {
                    "id": rodada,
                    "tenant": tenant,
                    "robo": robo,
                    "ini": iniciada_em,
                    "res": resultado,
                    "resumo": _sem_dado_pessoal(resumo),
                    "motivo": motivo,
                    "detalhe": json.dumps(detalhe or {}),
                    "prints": nomes,
                },
            ).all()
    except Exception as erro:  # noqa: BLE001 — histórico nunca derruba o robô
        log.warning("histórico %s: rodada não registrada (%s)", robo, type(erro).__name__)
        shutil.rmtree(pasta, ignore_errors=True)
        return None
    for velho, ident in podadas:
        shutil.rmtree(pasta_rodada(velho, ident), ignore_errors=True)
    return rodada


def registrar_execucao(
    engine: Engine,
    tenant: uuid.UUID,
    robo: str,
    iniciada_em: datetime,
    etapa: Literal["prévia", "envio"],
    situacao: str,
    motivo: str | None = None,
) -> None:
    """Uma execução da fila (prévia ou envio) é uma rodada; o print é o de fotografar_final, se
    tirado depois de iniciada_em (sobra de uma execução que estourou não entra)."""
    sucesso = situacao in ("previa_pronta", "enviado")
    motivo = None if sucesso else motivo or situacao
    final = _PRINT_FINAL.get()
    _PRINT_FINAL.set(None)
    registrar_rodada(
        engine,
        robo,
        iniciada_em,
        resultado_de(robo, motivo),
        f"{etapa}: 1 par, {situacao}",
        motivo,
        {"pares": 1},
        [final[1]] if final and final[0] >= iniciada_em else [],
        tenant=tenant,
    )
