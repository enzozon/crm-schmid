"""Toda guarda de rede (`.route`) precisa lidar com service worker (#611).

`page.route` não vê pedido feito pelo service worker da página; `context.route` vê, mas a regra
vale para as duas, porque sem o worker não há o que escapar. Quem abre o próprio contexto usa
`service_workers="block"`; quem usa o Chrome dos robôs (CDP) ou recebe a página de fora confere
`navigator.serviceWorker?.controller` e para. A regra é lida na árvore sintática.
"""

import ast
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import Page

from app.robos import canario

_RAIZ = Path(__file__).resolve().parents[2]
_EXCECOES = {
    "bots/zurich/src/bot_zurich/portal.py": "PortalPlaywright recebe a página e não tem chamador",
}
_CONTEXTOS = {"new_context", "launch_persistent_context"}
_NAVEGADORES = {"browser", "navegador"}


def violacoes(fonte: str, arquivo: str) -> list[str]:
    # shortcut: olha o módulo inteiro e nomes usuais; guarda e contexto em módulos separados
    # ou navegador com outro nome pedem análise de fluxo.
    chamadas = [
        (no, no.func)
        for no in ast.walk(ast.parse(fonte))
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute)
    ]
    guardas = [no for no, f in chamadas if f.attr == "route" and len(no.args) >= 2]
    if not guardas:
        return []
    erros = []
    contextos = 0
    for no, f in chamadas:
        if f.attr in _CONTEXTOS:
            contextos += 1
            if not any(
                k.arg == "service_workers"
                and isinstance(k.value, ast.Constant)
                and k.value.value == "block"
                for k in no.keywords
            ):
                erros.append(
                    f'{arquivo}:{no.lineno}: {f.attr} sem service_workers="block"; acrescente'
                )
        dono = f.value
        nome = getattr(dono, "id", getattr(dono, "attr", None))
        if f.attr == "new_page" and nome in _NAVEGADORES:
            erros.append(
                f"{arquivo}:{no.lineno}: new_page direto no navegador; abra antes "
                'new_context(service_workers="block")'
            )
    cdp = [no for no, f in chamadas if f.attr == "connect_over_cdp"]
    confere = any(
        f.attr == "evaluate"
        and no.args
        and isinstance(no.args[0], ast.Constant)
        and "serviceWorker?.controller" in str(no.args[0].value)
        for no, f in chamadas
    )
    if (cdp or not contextos) and not confere:
        linha = (cdp or guardas)[0].lineno
        erros.append(
            f"{arquivo}:{linha}: guarda em aba do CDP ou recebida de fora sem conferir service "
            "worker; pare se page.evaluate('() => Boolean(navigator.serviceWorker?.controller)')"
        )
    return erros


def _modulos() -> Iterator[tuple[str, str]]:
    pastas = [_RAIZ / "backend/app", *_RAIZ.glob("bots/*/src")]
    for pasta in pastas:
        for caminho in sorted(pasta.rglob("*.py")):
            yield caminho.relative_to(_RAIZ).as_posix(), caminho.read_text(encoding="utf-8")


def test_toda_guarda_de_rede_lida_com_service_worker() -> None:
    erros = {nome: violacoes(fonte, nome) for nome, fonte in _modulos()}
    fora = [e for nome, lista in erros.items() if nome not in _EXCECOES for e in lista]
    assert not fora, "\n".join(fora)
    sobrando = [nome for nome in _EXCECOES if not erros.get(nome)]
    assert not sobrando, f"exceção sem uso, tire da lista: {sobrando}"


_GUARDA = "\ncontexto.route('**/*', guarda)\n"
_CONFERE = "page.evaluate('() => Boolean(navigator.serviceWorker?.controller)')"
_CDP = "navegador = pw.chromium.connect_over_cdp(url)"


@pytest.mark.parametrize(
    "ruim",
    [
        "contexto = navegador.new_context()",
        "contexto = navegador.new_context(service_workers='allow')",
        "contexto = pw.chromium.launch_persistent_context(pasta)",
        "a = navegador.new_context(service_workers='block')\npage = navegador.new_page()",
        _CDP,
        _CDP + "\n'navigator.serviceWorker?.controller'",
        "page = recebida",
    ],
)
def test_regra_acusa_codigo_ruim(ruim: str) -> None:
    erros = violacoes(ruim + _GUARDA, "robo.py")
    assert erros and all(e.startswith("robo.py:") for e in erros)


@pytest.mark.parametrize(
    "bom",
    ["contexto = navegador.new_context(service_workers='block')", f"{_CDP}\n{_CONFERE}"],
)
def test_regra_aceita_codigo_bom(bom: str) -> None:
    assert violacoes(bom + _GUARDA, "robo.py") == []


_PAGINA = b"""<!doctype html><script>
navigator.serviceWorker.register('/sw.js');
navigator.serviceWorker.ready.then(r => r.active.postMessage('grave'));
</script>"""
_SW = b"""self.addEventListener('message', e =>
  e.waitUntil(fetch('/gravar', {method: 'POST', body: 'ficticio'})));"""


@pytest.mark.navegador
def test_canario_nao_deixa_service_worker_gravar(monkeypatch: pytest.MonkeyPatch) -> None:
    pedidos: list[str] = []

    class Portal(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            pedidos.append(self.path)
            sw = self.path == "/sw.js"
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript" if sw else "text/html")
            self.end_headers()
            self.wfile.write(_SW if sw else _PAGINA)

        def do_POST(self) -> None:
            pedidos.append(self.path)
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_: object) -> None:
            pass

    def esperar(page: Page, _: tuple[str, ...]) -> list[str]:
        page.wait_for_timeout(2_000)  # tempo de o service worker ativar e gravar
        return []

    monkeypatch.setattr(canario, "seletores_faltando", esperar)
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Portal)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        canario.verificar_no_navegador(f"http://127.0.0.1:{servidor.server_port}/", "test")()
    finally:
        servidor.shutdown()
        servidor.server_close()
    # a guarda no contexto já barra o POST; o bloqueio impede o service worker de existir
    assert "/gravar" not in pedidos
    assert "/sw.js" not in pedidos
