"""Leitor da Consulta Expressa Assessoria do Bradesco, Seguros Emitidos (spec 067).

A página traz um bloco por corretora: uma tabela curta com "Corretor" e "Assessoria" e a tabela
de dados. O nome do segurado é descartado aqui. Na dúvida recusa a página inteira; a mensagem
de erro nunca leva o conteúdo de uma célula.
"""

import re
from collections.abc import Collection
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from html.parser import HTMLParser
from typing import Literal

from .modelos import ErroImportacao
from .normalizacao import normalizar

COLUNAS = (
    "Cia",
    "Ramo",
    "Apólice",
    "Item",
    "Endosso",
    "Vigência",
    "Segurado",
    "Nº Con trato",  # escrito assim no portal
    "Data de Emissão",
    "Prestação",
    "Valor Prêmio Líquido (*)",
    "Valor Prêmio Total",
    "Hist. da Apólice",
)
CABECALHO = [normalizar(coluna) for coluna in COLUNAS]
VALOR = re.compile(r"(-?)\s*R\$\s*(-?)((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})")

Fora = Literal["corretora", "endosso", "frota"]


@dataclass(frozen=True, kw_only=True)
class LinhaConsulta:
    corretor_codigo: str
    corretor_nome: str
    cia: str
    ramo: str
    apolice: str
    item: int
    endosso: int
    vigencia: str
    contrato: str
    emissao: date
    liquido: Decimal
    total: Decimal
    fora: Fora | None = None  # None: conta na produção

    @property
    def apolice_endosso(self) -> tuple[str, str, str, str, int]:
        return self.corretor_codigo.lstrip("0"), self.cia, self.ramo, self.apolice, self.endosso


@dataclass(frozen=True, kw_only=True)
class Resumo:
    """Somas do Líquido: producao = soma_crua - frota - endosso - corretoras."""

    soma_crua: Decimal
    frota: Decimal
    endosso: Decimal
    corretoras: Decimal
    producao: Decimal
    frotas_sem_item_0: int


@dataclass(frozen=True)
class Consulta:
    linhas: list[LinhaConsulta]
    resumo: Resumo


@dataclass
class _Tabela:
    linhas: list[list[list[str]]] = field(default_factory=list)  # linha > célula > pedaços
    celula: list[str] | None = None

    def textos(self) -> list[list[str]]:
        return [[" ".join("".join(c).split()) for c in linha] for linha in self.linhas]

    def de_dados(self) -> bool:
        cheias = [linha for linha in self.textos() if any(linha)]
        return bool(cheias) and normalizar(cheias[0][0]) == "cia"


class _Tabelas(HTMLParser):
    """Junta as tabelas na ordem em que fecham; o texto é só o da própria célula."""

    def __init__(self) -> None:
        super().__init__()
        self.abertas: list[_Tabela] = []
        self.fechadas: list[list[list[str]]] = []
        self.soltos: list[str] = []  # texto fora de célula
        self.ignorando = 0
        self.fim = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "select"):
            self.ignorando += 1
        elif tag == "table":
            # o texto da tabela de dentro sumiria da célula
            if self.abertas and self.abertas[-1].de_dados():
                raise ErroImportacao("Tabela dentro da tabela de dados.")
            self.abertas.append(_Tabela())
        elif self.abertas and tag in ("tr", "td", "th", "br"):
            tabela = self.abertas[-1]
            if tag == "br":
                self.handle_data(" ")
            elif tag == "tr":
                tabela.linhas.append([])
                tabela.celula = None
            else:
                if not tabela.linhas:
                    tabela.linhas.append([])
                tabela.celula = []
                tabela.linhas[-1].append(tabela.celula)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "select"):
            self.ignorando = max(0, self.ignorando - 1)
        elif tag == "html":
            self.fim = True
        elif self.abertas and tag == "table":
            self.fechadas.append(self.abertas.pop().textos())
        elif self.abertas and tag in ("tr", "td", "th"):
            self.abertas[-1].celula = None

    def handle_data(self, data: str) -> None:
        if self.ignorando:
            return
        if self.abertas and self.abertas[-1].celula is not None:
            self.abertas[-1].celula.append(data)
        else:
            self.soltos.append(data)


def _corretor(linhas: list[list[str]]) -> tuple[str, str] | None:
    """(código, nome) se for a tabela curta de um bloco."""
    rotulos = [[normalizar(c) for c in linha] for linha in linhas]
    todos = {r for linha in rotulos for r in linha}
    if len(linhas) > 3 or not {"corretor", "assessoria"} <= todos:
        return None
    for linha, nomes in zip(linhas, rotulos, strict=True):
        if "corretor" in nomes:
            posicao = nomes.index("corretor") + 1
            valor = linha[posicao] if posicao < len(linha) else ""
            achado = re.fullmatch(r"(\d+)\s*-\s*(.+)", valor)
            if achado:
                return achado[1], achado[2]
    raise ErroImportacao("Corretora sem código e nome legíveis.")


