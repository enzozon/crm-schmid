"""Valores financeiros em centavos e períodos civis de São Paulo."""

import calendar
import re
import unicodedata
from collections.abc import Iterable
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation

from fastapi import HTTPException

from app.producao.importadores.normalizacao import numero


def chave(valor: str) -> str:
    letras = "".join(
        c for c in unicodedata.normalize("NFKD", valor) if not unicodedata.combining(c)
    )
    return " ".join(letras.lower().split())


def centavos(valor: str) -> int:
    try:
        bruto = valor.strip()
        if "," in bruto and not bruto.endswith("%"):
            d = numero(bruto, 0, 0)
        elif re.fullmatch(r"[+-]?\d+(?:\.\d+)?", bruto):
            d = Decimal(bruto)
        else:
            raise ValueError
        if d is None or d.copy_abs() > Decimal("9999999999999"):
            raise ValueError
        return arredondar(d * 100)
    except (InvalidOperation, ValueError):
        raise HTTPException(422, "Valor monetário inválido") from None


def arredondar(d: Decimal) -> int:
    return int(d.to_integral_value(rounding=ROUND_HALF_UP))


def comissao(total: int) -> int:
    return max(0, arredondar(Decimal(total) * Decimal("0.0015")))


def janela_venda(hoje: date) -> date:
    return min(hoje.replace(day=1), hoje - timedelta(days=1))


def alvo_recorrente(base: int, periodos: Iterable[int]) -> int:
    alvo = base
    for contagem in periodos:
        alvo = base if contagem >= alvo else base + 1
    return alvo


def movimentos(cortes: list[tuple[date, dict[str, int]]]) -> list[tuple[date, str, int, bool]]:
    anterior: dict[str, int] = {}
    saida = []
    for i, (dia, atual) in enumerate(sorted(cortes, key=lambda corte: corte[0])):
        for produto in sorted(atual.keys() | anterior.keys()):
            saida.append(
                (
                    dia,
                    produto,
                    atual.get(produto, 0) - anterior.get(produto, 0),
                    i == 0 and dia.day > 1,
                )
            )
        anterior = atual
    return saida


def marco(dia: date) -> tuple[int, int, int]:
    bloco = min(3, (dia.day - 1) // 7)
    fim = [7, 14, 21, calendar.monthrange(dia.year, dia.month)[1]][bloco]
    return bloco * 7 + 1, fim, bloco + 1


def desempenho(realizado: int, alvo: int) -> tuple[Decimal | None, str]:
    if not alvo:
        return None, "Sem meta"
    pct = (Decimal(realizado) * 100 / alvo).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    cor = (
        "verde" if pct >= 100 else "amarelo" if pct >= 90 else "laranja" if pct > 80 else "vermelho"
    )
    return pct, cor
