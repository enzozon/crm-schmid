"""Browser do upload/consulta: rede fechada e corpo multipart conferido integralmente."""

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from metlife_bot.portal import PORTAL_REAL_HOMOLOGADO, PortalMetlife

URL_REAL = "https://docs.safee.com.br/WebForms/MetLife/Corretores/"
PROTOCOLO = re.compile(r"[0-9]{4}\.[0-9]{2}\.[0-9]{8}")


def envelope(response):
    raw = response.body()
    if response.status != 200 or len(raw) > 65536:
        raise ValueError("resposta_inconclusiva")
    outer = json.loads(raw)
    if not isinstance(outer, dict) or not isinstance(outer.get("data"), str):
        raise TypeError("resposta_inconclusiva")
    inner = json.loads(outer["data"])
    if (
        not isinstance(inner, dict)
        or inner.get("resultado") != "Success"
        or not isinstance(inner.get("data"), dict)
    ):
        raise ValueError("resposta_inconclusiva")
    return inner["data"]


def inteiro(valor):
    if isinstance(valor, bool) or not re.fullmatch(r"[0-9]+", str(valor)):
        raise ValueError("identificador_invalido")
    return int(valor)


def conferir_multipart(request, lote, identidade):
    content_type = request.headers.get("content-type", "")
    if not content_type.lower().startswith("multipart/form-data;"):
        raise ValueError("multipart_invalido")
    body = request.post_data_buffer or b""
    if len(body) > sum(len(a.conteudo) for a in lote.arquivos) + 65536:
        raise ValueError("multipart_excedido")
    msg = BytesParser(policy=policy.default).parsebytes(
        b"Content-Type: " + content_type.encode("ascii") + b"\r\n\r\n" + body
    )
    if (
        not msg.is_multipart()
        or msg.defects
        or msg.preamble not in (None, "")
        or msg.epilogue not in (None, "")
    ):
        raise ValueError("multipart_invalido")
    partes = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name or name in partes or part.is_multipart() or part.defects:
            raise ValueError("multipart_invalido")
        cabecalhos = [nome.lower() for nome, _ in part.raw_items()]
        if (
            len(cabecalhos) != len(set(cabecalhos))
            or set(cabecalhos) - {"content-disposition", "content-type"}
            or part.get_content_disposition() != "form-data"
        ):
            raise ValueError("multipart_cabecalhos_invalidos")
        nome_arquivo = part.get_filename()
        disposicao = f'form-data; name="{name}"'
        if nome_arquivo is not None:
            disposicao += f'; filename="{nome_arquivo}"'
        raw_disposicao = next(v for k, v in part.raw_items() if k.lower() == "content-disposition")
        if raw_disposicao != disposicao:
            raise ValueError("multipart_disposicao_ambigua")
        partes[name] = part
    esperado = {
        "tableName": "CAD_CORRETOR_ARQUIVOS",
        "rowId": ",".join(str(inteiro(identidade[f"IdArquivo{i}"])) for i in range(1, 6)),
        "serverLogin": "localhost",
        "userIdLogin": "1",
        "idCorretor": str(inteiro(identidade["IdCorretor"])),
    }
    if set(partes) != set(esperado) | {a.campo for a in lote.arquivos}:
        raise ValueError("multipart_divergente")
    for nome, valor in esperado.items():
        if (
            partes[nome].get_filename() is not None
            or partes[nome].get_payload(decode=True) != valor.encode()
        ):
            raise ValueError("metadados_divergentes")
    for arquivo in lote.arquivos:
        parte = partes[arquivo.campo]
        if (
            parte.get_filename() != arquivo.nome
            or parte.get_content_type() != "application/pdf"
            or parte.get_payload(decode=True) != arquivo.conteudo
        ):
            raise ValueError("arquivo_divergente")


