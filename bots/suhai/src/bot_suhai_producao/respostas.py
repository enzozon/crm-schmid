"""Leitura da resposta que o portal devolve à tela: bytes entram, valores tipados saem.

A resposta é uma lista com uma linha por item do agrupamento (status ou corretora). Os
erros trazem só um código: as linhas podem ter nomes de pessoas.

`FimModo` diz como o período pedido cobre o último dia; fica aqui para quem só lê as
respostas não precisar do navegador.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

_CAMPOS_LINHA = ("id", "ds_Descricao", "nr_Total", "vl_Total", "nr_TotalGeral", "vl_TotalGeral")
_CAMPOS_DIA = (
    "nr_Dia",
    "nr_Mes",
    "nr_Ano",
    "nr_Quantidade",
    "vl_Valor",
    "nr_Total",
    "vl_Total",
)
_TEXTOS = ("id", "ds_Descricao")
_MAIOR_EXPOENTE = 15  # além disso não é produção, e converter para int travaria o processo
# cabe todo float de 64 bits (até 5e-324); muito abaixo, escrever por extenso esgota a memória
_MENOR_EXPOENTE = -400


class FimModo(StrEnum):
    HORA_24 = "hora_24"  # o próprio dia final, até 24:00
    DIA_SEGUINTE = "dia_seguinte"  # o dia seguinte ao final, às 00:00


FIM_MODO = FimModo.HORA_24  # calibrado: traz o último dia inteiro, sem dia a mais


class ErroResposta(ValueError):
    """A resposta não está no formato esperado; `motivo` é só um código."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


@dataclass(frozen=True)
class Dia:
    data: date
    quantidade: int
    valor: Decimal


@dataclass(frozen=True)
class Linha:
    codigo: str
    descricao: str
    quantidade: int
    valor: Decimal
    dias: tuple[Dia, ...]


@dataclass(frozen=True)
class Mapa:
    linhas: tuple[Linha, ...]
    quantidade: int  # total geral informado pelo portal, não somado aqui
    valor: Decimal
    dias: tuple[Dia, ...]  # total geral de cada dia, também informado pelo portal


def _carregar(dados: bytes) -> list[dict[str, Any]]:
    """JSON com números em `Decimal`, conferido até ser lista de linhas com lista de dias."""
    corpo: Any = None
    ilegivel = False
    try:
        corpo = json.loads(dados, parse_float=Decimal)
    except (ValueError, ArithmeticError, RecursionError):
        ilegivel = True
    if ilegivel:
        # fora do except: o erro original guarda a resposta inteira
        raise ErroResposta("json")
    if not isinstance(corpo, list):
        raise ErroResposta("estrutura")
    for linha in corpo:
        if not isinstance(linha, dict):
            raise ErroResposta("estrutura")
        dias = linha.get("dias", [])
        if not isinstance(dias, list) or not all(isinstance(dia, dict) for dia in dias):
            raise ErroResposta("estrutura")
    return corpo


def _campo(objeto: dict[str, Any], nome: str) -> Any:
    if nome not in objeto:
        raise ErroResposta(f"campo:{nome}")
    return objeto[nome]


def _decimal(objeto: dict[str, Any], nome: str) -> Decimal:
    bruto = _campo(objeto, nome)
    # float aqui só pode ser NaN ou Infinity; bool é subclasse de int
    if isinstance(bruto, int | Decimal) and not isinstance(bruto, bool):
        numero = Decimal(bruto)
        expoente = int(numero.as_tuple().exponent)  # o do último dígito, zero incluído
        if expoente >= _MENOR_EXPOENTE and numero.adjusted() <= _MAIOR_EXPOENTE:
            return numero
    raise ErroResposta(f"valor:{nome}")


def _inteiro(objeto: dict[str, Any], nome: str) -> int:
    numero = _decimal(objeto, nome)
    if numero != numero.to_integral_value():
        raise ErroResposta(f"valor:{nome}")
    return int(numero)


def _gravavel(texto: str) -> bool:
    """O JSON aceita um substituto solto, que não vira UTF-8 no pacote nem no hash."""
    try:
        texto.encode()
    except UnicodeEncodeError:
        return False  # o erro dele guarda o texto: o ErroResposta sai de quem chamou
    return True


