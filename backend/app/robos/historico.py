"""Histórico dos robôs (spec 031): as 3 últimas rodadas por robô, com até 5 prints.

Rodada é um ciclo que fez algo (processou, coletou, fez backup ou falhou); ciclo vazio não
registra. Os prints vão para $CRM_RAIZ/robo-historico/<robo>/<id>/<n>.png; o banco só guarda os
nomes. registrar_rodada nunca derruba o robô: erro aqui vira log sem dado pessoal.
"""

import json
import logging
import re
import shutil
import uuid
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.robos.catalogo import CATALOGO
from app.robos.previa import caminho_print, raiz_estado

log = logging.getLogger(__name__)

Resultado = Literal["ok", "parcial", "erro"]
MAX_PRINTS = 5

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
    prints: Sequence[Path] = (),
) -> uuid.UUID | None:
    """Copia os PNGs (os 5 últimos: o último é a tela final), grava e poda; nunca levanta."""
    rodada = uuid.uuid4()
    pasta = pasta_rodada(robo, rodada)
    nomes: list[str] = []
    try:
        for origem in [p for p in prints if p.is_file()][-MAX_PRINTS:]:
            pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
            nome = f"{len(nomes) + 1}.png"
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
                    "SELECT robo, id FROM robo_registrar_rodada(:id, :robo, :ini, :res, :resumo,"
                    " :motivo, CAST(:detalhe AS jsonb), :prints)"
                ),
                {
                    "id": rodada,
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
    robo: str,
    iniciada_em: datetime,
    etapa: Literal["prévia", "envio"],
    situacao: str,
    motivo: str | None = None,
    execucao_id: uuid.UUID | None = None,
    n_prints: int = 0,
) -> None:
    """Uma execução da fila (prévia ou envio) é uma rodada; os prints são os da prévia (o último é
    a tela final). Chame antes de apagar a pasta de prints da execução."""
    sucesso = situacao in ("previa_pronta", "enviado")
    motivo = None if sucesso else motivo or situacao
    prints = [caminho_print(execucao_id, n) for n in range(1, n_prints + 1)] if execucao_id else []
    registrar_rodada(
        engine,
        robo,
        iniciada_em,
        resultado_de(robo, motivo),
        f"{etapa}: 1 par, {situacao}",
        motivo,
        {"pares": 1},
        prints,
    )
