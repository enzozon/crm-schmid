"""Leitor da produção da Ezze no Chrome dedicado, só pela tela (spec 060, parte 3).

Uso: python -m app.ezze.leitura [--conhecidas ARQUIVO] [--teto N]

Escolhe, clica e guarda a resposta que a própria página recebeu: não copia cabeçalho nem token e
não monta chamada. Não faz login e não usa banco. Grava um pacote JSON, também quando falha.
"""

import argparse
import json
import os
import re
import signal
import stat
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from playwright.sync_api import CDPSession, Page, Request, Response, Route
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

from app.cadastros import listas
from app.cadastros.listas import FalhaLista
from app.ezze.coletor import (
    Falha,
    Periodo,
    Resposta,
    RespostasApolice,
    _apolice,
    _corretoras,
    _inteiro,
    _itens,
    _lista,
    _paginas,
    montar_pacote,
)

PASTA = Path.home() / ".local/state/crm/ezze-coleta"
TETO = 1500  # chamadas por rodada (regra 7)
PAUSA_S: float = 2
PRAZO_S: float = 30
TENTATIVAS = 3  # do mesmo passo, quando o portal não responde (regra 7)
REPETICOES = 20  # por rodada
CORTE_S: float = 5  # paginador parado sem a página seguinte: a tela cortou a lista
CLIQUE_S: float = 3  # para o botão da página seguinte aceitar o clique e a chamada sair
# bloco de até 5 min (regra 9): depois de ULTIMO_PASSO_S nada novo começa; em FIM_DO_BLOCO_S o passo
# é largado e refeito no bloco seguinte
ULTIMO_PASSO_S: float = 200
FIM_DO_BLOCO_S: float = 250
ASSENTAR_S: float = 5  # chamadas da tela de volta, antes de tirar a guarda
FECHAR_S: float = 15  # para bloquear e fechar as janelas abertas pela aba
ENTRE_BLOCOS_S: float = 10  # quem espera a trava tenta a cada 5 s
MAX_PAGINAS = 1000
DIAS_GUARDADOS = 30
FUSO = ZoneInfo("America/Sao_Paulo")

_BUS = "bus.ezzeseguros.com.br"
_EZZE = re.compile(r"^https?://([^/?#]*\.)?ezzeseguros\.com\.br([:/?#]|$)", re.I)
_CORRETORAS = "obter-corretores-assessoria"
_LISTA = "obter-apolices-por-corretor-ramo"
_DETALHE = "obter-detalhe-apolice"
_ENDOSSOS = "listar-endossos"
_PARCELAS = "listar-todas-parcelas-endossos"
_LIDERES = "obter-corretores-apolice"
_ROTAS = {_CORRETORAS, _LISTA, _DETALHE, _ENDOSSOS, _PARCELAS, _LIDERES}

Corpo = dict[str, Any]
_Numero = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,40}$")]