def _codigo(linha: dict[str, Any]) -> str:
    bruto = linha.get("id")
    if bruto is None:
        raise ErroResposta("campo:id")
    if isinstance(bruto, bool) or not isinstance(bruto, int | str) or bruto == "":
        raise ErroResposta("valor:id")
    codigo = str(bruto)
    if not _gravavel(codigo):
        raise ErroResposta("valor:id")
    return codigo


def _descricao(linha: dict[str, Any]) -> str:
    bruto = _campo(linha, "ds_Descricao")
    if not isinstance(bruto, str) or not _gravavel(bruto):
        raise ErroResposta("valor:ds_Descricao")
    return bruto


def _data(dia: dict[str, Any]) -> date:
    numero, mes, ano = (_inteiro(dia, nome) for nome in ("nr_Dia", "nr_Mes", "nr_Ano"))
    try:
        return date(ano, mes, numero)
    except (ValueError, OverflowError):
        pass
    raise ErroResposta("valor:nr_Dia")


def _dias(linha: dict[str, Any], quantidade: str, valor: str) -> tuple[Dia, ...]:
    """Os dias de uma linha, lendo a quantidade e o valor dos campos pedidos."""
    dias = tuple(
        Dia(_data(dia), _inteiro(dia, quantidade), _decimal(dia, valor))
        for dia in _campo(linha, "dias")
    )
    if len({dia.data for dia in dias}) != len(dias):
        raise ErroResposta("dia_repetido")
    return dias


def _linha(linha: dict[str, Any]) -> Linha:
    return Linha(
        codigo=_codigo(linha),
        descricao=_descricao(linha),
        quantidade=_inteiro(linha, "nr_Total"),
        valor=_decimal(linha, "vl_Total"),
        dias=_dias(linha, "nr_Quantidade", "vl_Valor"),
    )


def ler_mapa(dados: bytes) -> Mapa:
    """Lê a resposta; os totais gerais são os que o portal repete na primeira linha."""
    corpo = _carregar(dados)
    if not corpo:
        return Mapa((), 0, Decimal(0), ())
    linhas = tuple(_linha(linha) for linha in corpo)
    datas = [dia.data for dia in linhas[0].dias]
    if any([dia.data for dia in linha.dias] != datas for linha in linhas):
        raise ErroResposta("dias_diferentes")
    primeira = corpo[0]
    return Mapa(
        linhas=linhas,
        quantidade=_inteiro(primeira, "nr_TotalGeral"),
        valor=_decimal(primeira, "vl_TotalGeral"),
        dias=_dias(primeira, "nr_Total", "vl_Total"),
    )


def _filtrar(
    objeto: dict[str, Any], campos: tuple[str, ...], serve: Callable[[str, Any], bool]
) -> dict[str, Any]:
    mantidos = {nome: objeto[nome] for nome in campos if nome in objeto}
    for nome, bruto in mantidos.items():
        if not serve(nome, bruto):
            raise ErroResposta(f"valor:{nome}")
    return mantidos


def _serve(nome: str, bruto: Any) -> bool:
    """Texto só nos campos de texto: nome escondido num campo de número não passa."""
    if bruto is None:
        return True
    if nome in _TEXTOS and isinstance(bruto, str):
        return True
    return nome != "ds_Descricao" and isinstance(bruto, int | Decimal)


def _canonico(valor: Any) -> str:
    """JSON compacto, chaves em ordem, com cada `Decimal` escrito sem passar por float."""
    if isinstance(valor, dict):
        itens = (f"{json.dumps(c)}:{_canonico(v)}" for c, v in sorted(valor.items()))
        return "{" + ",".join(itens) + "}"
    if isinstance(valor, list):
        return "[" + ",".join(map(_canonico, valor)) + "]"
    if isinstance(valor, Decimal):
        return str(valor)
    return json.dumps(valor)


def reduzir(dados: bytes) -> bytes:
    """Guarda só os campos usados na leitura; tudo o mais que o portal mandar é descartado."""
    reduzidas = []
    for linha in _carregar(dados):
        reduzida = _filtrar(linha, _CAMPOS_LINHA, _serve)
        if "dias" in linha:
            reduzida["dias"] = [_filtrar(dia, _CAMPOS_DIA, _serve) for dia in linha["dias"]]
        reduzidas.append(reduzida)
    return _canonico(reduzidas).encode("ascii")
