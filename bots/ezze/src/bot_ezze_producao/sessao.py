"""Sessão no portal da EZZE: prova que está viva com uma consulta e entra quando precisa.

O portal é uma página só, com rotas depois do `#`, e guarda a sessão no `localStorage`. Só
lê se ela existe: o token nunca sai do navegador. Há uma tentativa de login por rodada, e a
trava gravada antes do envio só sai com prova de entrada ou se nada foi enviado.
"""

import json
import os
import re
import tempfile
import time
from collections.abc import Callable, Iterable
from contextlib import suppress
from pathlib import Path
from urllib.parse import quote, quote_plus, urlsplit

from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import Locator, Page, Request, Response

from bot_ezze_producao.config import Config
from bot_ezze_producao.navegador import Guarda

MAPA = "/#/app/gestao/mapa.producao"
TELA_LOGIN = "/#/user/login"
API_LOGIN = "/app/api/authorization/getToken"
API_CONSULTA = "/app/api/analytics/getAllPropostasDia"
API_LISTA = "/app/api/analytics/getAllPropostasDetalhe"
API_PROPOSTA = "/app/api/proposta/getOne"

SELETORES = {
    "usuario": "input[name=login]",
    "senha": "input[name=password]",
    "codigo": "input[autocomplete=one-time-code]",
    "captcha": "iframe[src*=captcha], iframe[src*='challenges.cloudflare.com']",
}
_TEM_SESSAO = """() => ["token", "user"].every(
  (nome) => !["", "null", "undefined"].includes(localStorage.getItem(nome) ?? ""))"""
# o nome da pessoa ou da corretora; o login, que também está ali, não é lido
_CONTA = """() => {
  const usuario = JSON.parse(localStorage.getItem("user") || "null") || {};
  return String(usuario.ds_Nome || usuario.ds_Nickname || "");
}"""

RECUSADO = "login_recusado"  # o portal não diz a causa: senha, bloqueio ou conta inativa
SEM_RESPOSTA = "login_sem_resposta"  # o envio saiu (ou ia sair) e não se sabe o desfecho
TRAVAM = frozenset({RECUSADO, SEM_RESPOSTA})
MOTIVOS = TRAVAM | {"captcha", "codigo", "sessao_caiu", "tela_desconhecida"}
ASSENTAR_MS = 500  # tempo para a tela reagir a uma resposta que acabou de chegar
ESPERA_EXTRA_MS = 10_000  # teto das esperas que não são condição de parada
_PASSO_MS = 100


class PrecisaLogin(Exception):
    def __init__(self, motivo: str, codigo: int | None = None) -> None:
        assert motivo in MOTIVOS
        self.motivo = motivo
        self.codigo = codigo  # o `cd_Erro` da recusa, quando houve
        super().__init__(motivo)


def saneado(erro: BaseException, segredos: Iterable[str]) -> str:
    """Mensagem de erro segura para log: sem nenhum dos segredos, nem escapados."""
    texto = f"{type(erro).__name__}: {erro}"
    formas = {
        forma
        for segredo in segredos
        if segredo
        for forma in (
            segredo,
            repr(segredo)[1:-1],
            json.dumps(segredo)[1:-1],
            json.dumps(segredo, ensure_ascii=False)[1:-1],  # como o JavaScript escapa
            quote(segredo, safe=""),
            quote_plus(segredo),
        )
    }
    for forma in sorted(formas, key=len, reverse=True):  # o maior primeiro, para não sobrar resto
        texto = texto.replace(forma, "***")
    return texto[:500]


