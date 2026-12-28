"""Mostra na tela os números do último pacote, para comparar com o site.

É o único comando que escreve produção no terminal. Não abre o navegador nem mostra nomes.
"""

from decimal import Decimal
from pathlib import Path

from bot_ezze_producao.contrato_crm import LoteEzze
from bot_ezze_producao.pacote import ErroPacote, ler_pacote


def reais(valor: Decimal) -> str:
    """`1234.5` vira `1.234,50`."""
    return f"{valor:,.2f}".translate(str.maketrans(",.", ".,"))


def ultimo_lote(pasta: Path) -> tuple[str, LoteEzze]:
    """O pacote mais novo, conferido como o CRM confere; o nome dele tem a data e a hora."""
    pacotes = sorted((pasta / "pacotes").glob("ezze-*.zip"))
    if not pacotes:
        raise ErroPacote("nenhum_pacote")
    return pacotes[-1].name, ler_pacote(pacotes[-1].read_bytes()).lote


def _linha(nome: str, valor: Decimal, quantidade: int) -> str:
    return f"{nome:<12}{reais(valor):>16}{quantidade:>10}"


def tabela(nome: str, lote: LoteEzze, mes: str | None = None) -> str:
    """Os meses do lote ou, com `mes` (AAAA-MM), os dias dele que têm emissão."""
    if mes is None:
        partes = [(f"{m.competencia:%m/%Y}", m.valor, m.quantidade) for m in lote.meses]
    else:
        achados = [m for m in lote.meses if f"{m.competencia:%Y-%m}" == mes]
        if not achados:
            raise ErroPacote("mes_fora_do_pacote")
        partes = [(f"{d.data:%d/%m/%Y}", d.valor, d.quantidade) for d in achados[0].dias]
    total = _linha(
        "TOTAL", sum((v for _, v, _ in partes), Decimal(0)), sum(q for _, _, q in partes)
    )
    return "\n".join(
        [
            f"Pacote {nome}",
            "Só apólices Emitidas, pela Data Emissão. Produção real: não cole em conversas.",
            "",
            f"{'Dia' if mes else 'Mês':<12}{'Valor (R$)':>16}{'Apólices':>10}",
            *(_linha(*parte) for parte in partes),
            total,
        ]
    )
