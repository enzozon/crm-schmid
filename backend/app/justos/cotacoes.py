"""Cotações da Justos por corretora e mês (#564): só a contagem, nenhum dado de cliente.

Um GET por corretora, em série, na aba já logada do Chrome dos robôs. As linhas da resposta ficam
na página: ao Python só chegam o total e a divisão entre mensal e anual.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from playwright.sync_api import Page

PAUSA_MS = 1_000
TETO = 250  # pedidos por rodada

# shortcut: nomes da divisão (`meta.monthly` e `meta.annual`) não provados no portal; ausentes,
# ela fica vazia e o total vale. Conferir na primeira leitura real.
_LER_TOTAL = """async (consulta) => {
    const token = localStorage.getItem('token');
    if (!token) return {status: 401};
    const num = v => v === undefined || v === null ? null : typeof v === 'number' ? v : 'ilegivel';
    const resposta = await fetch(
        'https://api.justos.com.br/consulting/cotacoes?' + new URLSearchParams(consulta),
        {headers: {Authorization: `Bearer ${token}`}, redirect: 'error',
         signal: AbortSignal.timeout(30000)});
    if (!resposta.ok) return {status: resposta.status};
    const meta = (await resposta.json())?.meta;
    return {status: resposta.status, total: num(meta?.total),
        mensais: num(meta?.monthly), anuais: num(meta?.annual)};
}"""


@dataclass(frozen=True)
class Leitura:
    """Uma corretora no mês. Sem total há sempre o código da falha: nunca vira zero."""

    slug: str = field(repr=False)
    total: int | None = None
    mensais: int | None = None  # a divisão só vale se somar o total
    anuais: int | None = None
    falha: str | None = None


def _contagem(valor: Any) -> int | None:
    """Inteiro que cabe na coluna do banco; o resto é ilegível."""
    return valor if type(valor) is int and 0 <= valor < 2**31 else None


def _consultar(pagina: Page, slug: str, mes: date, hoje: date) -> Leitura:
    fim = (mes + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    bruto = pagina.evaluate(
        _LER_TOTAL,
        {
            "partner": slug,
            "created_from": str(mes),
            "created_to": str(min(fim, hoje)),
            "per_page": "1",
            "with_total": "true",
        },
    )
    total = _contagem(bruto["total"])
    mensais, anuais = _contagem(bruto["mensais"]), _contagem(bruto["anuais"])
    if mensais is None or anuais is None or mensais + anuais != total:
        mensais = anuais = None
    return Leitura(slug, total, mensais, anuais)


def ler_cotacoes(
    pagina: Page, slugs: Iterable[str], mes: date, hoje: date, teto: int = TETO
) -> list[Leitura]:
    """Uma leitura por corretora, na ordem recebida; `mes` é o dia 1."""
    leituras: list[Leitura] = []
    for n, slug in enumerate(dict.fromkeys(slugs)):
        if n >= teto:
            leituras.append(Leitura(slug, falha="teto_da_rodada"))
            continue
        if n:
            pagina.wait_for_timeout(PAUSA_MS)
        leituras.append(_consultar(pagina, slug, mes, hoje))
    return leituras
