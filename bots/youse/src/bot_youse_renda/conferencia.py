"""Conferência de um mês: cards × CSVs (design, seção 7.2).

O valor publicado é sempre o do card; os CSVs servem para conferir. Uma regra devolve o nome da
falha (sem dado) ou `None`.

`REGRAS_CALIBRADAS` saiu de seis meses do portal real (jul. a dez. de 2026). O card às vezes deixa
de contar algumas linhas do CSV; o mês só confere se tirar linhas inteiras explica a diferença
exata, em quantidade e em valor. Apólices Ativas e Cotações Realizadas não têm conferência por CSV.
"""

from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from itertools import combinations
from math import comb
from typing import Literal

from bot_youse_renda.contrato_crm import CARDS, CARDS_DINHEIRO
from bot_youse_renda.csvs import Cancelamento, Venda

Cards = dict[str, Decimal | int]
Regra = Callable[[Cards, list[Venda], list[Cancelamento]], str | None]

CENTAVO = Decimal("0.01")
# Acima disso, achar por acaso uma combinação com o valor certo deixa de ser improvável: reprova.
MAX_COMBINACOES = 10_000


def _novas(vendas: list[Venda]) -> list[Venda]:
    return [v for v in vendas if v.tipo == "Venda nova"]


def _explicado[T: (Venda, Cancelamento)](
    linhas: Sequence[T],
    removiveis: Sequence[T],
    qtd: Decimal | int,
    valores: dict[str, Decimal | int],
) -> bool:
    """O card é igual ao CSV menos algumas linhas removíveis? `valores`: campo do CSV → card."""
    fora = len(linhas) - int(qtd)
    if not 0 <= fora <= len(removiveis) or comb(len(removiveis), fora) > MAX_COMBINACOES:
        return False
    sobra = {campo: _soma(linhas, campo) - valor for campo, valor in valores.items()}
    return any(
        all(_soma(tiradas, campo) == valor for campo, valor in sobra.items())
        for tiradas in combinations(removiveis, fora)
    )


def _vendas(cards: Cards, vendas: list[Venda], canc: list[Cancelamento]) -> str | None:
    """Só venda cancelada no mesmo período pode ficar fora do card."""
    canceladas = {c.apolice for c in canc}
    novas = _novas(vendas)
    ok = _explicado(
        novas,
        [v for v in novas if v.apolice in canceladas],
        cards["vendas_realizadas"],
        {
            "valor_parcela": cards["vendas_novas"],
            "valor_total": cards["premio_emitido"],
            "premio_liquido": cards["premio_liquido"],
        },
    )
    return None if ok else "vendas_x_csv"


def _cancelamentos(cards: Cards, vendas: list[Venda], canc: list[Cancelamento]) -> str | None:
    """O critério do portal para deixar um cancelamento fora do card não é conhecido."""
    valores = {"valor_total": cards["cancelamento_valor"]}
    ok = _explicado(canc, canc, cards["cancelamentos_qtd"], valores)
    return None if ok else "cancelamentos_x_csv"


def _renovacoes(cards: Cards, vendas: list[Venda], canc: list[Cancelamento]) -> str | None:
    ok = cards["renovacoes"] == sum(v.tipo == "Renovação" for v in vendas)
    return None if ok else "renovacoes_x_csv"


REGRAS_CALIBRADAS: tuple[Regra, ...] = (_vendas, _cancelamentos, _renovacoes)


def linhas_fora_do_card(cards: Cards, vendas: list[Venda], canc: list[Cancelamento]) -> list[str]:
    """Avisos de um mês que confere: quantas linhas do CSV o card não contou. Só contagens."""
    fora = {
        "vendas": len(_novas(vendas)) - int(cards["vendas_realizadas"]),
        "cancelamentos": len(canc) - int(cards["cancelamentos_qtd"]),
    }
    return [f"linhas_fora_do_card:{nome}:{n}" for nome, n in fora.items() if n]


def _estrutura(vendas: list[Venda], canc: list[Cancelamento], inicio: date, fim: date) -> list[str]:
    falhas = []
    if any(not inicio <= v.inicio_vigencia <= fim for v in vendas):
        falhas.append("data_fora_periodo:vendas")
    if any(not inicio <= c.data_cancelamento <= fim for c in canc):
        falhas.append("data_fora_periodo:cancelamentos")
    if any(abs(v.valor_total - v.premio_liquido - v.impostos) > CENTAVO for v in vendas):
        falhas.append("total_diferente_liquido_mais_impostos:vendas")
    if any(abs(c.valor_total - c.premio_liquido - c.impostos) > CENTAVO for c in canc):
        falhas.append("total_diferente_liquido_mais_impostos:cancelamentos")
    return falhas


def _sanidade(cards: Cards) -> list[str]:
    falhas = [f"card_ausente:{n}" for n in CARDS if n not in cards]
    if falhas:
        return falhas
    for nome in CARDS:
        valor = cards[nome]
        if nome not in CARDS_DINHEIRO and int(valor) < 0:
            falhas.append(f"quantidade_negativa:{nome}")
    emitido, liquido = Decimal(cards["premio_emitido"]), Decimal(cards["premio_liquido"])
    if emitido >= 0 and liquido > emitido:
        falhas.append("liquido_maior_que_emitido")
    return falhas


def conferir(
    cards: Cards,
    vendas: list[Venda],
    canc: list[Cancelamento],
    inicio: date,
    fim: date,
    regras: Sequence[Regra] = REGRAS_CALIBRADAS,
) -> tuple[Literal["ok", "nao_confere"], list[str]]:
    sanidade = _sanidade(cards)
    falhas = _estrutura(vendas, canc, inicio, fim) + sanidade
    if any(f.startswith("card_ausente") for f in sanidade):
        return "nao_confere", falhas
    for regra in regras:
        if (falha := regra(cards, vendas, canc)) is not None:
            falhas.append(falha)
    return ("ok" if not falhas else "nao_confere"), falhas


def _soma(itens: Sequence[Venda] | Sequence[Cancelamento], campo: str) -> Decimal:
    return sum((Decimal(getattr(i, campo)) for i in itens), Decimal("0"))


def agregados(
    vendas: list[Venda], canc: list[Cancelamento], inicio: date, fim: date
) -> dict[str, Decimal | int]:
    """Somas e contagens candidatas a explicar cada card (comando `calibrar`). Só números."""
    canceladas = {c.apolice for c in canc}
    grupos: dict[str, Sequence[Venda] | Sequence[Cancelamento]] = {
        "vendas": vendas,
        "vendas.venda_nova": _novas(vendas),
        "vendas.renovacao": [v for v in vendas if v.tipo == "Renovação"],
        "vendas.menos_cancelados_no_periodo": [v for v in vendas if v.apolice not in canceladas],
        "vendas.venda_nova.menos_cancelados_no_periodo": [
            v for v in vendas if v.tipo == "Venda nova" and v.apolice not in canceladas
        ],
        "cancelamentos": canc,
        "cancelamentos.emitidos_no_periodo": [c for c in canc if inicio <= c.data_emissao <= fim],
    }
    saida: dict[str, Decimal | int] = {}
    for nome, itens in grupos.items():
        saida[f"{nome}.linhas"] = len(itens)
        for campo in ("valor_total", "premio_liquido", "impostos"):
            saida[f"{nome}.{campo}"] = _soma(itens, campo)
    for nome in ("vendas", "vendas.venda_nova"):
        itens = grupos[nome]
        saida[f"{nome}.valor_parcela"] = _soma(itens, "valor_parcela")
        saida[f"{nome}.mesp"] = _soma(itens, "mesp")
    return saida
