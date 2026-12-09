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
