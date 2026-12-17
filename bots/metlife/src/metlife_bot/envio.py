"""Reconferência antes do navegador e intenção antes do primeiro byte de upload."""

import sqlite3
from dataclasses import dataclass

from playwright.sync_api import Error as PlaywrightError

from metlife_bot.diario import OperacaoBloqueada
from metlife_bot.diario_envios import DiarioEnvios
from metlife_bot.lote import preparar_lote


@dataclass(frozen=True)
class ResultadoEnvio:
    situacao: str
    envio_id: str


def enviar_documentos(snapshot, manifesto, requisitos, leitor, controle, portal, hash_aprovado):
    snapshot, manifesto, requisitos = (
        snapshot.model_copy(deep=True),
        manifesto.model_copy(deep=True),
        requisitos.model_copy(deep=True),
    )
    lote = preparar_lote(snapshot, manifesto, requisitos, leitor, controle)
    if lote.hash != hash_aprovado:
        raise ValueError("hash_upload_divergente")
    diario = DiarioEnvios(controle.diario)
    try:
        op = diario.reservar(snapshot, lote.hash)
    except OperacaoBloqueada:
        atual = diario.consultar(snapshot.tenant_id, snapshot.par_id)
        if atual.lote_hash != lote.hash:
            raise ValueError("envio_existente_outro_lote") from None
        return ResultadoEnvio(
            atual.situacao if atual.situacao in {"confirmado", "indeterminado"} else "ocupado",
            atual.id,
        )
    try:
        portal.enviar(
            snapshot,
            manifesto,
            lote,
            lambda: diario.registrar_intencao(op.id, snapshot, manifesto),
            lambda recibo_hash: diario.confirmar(op.id, recibo_hash),
        )
    except (ValueError, RuntimeError, OSError, sqlite3.Error, PlaywrightError):
        diario.falhar(op.id)
    atual = diario.consultar(snapshot.tenant_id, snapshot.par_id)
    if atual is None or atual.id != op.id:
        return ResultadoEnvio("ocupado", op.id)
    if atual.situacao not in {"confirmado", "indeterminado", "abortado"}:
        diario.falhar(op.id)
        atual = diario.consultar(snapshot.tenant_id, snapshot.par_id)
        if atual is None or atual.id != op.id:
            return ResultadoEnvio("ocupado", op.id)
    return ResultadoEnvio(atual.situacao, op.id)