def gravar(destino: Path, dados: bytes) -> None:
    """Por arquivo temporário e troca de nome: ninguém vê o destino pela metade."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    descritor, nome = tempfile.mkstemp(
        prefix=f".{destino.name}-", suffix=".tmp", dir=destino.parent
    )
    try:
        with open(descritor, "wb") as arquivo:
            arquivo.write(dados)
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(nome, destino)
    except BaseException:
        Path(nome).unlink(missing_ok=True)
        raise


def _arquivo_trava(config: Config) -> Path:
    return config.pasta_dados / "login-travado.json"


def _motivo_travado(config: Config) -> str | None:
    """Sem arquivo, está livre; arquivo ilegível ou estranho continua travando."""
    try:
        motivo = json.loads(_arquivo_trava(config).read_bytes())["motivo"]
        if motivo in TRAVAM:
            return str(motivo)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, LookupError, TypeError, RecursionError):
        pass
    return RECUSADO


def _travar(config: Config, motivo: str) -> None:
    gravar(_arquivo_trava(config), json.dumps({"motivo": motivo}).encode())


def liberar_login(config: Config) -> None:
    _arquivo_trava(config).unlink(missing_ok=True)


def ler_conta(page: Page) -> str:
    """O nome de quem entrou, ou vazio se o portal não o guardou."""
    try:
        return str(page.evaluate(_CONTA)).strip()
    except ErroPlaywright:
        return ""


def _visivel(alvo: Locator) -> bool:
    return alvo.locator("visible=true").count() > 0


def _bloqueio(page: Page) -> str | None:
    """O que na tela impede o bot de seguir; nada disso é clicado nem preenchido."""
    for motivo in ("captcha", "codigo"):
        if _visivel(page.locator(SELETORES[motivo])):
            return motivo
    return None


def parar_se_bloqueado(page: Page) -> None:
    if (motivo := _bloqueio(page)) is not None:
        raise PrecisaLogin(motivo)


def _formulario_login(page: Page) -> Locator:
    return (
        page.locator("form")
        .filter(has=page.locator(SELETORES["usuario"]))
        .filter(has=page.locator(SELETORES["senha"]))
        .locator("visible=true")
    )


def _botao_login(page: Page) -> Locator:
    """Na tela da EZZE ele fica fora do formulário."""
    texto = re.compile(r"^\s*login\s*$", re.IGNORECASE)
    return page.locator("button").filter(has_text=texto).locator("visible=true")


def na_tela_de_login(page: Page) -> bool:
    return _formulario_login(page).count() > 0


def botao_consultar(page: Page) -> Locator:
    """Só aparece depois que o portal entregou as listas dos filtros."""
    texto = re.compile(r"^\s*Consultar\s*$")
    return page.locator("button").filter(has_text=texto).locator("visible=true")


def nome_da_tela(url: str) -> str:
    """Só a área e a tela da rota, que são nomes do portal; o resto pode ter dados."""
    rota = re.match(
        r"/((?:app/)?[a-z]{1,20}(?:[/.][a-z]{1,20}){0,2})(?:/|$)", urlsplit(url).fragment
    )
    return rota[1] if rota else "outra"


def _no_mapa(page: Page) -> bool:
    return page.url.endswith(MAPA.removeprefix("/")) and botao_consultar(page).count() > 0


def aguardar(page: Page, pronto: Callable[[], bool], limite_ms: int) -> bool:
    """Repete `pronto` até valer ou o tempo acabar."""
    fim = time.monotonic() + limite_ms / 1000
    while True:
        try:
            if pronto():
                return True
        except ErroPlaywright:  # a página está trocando de documento
            pass
        if time.monotonic() >= fim:
            return False
        page.wait_for_timeout(_PASSO_MS)


def esperar(page: Page, pronto: Callable[[], bool], limite_ms: int) -> bool:
    """Como `aguardar`, mas para se aparecer um bloqueio."""

    def sem_bloqueio() -> bool:
        parar_se_bloqueado(page)
        return pronto()

    return aguardar(page, sem_bloqueio, limite_ms)


class Respostas:
    """Guarda as respostas dos pedidos a um caminho, lendo o corpo assim que chegam."""

    def __init__(self, page: Page, caminho: str, metodo: str = "POST") -> None:
        self.page = page
        self.metodo = metodo
        self.caminho = caminho.lower()
        self.recebidas: list[tuple[int, bytes | None]] = []  # corpo None: não deu para ler

    def __enter__(self) -> "Respostas":
        self.page.on("response", self._receber)
        return self

    def __exit__(self, *erro: object) -> None:
        self.page.remove_listener("response", self._receber)

    def do_caminho(self, pedido: Request) -> bool:
        return pedido.method == self.metodo and urlsplit(pedido.url).path.lower() == self.caminho

    def _receber(self, resposta: Response) -> None:
        if not self.do_caminho(resposta.request):
            return
        corpo: bytes | None
        try:
            corpo = resposta.body()
        except ErroPlaywright:  # o navegador descarta o corpo quando a página troca de documento
            corpo = None
        self._guardar(resposta, corpo)

    def _guardar(self, resposta: Response, corpo: bytes | None) -> None:
        self.recebidas.append((resposta.status, corpo))


def _abrir(page: Page, endereco: str) -> None:
    """Mudar só o que vem depois do `#` não recarrega a página: passa por uma em branco."""
    page.goto("about:blank")
    page.goto(endereco, wait_until="load")


def reabrir_mapa(page: Page, config: Config) -> None:
    """Recomeça a tela depois de uma falha; o que não abrir aparece na próxima consulta."""
    with suppress(ErroPlaywright):
        _abrir(page, f"{config.url_base}{MAPA}")
        aguardar(page, lambda: _no_mapa(page) or na_tela_de_login(page), ESPERA_EXTRA_MS)


def _consulta_responde(page: Page, config: Config) -> bool:
    """Clica em Consultar: 200 prova a sessão; 401 ou a tela de login diz que ela acabou."""
    with Respostas(page, API_CONSULTA) as consulta:
        with suppress(ErroPlaywright):  # a tela pode já ter ido para o login
            botao_consultar(page).click(timeout=min(config.timeout_ms, ESPERA_EXTRA_MS))
        esperar(
            page,
            lambda: bool(consulta.recebidas) or na_tela_de_login(page),
            config.timeout_ms,
        )
    status = consulta.recebidas[0][0] if consulta.recebidas else None
    if status == 200:
        return True
    if status == 401 or (status is None and na_tela_de_login(page)):
        return False
    raise PrecisaLogin("tela_desconhecida")


def _mapa_responde(page: Page, config: Config) -> bool:
    """Abre o Mapa e consulta. `False`: o portal pediu login."""
    _abrir(page, f"{config.url_base}{MAPA}")
    if not esperar(page, lambda: _no_mapa(page) or na_tela_de_login(page), config.timeout_ms):
        raise PrecisaLogin("tela_desconhecida")
    return _no_mapa(page) and _consulta_responde(page, config)


def _sessao_viva(page: Page, config: Config) -> bool:
    """`False` deixa a página na tela de login."""
    _abrir(page, f"{config.url_base}{TELA_LOGIN}")
    # sem sessão guardada o Mapa quebra ao abrir, em vez de mandar para o login
    if page.evaluate(_TEM_SESSAO):
        if _mapa_responde(page, config):
            return True
        _abrir(page, f"{config.url_base}{TELA_LOGIN}")
    if not esperar(page, lambda: na_tela_de_login(page), config.timeout_ms):
        raise PrecisaLogin("tela_desconhecida")
    return False


def _ler_login(corpo: bytes) -> tuple[int | None, bool]:
    """O `cd_Erro` e se veio um token. O resto da resposta é ignorado."""
    try:
        dados = json.loads(corpo)
        bruto = dados.get("cd_Erro")
        # texto com número também vale: uma recusa não pode passar sem travar
        codigo = int(bruto) if isinstance(bruto, int | str) else None
        token = dados.get("token")
        return codigo, isinstance(token, dict) and bool(token.get("ds_Token"))
    except (ValueError, AttributeError, RecursionError):
        return None, False


def _origem(url: str) -> tuple[str, str]:
    partes = urlsplit(url)
    return partes.scheme.lower(), partes.netloc.lower()


def _conferir_origem(page: Page, config: Config) -> None:
    """Usuário e senha só são digitados numa página do próprio portal."""
    if _origem(page.url) != _origem(config.url_base):
        raise PrecisaLogin("tela_desconhecida")


def _travar_antes_de_enviar(config: Config) -> None:
    falhou = False
    try:
        _travar(config, SEM_RESPOSTA)
    except OSError:
        falhou = True
    if falhou:  # sem trava gravada, nada é enviado
        raise PrecisaLogin("tela_desconhecida")


def _preencher_e_enviar(page: Page, config: Config) -> bool:
    """`False` se não deu para preencher; aí o botão nem é clicado."""
    formulario = _formulario_login(page)  # `page.locator` só enxerga o frame principal
    campos = (
        (SELETORES["usuario"], config.usuario),
        (SELETORES["senha"], config.senha.get_secret_value()),
    )
    # nada é relançado de dentro do except: o erro do Playwright repete o texto digitado
    try:
        for seletor, valor in campos:
            _conferir_origem(page, config)
            formulario.locator(seletor).fill(valor)
    except (ErroPlaywright, PrecisaLogin):
        return False
    try:
        _botao_login(page).click()
    except ErroPlaywright:  # o envio pode ter saído mesmo assim: quem decide é a resposta
        pass
    return True


def _na_tela(page: Page) -> str | None:
    try:
        return _bloqueio(page)
    except ErroPlaywright:
        return None


def _enviar_login(page: Page, config: Config, guarda: Guarda) -> tuple[int, bytes | None]:
    """Envia o login uma vez; devolve o HTTP e o corpo (`None`: não deu para ler)."""
    with guarda.login(), Respostas(page, API_LOGIN) as login:
        if _preencher_e_enviar(page, config):
            aguardar(page, lambda: bool(login.recebidas), config.timeout_ms)
    if login.recebidas:
        return login.recebidas[0]
    # Fora da janela a guarda barra qualquer envio atrasado: se nenhum passou, nenhum passa mais.
    if not guarda.login_saiu:
        liberar_login(config)
        raise PrecisaLogin(_na_tela(page) or "tela_desconhecida")
    raise PrecisaLogin(_na_tela(page) or SEM_RESPOSTA)


def _entrar(page: Page, config: Config, guarda: Guarda) -> None:
    """Uma tentativa de login, da tela de login até o Mapa."""
    parar_se_bloqueado(page)
    _conferir_origem(page, config)
    _travar_antes_de_enviar(config)
    http, corpo = _enviar_login(page, config, guarda)
    codigo, com_token = _ler_login(corpo or b"")
    if (codigo is not None and codigo > 0) or http in (400, 401, 403):
        with suppress(OSError):  # a trava gravada antes do envio continua valendo
            _travar(config, RECUSADO)
        raise PrecisaLogin(RECUSADO, codigo)
    if http != 200 or not com_token:
        raise PrecisaLogin(_na_tela(page) or SEM_RESPOSTA)
    liberar_login(config)  # o portal só manda token a quem ele aceitou
    # a tela guarda a sessão logo depois de receber a resposta
    if not aguardar(page, lambda: bool(page.evaluate(_TEM_SESSAO)), config.timeout_ms):
        raise PrecisaLogin("tela_desconhecida")
    if not _mapa_responde(page, config):  # nunca tenta entrar de novo na mesma rodada
        raise PrecisaLogin("sessao_caiu")


def garantir_sessao(page: Page, config: Config, guarda: Guarda) -> bool:
    """Termina com o Mapa aberto, ou lança `PrecisaLogin`. `True` se precisou entrar."""
    if _sessao_viva(page, config):
        return False
    if (motivo := _motivo_travado(config)) is not None:
        raise PrecisaLogin(motivo)
    _entrar(page, config, guarda)
    return True
