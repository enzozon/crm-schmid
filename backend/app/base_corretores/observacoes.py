"""Quebra do texto de observações da planilha em interações datadas."""

import re
from datetime import date
from typing import NamedTuple

MAX_TEXTO = 2000
_SEPARADOR = re.compile(r"\s+/\s+(?=\d{1,2}/\d{1,2})")
_DATA_INICIAL = re.compile(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?!\d)")


class TrechoInteracao(NamedTuple):
    em: date
    texto: str
    ano_inferido: bool


def _data(ano: int, mes: int, dia: int) -> date | None:
    try:
        return date(ano, mes, dia)
    except ValueError:
        return None


def quebrar_observacoes(
    texto: str | None, ultima_visita: date | None, data_carga: date
) -> list[TrechoInteracao]:
    if not texto or not texto.strip():
        return []
    base = (ultima_visita or data_carga).year
    anterior: tuple[int, int] | None = None
    decrescente = False
    recuo = 0  # anos a menos quando o texto vem do mais novo para o mais antigo
    saida: list[TrechoInteracao] = []
    for seg in _SEPARADOR.split(texto.strip()):
        em, inferido = data_carga, False
        m = _DATA_INICIAL.match(seg)
        if m:
            dia, mes, ano = int(m[1]), int(m[2]), m[3]
            if ano:
                d = _data(int(ano) + (2000 if len(ano) == 2 else 0), mes, dia)
            else:
                if anterior is not None:
                    if (mes, dia) < anterior:
                        decrescente = True
                    elif (mes, dia) > anterior and decrescente:
                        recuo += 1
                anterior = (mes, dia)
                d = _data(base - recuo, mes, dia)
                if d and d > data_carga:
                    d = _data(base - recuo - 1, mes, dia)
            if d:
                em, inferido = d, not ano
        saida += [
            TrechoInteracao(em, seg[i : i + MAX_TEXTO], inferido)
            for i in range(0, len(seg), MAX_TEXTO)
        ]
    return saida
