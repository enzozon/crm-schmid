"""Coletor do portal Bradesco (spec 016).

Roda no WSL contra o Chrome do Windows (perfil chrome-bradesco, CDP 127.0.0.1:9223), já logado
pelo usuário. Exporta o Mapa de Produção ("Dados com layout atual") e o Prêmio Aceito das
competências pedidas e imprime uma linha JSON:
  {"situacao": "ok"|"precisa_login"|"manutencao"|"erro",
   "arquivos": [{"fonte", "caminho", "referencia"}], "erro": str|null}
Portal em manutenção programada sai como "manutencao" com "ate" (AAAA-MM-DD|null), sem login.
Nunca lê, digita nem guarda senha: no login só clica, e o gerenciador de senhas do Chrome
preenche (regra 6).
Spec 067: --fontes consulta --destino <pasta> salva as páginas da Consulta Expressa (só leitura,
sem nenhuma tentativa de login) e devolve "meses": [{"mes", "paginas": [{"caminho","de","ate"}]}].
Spec 022: falha de rede/portal refaz a fonte até 3× (espera de 30 s e 120 s) e o número de
tentativas sai em "tentativas"; login caído tenta o relogin 2× (2 min); "precisa_login" traz o
"motivo" (token/captcha/senha/desconhecido). --manter é o keep-alive: só confere a sessão.
"""

from __future__ import annotations

import argparse
import asyncio
import calendar
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import time
import urllib.request
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import IO
from urllib.parse import unquote_plus, urlparse
from zoneinfo import ZoneInfo

from playwright.async_api import (
    BrowserContext,
    Dialog,
    FloatRect,
    Frame,
    Page,
    Playwright,
    Response,
    async_playwright,
)
from playwright.async_api import TimeoutError as PlaywrightTimeout

PORTA_DEDICADA = 9223  # Chrome só dos robôs (perfil chrome-bradesco)
CDP = os.environ.get("CRM_BRADESCO_CDP", f"http://127.0.0.1:{PORTA_DEDICADA}")
DL_WIN = os.environ.get("CRM_BRADESCO_DL_WIN", r"C:\Users\user\Downloads\crm-bradesco")
DL = Path(os.environ.get("CRM_BRADESCO_DL", "/mnt/c/Users/user/Downloads/crm-bradesco"))
# código da empresa no Prêmio Aceito (fica no ~/.config/crm/bradesco.env, fora do git)
EMPRESA = os.environ.get("CRM_BRADESCO_EMPRESA", "")
# nome do vínculo (corretora) escolhido em "Lista de vínculos" quando a sessão volta sem ele
VINCULO = os.environ.get("CRM_BRADESCO_VINCULO", "")
PORTAL = "https://wwwn.bradescoseguros.com.br/pnegocios/wps/myportal/portalnegocios/arealogada"
HOME = f"{PORTAL}/home"
LOGOUT = "https://wwwn.bradescoseguros.com.br/AGLogout"
BARE = f"{PORTAL}/painel-do-usuario/assessorias/relatorios-gerenciais-bare/"
MESES = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]  # fmt: skip


# prints da tela de login que falhou (local, 0700, 30 dias)
RETENCAO_FALHAS_SEGUNDOS = 30 * 86400
FALHAS = Path(
    os.environ.get("CRM_ROBO_FALHAS", Path.home() / ".local/state/crm/robo-falhas")
)
ESPERAS = (30, 120)  # entre as tentativas de uma fonte (3 no total)
ESPERA_RELOGIN = 120
# rede ou portal instável: vale tentar de novo (spec 022, regra 1)
TRANSITORIO = re.compile(
    r"net::ERR_|Timeout \d+ms exceeded|has been closed|HTTP 5\d\d|"
    r"Cannot read properties of null|Execution context was destroyed|não carregou",
    re.IGNORECASE,
)


class PrecisaLogin(Exception):
    def __init__(self, motivo: str = "desconhecido") -> None:
        super().__init__(motivo)
        self.motivo = motivo


class Manutencao(Exception):
    """Portal fora do ar de propósito: não é login caído nem erro."""

    def __init__(self, ate: str | None = None) -> None:
        super().__init__("manutenção")
        self.ate = ate


# Página de manutenção: o texto está no alt da imagem (o innerText não o traz) e no título do
# contador. Campo ou botão de login visível, ou área logada: é banner, não manutenção.
AVISO_MANUTENCAO = """() => {
  const visivel = e => !!(e.offsetWidth || e.offsetHeight);
  if ([...document.querySelectorAll('input')].some(visivel)) return null;
  if ([...document.querySelectorAll('a, button')].some(
    e => visivel(e) && /^(entrar|continuar)$/i.test(e.innerText.trim()))) return null;
  const texto = document.body?.innerText ?? '';
  if (texto.includes('Corretora:')) return null;
  const alt = [...document.querySelectorAll('img[alt]')].filter(visivel).map(i => i.alt)
    .find(a => /manuten[çc][ãa]o/i.test(a) && /indispon[íi]vel/i.test(a));
  if (!alt && !/fim da manuten[çc][ãa]o/i.test(texto)) return null;
  return {aviso: alt || ''};
}"""


def fim_manutencao(aviso: str) -> str | None:
    """Data de "até o dia DD/MM/AAAA" em ISO; o contador da página não é usado."""
    achado = re.search(r"até\s+o\s+dia\s+(\d{2})/(\d{2})/(\d{4})", aviso, re.IGNORECASE)
    if not achado:
        return None
    dia, mes, ano = map(int, achado.groups())
    try:
        return date(ano, mes, dia).isoformat()
    except ValueError:
        return None


async def conferir_manutencao(pg: Page) -> None:
    try:
        aviso = await pg.evaluate(AVISO_MANUTENCAO)
    except Exception:  # página navegando: segue o fluxo de login
        return
    if isinstance(aviso, dict):
        raise Manutencao(fim_manutencao(aviso["aviso"]))


SEM_RELATORIOS = re.compile(r"não há relatórios disponíveis", re.IGNORECASE)


class MapaSemDados(Exception):
    """O Power BI abriu sem relatório/dados: o Mapa é pulado, não é erro de seletor."""


def transitorio(erro: BaseException) -> bool:
    return isinstance(erro, PlaywrightTimeout) or bool(TRANSITORIO.search(str(erro)))


# Cabeçalho logado sem conteúdo (sessão meio morta): a tela de login não aparece sozinha
CAPTCHA = re.compile(r"captcha|não sou um robô")
TOKEN = re.compile(
    r"token|código de (verificação|segurança|acesso)|autenticação em (dois|2)"
)


