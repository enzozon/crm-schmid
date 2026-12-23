"""Sessão no portal da Suhai: prova que está viva com uma consulta e entra quando precisa.

A senha só é digitada no campo de senha do próprio portal; nunca vai para log, exceção, print
ou arquivo. Cada rodada envia o login no máximo uma vez. `login-travado.json` é gravado antes
do envio e só sai com prova de que o bot entrou, quando o portal pede captcha ou quando nada
foi enviado: a conta é usada pela equipe, e repetir uma recusa pode bloqueá-la.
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

from bot_suhai_producao.config import Config
from bot_suhai_producao.navegador import Guarda

PAINEL = "/home/analytics/painel-negocio/all/"
API_LOGIN = "/api/autorizacao/login"
API_CONSULTA = "/api/painelNegocios/getAllPropostasDia"
API_CONFORMIDADE = "/api/usuario/getUsuarioConformidade"

# Ajustados na calibração com o portal real.
SELETORES = {
    "usuario": "input[name=emailUser]",
    "senha": "input[name=passUser]",
    "codigo": "input[name*=codigo i], input[name*=token i], input[autocomplete=one-time-code]",
    # Só o desafio: o selo do reCAPTCHA invisível fica sempre visível e não conta.
    "captcha": (
        "iframe[src*=recaptcha][src*=bframe], "
        "iframe[src*=recaptcha][src*=anchor]:not([src*='size=invisible'])"
    ),
    "conta": ".xn-logo a",
}
TEXTO_TERMO = re.compile(r"TERMO DE RESPONSABILIDADE DO CORRETOR", re.IGNORECASE)
TEXTO_CADASTRO = re.compile(r"Atualização de Dados Cadastrais", re.IGNORECASE)
# O ícone de fonte do botão entra no nome acessível (área de uso privado); nada além dele.
NOME_ATUALIZAR = re.compile(r"^[\s\ue000-\uf8ff]*Atualizar\s*$")

# statusLogin -> motivo. Os de TRAVAM podem levar ao bloqueio da conta se repetidos.
RECUSAS = {
    1: "senha_recusada",
    2: "senha_expirada",
    3: "senha_recusada",
    4: "usuario_inativo",
    5: "usuario_bloqueado",
    9: "captcha",
}
SEM_RESPOSTA = "login_sem_resposta"  # o envio saiu (ou ia sair) e não se sabe o desfecho
TRAVAM = frozenset(
    {"senha_recusada", "senha_expirada", "usuario_inativo", "usuario_bloqueado", SEM_RESPOSTA}
)
_NA_TELA = ("codigo", "captcha")  # o que explica melhor um envio sem desfecho
# avisos que o portal só mostra a quem ele aceitou
_PROVAM_ENTRADA = frozenset({"termo_pendente", "cadastro_pendente", "codigo"})
MOTIVOS = TRAVAM | {
    "captcha",
    "codigo",
    "sessao_caiu",
    "termo_pendente",
    "cadastro_pendente",
    "tela_desconhecida",
}
ASSENTAR_MS = 500  # tempo para a tela reagir a uma resposta que acabou de chegar
ESPERA_EXTRA_MS = 10_000  # teto das esperas que não são condição de parada
_PASSO_MS = 100


class PrecisaLogin(Exception):
    def __init__(self, motivo: str) -> None:
        assert motivo in MOTIVOS
        self.motivo = motivo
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
    return "senha_recusada"


def _travar(config: Config, motivo: str) -> None:
    gravar(_arquivo_trava(config), json.dumps({"motivo": motivo}).encode())


def liberar_login(config: Config) -> None:
    _arquivo_trava(config).unlink(missing_ok=True)


def ler_conta(page: Page) -> str:
    """O nome exibido no topo, ou vazio se não deu para ler a tempo."""
    alvo = page.locator(SELETORES["conta"]).first
    nome = ""

    def lido() -> bool:
        nonlocal nome
        nome = alvo.inner_text(timeout=_PASSO_MS * 10).strip()
        return bool(nome)

    with suppress(ErroPlaywright):  # o navegador fechou no meio da espera
        aguardar(page, lido, ESPERA_EXTRA_MS)
    return nome


def _visivel(alvo: Locator) -> bool:
    return alvo.locator("visible=true").count() > 0


def _bloqueio(page: Page) -> str | None:
    """O que na tela impede o bot de seguir; nada disso é clicado nem preenchido."""
    if _visivel(page.locator(SELETORES["captcha"])):
        return "captcha"
    if _visivel(page.locator(SELETORES["codigo"])):
        return "codigo"
    if _visivel(page.get_by_text(TEXTO_TERMO)):
        return "termo_pendente"
    if _visivel(page.get_by_text(TEXTO_CADASTRO)):
        return "cadastro_pendente"
    return None


def parar_se_bloqueado(page: Page) -> None:
    if (motivo := _bloqueio(page)) is not None:
        raise PrecisaLogin(motivo)


def _formulario_login(page: Page) -> Locator:
    """A tela de login tem três formulários: só o de entrar serve."""
    return (
        page.locator("form")
        .filter(has=page.locator(SELETORES["senha"]))
        .filter(has=page.get_by_role("button", name="Entrar", exact=True))
        .locator("visible=true")
    )


def botao_atualizar(page: Page) -> Locator:
    """O do Painel. Os avisos são modais, e o "Atualizar" de um deles gravaria o cadastro."""
    botoes = page.get_by_role("button", name=NOME_ATUALIZAR).and_(page.locator(":not(.modal *)"))
    return botoes.locator("visible=true")


def nome_da_tela(url: str) -> str:
    """Só a área e a ação da rota, que são nomes de tela do portal; o resto pode ter dados."""
    caminho = urlsplit(url).path
    if caminho.lower().rstrip("/") == "/login":
        return "login"
    rota = re.match(r"/(home/[a-z-]{1,40}/[a-z-]{1,40})(?:/|$)", caminho, re.IGNORECASE)
    return rota[1] if rota else "outra"


def _em_outra_tela(page: Page) -> bool:
    """Já dentro do portal, mas fora do Painel."""
    tela = nome_da_tela(page.url).lower()
    return tela.startswith("home/") and not PAINEL.startswith(f"/{tela}/")


def _no_painel(page: Page) -> bool:
    caminho = urlsplit(page.url).path.lower().rstrip("/")
    return caminho == PAINEL.rstrip("/") and botao_atualizar(page).count() > 0


def na_tela_de_login(page: Page) -> bool:
    return _formulario_login(page).count() > 0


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
    """Guarda as respostas dos POSTs a um caminho, lendo o corpo assim que chegam."""

    def __init__(self, page: Page, caminho: str) -> None:
        self.page = page
        self.caminho = caminho.lower()
        self.recebidas: list[tuple[int, bytes | None]] = []  # corpo None: não deu para ler

    def __enter__(self) -> "Respostas":
        self.page.on("response", self._receber)
        return self

    def __exit__(self, *erro: object) -> None:
        self.page.remove_listener("response", self._receber)

    def do_caminho(self, pedido: Request) -> bool:
        return pedido.method == "POST" and urlsplit(pedido.url).path.lower() == self.caminho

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


def _esperar_painel(page: Page, config: Config, conformidade: Respostas) -> None:
    """Com o Painel na tela, dá tempo de o termo aparecer antes de qualquer clique."""
    limite = min(config.timeout_ms, ESPERA_EXTRA_MS)
    esperar(page, lambda: bool(conformidade.recebidas) or na_tela_de_login(page), limite)
    page.wait_for_timeout(ASSENTAR_MS)
    parar_se_bloqueado(page)


def _consulta_responde(page: Page, config: Config) -> bool:
    """Clica em Atualizar: 200 prova a sessão; 403 ou tela de login diz que ela acabou."""
    with Respostas(page, API_CONSULTA) as consulta:
        try:
            botao_atualizar(page).click(timeout=min(config.timeout_ms, ESPERA_EXTRA_MS))
        except ErroPlaywright:  # aviso por cima, ou a tela já foi para o login
            parar_se_bloqueado(page)
        esperar(
            page,
            lambda: bool(consulta.recebidas) or na_tela_de_login(page),
            config.timeout_ms,
        )
    status = consulta.recebidas[0][0] if consulta.recebidas else None
    if status == 200:
        parar_se_bloqueado(page)
        return True
    if status == 403 or (status is None and na_tela_de_login(page)):
        return False
    raise PrecisaLogin("tela_desconhecida")


def _sessao_viva(page: Page, config: Config) -> bool:
    """Abre o Painel e consulta. `False` deixa a página na tela de login."""
    with Respostas(page, API_CONFORMIDADE) as conformidade:
        page.goto(f"{config.url_base}{PAINEL}", wait_until="load")
        try:
            page.wait_for_load_state("networkidle", timeout=min(config.timeout_ms, ESPERA_EXTRA_MS))
        except ErroPlaywright:  # portal que não sossega: as esperas abaixo decidem
            pass
        if not esperar(page, lambda: _no_painel(page) or na_tela_de_login(page), config.timeout_ms):
            raise PrecisaLogin("tela_desconhecida")
        if _no_painel(page):
            _esperar_painel(page, config, conformidade)
    if not na_tela_de_login(page) and _consulta_responde(page, config):
        return True
    if not esperar(page, lambda: na_tela_de_login(page), config.timeout_ms):
        raise PrecisaLogin("tela_desconhecida")
    return False


def _status_login(corpo: bytes) -> int | None:
    """Só o `statusLogin` da resposta é lido; o resto, inclusive o token, é ignorado."""
    try:
        bruto = json.loads(corpo)["statusLogin"]
        # texto com número também vale: uma recusa não pode passar sem travar
        if isinstance(bruto, int | str) and not isinstance(bruto, bool):
            return int(bruto)
    except (ValueError, LookupError, TypeError, RecursionError):
        pass
    return None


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
    """`False` se não deu para preencher; aí o "Entrar" nem é clicado."""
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
        formulario.get_by_role("button", name="Entrar", exact=True).click()
    except ErroPlaywright:  # o envio pode ter saído mesmo assim: quem decide é a resposta
        pass
    return True


def _na_tela(page: Page) -> str | None:
    try:
        return _bloqueio(page)
    except ErroPlaywright:
        return None


def _sem_desfecho(page: Page) -> PrecisaLogin:
    """O erro da rodada quando o envio fica sem resposta conclusiva; a trava permanece."""
    motivo = _na_tela(page)
    return PrecisaLogin(motivo if motivo in _NA_TELA else SEM_RESPOSTA)


def _enviar_login(page: Page, config: Config, guarda: Guarda) -> tuple[int, bytes | None]:
    """Envia o login uma vez; devolve o HTTP e o corpo (`None`: o navegador o descartou)."""
    with guarda.login(), Respostas(page, API_LOGIN) as login:
        if _preencher_e_enviar(page, config):
            # a resposta vem antes do que a tela mostra: é ela que diz se houve recusa
            aguardar(page, lambda: bool(login.recebidas), config.timeout_ms)
    if login.recebidas:
        return login.recebidas[0]
    # Fora da janela a guarda barra qualquer envio atrasado: se nenhum passou, nenhum passa mais.
    if not guarda.login_saiu:
        liberar_login(config)
        raise PrecisaLogin(_na_tela(page) or "tela_desconhecida")
    raise _sem_desfecho(page)


def _consulta_prova_o_login(page: Page, config: Config, conformidade: Respostas) -> bool:
    """`True` só com a consulta respondida com 200; um aviso na tela continua parando."""
    if not _no_painel(page):
        return False
    _esperar_painel(page, config, conformidade)
    if not _no_painel(page):
        return False
    try:
        return _consulta_responde(page, config)
    except PrecisaLogin as erro:
        if erro.motivo != "tela_desconhecida":
            raise
        return False


def _confirmar_entrada(page: Page, config: Config, conformidade: Respostas) -> None:
    """Só tira a trava quando a tela mostra que o portal aceitou o login."""
    try:
        if not esperar(page, lambda: _no_painel(page) or _em_outra_tela(page), config.timeout_ms):
            raise PrecisaLogin(SEM_RESPOSTA)
        if not _em_outra_tela(page):
            _esperar_painel(page, config, conformidade)
            if na_tela_de_login(page):  # o Painel abre até sem sessão, e o portal volta daí
                raise PrecisaLogin(SEM_RESPOSTA)
    except PrecisaLogin as erro:
        if erro.motivo in _PROVAM_ENTRADA:
            liberar_login(config)
        raise
    liberar_login(config)


def _ir_ao_painel(page: Page, config: Config) -> None:
    """O portal abre, depois do login, a tela do menu de cada usuário: daí se vai ao Painel."""
    page.wait_for_timeout(ASSENTAR_MS)  # o portal termina de guardar a sessão
    with Respostas(page, API_CONFORMIDADE) as conformidade:  # a da outra tela não vale aqui
        page.goto(f"{config.url_base}{PAINEL}", wait_until="load")
        if not esperar(page, lambda: _no_painel(page) or na_tela_de_login(page), config.timeout_ms):
            raise PrecisaLogin("tela_desconhecida")
        if na_tela_de_login(page):  # nunca tenta entrar de novo na mesma rodada
            raise PrecisaLogin("sessao_caiu")
        _esperar_painel(page, config, conformidade)


def _entrar(page: Page, config: Config, guarda: Guarda) -> None:
    """Uma tentativa de login, da tela de login até o Painel."""
    parar_se_bloqueado(page)
    _conferir_origem(page, config)
    _travar_antes_de_enviar(config)
    with Respostas(page, API_CONFORMIDADE) as conformidade:
        http, corpo = _enviar_login(page, config, guarda)
        status = None if corpo is None else _status_login(corpo)
        if status not in RECUSAS and not 200 <= http < 300:
            status = None  # numa resposta de erro, só a recusa vale
        if status is None:
            # Sem statusLogin (a página trocou de documento, ou veio um erro): o Painel na
            # tela não basta, porque abre até com sessão vencida. Só a consulta prova o login.
            aguardar(
                page,
                lambda: _no_painel(page) or _na_tela(page) in _NA_TELA,
                config.timeout_ms,
            )
            if not _consulta_prova_o_login(page, config, conformidade):
                raise _sem_desfecho(page)
            liberar_login(config)
            return
        motivo = RECUSAS.get(status)
        if motivo in TRAVAM:
            try:
                _travar(config, motivo)
            except OSError:  # a trava gravada antes do envio continua valendo
                pass
            raise PrecisaLogin(motivo)
        if motivo is not None:  # captcha: não é recusa da conta
            liberar_login(config)
            raise PrecisaLogin(motivo)
        _confirmar_entrada(page, config, conformidade)
    if _em_outra_tela(page):
        _ir_ao_painel(page, config)
    if not _no_painel(page):
        raise PrecisaLogin("tela_desconhecida")


def garantir_sessao(page: Page, config: Config, guarda: Guarda) -> bool:
    """Termina com o Painel aberto, ou lança `PrecisaLogin`. `True` se precisou entrar."""
    if _sessao_viva(page, config):
        return False
    if (motivo := _motivo_travado(config)) is not None:
        raise PrecisaLogin(motivo)
    _entrar(page, config, guarda)
    return True
