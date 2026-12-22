"""2FA (spec 013): TOTP RFC 6238 (pyotp), cifra AES-256-GCM do segredo e códigos de recuperação.

O banco nunca vê o segredo em claro: guarda (chave_id, cifra, nonce) e o SHA-256 dos códigos.
Nada daqui é logado; a falha ao decifrar gera só um alerta com o id da chave.
"""

import base64
import hashlib
import hmac
import logging
import os
import secrets
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache

import pyotp
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.auth.seguranca import hmac_dominio
from app.ip import grupo_ip
from app.settings import get_settings

PASSO_S = 30
FORMATO = "v1"
EMISSOR = "CRM Schmid"
QTD_CODIGOS = 10
_ALFABETO_B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"

_log = logging.getLogger("app.auth.mfa")


class ChaveIndisponivel(Exception):
    """Chaveiro ausente/inválido, chave desconhecida ou cifra adulterada: nada de sessão (503)."""


@dataclass(frozen=True)
class Cifrado:
    chave_id: str
    cifra: bytes
    nonce: bytes


@lru_cache
def _chaveiro() -> tuple[str, dict[str, bytes]]:
    config = get_settings()
    ativa = (config.totp_encryption_key_id or "").strip()
    bruto = config.totp_encryption_keys or ""
    chaves: dict[str, bytes] = {}
    for item in filter(None, (p.strip() for p in bruto.split(","))):
        chave_id, sep, valor = item.partition(":")
        if not sep or not chave_id or chave_id in chaves:
            raise ChaveIndisponivel("TOTP_ENCRYPTION_KEYS malformada")
        try:
            chave = base64.b64decode(valor + "=", altchars=b"-_", validate=True)
        except ValueError:
            raise ChaveIndisponivel("TOTP_ENCRYPTION_KEYS malformada") from None
        if len(chave) != 32:
            raise ChaveIndisponivel("chave TOTP precisa ter 32 bytes")
        if base64.urlsafe_b64encode(chave).decode().rstrip("=") != valor:
            raise ChaveIndisponivel("chave TOTP precisa estar em Base64url canônico")
        chaves[chave_id] = chave
    if not ativa or ativa not in chaves:
        raise ChaveIndisponivel("TOTP_ENCRYPTION_KEY_ID ausente do chaveiro")
    if config.auth_secret and any(
        hmac.compare_digest(c, config.auth_secret.encode()) for c in chaves.values()
    ):
        raise ChaveIndisponivel("chave TOTP igual ao AUTH_SECRET")
    return ativa, chaves


def validar_config() -> None:
    """Subida do app: recusa sem chaveiro válido (mensagem sem valores)."""
    _chaveiro()


def _aad(tenant: uuid.UUID, usuario: uuid.UUID, fator: uuid.UUID) -> bytes:
    return f"{FORMATO}|{tenant}|{usuario}|{fator}".encode()


def cifrar(segredo: str, tenant: uuid.UUID, usuario: uuid.UUID, fator: uuid.UUID) -> Cifrado:
    ativa, chaves = _chaveiro()
    nonce = os.urandom(12)
    cifra = AESGCM(chaves[ativa]).encrypt(nonce, segredo.encode(), _aad(tenant, usuario, fator))
    return Cifrado(ativa, cifra, nonce)


def decifrar(dado: Cifrado, tenant: uuid.UUID, usuario: uuid.UUID, fator: uuid.UUID) -> str:
    try:
        _ativa, chaves = _chaveiro()
        chave = chaves.get(dado.chave_id)
        if chave is None:
            raise ChaveIndisponivel("chave desconhecida")
        claro = AESGCM(chave).decrypt(dado.nonce, dado.cifra, _aad(tenant, usuario, fator))
    except (ChaveIndisponivel, InvalidTag, ValueError):
        _log.error("2FA: falha ao decifrar fator", extra={"chave_id": dado.chave_id})
        raise ChaveIndisponivel("falha ao decifrar") from None
    return claro.decode()


def novo_segredo() -> str:
    """160 bits em Base32 (32 caracteres)."""
    return "".join(secrets.choice(_ALFABETO_B32) for _ in range(32))


def uri_cadastro(segredo: str, fator: uuid.UUID) -> str:
    """Rótulo opaco (sem e-mail)."""
    return pyotp.TOTP(segredo, interval=PASSO_S).provisioning_uri(
        name=f"conta-{str(fator)[:8]}", issuer_name=EMISSOR
    )


def passo_aceito(segredo: str, codigo: str, agora: float | None = None) -> int | None:
    """Passo (contador) cujo código bate, com tolerância de 1 passo para cada lado. O banco
    exige depois que ele seja estritamente maior que o último aceito (anti-repetição)."""
    if len(codigo) != 6 or not codigo.isascii() or not codigo.isdigit():
        return None
    totp = pyotp.TOTP(segredo, interval=PASSO_S)
    atual = int((time.time() if agora is None else agora) // PASSO_S)
    aceito = None
    for passo in (atual - 1, atual, atual + 1):
        if hmac.compare_digest(totp.generate_otp(passo), codigo):
            aceito = passo
    return aceito


def novos_codigos() -> list[str]:
    """10 códigos de 128 bits, Base32 sem padding (26 caracteres) em grupos de 5 para leitura."""
    codigos = []
    for _ in range(QTD_CODIGOS):
        bruto = base64.b32encode(secrets.token_bytes(16)).decode().rstrip("=")
        codigos.append("-".join(bruto[i : i + 5] for i in range(0, len(bruto), 5)))
    return codigos


def normalizar_codigo(codigo: str) -> str:
    """Forma canônica: maiúsculas, sem hífens nem espaços."""
    return "".join(c for c in codigo.upper() if c not in "- ")


def hash_codigo(codigo: str) -> bytes:
    return hashlib.sha256(normalizar_codigo(codigo).encode()).digest()


def chave_ip(ip: str) -> bytes:
    """IP das cotas de 2FA via HMAC com domínio próprio (não reaproveita a chave do login)."""
    return hmac_dominio("2fa-ip", grupo_ip(ip))