def meio_logado(t: str) -> bool:
    """As duas frases juntas (ou uma com o cabeçalho logado); captcha/token nunca são meia sessão."""
    if CAPTCHA.search(t) or TOKEN.search(t):
        return False
    nome, vazio = "nome não encontrado" in t, "nenhum conteúdo localizado" in t
    return (nome and vazio) or ((nome or vazio) and "corretora:" in t)


def acesso_proibido(t: str) -> bool:
    """Página "Acesso Proibido" do gateway ou "Error 403: AuthorizationFailed" do portal (cookies de
    sessão inválidos): também pede o logout."""
    if CAPTCHA.search(t) or TOKEN.search(t):
        return False
    return (
        "não tem permissão para acessar o diretório" in t
        or re.search(r"error\s*403\s*:\s*authorizationfailed", t) is not None
        or any(l.strip().rstrip("!") == "acesso proibido" for l in t.splitlines())
    )


def motivo_login(texto: str) -> str:
    """Por que o login não passou, pelos textos da tela (nada é lido de campo)."""
    t = texto.lower()
    if CAPTCHA.search(t):
        return "captcha"
    if TOKEN.search(t):
        return "token"
    if re.search(
        r"senha (expirada|expirou|vencida)|troca de senha|(troque|altere|crie|cadastre) "
        r"(a |sua |uma )*nova senha|(trocar|alterar) (a |sua )?senha",
        t,
    ):
        return "senha"
    if re.search(r"senha (inv[aá]lida|incorreta)|usu[aá]rio ou senha", t):
        return "senha"
    if meio_logado(t):
        return "sessao_meia"
    return "desconhecido"


async def _texto(pg: Page) -> str:
    try:
        return str(await pg.evaluate("document.body?.innerText ?? ''"))
    except Exception:  # página fechada ou navegando: sem texto
        return ""


# fonte consulta: a tela tem dado pessoal (nada de print nem HTML) e é só leitura (nada de vínculo)
SO_CONSULTA = False


def limpar_prints(agora: float | None = None) -> None:
    limite = (time.time() if agora is None else agora) - RETENCAO_FALHAS_SEGUNDOS
    for pasta in FALHAS.glob("bradesco-*"):
        if pasta.is_dir() and pasta.stat().st_mtime < limite:
            shutil.rmtree(pasta, ignore_errors=True)


async def guardar_print(pg: Page, prefixo: str = "login") -> None:
    if SO_CONSULTA:
        return
    try:
        FALHAS.mkdir(mode=0o700, parents=True, exist_ok=True)
        FALHAS.chmod(0o700)
        limpar_prints()
        pasta = FALHAS / f"bradesco-{date.today().isoformat()}"
        pasta.mkdir(mode=0o700, exist_ok=True)
        await pg.screenshot(  # sem máscara (#370): só os papéis internos leem no CRM
            path=str(pasta / f"{prefixo}-{time.strftime('%H%M%S')}.png"),
            full_page=True,
        )
    except Exception:  # o print só ajuda a entender; nunca derruba a coleta
        pass


PAGINA: Path | None = (
    None  # HTML da aba que falhou: o wrapper passa ao diagnóstico por IA e apaga
)


async def guardar_pagina(pg: Page) -> None:
    """Spec 022: HTML bruto fica local (0600); só o retrato saneado pelo CRM vai para a IA."""
    global PAGINA
    if SO_CONSULTA:
        return
    try:
        FALHAS.mkdir(mode=0o700, parents=True, exist_ok=True)
        pasta = FALHAS / f"bradesco-{date.today().isoformat()}"
        pasta.mkdir(mode=0o700, exist_ok=True)
        destino = pasta / f"pagina-{time.strftime('%H%M%S')}.html"
        destino.touch(mode=0o600)
        destino.write_text(await pg.content(), encoding="utf-8")
        PAGINA = destino
    except Exception:  # o diagnóstico só ajuda a entender; nunca derruba a coleta
        pass


SO_CONFERIR = False  # --so-conferir: só confere a sessão, nunca submete o login


async def garantir_login(pg: Page) -> None:
    """entrar() com relogin: 2 tentativas, 2 min entre elas; token/captcha/senha param já."""
    for tentativa in range(1 if SO_CONFERIR else 2):
        try:
            await entrar(pg)
            return
        except PrecisaLogin:
            motivo = motivo_login(await _texto(pg))
            if (
                tentativa
                or SO_CONFERIR
                or motivo not in ("desconhecido", "sessao_meia")
            ):
                await guardar_print(pg)
                raise PrecisaLogin(motivo) from None
        await asyncio.sleep(ESPERA_RELOGIN)


async def com_tentativas[T](
    passo: Callable[[], Awaitable[T]], nome: str, tentativas: dict[str, int]
) -> T:
    for n in range(len(ESPERAS) + 1):
        tentativas[nome] = n + 1
        try:
            return await passo()
        except (PrecisaLogin, Manutencao):
            raise  # o relogin já foi tentado dentro do passo
        except Exception as erro:
            if n == len(ESPERAS) or not transitorio(erro):
                raise
        await asyncio.sleep(ESPERAS[n])
    raise AssertionError("inalcançável")


# Banner de consentimento de cookies: cobre a página e bloqueia os cliques do login. Só clica num
# botão visível de aceite dentro de um bloco curto (até 5 níveis, < 1500 caracteres) que fala de
# cookies: um "Aceito" de termos ou de uma tela grande do portal não bate.
ACEITAR_COOKIES = """() => {
  const perto = e => { for (let p = e.parentElement, i = 0; p && i < 5; p = p.parentElement, i++) {
    const t = p.innerText || '';
    if (t.length >= 1500) return false;
    if (/cookie/i.test(t)) return true;
  } return false; };
  const visivel = e => !!(e && (e.offsetWidth || e.offsetHeight));
  const rotulo = new RegExp('^(aceitar|aceito|concordo|entendi|ok, entendi|aceitar cookies|' +
    'aceitar e (fechar|continuar)|(aceitar|permitir) (todos|tudo)( os cookies)?)$', 'i');
  const ot = document.querySelector('#onetrust-accept-btn-handler');
  const b = (visivel(ot) && ot) ||
    [...document.querySelectorAll('button,a,[role=button]')].find(e =>
      visivel(e) && rotulo.test((e.innerText || '').trim()) && perto(e));
  if (!b) return false;
  b.click();
  return true;
}"""


