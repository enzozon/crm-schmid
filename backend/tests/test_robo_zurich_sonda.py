"""Sonda da entrada pública da Zurich contra uma página falsa local (spec 036, regra 10)."""

from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any

import pytest
from bot_zurich.sonda import sondar_entrada
from playwright.sync_api import sync_playwright

from tests.test_robo_excelsior import chromium as chromium

PAGINA = """<!doctype html><title>Entrada fictícia</title>
<button id="btnNewBroker" onclick="formNewCadastro.hidden = false">Novo</button>
<form id="formNewCadastro" hidden>
  <input data-bind="value: CPFCNPJ, enable: true"><input data-bind="value: NumProtocolo">
  <button type="button" data-bind="click: ValidarNovoCorretor">Consultar</button>
</form>
<script>
  window.tentativas = {};
  const anota = (nome, pedido) => pedido.then(
    () => { tentativas[nome] = "passou"; }, () => { tentativas[nome] = "barrado"; });
  anota("mesma_origem", fetch("/dados"));
  anota("post", fetch("/gravar", { method: "POST", body: "x" }));
  anota("outra_origem", fetch("OUTRA/externo", { mode: "no-cors" }));
  new WebSocket("ws://" + location.host + "/ws").onclose = () => { tentativas.ws = "fechado"; };
</script>"""


class Falsa(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Manipulador)
        self.recebidas: list[str] = []
        self.pagina = b""
        Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class Manipulador(BaseHTTPRequestHandler):
    server: Falsa

    def log_message(self, *args: Any) -> None: ...

    def responder(self) -> None:
        self.server.recebidas.append(f"{self.command} {self.path}")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(self.server.pagina)))
        self.end_headers()
        self.wfile.write(self.server.pagina)

    do_GET = do_POST = responder


@pytest.fixture
def servidores() -> Iterator[tuple[Falsa, Falsa]]:
    site, outra = Falsa(), Falsa()
    site.pagina = PAGINA.replace("OUTRA", outra.url).encode()
    yield site, outra
    for servidor in (site, outra):
        servidor.shutdown()
        servidor.server_close()


def test_sonda_so_deixa_passar_get_do_proprio_site(
    chromium: None, servidores: tuple[Falsa, Falsa]
) -> None:
    site, outra = servidores
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(headless=True)
        try:
            page = navegador.new_context(service_workers="block").new_page()
            assert sondar_entrada(page, site.url)["resultado"] == "entrada_confirmada"
            page.wait_for_function("Object.keys(tentativas).length === 4", timeout=15_000)
            tentativas = page.evaluate("tentativas")
        finally:
            navegador.close()
    assert tentativas == {
        "mesma_origem": "passou",
        "post": "barrado",
        "outra_origem": "barrado",
        "ws": "fechado",
    }
    # o navegador pede /favicon.ico por conta própria
    assert set(site.recebidas) - {"GET /favicon.ico"} == {"GET /", "GET /dados"}
    assert outra.recebidas == []
