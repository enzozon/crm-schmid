"""Mapa de Produção: põe os filtros, clica em Consultar e devolve o que o portal respondeu.

Só leitura: não clica na tabela nem no relatório, e nunca faz login. Do que está na tela, lê só
o rodapé, porque as linhas têm nomes de corretora.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import IntEnum
from zoneinfo import ZoneInfo

from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import Locator, Page, Request, Response

from bot_ezze_producao.respostas import ler_mapa, reduzir
from bot_ezze_producao.sessao import (
    API_CONSULTA,
    ASSENTAR_MS,
    PrecisaLogin,
    Respostas,
    aguardar,
    botao_consultar,
    na_tela_de_login,
    parar_se_bloqueado,
)

FUSO = ZoneInfo("America/Sao_Paulo")
LIMITE_CONSULTA_MS = 60_000
LIMITE_OPCAO_MS = 10_000
TENTATIVAS = 3
VAZIA = b"[]"
EMISSAO = re.compile("emiss", re.IGNORECASE)  # a Data Referência; tem que ser uma opção só
_NUMERO = re.compile(r"(-?)(\d+|\d{1,3}(?:\.\d{3})+)(?:,(\d+))?")

# Os únicos códigos de ErroPortal.
CODIGOS = frozenset(
    {
        "consulta_erro",  # o portal respondeu a consulta com erro que não é 401
        "tempo_esgotado",  # a tela ou a resposta não ficou pronta
        "filtro_ausente",
        "opcao_ausente",
        "filtro_nao_confere",  # o pedido da tela saiu diferente do filtro
        "tabela_ilegivel",
        "producao_mudando",
    }
)


class Agrupamento(IntEnum):
    STATUS = 1
    SEGMENTO = 2
    TIPO_SEGURO = 3
    REGIAO = 4
    CATEGORIA = 5
    CORRETOR = 6
    ASSESSORIA = 7


class Exibicao(IntEnum):
    QUANTIDADE = 1
    VALORES = 2


def _exato(texto: str) -> re.Pattern[str]:
    return re.compile(rf"^\s*{re.escape(texto)}\s*$")


_ROTULO_AGRUPAMENTO = {
    Agrupamento.STATUS: _exato("Status da Proposta"),
    Agrupamento.SEGMENTO: _exato("Segmento"),
    Agrupamento.TIPO_SEGURO: _exato("Tipo de Seguro"),
    Agrupamento.REGIAO: _exato("Região Tarifária"),
    Agrupamento.CATEGORIA: _exato("Categoria"),
    Agrupamento.CORRETOR: _exato("Corretor"),
    Agrupamento.ASSESSORIA: _exato("Assessoria"),
}
_ROTULO_EXIBICAO = {
    Exibicao.QUANTIDADE: _exato("Quantidade"),
    Exibicao.VALORES: _exato("Valores"),
}
_CONHECIDOS = frozenset(
    {
        "id_TipoConsulta",
        "id_TipoExibicao",
        "id_TipoAgrupamento",
        "id_TipoDocumento",
        "id_TipoAglutinacao",
        "dt_InicioVigencia",
        "dt_TerminoVigencia",
    }
)


@dataclass(frozen=True)
class Filtro:
    inicio: date
    fim: date
    agrupamento: Agrupamento
    referencia: re.Pattern[str] = EMISSAO


@dataclass(frozen=True)
class ColetaMes:
    inicio: date
    fim: date
    arquivos: dict[str, bytes]
    tentativas: int


class ErroPortal(RuntimeError):
    """A tela não deu o que se esperava; só o código, nunca texto do portal."""

    def __init__(self, codigo: str, http: int | None = None) -> None:
        assert codigo in CODIGOS
        self.codigo = codigo
        self.http = http  # o status da resposta, quando foi ela que falhou
        super().__init__(codigo)


def _no_dia(valor: object, dia: date) -> bool:
    """`valor` é um instante ISO que cai em `dia`, em São Paulo."""
    if not isinstance(valor, str):
        return False
    try:
        momento = datetime.fromisoformat(valor)
    except ValueError:
        return False
    return momento.tzinfo is not None and momento.astimezone(FUSO).date() == dia


def corpo_confere(corpo: dict[str, object], filtro: Filtro) -> bool:
    """O pedido que a tela mandou é exatamente o do filtro, sem recorte a mais.

    A Data Referência vai como um número que o portal define: quem a confere é o texto da tela.
    """
    numeros = {
        "id_TipoConsulta": 1,
        "id_TipoExibicao": 1,  # a tela sempre manda 1; a resposta traz valor e quantidade
        "id_TipoAgrupamento": int(filtro.agrupamento),
        "id_TipoDocumento": 1,  # Apólice
    }
    return (
        all(
            type(corpo.get(nome)) is int and corpo[nome] == numero
            for nome, numero in numeros.items()
        )
        and type(corpo.get("id_TipoAglutinacao")) is int
        and _no_dia(corpo.get("dt_InicioVigencia"), filtro.inicio)
        and _no_dia(corpo.get("dt_TerminoVigencia"), filtro.fim)
        # corretor, assessoria, segmento... e um filtro que o portal venha a criar
        and all(valor is None for nome, valor in corpo.items() if nome not in _CONHECIDOS)
    )


class _Consultas(Respostas):
    """Além das respostas, sabe o que ainda está em andamento."""

    def __init__(self, page: Page) -> None:
        super().__init__(page, API_CONSULTA)
        self.pendentes: set[Request] = set()

    def __enter__(self) -> "_Consultas":
        super().__enter__()
        self.page.on("request", self._saiu)
        self.page.on("requestfailed", self._falhou)
        return self

    def __exit__(self, *erro: object) -> None:
        self.page.remove_listener("request", self._saiu)
        self.page.remove_listener("requestfailed", self._falhou)
        super().__exit__(*erro)

    def _saiu(self, pedido: Request) -> None:
        if self.do_caminho(pedido):
            self.pendentes.add(pedido)

    def _falhou(self, pedido: Request) -> None:
        self.pendentes.discard(pedido)

    def _guardar(self, resposta: Response, corpo: bytes | None) -> None:
        if resposta.request in self.pendentes:  # o de uma consulta abandonada não conta
            super()._guardar(resposta, corpo)
            self.pendentes.discard(resposta.request)


def _ate(page: Page, consultas: _Consultas, pronto: Callable[[], bool], limite_ms: int) -> bool:
    """Espera, e para se a sessão acabou ou se apareceu algo que o bot não pode responder."""

    def conferido() -> bool:
        if any(status == 401 for status, _ in consultas.recebidas) or na_tela_de_login(page):
            raise PrecisaLogin("sessao_caiu")
        parar_se_bloqueado(page)
        return pronto()

    return aguardar(page, conferido, limite_ms)


def _campo(page: Page, rotulo: str) -> Locator:
    """O rótulo do filtro, com o controle dentro."""
    nome = page.locator("span").filter(has_text=_exato(f"{rotulo}:"))
    return page.locator("label").filter(has=nome).locator("visible=true")


def escolhido(page: Page, rotulo: str) -> str:
    """O texto da opção que o filtro mostra, ou vazio."""
    return "".join(_campo(page, rotulo).locator(".ng-value-label").all_inner_texts()).strip()


def opcoes(page: Page, rotulo: str) -> list[str]:
    """Abre a lista do filtro e devolve os textos; deixa a lista aberta."""
    lista = _campo(page, rotulo).locator("ng-select")
    if not aguardar(page, lambda: lista.count() == 1, LIMITE_OPCAO_MS):
        raise ErroPortal("filtro_ausente")
    itens = page.locator("ng-dropdown-panel .ng-option")
    if itens.count() == 0:
        lista.locator(".ng-select-container").click()
    if not aguardar(page, lambda: itens.count() > 0, LIMITE_OPCAO_MS):
        raise ErroPortal("opcao_ausente")
    return [texto.strip() for texto in itens.all_inner_texts()]


def fechar_lista(page: Page) -> None:
    page.keyboard.press("Escape")
    aguardar(page, lambda: page.locator("ng-dropdown-panel").count() == 0, LIMITE_OPCAO_MS)


def escolher(page: Page, rotulo: str, opcao: re.Pattern[str]) -> None:
    """Escolhe a única opção que casa, e confere que a tela ficou com ela."""
    casam = [i for i, texto in enumerate(opcoes(page, rotulo)) if opcao.search(texto)]
    if len(casam) != 1:  # nenhuma, ou mais de uma: escolher por conta própria seria chute
        fechar_lista(page)
        raise ErroPortal("opcao_ausente")
    page.locator("ng-dropdown-panel .ng-option").nth(casam[0]).click()
    fechada = page.locator("ng-dropdown-panel")
    if not aguardar(
        page,
        lambda: fechada.count() == 0 and opcao.search(escolhido(page, rotulo)) is not None,
        LIMITE_OPCAO_MS,
    ):
        raise ErroPortal("filtro_nao_confere")


def _digitar_data(page: Page, rotulo: str, dia: date) -> None:
    campo = _campo(page, rotulo).locator("input")
    if not aguardar(page, lambda: campo.count() == 1, LIMITE_OPCAO_MS):
        raise ErroPortal("filtro_ausente")
    texto = f"{dia:%d/%m/%Y}"
    campo.fill(texto)
    campo.press("Tab")  # a tela só aplica a data ao sair do campo
    if not aguardar(page, lambda: campo.input_value() == texto, LIMITE_OPCAO_MS):
        raise ErroPortal("filtro_nao_confere")


def _por_filtros(page: Page, filtro: Filtro) -> None:
    _digitar_data(page, "Início", filtro.inicio)
    _digitar_data(page, "Término", filtro.fim)
    escolher(page, "Agrupamento", _ROTULO_AGRUPAMENTO[filtro.agrupamento])
    escolher(page, "Documento", _exato("Apólice"))
    escolher(page, "Data Referência", filtro.referencia)


def _pedidos(page: Page) -> list[str]:
    return [str(texto) for texto in page.evaluate("() => window.__pedidosDoMapa || []")]


def _pedido_confere(pedidos: list[str], filtro: Filtro) -> bool:
    if len(pedidos) != 1:  # um clique, uma consulta
        return False
    corpo = json.loads(pedidos[0])
    return isinstance(corpo, dict) and corpo_confere(corpo, filtro)


def _consultar(page: Page, consultas: _Consultas, filtro: Filtro) -> bytes:
    def parado() -> bool:
        return not consultas.pendentes

    if not _ate(page, consultas, parado, LIMITE_CONSULTA_MS):
        raise ErroPortal("tempo_esgotado")
    _por_filtros(page, filtro)
    marca, antes = len(consultas.recebidas), len(_pedidos(page))
    botao_consultar(page).click()
    if not _ate(page, consultas, lambda: len(consultas.recebidas) > marca, LIMITE_CONSULTA_MS):
        # sem pedido nenhum, foi a própria tela que recusou o filtro
        saiu = len(_pedidos(page)) > antes
        raise ErroPortal("tempo_esgotado" if saiu else "filtro_nao_confere")
    status, corpo = consultas.recebidas[marca]
    if status != 200 or corpo is None:
        raise ErroPortal("consulta_erro", status)
    if not _pedido_confere(_pedidos(page)[antes:], filtro):
        raise ErroPortal("filtro_nao_confere")
    return corpo


def consultar(page: Page, filtro: Filtro) -> bytes:
    """Uma consulta com o Mapa aberto; devolve a resposta já reduzida."""
    corpo: bytes | None = None
    with _Consultas(page) as consultas:
        try:
            corpo = _consultar(page, consultas, filtro)
        except ErroPlaywright:  # o erro dele pode repetir texto da tela: não segue adiante
            pass
        if corpo is None:
            page.wait_for_timeout(ASSENTAR_MS)
            _ate(page, consultas, lambda: True, ASSENTAR_MS)  # a sessão explica melhor que o tempo
            raise ErroPortal("tempo_esgotado")
    return reduzir(corpo)


def numero_da_tela(texto: str) -> int:
    """O número em português, arredondado para inteiro."""
    achado = _NUMERO.fullmatch(texto.strip())
    if achado is None:
        raise ErroPortal("tabela_ilegivel")
    sinal, inteiro, centavos = achado.groups()
    numero = Decimal(f"{sinal}{inteiro.replace('.', '')}.{centavos or 0}")
    return int(numero.quantize(Decimal(1), ROUND_HALF_UP))


def _rodape(page: Page) -> tuple[int, list[int]]:
    """Total e dias do rodapé da tabela. As linhas, com os nomes, não são lidas."""
    rodape = page.locator("table#table tfoot tr").locator("visible=true")
    if rodape.count() == 0:  # sem produção não há tabela
        return 0, []
    celulas = rodape.locator("th, td").all_inner_texts()
    if len(celulas) < 3:  # "Total", os dias, o total e o percentual
        raise ErroPortal("tabela_ilegivel")
    *dias, total = [numero_da_tela(texto) for texto in celulas[1:-1]]
    return total, dias


def ler_tela(page: Page, exibicao: Exibicao, resposta: bytes) -> bytes:
    """O rodapé na exibição pedida, que a tela troca sem consultar de novo.

    A tabela é redesenhada depois da resposta: espera até o total mudar para o dela. Se isso
    não acontece, devolve o que está na tela, e a conferência acusa.
    """
    escolher(page, "Exibição", _ROTULO_EXIBICAO[exibicao])
    mapa = ler_mapa(resposta)
    esperado = mapa.valor if exibicao is Exibicao.VALORES else Decimal(mapa.quantidade)
    lido: tuple[int, list[int]] = (0, [])

    def redesenhada() -> bool:
        nonlocal lido
        lido = _rodape(page)
        return abs(lido[0] - esperado) <= 1 and len(lido[1]) == len(mapa.dias)

    aguardar(page, redesenhada, LIMITE_OPCAO_MS)
    return json.dumps({"total": lido[0], "dias": lido[1]}).encode()


def _tela(page: Page, exibicao: Exibicao, resposta: bytes) -> bytes:
    lida: bytes | None = None
    with _Consultas(page) as consultas:
        try:
            lida = ler_tela(page, exibicao, resposta)
        except ErroPlaywright:
            pass
        if lida is None:
            _ate(page, consultas, lambda: True, ASSENTAR_MS)
            raise ErroPortal("tempo_esgotado")
    return lida


def coletar_mes(page: Page, inicio: date, fim: date) -> ColetaMes:
    """Os dois recortes do mês e a tela; repete tudo se o total mudar no meio."""
    for tentativa in range(1, TENTATIVAS + 1):
        status = consultar(page, Filtro(inicio, fim, Agrupamento.STATUS))
        telas = {f"tela-{e.name.lower()}": _tela(page, e, status) for e in Exibicao}
        corretor = consultar(page, Filtro(inicio, fim, Agrupamento.CORRETOR))
        if corretor == VAZIA != status:  # uma falha passageira também responde vazio
            corretor = consultar(page, Filtro(inicio, fim, Agrupamento.CORRETOR))
        if consultar(page, Filtro(inicio, fim, Agrupamento.STATUS)) == status:
            # uma resposta traz os dois números; o pacote segue o formato do bot da Suhai
            respostas = {
                f"{origem}-{e.name.lower()}": dados
                for origem, dados in (("status", status), ("corretor", corretor))
                for e in Exibicao
            }
            return ColetaMes(inicio, fim, respostas | telas, tentativa)
    raise ErroPortal("producao_mudando")
