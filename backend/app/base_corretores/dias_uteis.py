"""Dias úteis (Brasil + ES) e cálculo da próxima visita."""

from datetime import date, timedelta

_NACIONAIS_FIXOS = {
    (1, 1),
    (4, 21),
    (5, 1),
    (9, 7),
    (10, 12),
    (11, 2),
    (11, 15),
    (11, 20),
    (12, 25),
}
# Enzo (issue #47): ES só tem 23/05; municipais só de Vitória; ponto facultativo é dia útil.
FERIADOS_ES = {(5, 23)}
FERIADOS_VITORIA = {(9, 8)}  # aniversário de Vitória


def _pascoa(ano: int) -> date:
    # algoritmo anônimo gregoriano
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 19 * ell) // 433
    mes = (h + ell - 7 * m + 90) // 25
    return date(ano, mes, (h + ell - 7 * m + 114) % 31 + 1)


def feriados_nacionais(ano: int) -> set[date]:
    p = _pascoa(ano)
    # Carnaval seg/ter, Sexta Santa e Corpus Christi
    moveis = {p - timedelta(n) for n in (48, 47, 2)} | {p + timedelta(60)}
    return {date(ano, m, d) for m, d in _NACIONAIS_FIXOS} | moveis


def feriados(ano: int) -> set[date]:
    # N. Sra. da Penha (Vitória): Páscoa + 8
    locais = {date(ano, m, d) for m, d in FERIADOS_ES | FERIADOS_VITORIA}
    return feriados_nacionais(ano) | locais | {_pascoa(ano) + timedelta(8)}


def proxima_visita(ultima: date | None, dias: int | None) -> date | None:
    """`dias` dias úteis depois de `ultima`."""
    if ultima is None or not dias or dias <= 0:
        return None
    atual, faltam = ultima, dias
    while faltam:
        atual += timedelta(1)
        if atual.weekday() < 5 and atual not in feriados(atual.year):
            faltam -= 1
    return atual
