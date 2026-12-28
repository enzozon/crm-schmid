"""Classificação de ramo e cálculo de prêmio líquido da Ezze (spec 060, regra Ezze 28/12)."""

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

ClassificacaoRamo = Literal["com_iof", "sem_iof", "transporte", "a_parte"]

FATOR_IOF = Decimal("1.0738")

_TRANSPORTE_PALAVRAS = frozenset(
    {
        "transporte",
        "transportes",
        "transportador",
        "transportadora",
        "trans",
        "transp",
        "carga",
        "cargas",
        "rctr",
        "rcta",
        "rctf",
        "rctrc",
        "rcdc",
        "rcfdc",
        "rctac",
        "rctfc",
        "rcac",
        "rctrvi",
        "rctvi",
        "rcv",
    }
)
_TRANSPORTE_SIGLAS = frozenset(
    {"rctrc", "rcdc", "rcfdc", "rctac", "rctfc", "rcac", "rctrvi", "rctvi", "rcv"}
)
_TRANSPORTE_PARES = frozenset(
    {
        ("rc", "dc"),
        ("rcf", "dc"),
        ("rctr", "c"),
        ("rcta", "c"),
        ("rctf", "c"),
        ("rca", "c"),
        ("rctr", "vi"),
    }
)
_A_PARTE_PALAVRAS = frozenset(
    {
        "pessoas",
        "pessoa",
        "vida",
        "vidas",
        "acidentes",
        "acidente",
        "prestamista",
        "habitacional",
        "habitacionais",
    }
)
_SEM_IOF_PALAVRAS = frozenset({"rural", "rurais", "garantia", "garantias"})

_PALAVRA_RE = re.compile(r"[a-z0-9]+")
_GRUPO_RE = re.compile(r"[^\s/,;:()]+")
_PONTO_SIGLA_RE = re.compile(r"(?<=\b[a-z])\.(?=[a-z]\b)")


def _normalizar(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


def classificar_ramo(ramo: str) -> ClassificacaoRamo:
    """Classifica o nome do ramo por palavra/sigla, sem depender de acento ou caixa."""
    plano = _normalizar(ramo)
    compacto = _PONTO_SIGLA_RE.sub("", plano)
    palavras = _PALAVRA_RE.findall(compacto)
    conjunto = set(palavras)
    siglas = {re.sub(r"[.\-]", "", grupo) for grupo in _GRUPO_RE.findall(compacto)}
    pares = set(zip(palavras, palavras[1:], strict=False))
    if conjunto & _TRANSPORTE_PALAVRAS or siglas & _TRANSPORTE_SIGLAS or pares & _TRANSPORTE_PARES:
        return "transporte"
    if conjunto & _A_PARTE_PALAVRAS:
        return "a_parte"
    if conjunto & _SEM_IOF_PALAVRAS:
        return "sem_iof"
    return "com_iof"


def liquido_endosso(valor_centavos: int, classificacao: ClassificacaoRamo) -> int:
    """Prêmio líquido em centavos de um endosso; meio para longe do zero também no negativo."""
    if classificacao in ("transporte", "a_parte"):
        return 0
    if classificacao == "sem_iof":
        return valor_centavos
    return int((Decimal(valor_centavos) / FATOR_IOF).to_integral_value(rounding=ROUND_HALF_UP))
