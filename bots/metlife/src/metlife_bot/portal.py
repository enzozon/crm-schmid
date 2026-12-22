"""Prévia exclusivamente local. Não disponibiliza operação de cadastro ou upload."""

from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from metlife_bot.modelos import SnapshotMetlife
from metlife_bot.previa import Previa, preparar
from metlife_bot.seletores import CAMPOS_PJ, CONTROLADORES

# Só muda por PR, depois da homologação: nenhum JSON, flag ou variável libera a URL real.
PORTAL_REAL_HOMOLOGADO = False


class PortalMetlife:
    def __init__(self, url: str):
        partes = urlsplit(url)
        if (
            partes.scheme != "http"
            or partes.hostname not in {"127.0.0.1", "::1"}
            or partes.username
            or partes.password
            or partes.query
            or partes.fragment
        ):
            raise ValueError("url_local_obrigatoria")
        self.url = url
        self.destino = (partes.scheme, partes.netloc, partes.path or "/")

    def preencher(self, snapshot: SnapshotMetlife) -> Previa:
        preparar(snapshot)
        if not set(snapshot.dados_pj) <= CAMPOS_PJ:
            raise ValueError("campo_desconhecido")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                context = browser.new_context(service_workers="block", accept_downloads=False)

                def guardar(route):
                    request = route.request
                    p = urlsplit(request.url)
                    # Apenas o documento inicial, sem consultas, recursos ou efeitos laterais.
                    if (
                        request.method == "GET"
                        and request.is_navigation_request()
                        and request.resource_type == "document"
                        and (p.scheme, p.netloc, p.path or "/") == self.destino
                        and not p.query
                    ):
                        route.continue_()
                    else:
                        route.abort()

                context.route("**/*", guardar)
                context.route_web_socket("**/*", lambda ws: ws.close())
                page = context.new_page()
                page.set_default_timeout(3000)
                page.goto(self.url, wait_until="load")
                return preencher_pagina(page, snapshot)
            finally:
                browser.close()


def preencher_pagina(page, snapshot: SnapshotMetlife) -> Previa:
    previa = preparar(snapshot)
    if not set(snapshot.dados_pj) <= CAMPOS_PJ:
        raise ValueError("campo_desconhecido")
    page.locator("#linkPJ").click()
    lidos = {}
    for campo, valor in previa.campos.items():
        if campo not in CAMPOS_PJ | CONTROLADORES:
            raise ValueError("campo_desconhecido")
        locator = page.locator("#" + campo)
        if locator.count() != 1:
            raise ValueError("layout_mudou")
        tipo = locator.evaluate("(el) => el.tagName")
        if tipo == "SELECT":
            if campo.startswith("PJ_controlador_pep_"):
                opcao = locator.locator(f'option[value="{valor}"]')
                if opcao.count() != 1 or opcao.inner_text().strip() != (
                    "Sim" if valor == "1" else "Não"
                ):
                    raise ValueError("opcao_alterada")
                locator.select_option(value=str(valor))
                lidos[campo] = locator.input_value()
            else:
                opcoes = locator.locator("option").all_text_contents()
                if opcoes.count(str(valor)) != 1:
                    raise ValueError("opcao_alterada")
                # Índice evita ambiguidade das faixas com value vazio.
                locator.select_option(index=opcoes.index(str(valor)))
                lidos[campo] = locator.locator("option:checked").inner_text()
        elif locator.get_attribute("type") in {"radio", "checkbox"}:
            if not isinstance(valor, bool):
                raise ValueError("booleano_obrigatorio")
            locator.set_checked(valor)
            lidos[campo] = locator.is_checked()
        else:
            locator.fill(str(valor))
            lidos[campo] = locator.input_value()
    # Releitura final detecta efeitos de onchange em campos preenchidos antes.
    for campo, esperado in lidos.items():
        locator = page.locator("#" + campo)
        if locator.evaluate("(el) => el.tagName") == "SELECT":
            if campo.startswith("PJ_controlador_pep_"):
                texto = locator.locator("option:checked").inner_text().strip()
                if texto != ("Sim" if esperado == "1" else "Não"):
                    raise ValueError("opcao_alterada")
            atual = (
                locator.input_value()
                if campo.startswith("PJ_controlador_pep_")
                else locator.locator("option:checked").inner_text()
            )
        elif isinstance(esperado, bool):
            atual = locator.is_checked()
        else:
            atual = locator.input_value()
        if atual != esperado or atual != previa.campos[campo]:
            raise ValueError("valor_divergente")
    return Previa(lidos, previa.hash)
