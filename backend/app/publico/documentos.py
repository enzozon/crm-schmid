"""Armazenamento dos documentos do cadastro (spec 017g): diretório privado, quarentena, MIME
real pelos bytes. Nada daqui loga nome, conteúdo ou hash de arquivo."""

import asyncio
import errno
import hashlib
import os
import shutil
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

PRAZO_UPLOAD = 120.0
MAX_ARQUIVO = 10 * 1024 * 1024  # igual à 0021
RESERVA_DISCO = 1024 * 1024 * 1024  # sobra mínima depois do arquivo
QUARENTENA = ".quarentena"
MIME_DA_EXTENSAO = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
}
EXTENSAO_DO_MIME = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}


class ArquivoGrande(Exception):
    pass


class SemEspaco(Exception):
    pass


def raiz_uploads() -> Path:
    """$CRM_RAIZ/uploads (mesmo padrão do deploy/local/comum.sh)."""
    raiz = os.environ.get("CRM_RAIZ") or str(Path.home() / ".local/state/crm")
    return Path(raiz) / "uploads"


def caminho_da_chave(chave: str) -> Path:
    """<tenant>/<uuid> -> arquivo; recusa qualquer chave fora desse formato."""
    tenant, _, nome = chave.partition("/")
    uuid.UUID(tenant)
    uuid.UUID(nome)
    return raiz_uploads() / tenant / nome


def mime_real(cabeca: bytes) -> str | None:
    if cabeca.startswith(b"%PDF-"):
        return "application/pdf"
    if cabeca.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if cabeca.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


def _diretorio(caminho: Path) -> Path:
    caminho.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(caminho, 0o700)
    return caminho


@dataclass
class Recebido:
    quarentena: Path
    nome: str
    tamanho: int
    sha256: bytes
    mime: str | None


_trava_reserva = Lock()
_reservado = 0


@contextmanager
def _reservar(pasta: Path) -> Iterator[None]:
    global _reservado
    with _trava_reserva:
        if shutil.disk_usage(pasta).free < RESERVA_DISCO + _reservado + MAX_ARQUIVO:
            raise SemEspaco
        _reservado += MAX_ARQUIVO
    try:
        yield
    finally:
        with _trava_reserva:
            _reservado -= MAX_ARQUIVO


@contextmanager
def _erros_de_espaco() -> Iterator[None]:
    try:
        yield
    except OSError as erro:
        if erro.errno in {errno.ENOSPC, errno.EDQUOT}:
            raise SemEspaco from None
        raise


async def receber(corpo: AsyncIterator[bytes], tenant: str) -> Recebido:
    """Grava e valida o corpo em quarentena, mantendo uma reserva até fechar o arquivo."""
    with _erros_de_espaco():
        pasta = _diretorio(raiz_uploads() / tenant / QUARENTENA)
        os.chmod(pasta.parent, 0o700)
        os.chmod(raiz_uploads(), 0o700)
        with _reservar(pasta):
            return await _gravar(corpo, pasta)


async def _gravar(corpo: AsyncIterator[bytes], pasta: Path) -> Recebido:
    nome = str(uuid.uuid4())
    caminho = pasta / nome
    soma = hashlib.sha256()
    cabeca = b""
    tamanho = 0
    fd = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as arquivo:
            async for pedaco in corpo:
                tamanho += len(pedaco)
                if tamanho > MAX_ARQUIVO:
                    raise ArquivoGrande
                if len(cabeca) < 8:
                    cabeca += pedaco[: 8 - len(cabeca)]
                soma.update(pedaco)
                arquivo.write(pedaco)
    except BaseException:
        caminho.unlink(missing_ok=True)
        raise
    return Recebido(caminho, nome, tamanho, soma.digest(), mime_real(cabeca))


def publicar(recebido: Recebido, tenant: str) -> Path:
    """Sai da quarentena (rename no mesmo disco) para uploads/<tenant>/<uuid>."""
    final = raiz_uploads() / tenant / recebido.nome
    with _erros_de_espaco():
        os.replace(recebido.quarentena, final)
    return final


async def receber_e_registrar(
    request: Request, tenant: str, extensao: str, registrar: Callable[[Recebido], str]
) -> str:
    """Publica o arquivo validado. O callback confirma a transação antes de devolver o id."""
    try:
        async with asyncio.timeout(PRAZO_UPLOAD):
            recebido = await receber(request.stream(), tenant)
    except TimeoutError:
        raise HTTPException(408, detail="prazo_upload") from None
    except ArquivoGrande:
        raise HTTPException(413, detail="corpo_grande") from None
    except SemEspaco:
        raise HTTPException(503, detail="sem_espaco") from None
    final = recebido.quarentena
    try:
        if recebido.tamanho == 0 or recebido.mime != MIME_DA_EXTENSAO[extensao]:
            raise HTTPException(422, detail={"campo": "arquivo"})
        final = publicar(recebido, tenant)
        id_ = await run_in_threadpool(registrar, recebido)
    except SemEspaco:
        final.unlink(missing_ok=True)
        raise HTTPException(503, detail="sem_espaco") from None
    except BaseException:
        final.unlink(missing_ok=True)  # banco e disco reconciliados: recusado = nada gravado
        raise
    return id_
