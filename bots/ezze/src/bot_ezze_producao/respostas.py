"""Leitura da resposta que o portal devolve à tela: bytes entram, valores tipados saem.

A resposta é uma lista com uma linha por item do agrupamento (status ou corretora). Os
erros trazem só um código: as linhas podem ter nomes de pessoas.
"""

import hashlib
import json
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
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


def _json(dados: bytes) -> Any:
    """JSON com números em `Decimal`."""
    corpo: Any = None
    ilegivel = False
    try:
        corpo = json.loads(dados, parse_float=Decimal)
    except (ValueError, ArithmeticError, RecursionError):
        ilegivel = True
    if ilegivel:
        # fora do except: o erro original guarda a resposta inteira
        raise ErroResposta("json")
    return corpo


def _carregar(dados: bytes) -> list[dict[str, Any]]:
    """A resposta do Mapa, conferida até ser lista de linhas com lista de dias."""
    corpo = _json(dados)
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


# --- propostas: daqui para baixo a resposta traz dados do cliente, e nenhum é guardado ------


@dataclass(frozen=True)
class Proposta:
    """O que se guarda de uma proposta aberta. `codigo` nulo: sem uma corretora clara."""

    numero: int
    apolice: str | None
    valor: Decimal  # prêmio líquido
    codigo: str | None
    nome: str | None
    endosso: bool
    campos: tuple[str, ...] = ()  # nomes dos campos e tipos do quadro Remuneração, para calibrar


@dataclass(frozen=True)
class LinhaProposta:
    """Uma apólice no pacote: sem número de proposta nem de apólice."""

    dia: date
    situacao: str
    valor: Decimal
    codigo: str | None
    nome: str | None


def ler_lista(dados: bytes) -> tuple[int, list[int]]:
    """Quantas propostas a lista diz ter e os números das que vieram nesta página."""
    corpo = _json(dados)
    if not isinstance(corpo, list) or not all(isinstance(item, dict) for item in corpo):
        raise ErroResposta("estrutura")
    if not corpo:
        return 0, []
    return _inteiro(corpo[0], "count"), [_inteiro(item, "id_Proposta") for item in corpo]


def _texto(objeto: dict[str, Any], nome: str) -> str:
    bruto = objeto.get(nome)
    if bruto is None:
        return ""
    if isinstance(bruto, bool) or not isinstance(bruto, str | int) or not _gravavel(str(bruto)):
        raise ErroResposta(f"valor:{nome}")
    return " ".join(str(bruto).split())


def _corretora(agentes: list[dict[str, Any]]) -> tuple[str, str] | None:
    """Código e nome da líder; sem líder, da única corretora. Na dúvida, nenhuma."""
    corretoras = [
        a for a in agentes if _texto(a, "ds_TipoCorretor").casefold().startswith("corretor")
    ]
    lideres = [a for a in corretoras if a.get("in_Lider") is True]
    if len(lideres) != 1 and (lideres or len(corretoras) != 1):
        return None
    escolhida = (lideres or corretoras)[0]
    if not (nome := _texto(escolhida, "ds_NomeRazaoSocial")):
        return None
    codigo = escolhida.get("id_Corretor")
    if type(codigo) is int and codigo > 0:
        return str(codigo), nome
    # sem código no quadro, um que é sempre o mesmo para o mesmo nome
    return "nome-" + hashlib.sha256(nome.casefold().encode()).hexdigest()[:12], nome


def ler_proposta(dados: bytes, numero: int) -> Proposta:
    corpo = _json(dados)
    if not isinstance(corpo, dict):
        raise ErroResposta("estrutura")
    if _inteiro(corpo, "id_Proposta") != numero:
        raise ErroResposta("outra_proposta")
    agentes = corpo.get("remuneracao") or []
    if not isinstance(agentes, list) or not all(isinstance(a, dict) for a in agentes):
        raise ErroResposta("valor:remuneracao")
    codigo, nome = _corretora(agentes) or (None, None)
    return Proposta(
        numero=numero,
        apolice=_texto(corpo, "cd_Apolicei4Pro") or None,
        valor=_decimal(corpo, "vl_Premio"),
        codigo=codigo,
        nome=nome,
        endosso=bool(corpo.get("in_Endosso") or corpo.get("id_Endosso")),
        campos=tuple(
            sorted(
                {campo for agente in agentes for campo in agente}
                | {"tipo=" + _texto(agente, "ds_TipoCorretor") for agente in agentes}
            )
        ),
    )


_CAMPOS_PROPOSTA = {"dia", "situacao", "valor", "codigo", "nome"}


def escrever_propostas(linhas: Iterable[LinhaProposta]) -> bytes:
    """O arquivo do pacote, numa forma só: a ordem não depende da ordem de leitura."""
    prontas = [
        {
            "dia": linha.dia.isoformat(),
            "situacao": linha.situacao,
            "valor": linha.valor,
            "codigo": linha.codigo,
            "nome": linha.nome,
        }
        for linha in linhas
    ]
    return _canonico(sorted(prontas, key=_canonico)).encode("ascii")


def ler_propostas(dados: bytes) -> list[LinhaProposta]:
    corpo = _json(dados)
    if not isinstance(corpo, list):
        raise ErroResposta("estrutura")
    linhas: list[LinhaProposta] = []
    for item in corpo:
        if not isinstance(item, dict) or item.keys() != _CAMPOS_PROPOSTA:
            raise ErroResposta("estrutura")
        dia: date | None = None
        with suppress(ValueError, TypeError):
            dia = date.fromisoformat(item["dia"])
        if dia is None:
            raise ErroResposta("valor:dia")
        situacao, codigo, nome = (_texto(item, c) for c in ("situacao", "codigo", "nome"))
        if not situacao or bool(codigo) != bool(nome):
            raise ErroResposta("valor:codigo")
        linhas.append(
            LinhaProposta(dia, situacao, _decimal(item, "valor"), codigo or None, nome or None)
        )
    return linhas