async def aceitar_cookies(pg: Page) -> bool:
    """Fecha o banner de cookies, como o usuário faz; nada a fazer se ele não aparece."""
    try:
        aceitou = bool(await pg.evaluate(ACEITAR_COOKIES))
    except Exception:  # página navegando: o próximo ir()/entrar() tenta de novo
        return False
    if aceitou:
        await pg.wait_for_timeout(1500)
    return aceitou


async def ir(pg: Page, url: str) -> None:
    resposta = await pg.goto(url, wait_until="domcontentloaded", timeout=90000)
    if resposta is not None and resposta.status >= 500:
        raise RuntimeError(f"portal respondeu HTTP {resposta.status}")
    await aceitar_cookies(pg)


def garantir_chrome() -> None:
    if _cdp_no_ar():
        return
    comando = (
        '$perfil = Join-Path $env:LOCALAPPDATA "chrome-bradesco"; '
        'Start-Process chrome -ArgumentList "--user-data-dir=`"$perfil`"",'
        f"'--remote-debugging-port={PORTA_DEDICADA}','--no-first-run',"
        "'--disable-features=ChromeWhatsNewUI','about:blank'"
    )
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", comando],
        check=False,
        capture_output=True,
        timeout=60,
    )
    for _ in range(30):
        time.sleep(2)
        if _cdp_no_ar():
            return
    raise RuntimeError("Chrome com depuração (9223) não abriu")


def _cdp_no_ar() -> bool:
    try:
        urllib.request.urlopen(f"{CDP}/json/version", timeout=3).read()
    except OSError:
        return False
    return True


async def logado(pg: Page) -> bool:
    if "/arealogada/" not in pg.url or "alterarvinculo" in pg.url.lower():
        return False
    texto = await _texto(pg)
    return (
        "Corretora:" in texto and await pg.locator("input[type=password]").count() == 0
    )


async def forcar_login(pg: Page) -> None:
    """Sessão meio logada: sai pelo "Sair" do portal (ou pela URL de logout do gateway) para abrir o login."""
    for papel in ("link", "button"):
        sair = pg.get_by_role(papel, name="Sair", exact=True)
        for i in range(await sair.count()):
            if await sair.nth(i).is_visible():
                await sair.nth(i).click(timeout=5000)
                break
        else:
            continue
        break
    else:
        # sem "Sair" no DOM: o AGLogout encerra a sessão do gateway e a home abre o login
        try:
            await ir(pg, LOGOUT)
            await pg.wait_for_timeout(2000)
            await ir(pg, HOME)
        except Exception as e:  # 5xx/rede no logout: conta como rodada falha (teto e intervalo do bradesco.sh)
            raise PrecisaLogin("desconhecido") from e
    await pg.wait_for_timeout(5000)
    await aceitar_cookies(pg)


async def entrar(pg: Page) -> None:
    """Abre o portal; se a sessão caiu, tenta o login com o preenchimento do Chrome."""
    await ir(pg, HOME)
    await pg.wait_for_timeout(4000)
    await conferir_manutencao(pg)  # antes de qualquer clique ou login
    await aceitar_cookies(pg)  # o banner pode surgir depois do domcontentloaded
    if await logado(pg):
        return
    if "/arealogada/" in pg.url and "alterarvinculo" in pg.url.lower():
        await escolher_vinculo(pg)
        if await logado(pg):
            return
    if SO_CONFERIR:  # após uma queda: login a cada 10 min pode bloquear a conta
        raise PrecisaLogin("desconhecido")
    texto = (await _texto(pg)).lower()
    if await pg.locator("input[type=password]").count() == 0 and (
        meio_logado(texto) or acesso_proibido(texto)
    ):
        await forcar_login(pg)
    if await pg.locator("input[type=password]").count() == 0:
        entrar_link = pg.get_by_text("Entrar", exact=True)
        if await entrar_link.count():
            await entrar_link.first.click()
            await pg.wait_for_timeout(5000)
    # tela de login nova: CPF/CNPJ já preenchido pelo Chrome, senha só depois de "Continuar"
    continuar = pg.get_by_role("button", name="Continuar")
    if (
        await pg.locator("input[type=password]").count() == 0
        and await continuar.count()
    ):
        await continuar.first.click()
        await pg.wait_for_timeout(5000)
    senha = pg.locator("input[type=password]")
    # só envia se o Chrome preencheu (pseudo-classe; o valor nunca é lido)
    if await senha.count() and await senha.first.evaluate(
        "e=>e.matches(':-webkit-autofill')"
    ):
        # clique real nos campos libera o valor que o Chrome preencheu; nada é digitado
        campos = pg.locator("input:not([type=hidden]):not([type=password])")
        if await campos.count():
            await campos.first.click()
        await senha.first.click()
        await pg.wait_for_timeout(1000)
        await senha.first.press("Enter")
        await pg.wait_for_timeout(10000)
        await ir(pg, HOME)
        await pg.wait_for_timeout(4000)
    if not await logado(pg):
        await escolher_vinculo(pg)
    if not await logado(pg):
        await conferir_manutencao(pg)  # o "Entrar"/logout pode cair no aviso
        raise PrecisaLogin


async def escolher_vinculo(pg: Page) -> None:
    """Sessão sem corretora escolhida: entra no vínculo configurado, como o usuário faz."""
    if not VINCULO or SO_CONSULTA:
        return
    if "alterarvinculo" not in pg.url:
        await ir(pg, f"{PORTAL}/painel-do-usuario/alterarvinculo/")
        await pg.wait_for_timeout(5000)
    if "/arealogada/" not in pg.url:
        return  # sem login não há lista de vínculos
    # a lista é paginada: filtra pelo nome, como o usuário faz
    busca = pg.locator("#input-search")
    try:
        await busca.wait_for(timeout=30000)
    except PlaywrightTimeout:
        return  # sem lista disponível, entrar sinaliza a necessidade de login
    await busca.click()
    await busca.fill("")
    await busca.press_sequentially(VINCULO, delay=40)  # o filtro só reage a teclas
    await pg.wait_for_timeout(3000)
    linha = (
        pg.locator("tr")
        .filter(
            has=pg.locator("td", has_text=re.compile(rf"^\s*{re.escape(VINCULO)}\s*$"))
        )
        .filter(has=pg.get_by_role("button", name="Acessar"))
    )
    if await linha.count() != 1:
        return  # nenhum ou ambíguo: melhor pedir login que entrar na corretora errada
    acessar = linha.get_by_role("button", name="Acessar")
    if await acessar.is_enabled():  # desabilitado = já é o vínculo atual
        await acessar.click()
    await pg.wait_for_timeout(8000)
    await ir(pg, HOME)
    await pg.wait_for_timeout(4000)