class Conhecida(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    emissao: date
    listada_em: Annotated[str, StringConstraints(min_length=1)]  # código do vínculo


class Conhecidas(BaseModel):
    """O que o gravador já tem e o que refazer hoje (regra 6)."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    apolices: dict[_Numero, Conhecida] = {}
    refazer: list[_Numero] = []


def ler_conhecidas(arquivo: Path | None) -> Conhecidas:
    """Sem arquivo, todas são novas; arquivo aberto a outros usuários é recusado."""
    if arquivo is None:
        return Conhecidas()
    try:
        # NONBLOCK: um FIFO no lugar do arquivo não pode prender a leitura
        descritor = os.open(arquivo, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descritor, "rb") as fonte:
            info = os.fstat(fonte.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077
            ):
                raise Falha("arquivo_inseguro")
            dados = fonte.read()
    except FileNotFoundError:
        return Conhecidas()
    except OSError:
        raise Falha("arquivo_inseguro") from None
    try:
        conhecidas = Conhecidas.model_validate_json(dados)
    except ValidationError:
        raise Falha("arquivo_formato") from None
    if not conhecidas.apolices.keys() >= set(conhecidas.refazer):
        raise Falha("arquivo_formato")
    return conhecidas


def so_leitura(metodo: str, url: str) -> bool:
    """GET, ou POST cujo último trecho do caminho é `obter-*`, `listar-*` ou `consultar-ramo`.

    `consultar-ramo` é a lista de ramos do filtro, que a página pede ao montar a tela.
    """
    rota = urlsplit(url).path.rsplit("/", 1)[-1]
    return metodo == "GET" or (
        metodo == "POST" and (rota.startswith(("obter-", "listar-")) or rota == "consultar-ramo")
    )


def _corpo(pedido: Request) -> Corpo:
    try:
        corpo = json.loads(pedido.post_data or "", parse_float=Decimal)
    except ValueError:
        return {}
    return corpo if isinstance(corpo, dict) else {}


def _igual(visto: object, numero: str) -> bool:
    if isinstance(visto, str):
        return visto == numero
    return type(visto) in (int, Decimal) and visto == Decimal(numero)


def _dia(valor: object) -> date | None:
    texto = str(valor)
    for trecho, formato in ((texto[:10], "%Y-%m-%d"), (texto, "%d/%m/%Y")):
        try:
            return datetime.strptime(trecho, formato).date()
        except ValueError:
            pass
    return None


def _total_paginas(resposta: Resposta) -> int:
    _, objeto = _itens(resposta, "Apolices")
    paginacao = objeto.get("Paginacao")
    if not (isinstance(paginacao, list) and len(paginacao) == 1 and isinstance(paginacao[0], dict)):
        raise Falha("formato_novo")
    total = _inteiro(paginacao[0].get("NumeroTotalPaginas"))
    if not 1 <= total <= MAX_PAGINAS:
        raise Falha("formato_novo")
    return total


class _FimDoBloco(Exception):
    pass


@dataclass
class _Pedido:
    request: Request
    rota: str
    corpo: Corpo
    pronto: bool = False


@dataclass
class _Tela:
    """A aba durante um bloco: guarda, ouvintes, ritmo e os gestos na tela."""

    pagina: Page
    fim: float
    chamadas: int = 0
    erro: str | None = None  # visto por um ouvinte; vira falha na próxima conferência
    pedidos: list[_Pedido] = field(default_factory=list)  # só os feitos depois do último gesto
    no_ar: set[Request] = field(default_factory=set)
    alvos: set[str] = field(default_factory=set)  # esta aba e as janelas que saíram dela
    janelas: set[str] = field(default_factory=set)  # abertas por esta aba durante o bloco
    ultima: float = 0
    periodo: Periodo | None = None  # o que está preenchido na tela de consulta

    def _guardar(self, route: Route) -> None:
        if so_leitura(route.request.method, route.request.url):
            route.fallback()
        else:
            self.erro = "formato_novo"
            route.abort()

    def _no_alvo(self, evento: Corpo) -> None:
        """Avisa na criação; o `popup` do Playwright só vem com a primeira resposta da janela."""
        alvo = evento["targetInfo"]
        if alvo.get("openerId") in self.alvos:
            self.erro = "formato_novo"
            self.alvos.add(alvo["targetId"])
            self.janelas.add(alvo["targetId"])  # quem fecha é o fim do bloco, ainda com a guarda

    def _vigiar_janelas(self, navegador: CDPSession) -> None:
        # antes de saber qual é esta aba: os alvos que já existem também são anunciados
        navegador.on("Target.targetCreated", self._no_alvo)
        navegador.send("Target.setDiscoverTargets", {"discover": True})
        aba = self.pagina.context.new_cdp_session(self.pagina)
        self.alvos.add(aba.send("Target.getTargetInfo")["targetInfo"]["targetId"])
        aba.detach()

    def _fechar_janelas(self, navegador: CDPSession) -> None:
        """Só volta com elas fechadas: `closeTarget` responde antes de a janela sumir.

        O que a janela manda ao ser fechada não passa pela guarda: antes, fica sem rede. A que não
        confirma isso no prazo (script travado) fica aberta.
        """
        # por mensagem, e não `new_cdp_session`: essa não vê janela ainda sem a primeira resposta
        # e espera a travada sem limite
        sessoes: dict[str, str] = {}  # janela → sessão
        sem_rede: set[str] = set()  # sessões

        def confirmar(evento: Corpo) -> None:
            resposta = json.loads(evento["message"])
            if resposta.get("id") == 2 and "error" not in resposta:
                sem_rede.add(evento["sessionId"])

        navegador.on("Target.receivedMessageFromTarget", confirmar)
        limite = time.monotonic() + FECHAR_S
        while time.monotonic() < limite:
            alvos = navegador.send("Target.getTargets")["targetInfos"]
            abertas = self.janelas & {alvo["targetId"] for alvo in alvos}
            if not abertas:
                return
            for janela in abertas:
                with suppress(PlaywrightError):  # sumiu entre as chamadas
                    if janela not in sessoes:
                        sessoes[janela] = self._tirar_rede(navegador, janela)
                    elif sessoes[janela] in sem_rede:
                        navegador.send("Target.closeTarget", {"targetId": janela})
            time.sleep(0.05)

    @staticmethod
    def _tirar_rede(navegador: CDPSession, janela: str) -> str:
        """Pede o bloqueio sem esperar por ele; devolve a sessão, que fica até o fim do bloco."""
        sessao: str = navegador.send(
            "Target.attachToTarget", {"targetId": janela, "flatten": False}
        )["sessionId"]
        for pedido in (
            {"id": 1, "method": "Network.enable"},
            {"id": 2, "method": "Network.setBlockedURLs", "params": {"urls": ["*"]}},
        ):
            navegador.send(
                "Target.sendMessageToTarget", {"sessionId": sessao, "message": json.dumps(pedido)}
            )
        return sessao

    def _no_pedido(self, pedido: Request) -> None:
        partes = urlsplit(pedido.url)
        if partes.hostname == _BUS and pedido.method != "OPTIONS":
            self.chamadas += 1
            self.no_ar.add(pedido)
            rota = partes.path.rsplit("/", 1)[-1]
            self.pedidos.append(_Pedido(pedido, rota, _corpo(pedido)))

    def _na_resposta(self, resposta: Response) -> None:
        partes = urlsplit(resposta.url)
        if partes.hostname != _BUS:
            return
        if resposta.status == 429 or resposta.status >= 500:
            self.erro = self.erro or "erro_portal"
        elif resposta.status in (401, 403) and partes.path.rsplit("/", 1)[-1] in _ROTAS:
            self.erro = self.erro or "navegador_sem_login"

    def _no_fim(self, pedido: Request) -> None:
        self.no_ar.discard(pedido)
        for p in self.pedidos:
            if p.request == pedido:
                p.pronto = True

    def _na_queda(self, pedido: Request) -> None:
        self.no_ar.discard(pedido)
        self.pedidos = [p for p in self.pedidos if p.request != pedido]

    def _sem_service_worker(self) -> None:
        """Pedido de um service worker escaparia da guarda."""
        if self.pagina.evaluate("() => Boolean(navigator.serviceWorker?.controller)"):
            raise Falha("formato_novo")

    @contextmanager
    def ligada(self) -> Iterator[None]:
        """Guarda e ouvintes só durante o bloco; no fim a aba volta à tela em que estava."""
        listas._sessao(self.pagina)
        self._sem_service_worker()
        volta, contexto = self.pagina.url, self.pagina.context
        ouvintes: list[tuple[Any, Callable[[Any], None]]] = [
            ("request", self._no_pedido),
            ("response", self._na_resposta),
            ("requestfinished", self._no_fim),
            ("requestfailed", self._na_queda),
        ]
        assert contexto.browser is not None
        navegador = contexto.browser.new_browser_cdp_session()
        try:
            # no contexto: a rota da aba não cobre a janela que ela abre
            contexto.route(_EZZE, self._guardar)
            for evento, ouvinte in ouvintes:
                self.pagina.on(evento, ouvinte)
            self._vigiar_janelas(navegador)
            yield
        finally:
            try:
                self.pagina.goto(volta, wait_until="domcontentloaded")
                # chamada no ar quando a guarda sai seguiria sem passar por ela
                limite = time.monotonic() + ASSENTAR_S
                self.pagina.wait_for_timeout(200)
                while self.no_ar and time.monotonic() < limite:
                    self.pagina.wait_for_timeout(100)
            except PlaywrightError:
                pass  # a falha que interessa é a do bloco
            finally:
                try:
                    self._fechar_janelas(navegador)
                finally:
                    for evento, ouvinte in ouvintes:
                        self.pagina.remove_listener(evento, ouvinte)
                    contexto.unroute(_EZZE, self._guardar)
                    navegador.detach()

    def conferir(self) -> None:
        if self.erro:
            raise Falha(self.erro)
        listas._sessao(self.pagina)
        if time.monotonic() >= self.fim:
            raise _FimDoBloco

    def _gesto(self) -> None:
        """Antes de cada gesto que consulta: ritmo, sessão e esquece os pedidos anteriores."""
        falta = self.ultima + PAUSA_S - time.monotonic()
        if falta > 0:
            self.pagina.wait_for_timeout(falta * 1000)
        self.conferir()
        self._sem_service_worker()
        self.pedidos.clear()

    def _esperar(self, rota: str, confere: Callable[[Corpo], bool]) -> tuple[Corpo, Resposta]:
        """A resposta da chamada feita depois do gesto e com o corpo esperado."""
        limite = time.monotonic() + PRAZO_S
        while True:
            self.conferir()
            iguais = [p for p in self.pedidos if p.rota == rota and confere(p.corpo)]
            if iguais and all(p.pronto for p in iguais):
                resposta = iguais[-1].request.response()
                if resposta is not None:
                    self.ultima = time.monotonic()
                    return iguais[-1].corpo, Resposta(resposta.status, resposta.text())
            if time.monotonic() >= limite:
                raise Falha("tempo_esgotado")
            self.pagina.wait_for_timeout(100)

    def abrir_consulta(self, periodo: Periodo) -> Resposta:
        """Remonta a tela de apólices (como `ler_ezze`) e preenche o período."""
        pagina = self.pagina
        self.periodo = None
        self._gesto()
        if urlsplit(pagina.url).fragment != "/home":
            pagina.evaluate("location.hash='#/home'")
            pagina.wait_for_function("location.hash === '#/home'")
            pagina.get_by_text("Nome corretor(a)", exact=True).first.wait_for(state="hidden")
            self.pedidos.clear()
        pagina.evaluate("location.hash='#/apolices'")
        _, corretoras = self._esperar(_CORRETORAS, lambda _: True)
        datas = pagina.locator("input#search-from")
        for i, dia in enumerate(periodo):
            datas.nth(i).fill(f"{dia:%d/%m/%Y}")
            datas.nth(i).dispatch_event("change")
            datas.nth(i).press("Tab")
        self.periodo = periodo
        return corretoras

    def consultar(
        self,
        opcao: int,
        opcoes: int,
        periodo: Periodo,
        da_corretora: Callable[[str], bool],
        ate: str | None = None,
    ) -> tuple[str, list[Resposta], bool]:
        """CodigoPessoa, páginas de uma corretora e se a tela cortou a lista.

        Com `ate`, para na página dessa apólice.
        """
        pagina = self.pagina
        if self.periodo != periodo:
            self.abrir_consulta(periodo)
        pagina.locator(".corretor-autocomplete .vs__dropdown-toggle").click()
        itens = pagina.locator(".corretor-autocomplete [role=option]")
        itens.first.wait_for()
        if itens.count() != opcoes:
            raise Falha("formato_novo")
        itens.nth(opcao).click()

        def confere(corpo: Corpo) -> bool:
            if not da_corretora(str(corpo.get("CodigoPessoaCorretor"))):
                return False
            if (_dia(corpo.get("DataInicio")), _dia(corpo.get("DataFim"))) != periodo:
                raise Falha("formato_novo")
            return True

        self._gesto()
        pagina.get_by_role("button", name="Consultar", exact=True).click()
        corpo, resposta = self._esperar(_LISTA, confere)
        pessoa = str(corpo["CodigoPessoaCorretor"])
        paginas = [resposta]
        if resposta.status == 400:
            _lista(paginas)  # recusa o 400 que não é "Não existe registro"
            return pessoa, paginas, False
        total = _total_paginas(resposta)
        while len(paginas) < total and not (ate and _tem(paginas[-1], ate)):
            if not self._pagina_seguinte(len(paginas)):
                return pessoa, paginas, True
            paginas.append(self._esperar(_LISTA, confere)[1])
            _total_paginas(paginas[-1])
        return pessoa, paginas, False

    def _pagina_seguinte(self, lida: int) -> bool:
        """Clica na página depois da `lida`; False se o paginador termina nela.

        Provado no portal em 26/12: a resposta anuncia mais páginas do que a tela mostra, e a
        escondida tem apólice. O paginador na tela ainda pode ser o da consulta anterior: o botão só
        vale com a `lida` ativa, também depois da pausa, e o clique só conta se a chamada sair.
        """
        paginador = self.pagina.locator('[class*="pagination" i]')
        botao = paginador.locator("a, button").filter(has_text=re.compile(rf"^\s*{lida + 1}\s*$"))
        ativa = paginador.locator(".page-item.active")
        sem_avancar = paginador.locator(".page-item.disabled").filter(has_text="›")

        def na_lida() -> bool:
            return [t.strip() for t in ativa.all_inner_texts()] == [str(lida)]

        inicio = time.monotonic()
        parado_desde: float | None = None  # a resposta chega antes de a tela se redesenhar
        clicou: float | None = None
        while True:
            self.conferir()
            if clicou and any(p.rota == _LISTA for p in self.pedidos):
                return True
            esperando = clicou and time.monotonic() - clicou < CLIQUE_S
            if not esperando and na_lida() and botao.count():
                self._gesto()
                if na_lida() and botao.count():
                    with suppress(PlaywrightTimeout):  # sumiu com o clique em curso
                        botao.first.click(timeout=CLIQUE_S * 1000)
                    clicou = time.monotonic()
            agora = time.monotonic()
            if sem_avancar.count() and not botao.count() and na_lida():
                parado_desde = parado_desde or agora
                if agora - parado_desde >= CORTE_S:
                    return False
            else:
                parado_desde = None
            if agora - inicio >= PRAZO_S:
                raise Falha("tempo_esgotado")
            self.pagina.wait_for_timeout(100)

    def abrir_apolice(self, pessoa: str, numero: str) -> RespostasApolice:
        """As respostas da apólice, a partir da linha dela na lista já aberta."""
        pagina = self.pagina
        celula = pagina.locator("td").filter(
            has_text=re.compile(rf"^\s*{r'\D*'.join(numero)}\s*$")  # o número pode ter máscara
        )
        linha = pagina.locator("tbody tr").filter(has=celula).first
        linha.wait_for()
        self._gesto()
        self.periodo = None
        alvo = linha.locator("a, button")
        (alvo.first if alvo.count() else linha).click()

        def da_apolice(corpo: Corpo) -> bool:
            return _igual(corpo.get("NumeroApolice"), numero)

        _, detalhe = self._esperar(
            _DETALHE,
            lambda c: da_apolice(c) and _igual(c.get("CodigoPessoaCorretor"), pessoa),
        )
        aba = pagina.get_by_text("ENDOSSO", exact=True).first
        aba.wait_for()
        # sem `_gesto`: as chamadas da abertura ainda contam
        pagina.wait_for_timeout(PAUSA_S * 1000)
        self.conferir()
        aba.click()
        _, endossos = self._esperar(_ENDOSSOS, da_apolice)
        ids = [_inteiro(e.get("IdEndosso")) for e in _itens(endossos, "Endossos")[0]]
        parcelas = {i: self._esperar(_PARCELAS, _do_endosso(i))[1] for i in ids}
        _, corretoras = self._esperar(_LIDERES, da_apolice)
        return RespostasApolice(detalhe, endossos, parcelas, corretoras)


def _tem(resposta: Resposta, numero: str) -> bool:
    return any(i.get("NumeroApolice") == numero for i in _itens(resposta, "Apolices")[0])


def _do_endosso(id_endosso: int) -> Callable[[Corpo], bool]:
    return lambda corpo: _igual(corpo.get("IdEndosso"), str(id_endosso))


@dataclass
class _Consulta:
    """Lista em andamento de uma corretora: cada parte cortada pela tela vira duas metades."""

    periodo: Periodo
    pessoa: str | None = None  # na lista do período, só a primeira resposta diz
    antigas: list[str] | None = None  # as procuradas; None: é a lista do período
    faltam: list[Periodo] = field(default_factory=list)  # a próxima é a última
    partes: dict[Periodo, list[Resposta]] = field(default_factory=dict)
    mostradas: set[str] = field(default_factory=set)  # vistas nas listas cortadas

    def __post_init__(self) -> None:
        self.faltam.append(self.periodo)

    def dividir(self, paginas: list[Resposta]) -> None:
        ini, fim = self.faltam[-1]
        if ini == fim:
            raise Falha("paginacao_incompleta")
        self.mostradas.update(_paginas(paginas, _total_paginas(paginas[0])))
        meio = ini + (fim - ini) // 2
        self.faltam[-1:] = [(meio + timedelta(days=1), fim), (ini, meio)]


@dataclass
class Rodada:
    """O que já foi lido. Só muda com um passo inteiro: o bloco seguinte retoma daqui."""

    periodo: Periodo
    conhecidas: Conhecidas
    teto: int = TETO
    corretoras: Resposta | None = None
    codigos: dict[str, str] = field(default_factory=dict)
    # na ordem das opções da tela; cada uma pode vir em partes do período
    listas: dict[str, dict[Periodo, list[Resposta]]] = field(default_factory=dict)
    consulta: _Consulta | None = None  # dividida e ainda sem todas as partes
    onde: dict[str, tuple[str, Periodo]] = field(default_factory=dict)  # apólice → onde aparece
    # (corretora, apólice) das antigas a refazer que já foram procuradas
    procuradas: set[tuple[str, str]] = field(default_factory=set)
    apolices: dict[str, RespostasApolice] = field(default_factory=dict)
    chamadas: int = 0
    blocos: int = 0
    incompleta: bool = False
    seguidas: int = 0  # tentativas perdidas do passo em curso, também entre blocos
    repetidas: int = 0
    tela: _Tela | None = None  # a do bloco em curso
    erro: str | None = None  # causa já sabida, se soltar o Chrome também falhar
    encerrada: bool = False  # daqui em diante um sinal não interrompe: falta gravar o pacote

    def interromper(self, *_: object) -> None:
        """SIGTERM ou SIGINT. No bloco, só avisa a tela: a aba ainda tem de voltar."""
        if self.encerrada:
            return
        if self.tela:
            self.tela.erro = self.tela.erro or "interrompida"
        else:
            self.encerrada = True
            self.erro = "interrompida"
            raise Falha(self.erro)

    def _antigas(self) -> list[str]:
        """A refazer e fora da lista do período."""
        return [n for n in self.conhecidas.refazer if n not in self.onde]

    def _a_procurar(self) -> tuple[str, list[str]] | None:
        """Corretora e antigas a procurar nela: primeiro na que listou cada uma, depois em todas."""
        antigas = self._antigas()
        for so_na_que_listou in (True, False):
            for pessoa in self.listas:
                alvo = [
                    n
                    for n in antigas
                    if (pessoa, n) not in self.procuradas
                    and not (
                        so_na_que_listou
                        and self.conhecidas.apolices[n].listada_em != self.codigos[pessoa]
                    )
                ]
                if alvo:
                    return pessoa, alvo
        return None

    def _a_abrir(self) -> str | None:
        """Primeiro as novas, depois as que são para refazer."""
        refazer = dict.fromkeys(self.conhecidas.refazer)
        novas = (n for n in self.onde if n not in self.conhecidas.apolices)
        fila = (*novas, *(n for n in refazer if n in self.onde))
        return next((n for n in fila if n not in self.apolices), None)

    def _falta(self, chamadas: int) -> bool:
        """Ainda há passo a dar? O teto só corta aqui: entre apólices ou partes de uma lista."""
        if self.consulta is None:
            if self.corretoras is None or len(self.listas) < len(self.codigos):
                return True
            if self._a_abrir() is None and self._a_procurar() is None:
                return False
        self.incompleta = chamadas >= self.teto
        return not self.incompleta

    def _passo(self, tela: _Tela) -> None:
        """Uma lista (ou parte dela) ou uma apólice."""
        if self.corretoras is None:
            corretoras = tela.abrir_consulta(self.periodo)
            self.codigos, self.corretoras = _corretoras(corretoras), corretoras
        if self.consulta is not None:
            self._ler_parte(tela, self.consulta)
            return
        if len(self.listas) < len(self.codigos):
            self._ler_parte(tela, _Consulta(self.periodo))
            return

        numero = self._a_abrir()
        if numero is not None:
            pessoa, periodo = self.onde[numero]
            _, paginas, _ = tela.consultar(
                list(self.listas).index(pessoa),
                len(self.codigos),
                periodo,
                lambda p: p == pessoa,
                ate=numero,
            )
            if paginas[-1].status != 200 or not _tem(paginas[-1], numero):
                raise Falha("resposta_faltando")
            respostas = tela.abrir_apolice(pessoa, numero)
            _apolice(numero, respostas, self.codigos)  # recusa já, não no fim da rodada
            self.apolices[numero] = respostas
            return

        procura = self._a_procurar()
        if procura is None:
            return
        pessoa, alvo = procura
        dias = [self.conhecidas.apolices[n].emissao for n in alvo]
        self._ler_parte(tela, _Consulta((min(dias), max(dias)), pessoa, alvo))

    def _ler_parte(self, tela: _Tela, consulta: _Consulta) -> None:
        """Lê a próxima parte da lista; com a última, a lista está completa."""
        pessoas = list(self.listas)

        def da_corretora(pessoa: str) -> bool:
            # qual corretora é cada opção da tela, quem diz é o corpo da chamada
            if consulta.pessoa is None:
                return pessoa in self.codigos and pessoa not in self.listas
            return pessoa == consulta.pessoa

        parte = consulta.faltam[-1]
        pessoa, paginas, cortada = tela.consultar(
            pessoas.index(consulta.pessoa) if consulta.pessoa in self.listas else len(pessoas),
            len(self.codigos),
            parte,
            da_corretora,
        )
        consulta.pessoa = pessoa
        if cortada:
            consulta.dividir(paginas)
            self.consulta = consulta
            return
        lidas = _lista(paginas)
        partes = {**consulta.partes, parte: paginas}
        if (
            len(consulta.faltam) == 1
            and consulta.mostradas - _lista(partes, consulta.periodo).keys()
        ):
            raise Falha("paginacao_incompleta")  # as metades perderam apólice
        consulta.partes = partes
        consulta.faltam.pop()
        antigas = None if consulta.antigas is None else set(self._antigas())
        for listada in lidas:
            if antigas is None or listada in antigas:
                self.onde.setdefault(listada, (pessoa, parte))
        self.consulta = consulta if consulta.faltam else None
        if consulta.faltam:
            return
        if consulta.antigas is None:
            self.listas[pessoa] = partes
        else:
            self.procuradas.update((pessoa, n) for n in consulta.antigas)

    def _repetir(self, tela: _Tela, erro: Exception) -> None:
        """Conta a tentativa perdida e manda remontar a tela; levanta o que não se repete."""
        if tela.erro or (isinstance(erro, Falha) and str(erro) != "tempo_esgotado"):
            raise erro
        self.seguidas += 1
        if self.seguidas >= TENTATIVAS or self.repetidas >= REPETICOES:
            raise Falha("tempo_esgotado") from None
        self.repetidas += 1
        # sem a tela remontada, o que ficou da tentativa perdida poderia valer
        tela.periodo = None

    def bloco(self, pagina: Page, inicio: float) -> bool:
        """Trabalha até o fim do bloco; True quando a rodada acabou."""
        self.blocos += 1
        self.tela = tela = _Tela(pagina, inicio + FIM_DO_BLOCO_S)
        passos, perdidas, falta = 0, 0, True
        try:
            with tela.ligada():
                while falta and (not passos or time.monotonic() - inicio < ULTIMO_PASSO_S):
                    try:
                        self._passo(tela)
                    except (Falha, PlaywrightTimeout) as erro:
                        self._repetir(tela, erro)
                        perdidas += 1
                        if self.corretoras is None:
                            continue
                    else:
                        self.seguidas = 0
                        passos += 1
                    falta = self._falta(self.chamadas + tela.chamadas)
        except Exception as erro:
            # a tela pode ter sumido por causa da guarda, ou o driver pelo sinal: a causa vem antes
            if tela.erro:
                raise Falha(tela.erro) from None
            if not isinstance(erro, _FimDoBloco):
                raise
            if not passos and not perdidas:  # repetir daria no mesmo
                raise Falha("tempo_esgotado") from None
        finally:
            self.erro = tela.erro
            self.chamadas += tela.chamadas
            self.tela = None
        if tela.erro:
            raise Falha(tela.erro)
        return not falta

    def ler(self) -> None:
        while True:
            with listas.trava_chrome():
                acabou = listas.ler_na_aba("ezze", partial(self.bloco, inicio=time.monotonic()))
            if acabou:
                return
            time.sleep(ENTRE_BLOCOS_S)

    def pacote(self) -> dict[str, Any]:
        assert self.corretoras is not None
        ini, fim = self.periodo
        listas_lidas, cortada = dict(self.listas), self.consulta
        if cortada and cortada.pessoa and cortada.antigas is None:
            listas_lidas[cortada.pessoa] = cortada.partes  # o teto parou a divisão
        pacote = montar_pacote(
            self.corretoras,
            listas_lidas,
            self.apolices,
            conhecidas=self.conhecidas.apolices.keys(),
            crm_tem_apolice=any(ini <= c.emissao <= fim for c in self.conhecidas.apolices.values()),
            incompleta=self.incompleta,
            periodo=self.periodo,
            listas_cortadas=cortada is not None and cortada.antigas is None,
        )
        return {
            **pacote,
            # com o teto, quem não foi achada pode só não ter sido procurada
            "refazer_nao_encontradas": [] if self.incompleta else self._antigas(),
            # fora do período, `listadas` não diz em qual corretora ela está
            "refazer_encontradas": {
                n: self.codigos[pessoa]
                for n, (pessoa, _) in self.onde.items()
                if n not in pacote["listadas"]
            },
        }


def _hoje() -> date:
    return datetime.now(FUSO).date()


def _guardar(pacote: dict[str, Any], agora: datetime) -> None:
    """Escrita atômica (0600, pasta 0700); apaga os pacotes de mais de 30 dias."""
    PASTA.mkdir(parents=True, mode=0o700, exist_ok=True)
    PASTA.chmod(0o700)
    corte = (agora - timedelta(days=DIAS_GUARDADOS)).timestamp()
    for antigo in PASTA.glob("ezze_*.json*"):  # inclui rascunho de processo que caiu
        if antigo.lstat().st_mtime < corte:
            antigo.unlink(missing_ok=True)
    destino = PASTA / f"ezze_{agora:%Y%m%dT%H%M%S%f}.json"
    with NamedTemporaryFile(dir=PASTA, prefix=f"{destino.name}.", delete=False) as temporario:
        rascunho = Path(temporario.name)
        try:
            temporario.write(json.dumps(pacote, ensure_ascii=False).encode())
            temporario.flush()
            os.fsync(temporario.fileno())
            rascunho.replace(destino)
        finally:
            rascunho.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.ezze.leitura")
    parser.add_argument("--conhecidas", type=Path, help="apólices que o CRM já tem (JSON, 0600)")
    parser.add_argument("--teto", type=int, default=TETO, help="chamadas por rodada")
    args = parser.parse_args(argv)
    hoje = _hoje()
    periodo = ((hoje.replace(day=1) - timedelta(days=1)).replace(day=1), hoje)
    rodada = Rodada(periodo, Conhecidas(), args.teto)
    dados: dict[str, Any] = {}
    falha: str | None = None
    sinais = (signal.SIGTERM, signal.SIGINT)
    antes = [signal.signal(s, rodada.interromper) for s in sinais]
    try:
        rodada.conhecidas = ler_conhecidas(args.conhecidas)
        rodada.ler()
        dados = rodada.pacote()
    except (Falha, FalhaLista) as erro:
        falha = str(erro)
    except Exception:  # a mensagem pode ter conteúdo do portal: sai só o código
        falha = rodada.erro or "falha_na_coleta"
    rodada.encerrada = True
    agora = datetime.now(UTC)
    cabecalho = {
        "versao": 1,
        "falha": falha,
        "coletada_em": agora.isoformat(),
        "periodo_ini": periodo[0].isoformat(),
        "periodo_fim": periodo[1].isoformat(),
    }
    codigo = falha or ("incompleta" if rodada.incompleta else "ok")
    try:
        _guardar({**cabecalho, **dados}, agora)
    except OSError:
        falha = codigo = "falha_no_arquivo"
    apolices = dados.get("apolices", {}).values()
    resumo = {
        "codigo": codigo,
        "corretoras": len(rodada.listas),
        "listadas": len(dados.get("listadas", {})),
        "apolices": len(apolices),
        "endossos": sum(len(a["endossos"]) for a in apolices),
        "a_conferir": sum(bool(a["a_conferir"]) for a in apolices),
        "nao_encontradas": len(dados.get("refazer_nao_encontradas", [])),
        "chamadas": rodada.chamadas,
        "blocos": rodada.blocos,
        "repetidas": rodada.repetidas,
    }
    print(json.dumps(resumo))
    for sinal, anterior in zip(sinais, antes, strict=True):
        signal.signal(sinal, anterior)
    return 1 if falha else 0


if __name__ == "__main__":
    raise SystemExit(main())
