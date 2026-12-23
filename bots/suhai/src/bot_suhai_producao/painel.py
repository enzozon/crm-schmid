"""Painel de Negócios: põe os filtros, clica em Atualizar e devolve o que o portal respondeu.

Só leitura: não clica na tabela nem nas abas, e nunca faz login. Do que está na tela, lê só o
rodapé, porque as linhas têm nomes de corretora.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import IntEnum
from time import monotonic
from zoneinfo import ZoneInfo

from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import Locator, Page, Request, Response

from bot_suhai_producao.respostas import FIM_MODO, FimModo, reduzir
from bot_suhai_producao.sessao import (
    API_CONSULTA,
    ASSENTAR_MS,
    PrecisaLogin,
    Respostas,
    aguardar,
    botao_atualizar,
    na_tela_de_login,
    parar_se_bloqueado,
)

FUSO = ZoneInfo("America/Sao_Paulo")
LIMITE_CONSULTA_MS = 60_000
LIMITE_OPCAO_MS = 10_000
ESPERA_DATA_MS = 800  # o campo de data só aplica o texto uns 500 ms depois da digitação
CARENCIA_MS = 1_000  # depois de só vir resposta de outro pedido, sem nada em andamento
TENTATIVAS = 3
TEXTO_PROCURANDO = re.compile("Seus registros estão a caminho")
TEXTO_VAZIO = re.compile("Clique em atualizar")
_NUMERO = re.compile(r"-?(\d+|\d{1,3}([.,]\d{3})+)")  # a tela não mostra centavos

# Os únicos códigos de ErroPortal.
CODIGOS = frozenset(
    {
        "consulta_erro",  # o portal respondeu a consulta com erro que não é 403
        "tempo_esgotado",  # a tela ou a resposta não ficou pronta
        "filtro_ausente",
        "opcao_ausente",
        "filtro_nao_confere",  # o pedido da tela saiu diferente do filtro
        "tabela_ilegivel",
        "producao_mudando",
        "sem_permissao",  # o botão do relatório não está na tela
        "acesso_negado",  # o relatório respondeu 403
    }
)


class Agrupamento(IntEnum):
    STATUS = 5
    CORRETOR = 6


class Exibicao(IntEnum):
    QUANTIDADE = 1
    VALORES = 2


_ROTULO_AGRUPAMENTO = {Agrupamento.STATUS: "Status da Proposta", Agrupamento.CORRETOR: "Corretor"}
_ROTULO_EXIBICAO = {Exibicao.QUANTIDADE: "Quantidade", Exibicao.VALORES: "Valores"}
_HORA_FIM = {FimModo.HORA_24: "24", FimModo.DIA_SEGUINTE: "00"}
_AUSENTES = (
    "id_Assessoria",
    "id_Corretor",
    "id_TipoSeguro",
    "id_OrigemCalculo",
    "id_GrupoCategoriaVeiculo",
    "id_Plano",
    "in_Frota",
    "id_ParceiroNegocio",
)
_CONHECIDOS = frozenset(
    {
        "id_TipoConsulta",
        "id_TipoExibicao",
        "id_TipoAgrupamento",
        "id_TipoDocumento",
        "id_TipoAglutinacao",
        "cd_Cobertura",
        "in_IncluiCotacao",
        "nr_HoraInicio",
        "nr_HoraFim",
        "dt_InicioVigencia",
        "dt_TerminoVigencia",
        *_AUSENTES,
    }
)


@dataclass(frozen=True)
class Filtro:
    inicio: date
    fim: date
    agrupamento: Agrupamento
    exibicao: Exibicao
    fim_modo: FimModo

    @property
    def data_final(self) -> date:
        """A data que vai no campo Data Final da tela."""
        return self.fim + timedelta(days=self.fim_modo is FimModo.DIA_SEGUINTE)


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


def _inteiro(valor: object) -> int | None:
    """Número ou texto com número; booleano não conta."""
    if type(valor) is int or (isinstance(valor, str) and valor.isdecimal()):
        return int(valor)
    return None


def meia_noite(valor: object, dia: date) -> bool:
    """`valor` é o instante ISO da meia-noite exata de `dia` em São Paulo."""
    if not isinstance(valor, str):
        return False
    try:
        momento = datetime.fromisoformat(valor)
    except ValueError:
        return False
    return momento.tzinfo is not None and momento == datetime.combine(dia, time(), FUSO)


def corpo_confere(corpo: dict[str, object], filtro: Filtro) -> bool:
    """O pedido que a tela mandou é exatamente o do filtro, sem recorte a mais."""
    numeros = {
        "id_TipoConsulta": 1,  # aba Dias
        "id_TipoExibicao": filtro.exibicao,
        "id_TipoAgrupamento": filtro.agrupamento,
        "id_TipoDocumento": 1,  # Apólice
        "id_TipoAglutinacao": 4,  # Data Emissão
        "cd_Cobertura": 0,  # Todas
    }
    return (
        all(_inteiro(corpo.get(nome)) == numero for nome, numero in numeros.items())
        and corpo.get("in_IncluiCotacao") is False
        and corpo.get("nr_HoraInicio") == "00:00"
        and corpo.get("nr_HoraFim") == f"{_HORA_FIM[filtro.fim_modo]}:00"
        and meia_noite(corpo.get("dt_InicioVigencia"), filtro.inicio)
        and meia_noite(corpo.get("dt_TerminoVigencia"), filtro.data_final)
        and all(corpo.get(nome) is None for nome in _AUSENTES)
        # um filtro que o portal venha a criar não pode reduzir o total sem ninguém ver
        and all(valor is None for nome, valor in corpo.items() if nome not in _CONHECIDOS)
    )


class _Consultas(Respostas):
    """Além das respostas, guarda o que foi pedido e o que ainda está em andamento."""

    def __init__(self, page: Page) -> None:
        super().__init__(page, API_CONSULTA)
        self.pendentes: set[Request] = set()
        self.pedidos: list[str | None] = []  # na mesma ordem de `recebidas`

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
        super()._guardar(resposta, corpo)
        self.pedidos.append(resposta.request.post_data)
        self.pendentes.discard(resposta.request)


def _conferir(page: Page, consultas: _Consultas) -> None:
    """Para se a sessão acabou ou se apareceu um aviso que o bot não pode responder."""
    if any(status == 403 for status, _ in consultas.recebidas) or na_tela_de_login(page):
        raise PrecisaLogin("sessao_caiu")
    parar_se_bloqueado(page)


def _ate(page: Page, consultas: _Consultas, pronto: Callable[[], bool], limite_ms: int) -> bool:
    def conferido() -> bool:
        _conferir(page, consultas)
        return pronto()

    return aguardar(page, conferido, limite_ms)


def _sossegar(page: Page, consultas: _Consultas) -> None:
    """Espera não haver consulta em andamento e o aviso de carregamento sumir."""
    procurando = page.get_by_text(TEXTO_PROCURANDO).locator("visible=true")

    def parado() -> bool:
        return not consultas.pendentes and procurando.count() == 0

    if not _ate(page, consultas, parado, LIMITE_CONSULTA_MS):
        raise ErroPortal("tempo_esgotado")


def _lista(page: Page, consultas: _Consultas, modelo: str, rotulo: str) -> Locator:
    """A lista do filtro, já com a opção pedida; o valor interno não serve para escolher."""
    lista = page.locator(f'select[ng-model="{modelo}"]').locator("visible=true")
    texto = re.compile(rf"^\s*{re.escape(rotulo)}\s*$")
    opcao = lista.locator("option").filter(has_text=texto)
    if not _ate(page, consultas, lambda: opcao.count() > 0, LIMITE_OPCAO_MS):
        raise ErroPortal("opcao_ausente" if lista.count() else "filtro_ausente")
    return lista


def _digitar_data(page: Page, consultas: _Consultas, modelo: str, dia: date) -> None:
    campo = page.locator(f'md-datepicker[ng-model="{modelo}"] input').locator("visible=true")
    if not _ate(page, consultas, lambda: campo.count() > 0, LIMITE_OPCAO_MS):
        raise ErroPortal("filtro_ausente")
    campo.fill(f"{dia:%d/%m/%Y}")
    page.wait_for_timeout(ESPERA_DATA_MS)


def _por_filtros(page: Page, consultas: _Consultas, filtro: Filtro) -> None:
    agrupamento = _ROTULO_AGRUPAMENTO[filtro.agrupamento]
    # as listas e as datas iniciais chegam juntas: digitar antes disso seria sobrescrito
    _lista(page, consultas, "id_TipoAgrupamento", agrupamento)
    # As datas abrem com a hora do relógio, que só sai quando a data é redigitada: passar antes
    # pelo mês anterior garante a troca. O fim vai antes do início, sem inverter o período.
    anterior = (filtro.inicio.replace(day=1) - timedelta(days=1)).replace(day=1)
    for modelo, dia in (
        ("dt_InicioVigencia", anterior),
        ("dt_TerminoVigencia", anterior),
        ("dt_TerminoVigencia", filtro.data_final),
        ("dt_InicioVigencia", filtro.inicio),
    ):
        _digitar_data(page, consultas, modelo, dia)
    for modelo, rotulo in (
        ("id_TipoAgrupamento", agrupamento),
        ("id_TipoExibicao", _ROTULO_EXIBICAO[filtro.exibicao]),
        ("id_TipoDocumento", "Apólice"),
        ("id_TipoAglutinacao", "Data Emissão"),
        ("cd_Cobertura", "Todas"),
        ("nr_HoraInicio", "00"),
        ("nr_MinutoInicio", "00"),
        ("nr_HoraFim", _HORA_FIM[filtro.fim_modo]),
        ("nr_MinutoFim", "00"),
    ):
        _lista(page, consultas, modelo, rotulo).select_option(label=rotulo)


def _pedido_confere(pedido: str | None, filtro: Filtro) -> bool:
    try:
        corpo = json.loads(pedido or "")
    except ValueError:
        return False
    return isinstance(corpo, dict) and corpo_confere(corpo, filtro)


def _atualizar(page: Page, consultas: _Consultas, filtro: Filtro) -> bytes:
    """Clica em Atualizar e devolve a resposta ao pedido que confere com o filtro."""
    marca = len(consultas.recebidas)  # nada em andamento: o que vier daqui em diante é novo
    botao_atualizar(page).click()
    aceitas: list[tuple[int, bytes | None]] = []

    so_outras_desde: float | None = None  # só vieram respostas de outro pedido, e nada falta

    def decidido() -> bool:
        nonlocal so_outras_desde
        novas = zip(consultas.pedidos[marca:], consultas.recebidas[marca:], strict=True)
        aceitas[:] = [resposta for pedido, resposta in novas if _pedido_confere(pedido, filtro)]
        if aceitas:
            return True
        if consultas.pendentes or len(consultas.recebidas) == marca:
            so_outras_desde = None
            return False
        so_outras_desde = so_outras_desde or monotonic()
        return monotonic() - so_outras_desde >= CARENCIA_MS / 1000

    _ate(page, consultas, decidido, LIMITE_CONSULTA_MS)
    if not aceitas:
        veio = len(consultas.recebidas) > marca
        raise ErroPortal("filtro_nao_confere" if veio else "tempo_esgotado")
    status, corpo = aceitas[0]
    if status != 200 or corpo is None:
        raise ErroPortal("consulta_erro", status)
    _sossegar(page, consultas)
    return corpo


def consultar(page: Page, filtro: Filtro) -> bytes:
    """Uma consulta com o Painel aberto; devolve a resposta já reduzida."""
    corpo: bytes | None = None
    with _Consultas(page) as consultas:
        try:
            _por_filtros(page, consultas, filtro)
            _sossegar(page, consultas)
            corpo = _atualizar(page, consultas, filtro)
        except ErroPlaywright:  # o erro dele pode repetir texto da tela: não segue adiante
            pass
        if corpo is None:
            page.wait_for_timeout(ASSENTAR_MS)
            # a sessão ou um aviso explicam melhor que o tempo
            _ate(page, consultas, lambda: True, ASSENTAR_MS)
            raise ErroPortal("tempo_esgotado")
    return reduzir(corpo)


def _numero(texto: str) -> int:
    limpo = texto.strip()
    if _NUMERO.fullmatch(limpo) is None:
        raise ErroPortal("tabela_ilegivel")
    return int(re.sub(r"[.,]", "", limpo))


def ler_tela(page: Page) -> bytes:
    """Total e dias do rodapé da tabela. As linhas, com os nomes, não são lidas."""
    rodape = page.locator("table.table-producao tfoot tr").locator("visible=true")
    if rodape.count() == 0:
        # sem produção a tabela some e a tela volta a pedir para atualizar
        if page.get_by_text(TEXTO_VAZIO).locator("visible=true").count() == 0:
            raise ErroPortal("tabela_ilegivel")
        return json.dumps({"total": 0, "dias": []}).encode()
    celulas = rodape.locator("td").all_inner_texts()
    if len(celulas) < 3:  # "Total", os dias, o total e o percentual
        raise ErroPortal("tabela_ilegivel")
    *dias, total = [_numero(texto) for texto in celulas[1:-1]]
    return json.dumps({"total": total, "dias": dias}).encode()


def coletar_mes(page: Page, inicio: date, fim: date) -> ColetaMes:
    """Os quatro recortes do mês e a tela; repete tudo se o total mudar no meio."""
    exibicoes = (Exibicao.VALORES, Exibicao.QUANTIDADE)

    def recorte(agrupamento: Agrupamento, exibicao: Exibicao) -> bytes:
        return consultar(page, Filtro(inicio, fim, agrupamento, exibicao, FIM_MODO))

    for tentativa in range(1, TENTATIVAS + 1):
        arquivos: dict[str, bytes] = {}
        for agrupamento in (Agrupamento.STATUS, Agrupamento.CORRETOR):
            for exibicao in exibicoes:
                nome = exibicao.name.lower()
                arquivos[f"{agrupamento.name.lower()}-{nome}"] = recorte(agrupamento, exibicao)
                if agrupamento is Agrupamento.STATUS:
                    arquivos[f"tela-{nome}"] = ler_tela(page)
        if all(
            recorte(Agrupamento.STATUS, e) == arquivos[f"status-{e.name.lower()}"]
            for e in exibicoes
        ):
            return ColetaMes(inicio, fim, arquivos, tentativa)
    raise ErroPortal("producao_mudando")