# Abas (t278): tudo que o robô abre é fechado ao fim, inclusive popups. Se não sobrar nenhuma,
# fica uma about:blank de âncora: fechar a última fecha o Chrome e derruba o CDP e a sessão.
def vigiar(pg: Page, abas: list[Page]) -> None:
    abas.append(pg)
    pg.on("popup", lambda nova: vigiar(nova, abas))


async def fechar_abas(contexto: BrowserContext, abas: list[Page]) -> None:
    with suppress(Exception):
        if all(aba in abas for aba in contexto.pages):
            await contexto.new_page()
    for aba in abas:
        with suppress(Exception):  # aba já fechada não esconde o erro original
            await aba.close()


# login do NetIQ/SSO (o host não está no código, então vale o URL): o usuário pode estar digitando
LOGIN = re.compile(r"nidp|netiq|login|logon|(?<![a-z])sso(?![a-z])", re.IGNORECASE)


def travar() -> IO[str]:
    """Trava própria (a do bradesco.sh não cobre quem roda o coletor direto): sem ela a faxina
    fecharia abas de outro coletor. Vale até o processo sair."""
    FALHAS.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    trava = (FALHAS.parent / "bradesco-coletor.trava").open("w")
    try:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        trava.close()
        raise RuntimeError("outro coletor do Bradesco em andamento") from None
    return trava


def orfa(url: str, sessao_ok: bool = False) -> bool:
    """Sobra de execução anterior: toda aba da instância dedicada (porta 9223), de qualquer site.

    Exceções, só enquanto a sessão não está confirmada: aba em URL de login e, no --so-conferir,
    a aba do portal (usuário logando). Com a sessão ok, são sobras como as outras.
    """
    if (
        urlparse(CDP).port != PORTA_DEDICADA
    ):  # outro Chrome (talvez o pessoal): não toca
        return False
    if sessao_ok:
        return True
    partes = urlparse(url)
    host = partes.hostname or ""
    if LOGIN.search(host + partes.path):
        return False
    portal = host == "bradescoseguros.com.br" or host.endswith(
        ".bradescoseguros.com.br"
    )
    return not (portal and SO_CONFERIR)


async def _sem_modal(pg: Page) -> None:
    await pg.evaluate(
        "document.querySelectorAll('.modal,.modal-backdrop').forEach(e=>e.remove())"
    )


def _estado_downloads() -> dict[str, float]:
    return {n: (DL / n).stat().st_mtime for n in os.listdir(DL)}