def _linha(celulas: list[str], corretor: tuple[str, str], onde: str) -> LinhaConsulta:
    if len(celulas) != len(COLUNAS):
        raise ErroImportacao(f"Número de colunas errado {onde}.")
    cia, ramo, apolice, item, endosso, vigencia, _segurado, contrato = celulas[:8]
    emissao, _prestacao, liquido, total, _historico = celulas[8:]

    def inteiro(valor: str, coluna: str) -> int:
        if not re.fullmatch(r"\d+", valor):
            raise ErroImportacao(f"{coluna} inválido {onde}.")
        return int(valor)

    def dinheiro(valor: str, coluna: str) -> Decimal:
        achado = VALOR.fullmatch(valor)
        if not achado or (achado[1] and achado[2]):
            raise ErroImportacao(f"Valor inválido na coluna {coluna} {onde}.")
        numero = Decimal(achado[3].replace(".", "").replace(",", "."))
        return -numero if achado[1] or achado[2] else numero

    try:
        if not re.fullmatch(r"\d{2}/\d{2}/\d{4}", emissao):
            raise ValueError
        data = datetime.strptime(emissao, "%d/%m/%Y").date()
    except ValueError:
        raise ErroImportacao(f"Data de emissão inválida {onde}.") from None
    if not (cia and ramo and apolice):
        raise ErroImportacao(f"Cia, Ramo ou Apólice em branco {onde}.")
    return LinhaConsulta(
        corretor_codigo=corretor[0],
        corretor_nome=corretor[1],
        cia=cia,
        ramo=ramo,
        apolice=apolice,
        item=inteiro(item, "Item"),
        endosso=inteiro(endosso, "Endosso"),
        vigencia=vigencia,
        contrato=contrato,
        emissao=data,
        liquido=dinheiro(liquido, "Líquido"),
        total=dinheiro(total, "Total"),
    )


def extrair(html: str) -> list[LinhaConsulta]:
    """Linhas de uma página, ainda sem classificar."""
    pagina = _Tabelas()
    pagina.feed(html)
    pagina.close()
    if pagina.abertas or pagina.ignorando or not pagina.fim:
        raise ErroImportacao("Página incompleta.")
    # sem juntar os espaços, a busca fica quadrática na página real (1 s vira 30 s)
    if VALOR.search(" ".join("".join(pagina.soltos).split())):
        raise ErroImportacao("Valor fora de uma tabela de dados.")
    linhas: list[LinhaConsulta] = []
    corretor: tuple[str, str] | None = None
    blocos = 0
    for tabela in pagina.fechadas:
        cheias = [linha for linha in tabela if any(linha)]
        if cheias and normalizar(cheias[0][0]) == "cia":
            blocos += 1
            if corretor is None:
                raise ErroImportacao(f"Tabela sem corretora no bloco {blocos}.")
            if [normalizar(c) for c in cheias[0]] != CABECALHO:
                raise ErroImportacao(f"Cabeçalho diferente no bloco {blocos}.")
            dados = cheias[1:]
            if not dados:
                raise ErroImportacao(f"Tabela sem linhas no bloco {blocos}.")
            preenchidas = [c for c in dados[0] if c]
            vazio = (
                len(dados) == 1
                and len(preenchidas) == 1
                and normalizar(preenchidas[0]).startswith("nao existem")
            )
            if not vazio:
                linhas.extend(
                    _linha(celulas, corretor, f"no bloco {blocos}, linha {n}")
                    for n, celulas in enumerate(dados, 1)
                )
            corretor = None
            continue
        # linha de dado em tabela não reconhecida sumiria sem aviso
        if any(VALOR.search(c) for linha in cheias for c in linha):
            raise ErroImportacao("Valor fora de uma tabela de dados.")
        novo = _corretor(tabela)
        if novo:
            if corretor is not None:
                raise ErroImportacao("Corretora sem tabela de dados.")
            corretor = novo
    if corretor is not None:
        raise ErroImportacao("Corretora sem tabela de dados.")
    if not blocos:
        raise ErroImportacao("Nenhum bloco de corretora na página.")
    return linhas


def ler(html: str, *, corretoras_fora: Collection[str] = ()) -> Consulta:
    return classificar(extrair(html), corretoras_fora)


def classificar(linhas: list[LinhaConsulta], corretoras_fora: Collection[str] = ()) -> Consulta:
    """Repetição, frota e resumo sobre tudo que foi passado: o mês junto, nunca por metade."""
    identidades = {(linha.apolice_endosso, linha.item) for linha in linhas}
    if len(identidades) != len(linhas):
        raise ErroImportacao("Linha repetida na página.")
    fora = {codigo.strip().lstrip("0") for codigo in corretoras_fora} - {""}

    def motivo(linha: LinhaConsulta) -> Fora | None:
        if linha.corretor_codigo.lstrip("0") in fora:
            return "corretora"
        return "endosso" if linha.endosso else None

    linhas = [replace(linha, fora=motivo(linha)) for linha in linhas]
    itens: dict[tuple[str, str, str, str, int], set[int]] = {}
    for linha in linhas:
        if linha.fora is None:
            itens.setdefault(linha.apolice_endosso, set()).add(linha.item)
    # o portal às vezes lista só os itens; o item 0 seria a soma deles, então todos contam
    sem_item_0 = sum(len(numeros) > 1 and 0 not in numeros for numeros in itens.values())
    linhas = [
        replace(linha, fora="frota")
        if linha.fora is None and linha.item and 0 in itens[linha.apolice_endosso]
        else linha
        for linha in linhas
    ]

    def soma(*motivos: Fora | None) -> Decimal:
        return sum((x.liquido for x in linhas if x.fora in motivos), Decimal("0.00"))

    return Consulta(
        linhas,
        Resumo(
            soma_crua=soma(None, "corretora", "endosso", "frota"),
            frota=soma("frota"),
            endosso=soma("endosso"),
            corretoras=soma("corretora"),
            producao=soma(None),
            frotas_sem_item_0=sem_item_0,
        ),
    )
