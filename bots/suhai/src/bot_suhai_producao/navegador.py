"""Navegador próprio do bot: perfil persistente do Chromium e guarda de rede.

A guarda deixa o bot só ler: fora GET, HEAD e OPTIONS, tudo é abortado, menos uma lista
fechada de POSTs que a tela precisa. Na dúvida, bloqueia. Nada aqui disfarça a automação.
"""

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import Page, Route, WebSocketRoute, sync_playwright

from bot_suhai_producao.config import Config

_LEITURA = frozenset({"GET", "HEAD", "OPTIONS"})
# caminhos em minúsculas: a comparação não diferencia maiúsculas
_SEMPRE = frozenset(
    {
        "/api/painelnegocios/getallpropostasdia",
        "/api/grupoacesso/getpermissaotelalogin",
        "/api/usuario/getusuarioconformidade",
    }
)
_LOGIN = "/api/autorizacao/login"
_CALIBRACAO = "/api/painelnegocios/getrelatoriopropostascsv"
# o reCAPTCHA é o único destino fora do portal
_HOST_RECAPTCHA = "www.google.com"
_PREFIXO_RECAPTCHA = "/recaptcha/"
# no reCAPTCHA vale o prefixo, então nada que possa levar para fora dele
_SUSPEITOS = ("..", "//", "%", "\\")
# A rota não vê pedidos feitos na saída da página (quem barra é `Guarda.vigiar`). Isto tira os
# envios feitos para sobreviver a ela, e o `window.close`: fechar a página derruba a vigia e
# solta o que ela segurava. Só restringe escritas, não disfarça a automação, e o que é recusado
# aqui nem vira pedido: não aparece em `bloqueadas`.
_SEM_ENVIO_NA_SAIDA = """
(() => {
  Navigator.prototype.sendBeacon = () => false;
  delete window.fetchLater;
  window.close = () => {};
  const buscar = window.fetch.bind(window);
  window.fetch = async (entrada, opcoes) => {
    const pedido = new Request(entrada, opcoes);
    return buscar(pedido.keepalive ? new Request(pedido, {keepalive: false}) : pedido);
  };
})();
"""