async def _esperar_arquivo(antes: dict[str, float], limite: int = 180) -> Path:
    # o Chrome sobrescreve um data.xlsx antigo: vale arquivo novo ou com data mudada
    for _ in range(limite // 2):
        await asyncio.sleep(2)
        novos = [
            n
            for n, quando in _estado_downloads().items()
            if antes.get(n) != quando and not n.endswith((".crdownload", ".tmp"))
        ]
        if novos:
            await asyncio.sleep(2)
            return DL / novos[0]
    raise RuntimeError("download não terminou")


async def _sem_relatorios(pg: Page) -> bool:
    for f in pg.frames:
        with suppress(Exception):  # frame navegando ou já removido
            if SEM_RELATORIOS.search(
                await f.evaluate("document.body?.innerText ?? ''")
            ):
                return True
    return False


async def _frame_powerbi(pg: Page) -> Frame:
    for _ in range(60):
        for f in pg.frames:
            if "powerbi" in f.url:
                texto = await f.evaluate("document.body?.innerText ?? ''")
                if (
                    "Dados até" in texto
                    and await f.locator("[role=columnheader]").count()
                ):
                    return f
        await pg.wait_for_timeout(2000)
    # só depois da espera toda: a mensagem pode piscar enquanto o relatório carrega
    if await _sem_relatorios(pg):
        raise MapaSemDados
    raise RuntimeError("relatório do Mapa de Produção não carregou")


async def mapa(pg: Page) -> dict[str, str]:
    # o viewport emulado (1600×1000, do premio_aceito) escala o iframe do Power BI e o
    # "Mais opções" da tabela não abre: o Mapa roda numa aba do tamanho real da janela
    pg2 = await pg.context.new_page()
    abas: list[Page] = []
    try:
        vigiar(pg2, abas)
        return await _mapa(pg2)
    except MapaSemDados:
        raise
    except Exception as erro:
        # o diagnóstico é o da aba do Mapa; mesmo se falhar, _na_aba não troca pela aba do PA
        erro.pagina_do_mapa = True  # type: ignore[attr-defined]
        await guardar_pagina(pg2)
        raise
    finally:
        await fechar_abas(pg.context, abas)


async def _abrir_exportar(
    pg: Page, f: Frame, fb: FloatRect, tabela: list[float]
) -> None:
    """Hover na tabela, clique no "Mais opções" do visual e no "Exportar dados"."""
    x, y, w, h = tabela
    menu = f.get_by_role("menuitem", name="Exportar dados")
    for tentativa in range(2):  # o menu às vezes não abre no 1º clique; refaz uma vez
        if tentativa:
            if await menu.is_visible():  # abriu depois da espera: usa sem reclicar
                break
            await pg.keyboard.press("Escape")  # fecha menu/realce pela metade
        for dx, dy in ((w / 2, h / 2), (w - 60, 40), (w - 30, 20)):
            await pg.mouse.move(fb["x"] + x + dx, fb["y"] + y + dy)
            await pg.wait_for_timeout(700)
        # o "Mais opções" certo é o do visual que contém a tabela (há outros no relatório)
        botao = await f.evaluate(
            "()=>{let melhor=null,nivel=99;for(const b of document.querySelectorAll("
            "'button[aria-label=\\\"Mais opções\\\"]')){const r=b.getBoundingClientRect();"
            "if(!r.width)continue;let a=b;for(let k=0;k<15&&a;k++){a=a.parentElement;"
            "if(a&&a.querySelector('[data-crm-alvo]')){if(k<nivel){nivel=k;melhor=r}break}}}"
            "return melhor?[melhor.x+melhor.width/2,melhor.y+melhor.height/2]:null}"
        )
        if not botao:
            raise RuntimeError("menu da tabela do Mapa não apareceu")
        await pg.mouse.click(fb["x"] + botao[0], fb["y"] + botao[1])
        try:
            await menu.wait_for(timeout=15000)
            break
        except PlaywrightTimeout:
            if tentativa:
                raise RuntimeError("menu de exportação do Mapa não abriu") from None
    await menu.click()


async def _mapa(pg: Page) -> dict[str, str]:
    linha = pg.locator("tr", has_text="MAPA DE PRODUÇÃO").first
    for tentativa in range(2):  # a lista às vezes não carrega; recarregar resolve
        await ir(pg, BARE)
        await pg.wait_for_timeout(5000)
        await _sem_modal(pg)
        try:
            await linha.wait_for(state="attached", timeout=60000)
            break
        except PlaywrightTimeout:
            if tentativa:
                if await _sem_relatorios(pg):
                    raise MapaSemDados from None
                raise RuntimeError(
                    "lista de relatórios do portal não carregou"
                ) from None
    await _sem_modal(pg)
    await linha.locator(
        "button.action-button, td:last-child a, td:last-child button"
    ).last.click(force=True)
    f = await _frame_powerbi(pg)
    texto = await f.evaluate("document.body?.innerText ?? ''")
    achado = re.search(r"Dados até:\s*(\d{2})/(\d{2})/(\d{4})", texto)
    if not achado:
        raise RuntimeError("'Dados até' não encontrado no relatório")
    dia, mes, ano = achado.groups()
    referencia = date(int(ano), int(mes), int(dia))
    moldura = await f.frame_element()
    await moldura.evaluate("e=>e.scrollIntoView()")
    # o relatório também rola dentro do iframe; volta ao topo para o cabeçalho da tabela aparecer
    await f.evaluate(
        "()=>document.querySelectorAll('*').forEach(e=>{if(e.scrollTop>0&&"
        "!e.closest('[role=grid]'))e.scrollTop=0})"
    )
    await pg.wait_for_timeout(1500)
    fb = await moldura.bounding_box()
    assert fb
    # cartões do cabeçalho também usam role=grid: a tabela é o maior deles
    tabela = await f.evaluate(
        "()=>{const g=[...document.querySelectorAll('[role=grid]')].map(e=>[e,"
        "e.getBoundingClientRect()]).sort((a,b)=>b[1].width*b[1].height-a[1].width*a[1].height)[0];"
        "if(!g||!g[1].width)return null;g[0].setAttribute('data-crm-alvo','1');"
        "const r=g[1];return [r.x,r.y,r.width,r.height]}"
    )
    if not tabela:
        raise RuntimeError("tabela do Mapa não encontrada")
    await _abrir_exportar(pg, f, fb, tabela)
    await pg.wait_for_timeout(3000)
    # já vem marcado por padrão; o clique só garante
    await f.get_by_text("Dados com layout atual", exact=True).click(
        force=True, timeout=5000
    )
    await pg.wait_for_timeout(1000)
    antes = _estado_downloads()
    await f.get_by_role("button", name="Exportar").last.click()
    baixado = await _esperar_arquivo(antes)
    destino = DL / f"Producao_BI_{referencia.isoformat()}.xlsx"
    baixado.replace(destino)
    return {
        "fonte": "bi_xlsx",
        "caminho": str(destino),
        "referencia": referencia.isoformat(),
    }


async def premio_aceito(pg: Page, competencias: list[date]) -> list[dict[str, str]]:
    if not EMPRESA:
        raise RuntimeError("defina CRM_BRADESCO_EMPRESA em ~/.config/crm/bradesco.env")
    await ir(pg, HOME)
    await pg.wait_for_timeout(4000)
    await _sem_modal(pg)
    # menu do usuário → Extratos e relatórios → Remunerações (layout 1600×1000)
    await pg.mouse.click(1435, 32)
    await pg.wait_for_timeout(1500)
    await pg.mouse.click(1290, 84)
    await pg.wait_for_timeout(1500)
    await pg.mouse.click(1290, 159)
    await pg.wait_for_timeout(9000)
    await pg.wait_for_load_state("domcontentloaded")
    inicio, fim = min(competencias), max(competencias)
    ok = await pg.evaluate(
        "(d)=>{const i=[...document.querySelectorAll('input')].find(x=>x._flatpickr);"
        "if(!i)return false;i._flatpickr.setDate([new Date(d[0],d[1]-1,1),"
        "new Date(d[2],d[3]-1,1)],true);i._flatpickr.close();return true}",
        [inicio.year, inicio.month, fim.year, fim.month],
    )
    if not ok:
        raise RuntimeError("filtro de competência do Prêmio Aceito não encontrado")
    await pg.mouse.click(5, 5)
    await pg.evaluate(
        "()=>[...document.querySelectorAll('button')].find(x=>x.innerText.trim()==='Buscar')"
        ".click()"
    )
    linhas: list[list[str]] = []
    # a tabela mostra "nenhum" antes de os dados chegarem: vazio só depois do prazo inteiro
    for _ in range(20):  # até ~60 s
        await pg.wait_for_timeout(3000)
        linhas = await pg.evaluate(
            "()=>[...document.querySelectorAll('tr')].map(r=>[...r.querySelectorAll('td')]"
            ".map(t=>t.innerText.trim())).filter(r=>r.length>=4&&/20\\d\\d/.test(r[0]))"
        )
        if linhas:
            break
    else:
        texto = await pg.evaluate("document.body?.innerText ?? ''")
        if re.search(r"nenhum|não (foram )?encontrad", texto, re.IGNORECASE):
            return []
        raise RuntimeError("lista do Prêmio Aceito não carregou")
    saida = []
    for linha in linhas:
        achado = re.match(r"(\w+)\s+(\d{4})", linha[0])
        if not achado or not linha[1].startswith(EMPRESA):
            continue
        competencia = date(int(achado[2]), MESES.index(achado[1].lower()) + 1, 1)
        await _sem_modal(pg)
        # clique pelo DOM na linha exata (competência + empresa); o Playwright esperava
        # visibilidade que a tabela do portal nem sempre reporta
        achou = await pg.evaluate(
            "(l)=>{const r=[...document.querySelectorAll('tr')].find(r=>{const t=[...r."
            "querySelectorAll('td')].map(x=>x.innerText.trim());"
            "return t[0]===l[0]&&t[1]===l[1]});"
            "const b=r&&r.querySelector('td.mat-column-RELATORIO button');"
            "if(b)b.click();return !!b}",
            linha[:2],
        )
        if not achou:
            raise RuntimeError("botão de relatório do Prêmio Aceito não encontrado")
        await pg.wait_for_timeout(1500)
        await pg.get_by_text(".XLS", exact=True).last.wait_for(state="attached")
        achou_xls = await pg.evaluate(
            "()=>{const ls=[...document.querySelectorAll('label')].filter(x=>x.innerText.trim()"
            "==='.XLS');const l=ls.filter(x=>x.offsetParent).pop()||ls.pop();"
            "const i=l&&document.getElementById(l.htmlFor);const a=i||l;"
            "if(a)a.click();return !!a}"
        )
        if not achou_xls:
            raise RuntimeError("opção .XLS do Prêmio Aceito não encontrada")
        await pg.wait_for_timeout(500)
        antes = _estado_downloads()
        achou_exp = await pg.evaluate(
            "()=>{const b=[...document.querySelectorAll('button')].filter(x=>x.offsetParent&&"
            "x.innerText.trim()==='Exportar').pop();if(b)b.click();return !!b}"
        )
        if not achou_exp:
            raise RuntimeError("botão Exportar do Prêmio Aceito não encontrado")
        baixado = await _esperar_arquivo(antes)
        destino = DL / f"PremioAceito_{competencia:%Y-%m}{baixado.suffix or '.xls'}"
        baixado.replace(destino)
        saida.append(
            {
                "fonte": "premio_aceito_xls",
                "caminho": str(destino),
                "referencia": competencia.isoformat(),
            }
        )
        await pg.wait_for_timeout(1500)
    return saida


MENU_CONSULTA = "Consulta expressa - assessoria"
Meses = list[dict[str, object]]


def periodos_consulta(hoje: date) -> list[list[tuple[date, date]]]:
    """Um item por mês, do corrente para trás, em metades (1-15 e 16-fim), sempre até ontem.
    O mês cujo dia 1º saiu dos 180 dias é o da ponta: começa onde o portal ainda mostra."""
    ontem = hoje - timedelta(days=1)
    # 179: foi o período provado no portal; o mês é inteiro com o dia 1º até 180 dias atrás
    ponta, limite = hoje - timedelta(days=179), hoje - timedelta(days=180)
    meses: list[list[tuple[date, date]]] = []
    mes = ontem.replace(day=1)
    while True:
        ultimo = mes.replace(day=calendar.monthrange(mes.year, mes.month)[1])
        if ultimo < ponta:
            return meses
        de, ate = mes if mes >= limite else ponta, min(ultimo, ontem)
        metades = [
            (de, min(ate, mes.replace(day=15))),
            (max(de, mes.replace(day=16)), ate),
        ]
        meses.append([(a, b) for a, b in metades if a <= b])
        mes = (mes - timedelta(days=1)).replace(day=1)


async def _tela_ruim(pg: Page) -> None:
    """Manutenção, captcha ou sessão caída: para com o código que já existe."""
    await conferir_manutencao(pg)
    textos = [await _texto(pg)]
    for f in pg.frames:
        with suppress(Exception):  # frame navegando ou já removido
            textos.append(str(await f.evaluate("document.body?.innerText ?? ''")))
    texto = "\n".join(textos).lower()
    if (
        CAPTCHA.search(texto)
        or acesso_proibido(texto)
        or meio_logado(texto)
        or await pg.locator("input[type=password]").count()
    ):
        raise PrecisaLogin(motivo_login(texto))


async def _abrir_consulta(pg: Page) -> None:
    """Só pelo menu: o endereço direto dá "Acesso Proibido"."""
    await pg.mouse.click(1436, 32)
    await pg.wait_for_timeout(2500)
    item = pg.get_by_text(MENU_CONSULTA, exact=True)
    for grupo in ("Extratos e relatórios", "Remunerações"):
        rotulo = pg.get_by_text(grupo, exact=True).first
        if await rotulo.count():
            with suppress(Exception):  # grupo já aberto pode não aceitar clique
                await rotulo.click(timeout=3000)
            await pg.wait_for_timeout(1200)
        with suppress(Exception):  # item ainda escondido: abre o próximo grupo
            await item.first.click(trial=True, timeout=1500)
            break
    if not await item.count():
        await _tela_ruim(pg)
        raise RuntimeError("item da Consulta Expressa não encontrado no menu")
    await item.first.click(timeout=4000)
    await pg.wait_for_timeout(10000)


FORMULARIO_PRONTO = (
    "document.readyState=='complete'&&!!document.getElementById('codigoCorretor')"
)


async def _frame_consulta(pg: Page) -> Frame | None:
    for f in pg.frames:
        if "AUTO-AssessoriasConsulta" in f.url and "aguarde" not in f.url:
            with suppress(Exception):  # frame navegando
                if await f.evaluate(FORMULARIO_PRONTO):
                    return f
    return None


async def _aba_consulta(pg: Page, abertas: list[Page]) -> Page:
    """A aba com o formulário: primeiro as que o clique abriu, depois a própria."""
    for _ in range(30):
        for aba in [*abertas, pg]:
            if await _frame_consulta(aba):
                return aba
        await pg.wait_for_timeout(500)
    for aba in [*abertas, pg]:
        await _tela_ruim(aba)
    raise RuntimeError("formulário da Consulta Expressa não carregou")


async def _formulario(pg: Page) -> Frame:
    for _ in range(30):
        if f := await _frame_consulta(pg):
            return f
        await pg.wait_for_timeout(500)
    await _tela_ruim(pg)
    raise RuntimeError("formulário da Consulta Expressa não carregou")


async def _opcoes(f: Frame, campo: str) -> list[list[str]]:
    return list(
        await f.evaluate(
            "i=>[...document.getElementById(i).options].map(o=>[o.value,o.text.trim()])",
            campo,
        )
    )


async def _escolher_todos(pg: Page) -> str:
    """Assessoria, depois o último inspetor que oferece TODOS; devolve o valor de TODOS."""
    f = await _formulario(pg)
    assessorias = await _opcoes(f, "codigoAssessoria")
    if len(assessorias) < 2:
        raise RuntimeError("assessoria não encontrada na Consulta Expressa")
    await f.select_option("#codigoAssessoria", assessorias[1][0])
    inspetores: list[list[str]] = []
    for _ in range(20):
        await pg.wait_for_timeout(500)
        f = await _formulario(pg)
        inspetores = await _opcoes(f, "codigoInspetor")
        if len(inspetores) > 1:
            break
    for valor, _nome in reversed(inspetores[1:]):
        await f.select_option("#codigoInspetor", valor)
        await pg.wait_for_timeout(2500)
        f = await _formulario(pg)
        for codigo, nome in await _opcoes(f, "codigoCorretor"):
            if nome.upper() == "TODOS":
                return codigo
    await _tela_ruim(pg)
    raise RuntimeError("opção TODOS não encontrada na Consulta Expressa")


async def _pesquisar(pg: Page, todos: str, de: date, ate: date) -> str:
    """HTML da resposta de Seguros Emitidos do período, conferido."""
    pedido = [f"{de:%d/%m/%Y}", f"{ate:%d/%m/%Y}"]
    f = await _formulario(pg)
    await f.select_option("#codigoCorretor", todos)
    await f.select_option("#tipoConsulta", label="Seguros Emitidos")

    def minha(r: Response) -> bool:
        """Navegação do frame do formulário que leva o período pedido."""
        q = r.request
        if not q.is_navigation_request() or q.frame != f:
            return False
        envio = unquote_plus(f"{q.url} {q.post_data or ''}")
        return all(dia in envio for dia in pedido)

    try:
        async with pg.expect_response(minha, timeout=60000) as resposta:
            await f.evaluate(
                "([a,b])=>{iniPeriodo.value=a;fimPeriodo.value=b;window.__velho=1;pesquisar()}",
                pedido,
            )
    except PlaywrightTimeout:
        await _tela_ruim(pg)  # sessão caída ou manutenção não respondem à pesquisa
        raise
    if (await resposta.value).status >= 400:
        await _tela_ruim(pg)
        raise RuntimeError("portal respondeu HTTP de erro na Consulta Expressa")
    for _ in range(120):
        await pg.wait_for_timeout(500)
        with suppress(Exception):  # frame trocando
            if "aguarde" not in f.url and await f.evaluate(
                f"!window.__velho&&{FORMULARIO_PRONTO}"
            ):
                break
    else:
        await _tela_ruim(pg)
        raise RuntimeError("resposta da Consulta Expressa não carregou")
    await _tela_ruim(pg)
    html = await f.content()
    if not await f.evaluate(
        "([a,b,t])=>iniPeriodo.value==a&&fimPeriodo.value==b"
        "&&tipoConsulta.selectedOptions[0]?.text.trim()=='Seguros Emitidos'"
        "&&codigoCorretor.value==t"
        "&&codigoCorretor.selectedOptions[0]?.text.trim().toUpperCase()=='TODOS'",
        [*pedido, todos],
    ):
        raise RuntimeError("resposta estranha da Consulta Expressa")
    return html


def _salvar(caminho: Path, html: str) -> None:
    descritor = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descritor, "w", encoding="utf-8") as saida:
        saida.write(html)


