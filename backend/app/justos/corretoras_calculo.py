"""Comparações do prêmio emitido da Justos (spec 054)."""

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta
from fractions import Fraction
from typing import Literal, NamedTuple
from uuid import UUID

INICIO = date(2026, 1, 1)
Situacao = Literal["indisponivel", "nova", "parou", "cresceu", "caiu"]
Regra = Literal["a", "b", "c", "d", "e", "f", "g"]
Producao = Mapping[UUID, tuple[str, int]]


class Apolices(NamedTuple):
    nome: str
    emitida: int
    cancelada: int


# Um mês por corretora; None junta o que não casa com cadastro.
ApolicesMes = Mapping[UUID | None, Apolices]


def participacao(premio: int, total: int) -> int | None:
    return (premio * 10_000 + total // 2) // total if total > 0 else None


def situacao(atual: int, anterior: int | None, *, base_gravada: bool) -> Situacao | None:
    if not base_gravada:
        return "indisponivel"
    if anterior is None or anterior == 0:
        return "nova" if atual > 0 else None
    if atual <= 0:
        return "parou"
    return "cresceu" if atual >= anterior else "caiu"


def variacao(atual: int, anterior: int | None) -> int | None:
    if anterior is None or anterior <= 0:
        return None
    # Uma casa decimal em percentual equivale a múltiplos de dez pontos-base.
    delta = atual - anterior
    pontos = ((abs(delta) * 1000 + anterior // 2) // anterior) * 10
    return -pontos if delta < 0 else pontos


def fechado(mes: date, abertura: date) -> bool:
    return mes < abertura


def meses_comparacao(escolhido: date, abertura: date) -> tuple[date | None, date | None]:
    """Última competência fechada até a selecionada e a imediatamente anterior."""
    atual = min(escolhido, abertura - timedelta(days=1)).replace(day=1)
    if atual < INICIO:
        return None, None
    base = (atual - timedelta(days=1)).replace(day=1)
    return atual, base if base >= INICIO else None


def somar_apolices(linhas: Iterable[Apolices]) -> Apolices:
    linhas = list(linhas)
    return Apolices("", sum(a.emitida for a in linhas), sum(a.cancelada for a in linhas))


def _reais(centavos: int) -> str:
    reais, resto = divmod(centavos, 100)
    milhares = f"{reais:,}".replace(",", ".")
    return f"R$ {milhares},{resto:02}"


def _percentual(pontos_base: int) -> str:
    inteiro, decimal = divmod((pontos_base + 5) // 10, 10)
    return f"{inteiro},{decimal}%"


def _conta(n: int, um: str, varias: str) -> str:
    return f"{n} {um if n == 1 else varias}"


def insights(
    atual: date | None,
    base: date | None,
    producao: Producao | None,
    anterior: Producao | None,
    total: int | None,
    sem_producao: int | None,
    faltantes_historico: Sequence[date],
    faltantes_consulta: Sequence[date],
    escolhido: date,
) -> list[tuple[Regra, str]]:
    frases: list[tuple[Regra, str]] = []
    if atual is not None and base is not None and producao is not None and anterior is not None:
        altas: list[tuple[int, str]] = []
        quedas: list[tuple[int, str]] = []
        pararam: list[int] = []
        for corretor in producao.keys() | anterior.keys():
            nome, valor = producao.get(corretor, ("", 0))
            nome_anterior, valor_anterior = anterior.get(corretor, ("", 0))
            delta = valor - valor_anterior
            if delta > 0:
                altas.append((delta, nome or nome_anterior))
            elif delta < 0:
                quedas.append((-delta, nome or nome_anterior))
            if valor_anterior > 0 and valor <= 0:
                pararam.append(valor_anterior)

        extremos = []
        for rotulo, valores in (("Maior alta", altas), ("maior queda", quedas)):
            if valores:
                valor, nome = min(valores, key=lambda item: (-item[0], item[1]))
                extremos.append(f"{rotulo}: {nome} ({_reais(valor)})")
        if extremos:
            frases.append(("a", f"{base:%m/%Y} a {atual:%m/%Y}: {'; '.join(extremos)}."))
        if total is not None and pararam:
            frases.append(
                (
                    "b",
                    f"{_conta(len(pararam), 'corretora parou', 'corretoras pararam')} em "
                    f"{atual:%m/%Y}; em {base:%m/%Y} "
                    f"{'somava' if len(pararam) == 1 else 'somavam'} "
                    f"{_reais(sum(pararam))}.",
                )
            )
    if atual is not None and producao is not None and total is not None:
        maiores = sorted((valor for _, valor in producao.values() if valor > 0), reverse=True)[:3]
        parte = participacao(sum(maiores), total) if len(maiores) == 3 else None
        if parte is not None:
            frases.append(
                ("c", f"As 3 maiores respondem por {_percentual(parte)} de {atual:%m/%Y}.")
            )
    if sem_producao is not None:
        ressalva = ""
        if faltantes_historico:
            meses = ", ".join(f"{mes:%m/%Y}" for mes in faltantes_historico)
            ressalva = f", nos meses com detalhe (faltam {meses})"
        frases.append(
            (
                "d",
                f"{_conta(sem_producao, 'corretora ativa', 'corretoras ativas')} "
                "sem produção desde janeiro de 2026 "
                f"até {escolhido:%m/%Y}{ressalva}.",
            )
        )
    if faltantes_consulta:
        meses = ", ".join(f"{mes:%m/%Y}" for mes in faltantes_consulta)
        frases.append(
            ("e", f"{_conta(len(faltantes_consulta), 'mês', 'meses')} sem detalhe: {meses}.")
        )
    return frases


def insights_cancelamento(
    atual: date | None, base: date | None, por_mes: Mapping[date, ApolicesMes]
) -> list[tuple[Regra, str]]:
    """Cancelamento acima da média e aumento no mês, só em meses fechados. A média é o percentual
    cancelado do total do mês, com o que está sem corretora."""
    if atual is None:
        return []
    frases: list[tuple[Regra, str]] = []
    mes = por_mes.get(atual, {})
    corretoras = {i: a for i, a in mes.items() if i is not None}
    total = somar_apolices(mes.values())
    media = participacao(total.cancelada, total.emitida)
    acima = [
        a
        for a in corretoras.values()
        if a.emitida > 0 and a.cancelada * total.emitida > total.cancelada * a.emitida
    ]
    if media is not None and total.cancelada > 0 and acima:
        maior = min(acima, key=lambda a: (-Fraction(a.cancelada, a.emitida), a.nome))
        parte = participacao(maior.cancelada, maior.emitida)
        assert parte is not None
        frases.append(
            (
                "f",
                f"Cancelamento acima da média de {atual:%m/%Y} ({_percentual(media)}) em "
                f"{_conta(len(acima), 'corretora', 'corretoras')}; "
                f"maior: {maior.nome} ({_percentual(parte)}).",
            )
        )
    if base is not None:
        antes = por_mes.get(base, {})
        aumentos = [
            (delta, a.nome)
            for i, a in corretoras.items()
            # mês anterior negativo (reativação) não aumenta o que foi cancelado neste
            if (delta := a.cancelada - max(0, antes[i].cancelada if i in antes else 0)) > 0
        ]
        if aumentos:
            delta, nome = min(aumentos, key=lambda item: (-item[0], item[1]))
            frases.append(
                (
                    "g",
                    f"{base:%m/%Y} a {atual:%m/%Y}: o cancelamento aumentou em "
                    f"{_conta(len(aumentos), 'corretora', 'corretoras')}; "
                    f"maior aumento: {nome} ({_reais(delta)}).",
                )
            )
    return frases
