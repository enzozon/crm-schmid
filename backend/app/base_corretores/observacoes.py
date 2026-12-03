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
    """Observações são escritas em ordem cronológica: os anos faltantes são
    inferidos do último trecho para o primeiro, tendo ultima_visita (ou
    data_carga) como teto."""
    if not texto or not texto.strip():
        return []
    segs = _SEPARADOR.split(texto.strip())
    datas: list[tuple[date, bool] | None] = [None] * len(segs)
    ref = ultima_visita or data_carga  # data do trecho seguinte (ou teto)
    for i in range(len(segs) - 1, -1, -1):
        m = _DATA_INICIAL.match(segs[i])
        if not m:
            continue
        dia, mes, ano = int(m[1]), int(m[2]), m[3]
        if ano:
            d, inferido = _data(int(ano) + (2000 if len(ano) == 2 else 0), mes, dia), False
        else:
            y = ref.year if (mes, dia) <= (ref.month, ref.day) else ref.year - 1
            d, inferido = _data(y, mes, dia), True
        if d:
            datas[i] = (d, inferido)
            ref = d
    saida: list[TrechoInteracao] = []
    for seg, dt in zip(segs, datas, strict=True):
        em, inferido = dt or (data_carga, False)
        saida += [
            TrechoInteracao(em, seg[i : i + MAX_TEXTO], inferido)
            for i in range(0, len(seg), MAX_TEXTO)
        ]
    return saida