async def consulta(pg: Page, destino: Path, lidos: Meses, hoje: date) -> None:
    """O mês só entra em `lidos` com todas as metades salvas."""
    abertas: list[Page] = []  # só o que o clique da consulta abriu
    barrados: list[str] = []
    inesperado = "diálogo inesperado na Consulta Expressa"

    async def dialogo(d: Dialog) -> None:
        if d.type == "alert":  # só avisa
            await d.accept()
            return
        barrados.append(d.type)
        await d.dismiss()

    def nova(aba: Page) -> None:
        abertas.append(aba)
        aba.on("dialog", dialogo)
        aba.on("popup", nova)

    def sem_dialogo() -> None:
        if barrados:
            raise RuntimeError(inesperado)

    pg.on("dialog", dialogo)
    pg.on("popup", nova)
    try:
        await _abrir_consulta(pg)
        aba = await _aba_consulta(pg, abertas)
        todos = await _escolher_todos(aba)
        sem_dialogo()
        for metades in periodos_consulta(hoje):
            paginas = []
            for de, ate in metades:
                caminho = destino / f"{de}_{ate}.html"
                html = await _pesquisar(aba, todos, de, ate)
                sem_dialogo()
                _salvar(caminho, html)
                paginas.append(
                    {"caminho": str(caminho), "de": str(de), "ate": str(ate)}
                )
                await aba.wait_for_timeout(1500)
            lidos.append({"mes": f"{metades[0][0]:%Y-%m}", "paginas": paginas})
    except Exception as erro:
        falha = RuntimeError(inesperado) if barrados else erro
        # a tela tem dado pessoal: o _na_aba não a guarda para o diagnóstico
        falha.pagina_do_mapa = True  # type: ignore[attr-defined]
        raise falha from None
    finally:
        for aberta in abertas:
            with suppress(Exception):
                await aberta.close()


