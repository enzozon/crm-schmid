"""Senhas (argon2id), tokens, chave HMAC do limite de tentativas e IP do cliente."""

import hashlib
import hmac
import ipaddress
import secrets
import unicodedata
from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Request

from app.ip import grupo_ip
from app.settings import get_settings

# Aceita espaços nas pontas: o e-mail é canonizado (lower(trim)) antes de gravar.
EMAIL_PADRAO = r"^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$"
SESSAO_MAX_AGE = 7 * 24 * 3600

_hasher = PasswordHasher()


def gerar_hash_senha(senha: str) -> str:
    return _hasher.hash(senha)


@lru_cache
def _hash_ficticio() -> str:
    return _hasher.hash("senha-ficticia-so-para-igualar-o-tempo")


def verificar_senha(senha_hash: str | None, senha: str) -> bool:
    """Sem hash utilizável, verifica contra um hash fictício para o tempo não denunciar o caso."""
    try:
        return _hasher.verify(senha_hash or _hash_ficticio(), senha) and senha_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def canonizar_email(email: str) -> str:
    return email.strip().lower()


# Conta histórica do legado (spec 021d, item 3): domínio reservado, só a CLI cria.
DOMINIO_HISTORICO = "legado.invalid"


def email_historico(email: str) -> bool:
    """Compara o domínio já normalizado (NFKC, minúsculas, sem espaços nem ponto final), para que
    `x@legado.invalid.` ou variantes unicode não escapem da reserva."""
    dominio = unicodedata.normalize("NFKC", email).strip().lower().rpartition("@")[2]
    return dominio.rstrip(".") == DOMINIO_HISTORICO


def _hmac(valor: str) -> bytes:
    segredo = get_settings().auth_secret
    if not segredo:
        raise RuntimeError("AUTH_SECRET não definida")
    return hmac.new(segredo.encode(), valor.encode(), hashlib.sha256).digest()


def chave_email(email: str) -> bytes:
    return _hmac(canonizar_email(email))


def chave_convite(ip: str) -> bytes:
    """Chave do limite de falhas no convite (por IP); prefixo separa do espaço dos e-mails."""
    return _hmac("convite:" + grupo_ip(ip))


def hmac_dominio(dominio: str, valor: str) -> bytes:
    """HMAC com prefixo de domínio: espaços de chave separados (e-mail, convite, 2FA)."""
    return _hmac(f"{dominio}:{valor}")


def novo_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def ip_cliente(request: Request) -> str:
    """X-Forwarded-For só quando o socket é o TRUSTED_PROXY (último salto, o que ele anexou)."""
    socket_ip = request.client.host if request.client else ""
    proxy = get_settings().trusted_proxy
    encaminhado = request.headers.get("x-forwarded-for")
    if proxy and socket_ip == proxy and encaminhado:
        candidato = encaminhado.split(",")[-1].strip()
        try:
            return str(ipaddress.ip_address(candidato))
        except ValueError:
            pass
    return socket_ip


def truncar_ip(ip: str) -> str | None:
    """IPv4 em /24 e IPv6 em /48 (sessões e auditoria)."""
    try:
        endereco = ipaddress.ip_address(ip)
    except ValueError:
        return None
    prefixo = 24 if endereco.version == 4 else 48
    return str(ipaddress.ip_network(f"{endereco}/{prefixo}", strict=False))
