"""Coordena geração e retomada sem repetir efeitos externos."""

import hashlib
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError

from metlife_bot.diario import Diario, OperacaoBloqueada
from metlife_bot.modelos import SnapshotMetlife
from metlife_bot.previa import preparar


@dataclass(frozen=True)
class ResultadoOperacao:
    situacao: str
    operation_id: str
    pdf_disponivel: bool = False


def gerar(
    snapshot: SnapshotMetlife, hash_aprovado: str, diario: Diario, portal, pasta: Path
) -> ResultadoOperacao:
    # Copiar profundamente impede alterações do chamador durante a execução.
    snapshot = snapshot.model_copy(deep=True)
    previa = preparar(snapshot)
    if previa.hash != hash_aprovado:
        raise ValueError("hash_divergente")
    existente = diario.consultar(snapshot.tenant_id, snapshot.par_id)
    if existente and existente.situacao in {"confirmado", "indeterminado", "intencao"}:
        if existente.situacao != "confirmado":
            return ResultadoOperacao("indeterminado", existente.id)
        # Recuperar apenas PDF já vinculado; nova versão não reinterpreta impressão antiga.
        if existente.hash != hash_aprovado:
            raise ValueError("snapshot_original_obrigatorio")
        op = existente
    else:
        try:
            op = diario.reservar(
                snapshot.tenant_id, snapshot.par_id, "cadastro", snapshot.versao, previa.hash
            )
        except OperacaoBloqueada:
            return ResultadoOperacao("ocupado", "")
        try:
            portal.cadastrar(
                snapshot,
                hash_aprovado,
                lambda: diario.registrar_intencao(op.id),
                lambda protocolo: diario.confirmar(op.id, protocolo),
            )
        except (ValueError, RuntimeError, OSError, sqlite3.Error, PlaywrightError):
            # Biblioteca de navegador pode falhar após efeitos. Nunca propagar valores pessoais.
            diario.falhar(op.id)
        atual = diario.consultar(snapshot.tenant_id, snapshot.par_id)
        if atual is None or atual.id != op.id:
            return ResultadoOperacao("ocupado", op.id)
        op = atual
        if op.situacao != "confirmado":
            diario.falhar(op.id)
            atual = diario.consultar(snapshot.tenant_id, snapshot.par_id)
            if atual is None or atual.id != op.id:
                return ResultadoOperacao("ocupado", op.id)
            op = atual
            return ResultadoOperacao(op.situacao, op.id)
    pasta = Path(pasta)
    try:
        pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
        destino = pasta / (op.id + ".pdf")
        if (
            destino.exists()
            and op.pdf_sha256
            and hashlib.sha256(destino.read_bytes()).hexdigest() == op.pdf_sha256
        ):
            return ResultadoOperacao("confirmado", op.id, True)
        pdf = portal.recuperar_pdf(op.protocolo, snapshot)
        if not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF"):
            raise ValueError("pdf_invalido")
        # Arquivo exclusivo, permissões restritas e troca atômica após fsync.
        temporario = pasta / (op.id + "." + os.urandom(8).hex() + ".tmp")
        try:
            fd = os.open(temporario, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "wb") as arquivo:
                arquivo.write(pdf)
                arquivo.flush()
                os.fsync(arquivo.fileno())
            diario.publicar_pdf(op.id, temporario, destino)
        finally:
            temporario.unlink(missing_ok=True)
        return ResultadoOperacao("confirmado", op.id, True)
    except (OSError, ValueError, RuntimeError):
        return ResultadoOperacao("confirmado", op.id)
