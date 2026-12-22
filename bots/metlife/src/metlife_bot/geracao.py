"""Adaptador Playwright: um cadastro aprovado, impressão sempre recuperável."""

import json
import re
from contextlib import contextmanager
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from metlife_bot.portal import PORTAL_REAL_HOMOLOGADO, PortalMetlife, preencher_pagina
from metlife_bot.previa import preparar

BASE = "/WebForms/MetLife/Corretores/"
URL_REAL = "https://docs.safee.com.br" + BASE + "Cadastro"
PROTOCOLO = re.compile(r"[0-9]{4}\.[0-9]{2}\.[0-9]{8}")


class PortalGeracao:
    def __init__(self, url: str, *, envio_real_ativo: bool = False):
        self.real = url == URL_REAL
        if self.real and not PORTAL_REAL_HOMOLOGADO:
            raise ValueError("homologacao_pendente")
        if self.real and not envio_real_ativo:
            raise ValueError("envio_real_desligado")
        if not self.real:
            PortalMetlife(url)  # mesmos limites loopback do preparo
        self.url = url
        p = urlsplit(url)
        self.origem = f"{p.scheme}://{p.netloc}"
        self.prefixo = BASE if self.real else "/"

    @contextmanager
    def _pagina(self, *, protocolo=None, enviar=None, confirmacao=None):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                ctx = browser.new_context(service_workers="block", accept_downloads=False)
                ctx.route_web_socket("**/*", lambda ws: ws.close())
                page = ctx.new_page()
                page.set_default_timeout(10000)
                page.set_default_navigation_timeout(15000)
                usados = [False]

                def guardar(route):
                    req = route.request
                    p = urlsplit(req.url)
                    mesma_origem = f"{p.scheme}://{p.netloc}" == self.origem
                    permitido = False
                    if mesma_origem:
                        if (
                            (
                                req.method == "GET"
                                and p.path == urlsplit(self.url).path
                                and not p.query
                                and protocolo is None
                            )
                            or (
                                req.method == "GET"
                                and p.path == self.prefixo + "ImpressaoPJ"
                                and protocolo is not None
                                and parse_qs(p.query) == {"nroAcesso": [protocolo]}
                            )
                            or (
                                self.real
                                and req.method == "GET"
                                and not p.query
                                and p.path.startswith(
                                    ("/WebForms/MetLife/Content/", "/WebForms/MetLife/Scripts/")
                                )
                            )
                        ):
                            permitido = True
                        elif (
                            protocolo is None
                            and self.real
                            and p.path in {BASE + "BuscarFaixas", BASE + "BuscarTextoLGPD"}
                        ):
                            permitido = req.method in {"GET", "POST"}
                        elif (
                            req.method == "POST"
                            and p.path == self.prefixo + "CadastrarCorretor"
                            and not p.query
                            and enviar is not None
                            and not usados[0]
                        ):
                            # antes() valida o corpo e grava intenção durável ANTES de liberar.
                            try:
                                enviar(req)
                                usados[0] = True
                                response = route.fetch(max_redirects=0)
                                confirmacao(response)
                                route.fulfill(response=response)
                                return
                            except (ValueError, RuntimeError, PlaywrightError, KeyError, TypeError):
                                route.abort()
                                return
                    if permitido:
                        route.continue_()
                    else:
                        route.abort()

                ctx.route("**/*", guardar)
                yield page
            finally:
                browser.close()

    def cadastrar(self, snapshot, hash_aprovado, intencao, confirmar):
        if preparar(snapshot).hash != hash_aprovado:
            raise ValueError("hash_divergente")
        esperado = snapshot.config.get("payload_cadastro")
        if (
            not isinstance(esperado, dict)
            or not esperado
            or any(not isinstance(k, str) or not isinstance(v, str) for k, v in esperado.items())
        ):
            raise ValueError("payload_aprovado_obrigatorio")
        if self.real and snapshot.config.get("homologacao_metlife") is not True:
            raise ValueError("homologacao_pendente")
        if (
            esperado.get("TipoPessoa") != "2"
            or esperado.get("NroFormulario", "") != ""
            or esperado.get("Nome") != snapshot.dados_pj["PJ_razao_social"]
            or re.sub(r"[^0-9]", "", esperado.get("CNPJ", ""))
            != re.sub(r"[^0-9]", "", snapshot.dados_pj["PJ_cnpj"])
        ):
            raise ValueError("payload_identidade_divergente")
        liberado = [False]

        def antes(req):
            if not liberado[0]:
                raise ValueError("barreira_fechada")
            corpo = parse_qs(req.post_data or "", keep_blank_values=True)
            if corpo != {k: [v] for k, v in esperado.items()}:
                raise ValueError("payload_divergente")
            intencao()

        def gravar_resposta(response):
            if response.status != 200:
                raise ValueError("resposta_inconclusiva")
            raw = response.json()
            if not isinstance(raw, dict) or not isinstance(raw.get("data"), str):
                raise TypeError("resposta_inconclusiva")
            retorno = json.loads(raw["data"])
            if not isinstance(retorno, dict) or not isinstance(retorno.get("data"), dict):
                raise TypeError("resposta_inconclusiva")
            nro = retorno.get("data", {}).get("NroAcesso")
            if (
                retorno.get("resultado") != "Success"
                or not isinstance(nro, str)
                or not PROTOCOLO.fullmatch(nro)
            ):
                raise ValueError("resposta_inconclusiva")
            confirmar(nro)

        with self._pagina(enviar=antes, confirmacao=gravar_resposta) as page:
            page.goto(self.url, wait_until="load")
            previa = preencher_pagina(page, snapshot)
            if previa.hash != hash_aprovado:
                raise ValueError("hash_divergente")
            botao = page.locator("#PJ_imprimir")
            if botao.count() != 1 or "Gerar Formulário" not in botao.inner_text():
                raise ValueError("layout_mudou")
            liberado[0] = True
            with page.expect_response(
                lambda r: (
                    r.request.method == "POST"
                    and r.url == self.origem + self.prefixo + "CadastrarCorretor"
                )
            ) as resposta:
                botao.click()
            resposta.value.finished()

    def recuperar_pdf(self, nro_acesso: str, snapshot) -> bytes:
        if not PROTOCOLO.fullmatch(nro_acesso):
            raise ValueError("protocolo_invalido")
        try:
            with self._pagina(protocolo=nro_acesso) as page:
                page.goto(
                    self.origem
                    + self.prefixo
                    + "ImpressaoPJ?"
                    + urlencode({"nroAcesso": nro_acesso}),
                    wait_until="load",
                )
                texto = page.locator("body").inner_text()
                if (
                    nro_acesso not in texto
                    or snapshot.dados_pj["PJ_razao_social"] not in texto
                    or snapshot.dados_pj["PJ_cnpj"] not in re.sub(r"[^0-9]", "", texto)
                ):
                    raise ValueError("impressao_divergente")
                return page.pdf(format="A4", print_background=True)
        except PlaywrightError:
            raise RuntimeError("pdf_indisponivel") from None
