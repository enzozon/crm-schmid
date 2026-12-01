"""Normalização de documento (CPF/CNPJ) e nome de corretoras da planilha."""

import math
import re
import unicodedata
from typing import Literal, NamedTuple


class Documento(NamedTuple):
    tipo: Literal["pj", "pf"] | None
    digitos: str | None
    motivo: str | None  # sem_documento | invalido | ambiguo


def _cpf_valido(p: str) -> bool:
    if len(p) != 11 or len(set(p)) == 1:
        return False
    for k in (9, 10):
        soma = sum(int(p[i]) * (k + 1 - i) for i in range(k))
        if soma * 10 % 11 % 10 != int(p[k]):
            return False
    return True


def _cnpj_valido(p: str) -> bool:
    if len(p) != 14 or len(set(p)) == 1:
        return False
    pesos = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    for k in (12, 13):
        soma = sum(int(p[i]) * pesos[i + 13 - k] for i in range(k))
        dv = 0 if soma % 11 < 2 else 11 - soma % 11
        if dv != int(p[k]):
            return False
    return True


def normalizar_documento(valor: object) -> Documento:
    if valor is None or (isinstance(valor, float) and math.isnan(valor)):
        return Documento(None, None, "sem_documento")
    if isinstance(valor, bool) or (isinstance(valor, float) and math.isinf(valor)):
        return Documento(None, None, "invalido")
    if isinstance(valor, float):  # Excel guarda como número e perde zeros à esquerda
        valor = int(valor)
    digitos = re.sub(r"\D", "", str(valor))
    if not digitos:
        return Documento(None, None, "sem_documento")
    cpf = len(digitos) <= 11 and _cpf_valido(digitos.zfill(11))
    cnpj = len(digitos) <= 14 and _cnpj_valido(digitos.zfill(14))
    if cpf and cnpj:
        return Documento(None, None, "ambiguo")
    if cpf:
        return Documento("pf", digitos.zfill(11), None)
    if cnpj:
        return Documento("pj", digitos.zfill(14), None)
    return Documento(None, None, "invalido")


_ABREVIACOES = {
    "CORR": "CORRETORA",
    "COR": "CORRETORA",
    "SEGS": "SEGUROS",
    "SEG": "SEGUROS",
    "ADM": "ADMINISTRADORA",
    "ADMR": "ADMINISTRADORA",
    "ADMC": "ADMINISTRADORA",
    "CONS": "CONSULTORIA",
    "&": "E",
}
_LTDA = {"LTD", "LT", "L"}


def normalizar_nome(nome: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    tokens = re.sub(r"[^A-Z0-9&]+", " ", sem_acento.upper()).replace("&", " & ").split()
    tokens = [_ABREVIACOES.get(t, t) for t in tokens]
    if tokens and tokens[-1] in _LTDA:
        tokens[-1] = "LTDA"
    return " ".join(tokens)


def separar_grupo(nome: str) -> tuple[str, str | None]:
    nome = nome.strip()
    m = re.search(r"\(\s*GRUPO\s+([^)]*?)\s*\)$", nome, re.IGNORECASE)
    if not m:
        return nome, None
    return nome[: m.start()].rstrip(), m.group(1)