async def coletar_consulta(destino: Path, lidos: Meses) -> dict[str, object]:
    hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    async with async_playwright() as p:
        await _na_aba(p, lambda pg: consulta(pg, destino, lidos, hoje))
    return {"situacao": "ok", "arquivos": [], "erro": None}


# o texto do Playwright pode trazer a tela: na consulta só sai o código (o 1º que casar)
CODIGOS_CONSULTA = (
    ("dialogo", r"diálogo inesperado"),
    ("resposta", r"resposta estranha"),
    ("rede", r"net::ERR_|ERR_CONNECTION|ERR_EMPTY_RESPONSE|ERR_NAME|HTTP"),
    ("chrome", r"\(9223\)|ECONNREFUSED|has been closed"),
    ("zoom", r"zoom do Chrome"),
    ("timeout", r"Timeout \d+ms"),
    ("seletor", r"não encontrad|não apareceu|não carregou"),
)


def codigo_consulta(erro: BaseException) -> str:
    texto = str(erro)
    for codigo, padrao in CODIGOS_CONSULTA:
        if re.search(padrao, texto):
            return codigo
    return "timeout" if isinstance(erro, PlaywrightTimeout) else "coletor"


def competencias_padrao(hoje: date) -> list[date]:
    anterior = date(hoje.year - (hoje.month == 1), (hoje.month - 2) % 12 + 1, 1)
    return [anterior, hoje.replace(day=1)]