@dataclass
class Guarda:
    host: str  # host do portal, com a porta se houver
    bloqueadas: list[str] = field(default_factory=list)  # "MÉTODO caminho", sem query nem corpo
    login_saiu: bool = False  # a janela de login atual (ou a última) já deixou o envio passar
    _login: bool = False
    _calibracao: bool = False
    _vigiadas: set[Page] = field(default_factory=set)

    @contextmanager
    def login(self) -> Iterator[None]:
        """Deixa passar um único envio de login."""
        self.login_saiu = False
        self._login = True
        try:
            yield
        finally:
            self._login = False

    @contextmanager
    def calibracao(self) -> Iterator[None]:
        self._calibracao = True
        try:
            yield
        finally:
            self._calibracao = False

    def decidir(self, metodo: str, url: str) -> bool:
        """`True` deixa passar; `False` bloqueia e registra."""
        # Aceito: a rota não vê o segundo salto de um 307/308 dado por um caminho liberado.
        if metodo in _LEITURA or (metodo == "POST" and self._post_liberado(url)):
            return True
        self._registrar(metodo, url)
        return False

    def _post_liberado(self, url: str) -> bool:
        try:
            partes = urlsplit(url)
        except ValueError:
            return False
        if partes.scheme not in ("http", "https") or not url.isascii():
            return False
        host, caminho = partes.netloc.lower(), partes.path.lower()
        if host == _HOST_RECAPTCHA:
            return caminho.startswith(_PREFIXO_RECAPTCHA) and not any(
                trecho in caminho for trecho in _SUSPEITOS
            )
        if host != self.host.lower():
            return False
        if caminho == _LOGIN and self._login and not self.login_saiu:
            self.login_saiu = True
            return True
        return caminho in _SEMPRE or (self._calibracao and caminho == _CALIBRACAO)

    def _registrar(self, metodo: str, url: str) -> None:
        try:
            caminho = urlsplit(url).path
        except ValueError:
            caminho = "?"
        self.bloqueadas.append(f"{metodo} {caminho}")

    def __call__(self, route: Route) -> None:
        pedido = route.request
        if self.decidir(pedido.method, pedido.url):
            route.continue_()
        else:
            route.abort("blockedbyclient")

    def vigiar(self, page: Page) -> None:
        """Decide os pedidos que o Playwright não entrega à rota.

        Na saída da página o Chromium anuncia o pedido sem `networkId`, e o Playwright manda
        seguir sem consultar a rota. Uma segunda sessão de interceptação também segura cada
        pedido, e ele só sai quando as duas deixam: não depende de quem chega antes.

        Fica de fora só a escrita feita na saída de: página fechada por `page.close()` ou por
        janela de outro site; popup que sai antes de esta sessão ligar; iframe de outro site
        em processo próprio (no portal, só o do reCAPTCHA). O bot não fecha páginas nem abre
        popups; fechar isso pediria um proxy local que decidisse por método e caminho.
        """

        if page in self._vigiadas:  # uma segunda sessão decidiria cada pedido duas vezes
            return

        def pausado(evento: dict[str, Any]) -> None:
            alvo, pedido = {"requestId": evento["requestId"]}, evento["request"]
            try:
                # com `networkId`, a decisão (e o registro) é da rota
                if "networkId" in evento or self.decidir(pedido["method"], pedido["url"]):
                    cdp.send("Fetch.continueRequest", alvo)
                else:
                    cdp.send("Fetch.failRequest", {**alvo, "errorReason": "BlockedByClient"})
            except ErroPlaywright:  # o pedido já morreu com a página
                pass

        try:
            cdp = page.context.new_cdp_session(page)
            cdp.on("Fetch.requestPaused", pausado)
            cdp.send("Fetch.enable")
            self._vigiadas.add(page)
        except ErroPlaywright:
            if not page.is_closed():  # na página principal, `abrir` falha: sem vigia, não segue
                raise

    def fechar_websocket(self, ws: WebSocketRoute) -> None:
        """O portal não usa WebSocket: nenhum chega a conectar no servidor."""
        self._registrar("WS", ws.url)
        ws.close()


@contextmanager
def abrir(config: Config) -> Iterator[tuple[Page, Guarda]]:
    """Abre o perfil persistente (cria a pasta se preciso) com a guarda ligada."""
    config.perfil.mkdir(parents=True, exist_ok=True)
    guarda = Guarda(urlsplit(config.url_base).netloc)
    with sync_playwright() as pw:
        contexto = pw.chromium.launch_persistent_context(
            user_data_dir=str(config.perfil),
            headless=config.headless,
            executable_path=str(config.navegador) if config.navegador else None,
            accept_downloads=False,
            locale="pt-BR",
            timezone_id="America/Sao_Paulo",
            viewport={"width": 1366, "height": 900},  # abaixo de 700 px vira a tela de celular
            service_workers="block",  # um service worker faria pedidos por fora da guarda
            args=["--disable-shared-workers"],  # idem: a rota não vê o que um shared worker pede
        )
        try:
            contexto.set_default_timeout(config.timeout_ms)
            contexto.route("**/*", guarda)
            contexto.add_init_script(_SEM_ENVIO_NA_SAIDA)
            contexto.route_web_socket("**/*", guarda.fechar_websocket)
            # a primeira é criada antes do ouvinte e vigiada aqui, antes de ser entregue
            abertas = contexto.pages or [contexto.new_page()]
            contexto.on("page", guarda.vigiar)  # as que o portal abrir
            for aberta in [*abertas, *contexto.pages]:
                guarda.vigiar(aberta)
            pagina = abertas[0]
            # Nada pode chamar `page.close()`: fechar solta os pedidos que a guarda segura.
            yield pagina, guarda
        finally:
            with suppress(ErroPlaywright):  # falha ao fechar não troca o desfecho da rodada
                contexto.close()
