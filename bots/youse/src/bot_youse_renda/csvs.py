"""Leitura e validação dos CSVs de vendas e de cancelamentos do portal da Youse.

As mensagens de erro levam só o motivo, a linha e a coluna: nunca o conteúdo (número de apólice,
valores), para poderem ir para log e para issue sem vazar dado.
"""

import csv
import io
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

CABECALHO_VENDAS: tuple[str, ...] = (
    "Produto",
    "Número da apólice",
    "Tipo",
    "Duração do contrato",
    "Opção de parcelamento",
    "Data de início da vigência",
    "Data do fim da vigência",
    "Valor da parcela",
    "Valor total",
    "Custos de impostos",
    "Prêmio líquido",
    "MESP",
)
CABECALHO_CANCELAMENTOS: tuple[str, ...] = (
    "Número da apólice",
    "Motivo do cancelamento",
    "Data do cancelamento",
    "Data da emissão",
    "Meses da emissão",
    "Valor total",
    "Custos de impostos",
    "Prêmio líquido",
)

_NUMERO = re.compile(r"-?\d{1,3}(\.\d{3})*(,\d+)?|-?\d+(,\d+)?")


class ErroCsv(ValueError):
    def __init__(self, motivo: str, detalhe: str = "") -> None:
        self.motivo = motivo
        super().__init__(f"{motivo}{': ' + detalhe if detalhe else ''}")


def ler_valor(texto: str) -> Decimal:
    """`R$ -1.234,56` → Decimal('-1234.56'). Aceita sem `R$`, com espaço comum ou não separável."""
    limpo = texto.replace("R$", "").replace("\xa0", " ").strip().replace(" ", "")
    if not _NUMERO.fullmatch(limpo):
        raise ValueError("valor fora do formato brasileiro")
    try:
        return Decimal(limpo.replace(".", "").replace(",", "."))
    except InvalidOperation as erro:  # pragma: no cover - o regex já garante o formato
        raise ValueError("valor fora do formato brasileiro") from erro


def ler_data(texto: str) -> date:
    return datetime.strptime(texto.strip(), "%d/%m/%Y").date()


@dataclass(frozen=True, repr=False)
class Venda:
    produto: str
    apolice: str
    tipo: str
    duracao_meses: int
    parcelamento: str
    inicio_vigencia: date
    fim_vigencia: date
    valor_parcela: Decimal
    valor_total: Decimal
    impostos: Decimal
    premio_liquido: Decimal
    mesp: Decimal


@dataclass(frozen=True, repr=False)
class Cancelamento:
    apolice: str
    motivo: str
    data_cancelamento: date
    data_emissao: date
    meses_emissao: int
    valor_total: Decimal
    impostos: Decimal
    premio_liquido: Decimal


def _sem_erro_do_csv(leitor: Iterator[list[str]]) -> Iterator[list[str]]:
    try:
        yield from leitor
    except csv.Error as erro:
        raise ErroCsv("formato") from erro


def _linhas(dados: bytes, cabecalho: tuple[str, ...]) -> Iterator[tuple[int, dict[str, str]]]:
    try:
        texto = dados.decode("utf-8-sig")
    except UnicodeDecodeError as erro:
        raise ErroCsv("codificacao") from erro
    leitor = _sem_erro_do_csv(csv.reader(io.StringIO(texto)))
    topo = next(leitor, None)
    if topo is None or tuple(c.strip() for c in topo) != cabecalho:
        raise ErroCsv("cabecalho", "colunas diferentes das esperadas")
    for numero, linha in enumerate(leitor, start=2):
        if not any(c.strip() for c in linha):
            continue
        if len(linha) != len(cabecalho):
            raise ErroCsv("linha_incompleta", f"linha {numero}")
        yield numero, dict(zip(cabecalho, linha, strict=True))


def _campo[T](linha: dict[str, str], numero: int, coluna: str, conv: Callable[[str], T]) -> T:
    try:
        return conv(linha[coluna])
    except (ValueError, KeyError) as erro:
        motivo = "data_invalida" if conv is ler_data else "valor_invalido"
        raise ErroCsv(motivo, f"linha {numero}, coluna {coluna}") from erro


def _unicas[T](itens: list[T], chave: Callable[[T], str]) -> list[T]:
    vistos: set[str] = set()
    for i, item in enumerate(itens, start=2):
        k = chave(item)
        if k in vistos:
            raise ErroCsv("apolice_repetida", f"linha {i}")
        vistos.add(k)
    return itens


def ler_vendas(dados: bytes) -> list[Venda]:
    vendas = []
    for n, lin in _linhas(dados, CABECALHO_VENDAS):
        vendas.append(
            Venda(
                produto=lin["Produto"].strip(),
                apolice=lin["Número da apólice"].strip(),
                tipo=lin["Tipo"].strip(),
                duracao_meses=_campo(lin, n, "Duração do contrato", int),
                parcelamento=lin["Opção de parcelamento"].strip(),
                inicio_vigencia=_campo(lin, n, "Data de início da vigência", ler_data),
                fim_vigencia=_campo(lin, n, "Data do fim da vigência", ler_data),
                valor_parcela=_campo(lin, n, "Valor da parcela", ler_valor),
                valor_total=_campo(lin, n, "Valor total", ler_valor),
                impostos=_campo(lin, n, "Custos de impostos", ler_valor),
                premio_liquido=_campo(lin, n, "Prêmio líquido", ler_valor),
                mesp=_campo(lin, n, "MESP", ler_valor),
            )
        )
    return _unicas(vendas, lambda v: v.apolice)


def ler_cancelamentos(dados: bytes) -> list[Cancelamento]:
    canc = []
    for n, lin in _linhas(dados, CABECALHO_CANCELAMENTOS):
        canc.append(
            Cancelamento(
                apolice=lin["Número da apólice"].strip(),
                motivo=lin["Motivo do cancelamento"].strip(),
                data_cancelamento=_campo(lin, n, "Data do cancelamento", ler_data),
                data_emissao=_campo(lin, n, "Data da emissão", ler_data),
                meses_emissao=_campo(lin, n, "Meses da emissão", int),
                valor_total=_campo(lin, n, "Valor total", ler_valor),
                impostos=_campo(lin, n, "Custos de impostos", ler_valor),
                premio_liquido=_campo(lin, n, "Prêmio líquido", ler_valor),
            )
        )
    return _unicas(canc, lambda c: c.apolice)
