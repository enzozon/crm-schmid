"""Configuração das APIs Bradesco Seguros (spike #37).

Lê só do ambiente ou de um arquivo `.env.bradesco` (caminho por argumento ou BRADESCO_ENV_FILE).
Só aceita os ambientes dsv e hml: produção é recusada. Mensagens de erro e `repr` mostram
apenas NOMES de variáveis, nunca valores.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from .hosts import destino_permitido

PREFIXO = "BRADESCO_"
AMBIENTES_PERMITIDOS = ("dsv", "hml")
# raiz do repo: config.py -> bradesco -> integracoes -> app -> backend -> raiz
ARQUIVO_PADRAO = Path(__file__).resolve().parents[4] / ".env.bradesco"

_AUTH = (
    "BRADESCO_AUTO_BASE_URL",
    "BRADESCO_AUTH_URL",
    "BRADESCO_CLIENT_ID",
    "BRADESCO_CLIENT_SECRET",
    "BRADESCO_SCOPE",
    "BRADESCO_GRANT_TYPE",
)
_CARTEIRA = (*_AUTH, "BRADESCO_CNPJ_PROVEDOR", "BRADESCO_CPF_CNPJ_CORRETOR_TESTE")
_COTACAO = (*_AUTH, "BRADESCO_CPD_CORRETOR_TESTE", "BRADESCO_SUCURSAL_TESTE")

# Só endpoints de CONSULTA. Escrita (cotação, efetivação, endosso, cancelamento etc.) fica fora.
OBRIGATORIAS_POR_ENDPOINT: dict[str, tuple[str, ...]] = {
    "auth": _AUTH,
    "apolicesRenovar": _CARTEIRA,
    "parcelas": _CARTEIRA,
    "pendentes": _CARTEIRA,
    "lista-endossos": _CARTEIRA,
    "historicoApolices": _COTACAO,
    "historicoApoliceCompleto": _COTACAO,
    "parcelas-abertas": _AUTH,
    "listarParcelasApolice": _AUTH,
    "re-certificado": ("BRADESCO_RE_BASE_URL", "BRADESCO_RE_ID_PARCEIRO"),
}
_PARES_MTLS = ("BRADESCO_CERT_PATH", "BRADESCO_KEY_PATH")


class ConfigBradescoErro(ValueError):
    """Erro de configuração. A mensagem só contém nomes de variáveis."""


def _ler_arquivo(caminho: Path) -> dict[str, str]:
    valores: dict[str, str] = {}
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        nome, _, valor = linha.removeprefix("export ").partition("=")
        nome, valor = nome.strip(), valor.strip().strip("'\"")
        if nome.startswith(PREFIXO):
            valores[nome] = valor
    return valores


_SERVICOS_URL = {
    "BRADESCO_AUTO_BASE_URL": "auto",
    "BRADESCO_AUTH_URL": "auth",
    "BRADESCO_RE_BASE_URL": "re",
}


def _url_permitida(nome: str, url: str, ambiente: str) -> bool:
    try:
        return destino_permitido(url, _SERVICOS_URL.get(nome, ""), ambiente)
    except ValueError:
        pass
    raise ConfigBradescoErro(nome)


class BradescoConfig:
    def __init__(self, valores: Mapping[str, str]) -> None:
        self._valores = {k: v for k, v in valores.items() if k.startswith(PREFIXO) and v}
        ambiente = self._valores.setdefault("BRADESCO_AMBIENTE", "dsv").lower()
        if ambiente not in AMBIENTES_PERMITIDOS:
            raise ConfigBradescoErro(
                "BRADESCO_AMBIENTE inválido: só dsv ou hml (produção recusada)"
            )
        self._valores["BRADESCO_AMBIENTE"] = ambiente
        ruins = sorted(
            n
            for n, v in self._valores.items()
            if n.endswith("_URL") and not _url_permitida(n, v, ambiente)
        )
        if ruins:
            raise ConfigBradescoErro(
                f"URL fora de {ambiente} (https e host do ambiente; produção recusada): "
                + ", ".join(ruins)
            )
        mtls = [n for n in _PARES_MTLS if n in self._valores]
        if mtls and len(mtls) != len(_PARES_MTLS):
            faltam = [n for n in _PARES_MTLS if n not in self._valores]
            raise ConfigBradescoErro("mTLS incompleto, faltam: " + ", ".join(faltam))

    @property
    def ambiente(self) -> str:
        return self._valores["BRADESCO_AMBIENTE"]

    def faltantes(self, endpoint: str) -> list[str]:
        if endpoint not in OBRIGATORIAS_POR_ENDPOINT:
            raise ConfigBradescoErro(f"endpoint desconhecido ou fora de escopo: {endpoint}")
        return [n for n in OBRIGATORIAS_POR_ENDPOINT[endpoint] if n not in self._valores]

    def exigir(self, endpoint: str) -> None:
        """Valida antes de chamar: falha listando só os NOMES faltantes."""
        faltam = self.faltantes(endpoint)
        if faltam:
            raise ConfigBradescoErro(f"{endpoint}: faltam variáveis: " + ", ".join(faltam))

    def valor(self, nome: str) -> str:
        if nome not in self._valores:
            raise ConfigBradescoErro(f"variável ausente: {nome}")
        return self._valores[nome]

    def __repr__(self) -> str:
        nomes = ", ".join(sorted(self._valores))
        return f"BradescoConfig(ambiente={self.ambiente!r}, definidas=[{nomes}])"

    __str__ = __repr__


def carregar(
    arquivo: Path | None = None, ambiente: Mapping[str, str] | None = None
) -> BradescoConfig:
    """Arquivo (arg > BRADESCO_ENV_FILE > `.env.bradesco` da raiz, se existir) + ambiente.

    Variáveis do ambiente têm precedência sobre o arquivo.
    """
    env = os.environ if ambiente is None else ambiente
    if arquivo is None:
        arquivo = Path(env["BRADESCO_ENV_FILE"]) if env.get("BRADESCO_ENV_FILE") else ARQUIVO_PADRAO
        if not arquivo.is_file():
            arquivo = None
    elif not arquivo.is_file():
        raise ConfigBradescoErro("arquivo de configuração Bradesco não encontrado")
    try:
        valores = _ler_arquivo(arquivo) if arquivo else {}
    except (OSError, UnicodeDecodeError):
        # sem caminho, conteúdo nem causa na mensagem
        raise ConfigBradescoErro(
            "não foi possível ler o arquivo de configuração Bradesco"
        ) from None
    valores.update({k: v for k, v in env.items() if k.startswith(PREFIXO) and v})
    valores.pop("BRADESCO_ENV_FILE", None)
    return BradescoConfig(valores)
