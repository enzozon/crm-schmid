"""Canário somente de leitura da entrada pública Zurich; nunca envia CNPJ."""
import argparse
import json
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from playwright.sync_api import Page, Route, expect, sync_playwright

URL = "https://espacoparceiros.zurich.com.br/"
SELETORES = {
    "abrir": "#btnNewBroker",
    "cnpj": '#formNewCadastro input[data-bind^="value: CPFCNPJ,"]',
    "protocolo": '#formNewCadastro input[data-bind="value: NumProtocolo"]',
    "consultar": '#formNewCadastro button[data-bind="click: ValidarNovoCorretor"]',
}


def sondar_entrada(page: Page, url: str = URL) -> dict[str, Any]:
    destino = urlsplit(url)
    local = destino.hostname in {"localhost", "127.0.0.1", "::1"}
    if destino.username or destino.password or (
        not local and (
            destino.scheme != "https"
            or destino.hostname != "espacoparceiros.zurich.com.br"
        )
    ) or destino.scheme not in {"http", "https"}:
        raise ValueError("url_nao_permitida")

    def proteger(route: Route) -> None:
        alvo = urlsplit(route.request.url)
        # Nenhum POST/PUT/DELETE nem requisição de outra origem.
        if route.request.method == "GET" and (
            alvo.scheme, alvo.hostname, alvo.port
        ) == (destino.scheme, destino.hostname, destino.port):
            route.continue_()
        else:
            route.abort()

    page.context.route("**/*", proteger)
    # WebSocket não passa por route(): fecha sem nunca ligar ao servidor.
    page.context.route_web_socket(re.compile(""), lambda ws: ws.close())
    page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    if urlsplit(page.url).hostname != destino.hostname:
        raise ValueError("redirecionamento_nao_permitido")
    cookies = page.locator("#onetrust-reject-all-handler")
    if cookies.is_visible():
        cookies.click()
    page.locator(SELETORES["abrir"]).click(timeout=15_000)
    for nome in ("cnpj", "protocolo", "consultar"):
        locator = page.locator(SELETORES[nome])
        if locator.count() != 1:
            raise ValueError("entrada_ambigua")
        expect(locator).to_be_visible()
    return {
        "resultado": "entrada_confirmada",
        "observado_em": datetime.now(UTC).isoformat(),
        "host": destino.hostname,
        "cadastro_homologado": False,
        "gravacoes_realizadas": False,
        "seletores": SELETORES,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            contexto = browser.new_context(service_workers="block", accept_downloads=False)
            resultado = sondar_entrada(contexto.new_page())
        finally:
            browser.close()
    print(json.dumps(resultado, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