class PortalDocumental:
    def __init__(self, url: str, *, envio_real_ativo=False, consulta_real_ativa=False):
        self.real = url == URL_REAL
        if self.real and not PORTAL_REAL_HOMOLOGADO:
            raise ValueError("homologacao_pendente")
        if self.real and not (envio_real_ativo or consulta_real_ativa):
            raise ValueError("real_desligado")
        if not self.real:
            PortalMetlife(url)
            if urlsplit(url).path != "/":
                raise ValueError("raiz_local_obrigatoria")
        self.base = url
        self.envio_real_ativo = envio_real_ativo
        self.consulta_real_ativa = consulta_real_ativa
        p = urlsplit(url)
        self.origem = f"{p.scheme}://{p.netloc}"
        self.prefixo = p.path

    @contextmanager
    def _pagina(self, snapshot, protocolo, *, lote=None, intencao=None, confirmar=None):
        if not PROTOCOLO.fullmatch(protocolo):
            raise ValueError("protocolo_invalido")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            state = {
                "liberado": False,
                "tentou": False,
                "identidade": None,
                "erro": False,
                "confirmado": False,
                "status": None,
            }
            try:
                ctx = browser.new_context(service_workers="block", accept_downloads=False)
                ctx.route_web_socket("**/*", lambda ws: ws.close())
                page = ctx.new_page()
                page.set_default_timeout(8000)
                page.set_default_navigation_timeout(12000)

                def guardar(route):
                    req = route.request
                    p = urlsplit(req.url)
                    if f"{p.scheme}://{p.netloc}" != self.origem:
                        route.abort()
                        return
                    if req.method == "GET" and (
                        (
                            p.path
                            in {
                                self.prefixo + "UploadDocumentos",
                                self.prefixo + "AcompanhamentoProcesso",
                            }
                            and not p.query
                        )
                        or (
                            p.path == self.prefixo + "ImpressaoPJ"
                            and parse_qs(p.query) == {"nroAcesso": [protocolo]}
                        )
                        or (
                            self.real
                            and not p.query
                            and p.path.startswith(
                                ("/WebForms/MetLife/Content/", "/WebForms/MetLife/Scripts/")
                            )
                        )
                    ):
                        route.continue_()
                        return
                    try:
                        if (
                            req.method == "POST"
                            and not p.query
                            and p.path
                            in {
                                self.prefixo + "BuscarIdCorretor",
                                self.prefixo + "ConsultarProcesso",
                            }
                        ):
                            if parse_qs(req.post_data or "", keep_blank_values=True) != {
                                "nroAcesso": [protocolo]
                            }:
                                raise ValueError("consulta_divergente")
                            if p.path.endswith("BuscarIdCorretor"):
                                if state.get("busca_iniciada"):
                                    raise ValueError("identidade_ja_fixada")
                                state["busca_iniciada"] = True
                            response = route.fetch(max_redirects=0, max_retries=0)
                            data = envelope(response)
                            if p.path.endswith("BuscarIdCorretor"):
                                if (
                                    inteiro(data.get("TipoPessoa")) != 2
                                    or inteiro(data.get("IdCorretor")) <= 0
                                ):
                                    raise ValueError("identidade_divergente")
                                numero = data.get("NroAcesso", data.get("NroFormulario", protocolo))
                                if numero != protocolo:
                                    raise ValueError("identidade_divergente")
                                if "CNPJ" in data and re.sub(
                                    r"[^0-9]", "", str(data["CNPJ"])
                                ) != re.sub(r"[^0-9]", "", snapshot.dados_pj["PJ_cnpj"]):
                                    raise ValueError("identidade_divergente")
                                state["identidade"] = data
                            else:
                                if state["identidade"] is None or inteiro(
                                    data.get("IdCorretor")
                                ) != inteiro(state["identidade"]["IdCorretor"]):
                                    raise ValueError("identidade_divergente")
                                state["status"] = data
                            route.fulfill(response=response)
                            return
                        if (
                            req.method == "POST"
                            and not p.query
                            and p.path == self.prefixo + "UploadFiles"
                            and state["liberado"]
                            and not state["erro"]
                            and not state["tentou"]
                            and lote is not None
                        ):
                            conferir_multipart(req, lote, state["identidade"])
                            intencao()
                            state["tentou"] = True
                            response = route.fetch(max_redirects=0, max_retries=0)
                            data = envelope(response)
                            if (
                                inteiro(data.get("IdCorretor"))
                                != inteiro(state["identidade"]["IdCorretor"])
                                or data.get("NroAcesso") != protocolo
                                or inteiro(data.get("QuantidadeArquivos")) != len(lote.arquivos)
                            ):
                                raise ValueError("recibo_inconclusivo")
                            confirmar(hashlib.sha256(response.body()).hexdigest())
                            state["confirmado"] = True
                            route.fulfill(response=response)
                            return
                    except (
                        ValueError,
                        TypeError,
                        KeyError,
                        RuntimeError,
                        sqlite3.Error,
                        PlaywrightError,
                    ):
                        state["erro"] = True
                        route.fulfill(status=502, json={"erro": "resposta_inconclusiva"})
                        return
                    route.abort()

                ctx.route("**/*", guardar)
                yield page, state
            finally:
                browser.close()

    def _identificar(self, page, state, snapshot, protocolo):
        page.goto(self.base + "UploadDocumentos", wait_until="load")
        page.locator("#nro_formulario").fill(protocolo)
        with page.expect_response(lambda r: r.url == self.base + "BuscarIdCorretor") as response:
            page.locator('button[onclick="buscarIdCorretor();"]').click()
        response.value.finished()
        if state["erro"] or state["identidade"] is None:
            raise ValueError("identidade_divergente")
        identidade = state["identidade"]
        if "CNPJ" not in identidade:
            impressao = page.context.new_page()
            try:
                impressao.goto(
                    self.base + "ImpressaoPJ?" + urlencode({"nroAcesso": protocolo}),
                    wait_until="load",
                )
                texto = impressao.locator("body").inner_text()
                if (
                    protocolo not in texto
                    or snapshot.dados_pj["PJ_razao_social"] not in texto
                    or re.sub(r"[^0-9]", "", snapshot.dados_pj["PJ_cnpj"])
                    not in re.sub(r"[^0-9]", "", texto)
                ):
                    raise ValueError("identidade_divergente")
            finally:
                impressao.close()
        page.wait_for_function(
            "id => document.querySelector('#id_corretor').value === id",
            arg=str(inteiro(identidade["IdCorretor"])),
        )

    def enviar(self, snapshot, manifesto, lote, intencao, confirmar):
        if self.real and not self.envio_real_ativo:
            raise ValueError("envio_real_desligado")
        with self._pagina(
            snapshot, manifesto.protocolo, lote=lote, intencao=intencao, confirmar=confirmar
        ) as (page, state):
            self._identificar(page, state, snapshot, manifesto.protocolo)
            for arquivo in lote.arquivos:
                page.locator("#" + arquivo.seletor).set_input_files(
                    {
                        "name": arquivo.nome,
                        "mimeType": "application/pdf",
                        "buffer": arquivo.conteudo,
                    }
                )
            if state["erro"]:
                raise ValueError("pagina_divergente")
            state["liberado"] = True
            with page.expect_response(lambda r: r.url == self.base + "UploadFiles") as response:
                page.locator("#bt_enviar_arquivos_PJ").click()
            response.value.finished()
            if not state["confirmado"]:
                raise ValueError("upload_inconclusivo")

    def consultar(self, snapshot, protocolo):
        if self.real and not self.consulta_real_ativa:
            raise ValueError("consulta_real_desligada")
        with self._pagina(snapshot, protocolo) as (page, state):
            self._identificar(page, state, snapshot, protocolo)
            page.goto(self.base + "AcompanhamentoProcesso", wait_until="load")
            page.locator("#nro_formulario").fill(protocolo)
            with page.expect_response(
                lambda r: r.url == self.base + "ConsultarProcesso"
            ) as response:
                page.locator('button[onclick="consultarProcesso();"]').click()
            response.value.finished()
            if state["erro"] or state["status"] is None:
                raise ValueError("consulta_inconclusiva")
            return state["status"]
