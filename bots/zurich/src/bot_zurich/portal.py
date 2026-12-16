"""Automação declarativa; mapa real Zurich depende de homologação.

Cada passo descreve campos, navegação, gravação e evidência de confirmação.
Não há seletor de produção presumido a partir das imagens.
"""
import re
from typing import Literal
from urllib.parse import urlsplit

from playwright.sync_api import Page, Route, expect
from pydantic import Field

from .modelos import Cadastro, Documento, Modelo
from .validacao import texto

LOCAIS = {"127.0.0.1", "localhost", "::1"}
HOST_ZURICH = "espacoparceiros.zurich.com.br"


class CampoPortal(Modelo):
    campo: str
    seletor: str
    modo: Literal["texto", "select", "checkbox", "radio"] = "texto"
    opcoes: dict[str, str] = Field(default_factory=dict)


class Passo(Modelo):
    antes: list[str] = Field(default_factory=list)
    campos: list[CampoPortal] = Field(default_factory=list)
    botao: str
    confirmacao: str
    texto: str = Field(min_length=1)
    repetir_ranking: bool = False


class AnexoPortal(Modelo):
    input: str
    passo: Passo


class MapaPortal(Modelo):
    url: str
    homologado: bool = False
    hosts_recursos: list[str] = Field(default_factory=list)
    protocolo: str
    criar: Passo
    dados: list[Passo]
    anexos: dict[str, AnexoPortal]
    enviar: Passo
    retomar: Passo | None = None

    def validar_ambiente(self, producao: bool) -> None:
        url = urlsplit(self.url)
        if url.username or url.password:
            raise ValueError("url_invalida")
        if producao:
            if not self.homologado:
                raise ValueError("homologacao_necessaria")
            if url.scheme != "https" or url.hostname != HOST_ZURICH:
                raise ValueError("host_invalido")
        elif url.hostname not in LOCAIS or url.scheme not in {"http", "https"}:
            raise ValueError("somente_loopback")
        if self.enviar.confirmacao == self.protocolo:
            raise ValueError("protocolo_nao_confirma_envio")


class PortalPlaywright:
    def __init__(self, page: Page, mapa: MapaPortal, *, producao: bool = False) -> None:
        mapa.validar_ambiente(producao)
        self.page, self.mapa, self.producao = page, mapa, producao
        self.protocolo: str | None = None
        page.set_default_timeout(15_000)
        page.set_default_navigation_timeout(30_000)
        page.context.route("**/*", self._rede)

    def _rede(self, route: Route) -> None:
        url = urlsplit(route.request.url)
        locais = url.hostname in LOCAIS
        permitido = (
            (url.hostname == HOST_ZURICH or url.hostname in self.mapa.hosts_recursos)
            and url.scheme == "https"
        ) if self.producao else locais
        if permitido or url.scheme in {"data", "blob", "about"}:
            route.continue_()
        else:
            route.abort()

    def _valor(self, c: Cadastro, campo: str, indice: int | None) -> str:
        fixos = {
            "cnpj": c.cnpj, "faixa": "2", "conflito": "Não",
            "inscricao_estadual": "", "confirmar_email": c.dados.get("email", ""),
            "protocolo": self.protocolo or "",
        }
        if campo in fixos:
            return fixos[campo]
        if campo.startswith("ranking."):
            if indice is None:
                raise ValueError("ranking_sem_indice")
            return (c.ranking or [])[indice][campo.split(".", 1)[1]]
        if campo not in c.dados:
            raise ValueError("campo_sem_fonte")
        return c.dados[campo]

    def _passo(self, passo: Passo, c: Cadastro, indice: int | None = None) -> None:
        for seletor in passo.antes:
            self.page.locator(seletor).click()
        for campo in passo.campos:
            valor = self._valor(c, campo.campo, indice)
            seletor = campo.seletor
            if campo.modo == "radio":
                if valor not in campo.opcoes:
                    raise ValueError("radio_sem_opcao")
                seletor = campo.opcoes[valor]
            locator = self.page.locator(seletor)
            if locator.count() != 1:
                raise ValueError("seletor_ambiguo")
            if campo.modo == "select":
                locator.select_option(label=valor)
                selecionado = locator.locator("option:checked").inner_text()
                if texto(selecionado) != texto(valor):
                    raise ValueError("campo_divergente")
            elif campo.modo in {"checkbox", "radio"}:
                if campo.modo == "checkbox":
                    if valor not in {"Sim", "Não"}:
                        raise ValueError("checkbox_invalido")
                    locator.set_checked(valor == "Sim")
                    expect(locator).to_be_checked(checked=valor == "Sim")
                else:
                    locator.check()
                    expect(locator).to_be_checked()
            else:
                locator.fill(valor)
                if locator.input_value() != valor:
                    raise ValueError("campo_divergente")
        self._salvar(passo)

    def _salvar(self, passo: Passo) -> None:
        confirmacao = self.page.locator(passo.confirmacao)
        if confirmacao.count() and confirmacao.inner_text().strip() == passo.texto:
            raise ValueError("confirmacao_antiga")
        self.page.locator(passo.botao).click()
        expect(confirmacao).to_be_visible()
        expect(confirmacao).to_have_text(passo.texto)

    def abrir(self, cadastro: Cadastro, protocolo: str | None) -> None:
        self.protocolo = protocolo
        self.page.goto(self.mapa.url, wait_until="domcontentloaded")
        if protocolo:
            if self.mapa.retomar is None:
                raise ValueError("retomada_nao_configurada")
            self._passo(self.mapa.retomar, cadastro)
            if self.page.locator(self.mapa.protocolo).inner_text().strip() != protocolo:
                raise ValueError("protocolo_divergente")

    def criar(self, cadastro: Cadastro) -> str:
        self._passo(self.mapa.criar, cadastro)
        valor = self.page.locator(self.mapa.protocolo).inner_text().strip()
        if not re.fullmatch(r"[A-Za-z0-9./-]{4,80}", valor):
            raise ValueError("protocolo_invalido")
        self.protocolo = valor
        return valor

    def preencher(self, cadastro: Cadastro, protocolo: str) -> None:
        self._conferir_protocolo(protocolo)
        for passo in self.mapa.dados:
            if passo.repetir_ranking:
                for indice in range(len(cadastro.ranking or [])):
                    self._passo(passo, cadastro, indice)
            else:
                self._passo(passo, cadastro)

    def anexar(self, documento: Documento, protocolo: str) -> None:
        self._conferir_protocolo(protocolo)
        config = self.mapa.anexos[documento.tipo]
        for seletor in config.passo.antes:
            self.page.locator(seletor).click()
        extensao = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg"}
        self.page.locator(config.input).set_input_files({
            "name": documento.tipo + "." + extensao[documento.mime],
            "mimeType": documento.mime, "buffer": documento.conteudo,
        })
        # Sem Cadastro aqui: passos de anexação não preenchem dados cadastrais.
        if config.passo.campos or config.passo.repetir_ranking:
            raise ValueError("passo_de_anexo_invalido")
        self._salvar(config.passo)

    def enviar(self, cadastro: Cadastro, protocolo: str) -> bool:
        self._conferir_protocolo(protocolo)
        self._passo(self.mapa.enviar, cadastro)
        return True

    def _conferir_protocolo(self, protocolo: str) -> None:
        if self.protocolo != protocolo:
            raise ValueError("protocolo_divergente")

