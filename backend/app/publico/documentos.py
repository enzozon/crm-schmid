"""Armazenamento dos documentos do cadastro (spec 017g): diretório privado, quarentena, MIME
real pelos bytes. Nada daqui loga nome, conteúdo ou hash de arquivo."""

import hashlib
import os
import shutil
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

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


async def receber(corpo: AsyncIterator[bytes], tenant: str) -> Recebido:
    """Grava o corpo em uploads/<tenant>/.quarentena/<uuid> (0600) enquanto chega, com SHA-256.
    Acima de MAX_ARQUIVO ou sem disco: apaga e levanta. Quem chama apaga se recusar depois."""
    pasta = _diretorio(raiz_uploads() / tenant / QUARENTENA)
    os.chmod(pasta.parent, 0o700)
    os.chmod(raiz_uploads(), 0o700)
    if shutil.disk_usage(pasta).free < MAX_ARQUIVO + RESERVA_DISCO:
        raise SemEspaco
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
    os.replace(recebido.quarentena, final)
    return final