async def _na_aba[T](
    p: Playwright, acao: Callable[[Page], Awaitable[T]], final: bool = False
) -> T:
    """Conecta de novo a cada tentativa: aba ou conexão fechada não contamina a próxima.
    final: print da tela ao terminar (histórico da coleta, spec 031)."""
    garantir_chrome()
    navegador = await p.chromium.connect_over_cdp(CDP)
    cdp = await navegador.new_browser_cdp_session()
    await cdp.send(
        "Browser.setDownloadBehavior",
        {"behavior": "allow", "downloadPath": DL_WIN, "eventsEnabled": True},
    )
    contexto = navegador.contexts[0]
    pg = await contexto.new_page()
    abas: list[Page] = []
    try:
        vigiar(pg, abas)

        async def faxina(sessao_ok: bool = False) -> None:
            sobras = [
                a for a in contexto.pages if a not in abas and orfa(a.url, sessao_ok)
            ]
            await fechar_abas(contexto, sobras)

        # só um coletor roda por vez (travar() no main): essas abas não estão em uso
        await faxina()
        await pg.set_viewport_size({"width": 1600, "height": 1000})
        # zoom salvo no perfil encolhe a área visível e os cliques por coordenada erram
        largura, _ = await pg.evaluate(
            "()=>[window.innerWidth, window.devicePixelRatio]"
        )
        if largura != 1600:
            raise RuntimeError(
                "zoom do Chrome do Bradesco não está em 100% (largura visível "
                f"{largura} em vez de 1600): abra o Chrome do Bradesco e aperte Ctrl+0"
            )
        await garantir_login(pg)
        await faxina(sessao_ok=True)
        try:
            return await acao(pg)
        except Exception as erro:
            if not getattr(erro, "pagina_do_mapa", False):  # o mapa guarda a aba dele
                await guardar_pagina(pg)
            raise
        finally:
            if final:
                await guardar_print(pg, "final")
    finally:
        await fechar_abas(contexto, abas)


async def coletar(fontes: set[str], tentativas: dict[str, int]) -> dict[str, object]:
    DL.mkdir(parents=True, exist_ok=True)
    competencias = competencias_padrao(date.today())
    arquivos: list[dict[str, str]] = []
    aviso: dict[str, str] = {}
    async with async_playwright() as p:
        if "mapa" in fontes:
            try:
                arquivos.append(
                    await com_tentativas(
                        lambda: _na_aba(p, mapa, final=True), "mapa", tentativas
                    )
                )
            except (PrecisaLogin, Manutencao):
                raise
            except MapaSemDados:
                aviso = {"mapa": "sem_dados"}
            except Exception as erro:
                if "pa" not in fontes:
                    raise
                aviso = {"mapa": "erro", "erro": str(erro)[:300], "passo": "mapa"}
                if PAGINA is not None:
                    aviso["pagina"] = str(PAGINA)
        if "pa" in fontes:

            async def pa(pg: Page) -> list[dict[str, str]]:
                return await premio_aceito(pg, competencias)

            try:
                premios = await com_tentativas(
                    lambda: _na_aba(p, pa, final=True), "pa", tentativas
                )
                arquivos.extend(premios)
                if not premios:
                    aviso["pa"] = "sem_dados"
            except (PrecisaLogin, Manutencao):
                raise
            except Exception as erro:
                if not arquivos:
                    raise
                aviso = {"pa": "erro", "erro": str(erro)[:300], "passo": "pa"}
                if PAGINA is not None:
                    aviso["pagina"] = str(PAGINA)
    return {"situacao": "ok", "arquivos": arquivos, "erro": None, **aviso}


async def manter() -> dict[str, object]:
    """Keep-alive: abre a home da área logada (garantir_login) e não baixa nada."""

    async def nada(pg: Page) -> None:
        return None

    async with async_playwright() as p:
        await _na_aba(p, nada)
    return {"situacao": "ok", "arquivos": [], "erro": None}


async def interrompivel[T](execucao: Awaitable[T]) -> T:
    """SIGTERM (systemd stop) cancela a tarefa: os finally fecham as abas antes de sair."""
    tarefa = asyncio.current_task()
    assert tarefa
    loop = asyncio.get_running_loop()

    def parar() -> None:  # o 2º SIGTERM mata na hora se a limpeza travar
        loop.remove_signal_handler(signal.SIGTERM)
        tarefa.cancel()

    loop.add_signal_handler(signal.SIGTERM, parar)
    return await execucao


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fontes", default="mapa,pa")
    parser.add_argument("--manter", action="store_true", help="keep-alive da sessão")
    parser.add_argument("--so-conferir", action="store_true", help="não tenta login")
    parser.add_argument(
        "--destino", type=Path, help="pasta das páginas da fonte consulta"
    )
    args = parser.parse_args()
    so_consulta = "consulta" in args.fontes.split(",")
    if so_consulta and (args.fontes != "consulta" or args.destino is None):
        parser.error("a fonte consulta roda sozinha e precisa de --destino")
    meses: Meses = []
    tentativas: dict[str, int] = {}
    resultado: dict[str, object]
    try:
        global SO_CONFERIR, SO_CONSULTA
        SO_CONSULTA = so_consulta
        SO_CONFERIR = args.so_conferir or so_consulta  # consulta nunca tenta login
        with travar():
            if args.manter:
                resultado = asyncio.run(interrompivel(manter()))
            elif so_consulta:
                execucao = coletar_consulta(args.destino, meses)
                resultado = asyncio.run(interrompivel(execucao))
            else:
                fontes = set(args.fontes.split(","))
                resultado = asyncio.run(interrompivel(coletar(fontes, tentativas)))
    except PrecisaLogin as erro:
        resultado = {"situacao": "precisa_login", "arquivos": [], "erro": None}
        resultado["motivo"] = erro.motivo
    except Manutencao as erro:
        resultado = {"situacao": "manutencao", "arquivos": [], "erro": None}
        resultado["ate"] = erro.ate
    except (
        asyncio.CancelledError
    ):  # SIGTERM; "erro" é a situação que o bradesco.sh aceita
        resultado = {"situacao": "erro", "arquivos": [], "erro": "interrompido"}
    except Exception as erro:  # o wrapper registra a falha na coleta
        texto = codigo_consulta(erro) if so_consulta else str(erro)[:300]
        resultado = {"situacao": "erro", "arquivos": [], "erro": texto}
        resultado["passo"] = next(reversed(tentativas), "coletor")
        if PAGINA is not None:
            resultado["pagina"] = str(PAGINA)
    resultado["tentativas"] = tentativas
    if so_consulta:
        resultado["meses"] = (
            meses  # os completos valem mesmo se a leitura parou no meio
        )
    print(json.dumps(resultado, ensure_ascii=False))
    return 0 if resultado["situacao"] == "ok" else 1


if __name__ == "__main__":
    assert competencias_padrao(date(2026, 1, 15)) == [
        date(2025, 12, 1),
        date(2026, 1, 1),
    ]
    assert competencias_padrao(date(2026, 12, 7)) == [
        date(2026, 11, 1),
        date(2026, 12, 1),
    ]
    raise SystemExit(main())
