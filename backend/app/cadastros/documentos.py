"""Links internos de documento (spec 017g, regra 8): 5 minutos, uso único, presos ao usuário e
à sessão que os gerou. O token só existe na resposta; aqui fica o SHA-256 dele."""

import hashlib
import secrets
import time
from dataclasses import dataclass
from threading import Lock
from uuid import UUID

VALIDADE = 300.0
MAX_LINKS = 1000


@dataclass(frozen=True)
class _Link:
    documento: UUID
    usuario: UUID
    sessao: bytes
    expira: float


def _hash(valor: str) -> bytes:
    return hashlib.sha256(valor.encode()).digest()


class Links:
    """shortcut: em memória, vale para 1 processo (o uvicorn do notebook, como os limites da
    017e); some ao reiniciar. Com mais workers, ir para o banco."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._links: dict[bytes, _Link] = {}

    def criar(self, documento: UUID, usuario: UUID, sessao: str) -> tuple[str, float]:
        token = secrets.token_urlsafe(32)
        expira = time.monotonic() + VALIDADE
        with self._lock:
            agora = time.monotonic()
            self._links = {k: v for k, v in self._links.items() if v.expira > agora}
            if len(self._links) >= MAX_LINKS:
                self._links.pop(min(self._links, key=lambda k: self._links[k].expira))
            self._links[_hash(token)] = _Link(documento, usuario, _hash(sessao), expira)
        return token, VALIDADE

    def usar(self, token: str, usuario: UUID, sessao: str) -> UUID | None:
        """Consome o link (uso único, mesmo se recusado por usuário ou sessão)."""
        with self._lock:
            link = self._links.pop(_hash(token), None)
        if (
            link is None
            or link.expira <= time.monotonic()
            or link.usuario != usuario
            or not secrets.compare_digest(link.sessao, _hash(sessao))
        ):
            return None
        return link.documento

    def limpar(self) -> None:
        with self._lock:
            self._links.clear()


LINKS = Links()
