"""Sessão no portal da Youse: confere se está logado e entra sozinho quando precisa.

Usuário e senha vêm da `Config` (arquivo de segredos da máquina). A senha só é digitada no campo
de senha; nunca vai para log, exceção, print ou JSON (`saneado`). Captcha, código por e-mail,
senha recusada ou tela desconhecida param com `PrecisaLogin(motivo)`, sem tentar de novo.
"""

import re
from collections.abc import Iterable

from playwright.sync_api import Page

from bot_youse_renda.config import Config
from bot_youse_renda.navegador import Guarda

# Ajustados na calibração com o portal real (design, seção 12).
SELETORES = {
    "senha": "input[type=password]",
    "usuario": "input[type=email], input[name*=email i], input[name*=user i], input[type=text]",
    # Só o envio do formulário: a tela real (Amplify) tem antes uma aba oculta "Entrar".
    "entrar": "form button[type=submit]",
    "app": "h1:has-text('Relatórios')",
    "captcha": "iframe[title*=captcha i], iframe[src*=captcha i], iframe[src*=recaptcha i]",
}
TEXTO_CAPTCHA = re.compile(r"captcha|não sou um robô|não é um robô", re.IGNORECASE)
TEXTO_CODIGO = re.compile(
    r"código de (verificação|acesso)|enviamos um código|código enviado|token", re.IGNORECASE
)
TEXTO_RECUSA = re.compile(r"inválid|incorre[ct]|não confere", re.IGNORECASE)

MOTIVOS = ("captcha", "codigo", "senha_recusada", "tela_desconhecida")
RESPOSTA_LOGIN_MS = 30_000
ABERTURA_MS = 20_000
_PASSO_MS = 250


class PrecisaLogin(Exception):
    def __init__(self, motivo: str) -> None:
        assert motivo in MOTIVOS
        self.motivo = motivo
        super().__init__(motivo)


def saneado(erro: BaseException, segredos: Iterable[str]) -> str:
    """Mensagem de erro segura para log: sem nenhum dos segredos."""
    texto = f"{type(erro).__name__}: {erro}"
    for segredo in segredos:
        if segredo:
            texto = texto.replace(segredo, "***")
    return texto[:500]


def _visivel(page: Page, seletor: str) -> bool:
    return page.locator(seletor).first.is_visible()


def _texto(page: Page) -> str:
    return page.locator("body").inner_text(timeout=5_000)


def _bloqueio(page: Page) -> str | None:
    texto = _texto(page)
    if _visivel(page, SELETORES["captcha"]) or TEXTO_CAPTCHA.search(texto):
        return "captcha"
    if TEXTO_CODIGO.search(texto):
        return "codigo"
    return None


def logado(page: Page) -> bool:
    return _visivel(page, SELETORES["app"])


def _esperar_resposta(page: Page) -> None:
    """Espera a tela reagir ao "Entrar": o formulário some, ou aparece recusa ou bloqueio.

    `networkidle` não serve sozinho: já foi atingido no carregamento e não espera de novo.
    """
    for _ in range(RESPOSTA_LOGIN_MS // _PASSO_MS):
        if not _visivel(page, SELETORES["senha"]):
            break
        if _bloqueio(page) is not None or TEXTO_RECUSA.search(_texto(page)):
            break
        page.wait_for_timeout(_PASSO_MS)
    page.wait_for_load_state("networkidle")


def _abrir_relatorios(page: Page, config: Config) -> None:
    """Abre /relatorios e espera a tela se definir: o portal mostra "Carregando..." antes."""
    page.goto(f"{config.url_base}/relatorios", wait_until="networkidle")
    for _ in range(ABERTURA_MS // _PASSO_MS):
        if logado(page) or _visivel(page, SELETORES["senha"]) or _bloqueio(page) is not None:
            return
        page.wait_for_timeout(_PASSO_MS)


def garantir_sessao(page: Page, config: Config, guarda: Guarda) -> None:
    """Deixa a página em /relatorios logada, ou lança `PrecisaLogin`."""
    _abrir_relatorios(page, config)
    if logado(page):
        return
    if (motivo := _bloqueio(page)) is not None:
        raise PrecisaLogin(motivo)
    if not _visivel(page, SELETORES["senha"]):
        raise PrecisaLogin("tela_desconhecida")
    with guarda.login():
        page.locator(SELETORES["usuario"]).first.fill(config.usuario)
        page.locator(SELETORES["senha"]).first.fill(config.senha.get_secret_value())
        page.locator(SELETORES["entrar"]).first.click()
        _esperar_resposta(page)
    # Lê a tela que veio logo depois de "Entrar", antes de navegar de novo: é ela que diz o motivo.
    if (motivo := _bloqueio(page)) is not None:
        raise PrecisaLogin(motivo)
    if _visivel(page, SELETORES["senha"]):
        raise PrecisaLogin("senha_recusada")
    if not logado(page):
        _abrir_relatorios(page, config)
    if logado(page):
        return
    if (motivo := _bloqueio(page)) is not None:
        raise PrecisaLogin(motivo)
    if TEXTO_RECUSA.search(_texto(page)):
        raise PrecisaLogin("senha_recusada")
    raise PrecisaLogin("tela_desconhecida")
