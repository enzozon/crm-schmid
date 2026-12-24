"""Navegador próprio do bot: perfil persistente do Chromium e guarda de rede.

A guarda deixa o bot só ler: aborta PUT/PATCH/DELETE e qualquer requisição com `mutation`
GraphQL. A exceção é a janela de login (`Guarda.login()`), em que a entrada pode ser uma mutation.
"""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from playwright.sync_api import Page, Route, sync_playwright

from bot_youse_renda.config import Config

_MUTATION = re.compile(r"\bmutation\b")
_ESCRITA = frozenset({"PUT", "PATCH", "DELETE"})


@dataclass
class Guarda:
    bloqueadas: list[str] = field(default_factory=list)  # só "MÉTODO motivo", sem URL nem corpo
    _login: bool = False

    @contextmanager
    def login(self) -> Iterator[None]:
        self._login = True
        try:
            yield
        finally:
            self._login = False

    def decidir(self, metodo: str, corpo: str | None) -> str | None:
        """Devolve o motivo do bloqueio, ou `None` para deixar passar."""
        if metodo in _ESCRITA:
            return "escrita"
        if metodo == "POST" and corpo and _MUTATION.search(corpo) and not self._login:
            return "mutation"
        return None

    def __call__(self, route: Route) -> None:
        pedido = route.request
        try:
            corpo = pedido.post_data
        except UnicodeDecodeError:
            corpo = None
        motivo = self.decidir(pedido.method, corpo)
        if motivo is None:
            route.continue_()
        else:
            self.bloqueadas.append(f"{pedido.method} {motivo}")
            route.abort("blockedbyclient")


@contextmanager
def abrir(config: Config) -> Iterator[tuple[Page, Guarda]]:
    """Abre o perfil persistente (cria a pasta se preciso) com downloads e a guarda ligados."""
    config.perfil.mkdir(parents=True, exist_ok=True)
    guarda = Guarda()
    with sync_playwright() as pw:
        contexto = pw.chromium.launch_persistent_context(
            user_data_dir=str(config.perfil),
            headless=config.headless,
            executable_path=str(config.navegador) if config.navegador else None,
            accept_downloads=True,
            locale="pt-BR",
            timezone_id="America/Sao_Paulo",
        )
        try:
            contexto.set_default_timeout(config.timeout_ms)
            contexto.route("**/*", guarda)
            pagina = contexto.pages[0] if contexto.pages else contexto.new_page()
            yield pagina, guarda
        finally:
            contexto.close()
