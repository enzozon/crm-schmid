"""Regras puras do robô (spec 017i): URL permitida, hash e máscara da prévia.

Sem Playwright nem banco: a API importa daqui sem carregar o navegador.
"""

import hashlib
import json
from typing import Any
from urllib.parse import urlsplit

LOCAIS = frozenset({"127.0.0.1", "localhost", "::1"})
# regra 12: o que o administrativo vê mascarado; o gestor (que confirma o envio) vê inteiro
SENSIVEIS = frozenset({"email", "telefone", "agencia", "conta", "digito", "pix_chave"})


class UrlRecusada(ValueError):
    pass


def validar_url(url: str, app_env: str) -> str:
    """Fora de produção só a página falsa local (loopback); em produção só https."""
    partes = urlsplit(url)
    if partes.scheme not in {"http", "https"} or not partes.hostname:
        raise UrlRecusada("URL do robô inválida")
    if app_env == "production":
        if partes.scheme != "https":
            raise UrlRecusada("em produção o robô só abre https")
    elif partes.hostname not in LOCAIS:
        raise UrlRecusada(f"fora de produção ({app_env}) o robô só abre a página falsa local")
    return url


def pode_requisitar(url: str, app_env: str) -> bool:
    """Cada requisição da página passa por aqui: fora de produção, nada sai do loopback."""
    partes = urlsplit(url)
    if partes.scheme in {"data", "blob", "about"}:
        return True
    return app_env == "production" or partes.hostname in LOCAIS


# rastreadores de outro host: abortados no guarda sem contar como falha do site
RASTREADORES = (
    "google-analytics.com",
    "googletagmanager.com",
    "doubleclick.net",
    "clarity.ms",
    "bing.com",
)
GOOGLE_ANUNCIOS = ("/rmkt", "/pagead")


def _do_dominio(host: str, dominio: str) -> bool:
    return host == dominio or host.endswith("." + dominio)


def rastreador(url: str, host_do_site: str | None) -> bool:
    """Requisição de rastreador conhecido de outro host (o próprio host nunca é bloqueado)."""
    partes = urlsplit(url)
    host = (partes.hostname or "").lower()
    if not host or host == (host_do_site or "").lower():
        return False
    if any(_do_dominio(host, d) for d in RASTREADORES):
        return True
    google = host == "google.com" or host.startswith("www.google.")
    return google and partes.path.startswith(GOOGLE_ANUNCIOS)


def canonico(valor: Any) -> bytes:
    return json.dumps(valor, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def previa_sha256(dados_sha256: bytes, previa: list[dict[str, Any]]) -> bytes:
    """Hash imutável do conjunto: dados + documentos + config + aceite (dados_sha256, calculado
    no banco) mais os campos exatamente como seriam enviados."""
    return hashlib.sha256(dados_sha256 + canonico(previa)).digest()


def mascarar(valor: Any) -> Any:
    if not isinstance(valor, str) or not valor:
        return valor
    if "@" in valor:
        usuario, _, dominio = valor.partition("@")
        return f"{usuario[:1]}•••@{dominio}"
    return "•••" + valor[-2:] if len(valor) > 2 else "•••"


def previa_para(papel: str, previa: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if previa is None or papel == "gestor":
        return previa
    return [
        c | {"valor": mascarar(c.get("valor"))} if c.get("campo") in SENSIVEIS else c
        for c in previa
    ]
