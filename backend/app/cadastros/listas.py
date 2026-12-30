"""Coleta listas no Chrome dedicado, só leitura."""

import asyncio
import csv
import hashlib
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from fcntl import LOCK_EX, LOCK_NB, flock
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import urlopen
from uuid import UUID

from playwright.async_api import Page as PaginaAsync
from playwright.sync_api import Browser, CDPSession, Locator, Page, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from sqlalchemy.exc import SQLAlchemyError

from app.base_corretores.normalizacao import normalizar_documento, normalizar_nome
from app.cadastros import codigo_email, leitura_arquivo
from app.cadastros.leitura_arquivo import _CAB as _CAB
from app.cadastros.leitura_arquivo import _PASTA
from app.cadastros.leitura_arquivo import Coleta as Coleta
from app.cadastros.leitura_arquivo import FalhaLista as FalhaLista
from app.cadastros.leitura_arquivo import Linha as Linha
from app.cadastros.leitura_gravador import _reservar_login as _reservar_login
from app.robos.conexao import abrir_engine

_CDP = "http://127.0.0.1:9224"
# um processo por vez no Chrome 9224 (listas, vistoria, Drive): spec 043, ajuste 14
_TRAVA_CHROME = Path.home() / ".local/state/crm/chrome-9224.trava"
_HOSTS = {
    "zurich": "zurich.com.br",
    "ezze": "portal.ezzeseguros.com.br",
    "suhai": "suhaiseguradoracotacao.com.br",
    "justos": "assessorias.justos.com.br",
    "mapfre": "negocios.mapfre.com.br",
}
_URLS_INICIAIS = {
    **{seg: f"https://{host}/" for seg, host in _HOSTS.items()},
    "zurich": "https://espacoparceiros.zurich.com.br/",
    "ezze": "https://portal.ezzeseguros.com.br/portal/",
    "suhai": "https://suhaiseguradoracotacao.com.br/login",
    "mapfre": "https://negocios.mapfre.com.br/acesso",
}
_ESPERA_ABA = 30.0
# A Suhai mantém a tela de dentro com a sessão vencida no servidor: o login só aparece indo até ele.
# A Justos também: o 401 só chega à consulta do extrato, com a tela ainda aberta.
_TELA_LOGIN = {
    "suhai": "https://suhaiseguradoracotacao.com.br/login",
    "justos": "https://assessorias.justos.com.br/login",
    "mapfre": "https://negocios.mapfre.com.br/acesso",
}
CAMPO_SENHA = 'input[type="password"]:visible'
_CAPTCHA_VISIVEL = (
    'iframe[title*="challenge" i]:visible, iframe[src*="/bframe"]:visible,'
    ' input[name*="captcha" i]:visible'
)
_FORMULARIO = f"form:visible:has({CAMPO_SENHA})"
_USUARIO = 'input:is([type="email"],[type="text"],[type="tel"],:not([type])):visible'
# e-mail fica fora; a senha na tela diz que ainda é o login
_CAMPO_TEXTO = 'input:is([type="text"],[type="tel"],[type="number"],:not([type]))'
_CAMPO_CODIGO = f"{_CAMPO_TEXTO}:enabled:visible"
# direto no valor: o portal pode desabilitar ou esconder o campo depois do envio
_LIMPAR = "campos => campos.forEach(c => { c.value = '' })"
_BOTAO_ENVIO = ':is(button:is([type="submit"], :not([type])), input[type="submit"]):visible'
_AUTOFILL = "e => e.matches(':-webkit-autofill')"
_PREENCHIDO = f":scope:has({_USUARIO}:-webkit-autofill):has({CAMPO_SENHA}:-webkit-autofill)"


def _na_landing(pagina: Page) -> bool:
    """Ezze deslogada: página inicial sem campo de senha, só o "ACESSAR" (um <a> sem href)."""
    if not urlsplit(pagina.url).path.lower().startswith("/portal/landing"):
        return False
    return _link_acessar(pagina).count() > 0


def _link_acessar(pagina: Page) -> Locator:
    return pagina.locator("a:visible").filter(has_text=re.compile(r"^\s*acessar\s*$", re.I))


def sem_login(url: str) -> bool:
    partes = urlsplit(url)
    rota = re.split(r"[^a-z-]+", f"{partes.path}/{partes.fragment}".lower())
    return bool({"login", "signin", "sign-in", "entrar", "authorize", "auth"}.intersection(rota))


def _sessao(pagina: Page) -> None:
    if pagina.locator(_CAPTCHA_VISIVEL).count():
        raise FalhaLista("captcha_no_portal")
    if sem_login(pagina.url) or pagina.locator(CAMPO_SENHA).count() or _na_landing(pagina):
        raise FalhaLista("navegador_sem_login")


_CAPTCHA = re.compile(r"captcha|não sou um robô", re.I)
_CODIGO = re.compile(
    r"token|código de (verificação|segurança|acesso)|autenticação em (dois|2)", re.I
)
_SENHA = re.compile(
    r"senha (expirada|expirou|vencida|inv[aá]lida|incorreta)|troca de senha|usu[aá]rio ou senha"
    r"|(troque|altere|crie|cadastre) (a |sua |uma )*nova senha",
    re.I,
)


def motivo_login(texto: str) -> str | None:
    """Por que o login não pode seguir, só pelos textos da tela (nada é lido de campo)."""
    for motivo, padrao in (("captcha", _CAPTCHA), ("codigo", _CODIGO), ("senha", _SENHA)):
        if padrao.search(texto):
            return f"login_{motivo}"
    return None


def _conferir_desafio_login(captcha: int, texto: str) -> None:
    motivo = "login_captcha" if captcha else motivo_login(texto)
    if motivo:
        raise FalhaLista(motivo)


def _conferir_campos(*quantidades: int) -> None:
    if any(quantidade != 1 for quantidade in quantidades):
        raise FalhaLista("login_campo_vazio")


def _origem(url: str) -> tuple[str, str]:
    partes = urlsplit(url)
    return partes.scheme, partes.netloc


def _conferir_tela_codigo(url: str, origem: tuple[str, str], captcha: int, *unicos: int) -> None:
    if captcha:
        raise FalhaLista("login_captcha")
    if _origem(url) != origem or any(quantidade != 1 for quantidade in unicos):
        raise FalhaLista("login_codigo")


def _conferir_depois_do_codigo(
    url: str, origem: tuple[str, str], captcha: int, texto: str, senhas: int
) -> None:
    _conferir_tela_codigo(url, origem, captcha)
    _conferir_desafio_login(0, texto)
    if sem_login(url) or senhas:
        raise FalhaLista("login_codigo")


def _digitar_codigo(pagina: Page, canal: codigo_email.CanalCodigo) -> str | None:
    """Uma tentativa: o motivo da falha, com o campo limpo, ou None. O motivo é devolvido, e não
    levantado aqui, porque o erro do Playwright cita o valor digitado e iria junto no contexto."""
    origem = ("https", _HOSTS["justos"])
    campo = pagina.locator(_CAMPO_CODIGO)
    captcha = pagina.locator(_CAPTCHA_VISIVEL)
    senha = pagina.locator(CAMPO_SENHA)

    def conferir() -> None:
        _conferir_tela_codigo(pagina.url, origem, captcha.count(), campo.count())
        if senha.count():
            raise FalhaLista("login_codigo")

    motivo: str | None = "login_codigo"
    try:
        conferir()
        if codigo := canal.ler():
            conferir()  # a espera pode ter durado minutos
            campo.fill(codigo)
            campo.press("Enter")
            pagina.wait_for_timeout(10000)
            _conferir_depois_do_codigo(
                pagina.url, origem, captcha.count(),
                pagina.locator("body").inner_text(), senha.count(),
            )  # fmt: skip
            motivo = None
    except FalhaLista as falha:
        motivo = str(falha)
    except PlaywrightError:
        pass
    finally:
        if motivo:
            with suppress(PlaywrightError):
                pagina.locator(_CAMPO_TEXTO).evaluate_all(_LIMPAR)
    return motivo


async def _digitar_codigo_youse(
    pagina: PaginaAsync, portal: str, canal: codigo_email.CanalCodigo
) -> str | None:
    """_digitar_codigo na API assíncrona, com o clique no botão, como no login da Youse."""
    origem = _origem(portal)
    campo = pagina.locator(_CAMPO_CODIGO)
    captcha = pagina.locator(_CAPTCHA_VISIVEL)
    senha = pagina.locator(CAMPO_SENHA)
    botao = pagina.locator(f"form:visible:has({_CAMPO_CODIGO}) {_BOTAO_ENVIO}")

    async def conferir() -> None:
        _conferir_tela_codigo(
            pagina.url, origem, await captcha.count(), await campo.count(), await botao.count()
        )
        if await senha.count():
            raise FalhaLista("login_codigo")

    motivo: str | None = "login_codigo"
    try:
        await conferir()
        # em thread: a página segue respondendo enquanto o pai lê a caixa
        if codigo := await asyncio.to_thread(canal.ler):
            await conferir()
            await campo.fill(codigo)
            await botao.click(timeout=3000)
            await pagina.wait_for_timeout(10000)
            _conferir_depois_do_codigo(
                pagina.url, origem, await captcha.count(),
                await pagina.locator("body").inner_text(), await senha.count(),
            )  # fmt: skip
            motivo = None
    except FalhaLista as falha:
        motivo = str(falha)
    except PlaywrightError:
        pass
    finally:
        if motivo:
            with suppress(PlaywrightError):
                await pagina.locator(_CAMPO_TEXTO).evaluate_all(_LIMPAR)
    return motivo


def entrar(pagina: Page) -> None:
    """Envia só o que o Chrome preencheu (spec 043, regra 4)."""
    formulario = pagina.locator(_FORMULARIO)
    if not formulario.count() and _na_landing(pagina):
        _link_acessar(pagina).first.click()
        formulario.first.wait_for()
    captcha = pagina.locator(_CAPTCHA_VISIVEL).count()
    _conferir_desafio_login(captcha, "" if captcha else pagina.locator("body").inner_text())
    usuario = formulario.locator(_USUARIO)
    senha = formulario.locator(CAMPO_SENHA)
    _conferir_campos(formulario.count(), usuario.count(), senha.count())
    # force: na Ezze o rótulo fica por cima do campo; clicar nele também dá o foco
    usuario.click(force=True)
    senha.click(force=True)
    pagina.wait_for_timeout(1000)
    # MAPFRE: a máscara do CPF apaga a marca de preenchimento; lá basta não estar vazio
    com_mascara = _host_ok(pagina.url, _HOSTS["mapfre"])
    usuario_ok = usuario.evaluate("e => e.value !== ''" if com_mascara else _AUTOFILL)
    if not usuario_ok or not senha.evaluate(_AUTOFILL):
        raise FalhaLista("login_campo_vazio")
    preenchido = ":scope" if com_mascara else _PREENCHIDO
    if canal := codigo_email.canal:
        canal.marcar()
    formulario.locator(f"{preenchido} {CAMPO_SENHA}:-webkit-autofill").press("Enter")
    pagina.wait_for_timeout(10000)
    texto = pagina.locator("body").inner_text()
    if canal and motivo_login(texto) == "login_codigo":
        if motivo := _digitar_codigo(pagina, canal):
            raise FalhaLista(motivo)
        return
    _conferir_desafio_login(0, texto)
    try:
        _sessao(pagina)
    except FalhaLista:
        raise FalhaLista("login_recusado") from None


async def entrar_youse(
    pagina: PaginaAsync, portal: str, reservar_login: Callable[[], None]
) -> None:
    """Clica no botão de envio do formulário preenchido pelo Chrome."""

    def conferir_origem() -> None:
        atual, esperado = urlsplit(pagina.url), urlsplit(portal)
        if (atual.scheme, atual.netloc) != (esperado.scheme, esperado.netloc):
            raise FalhaLista("login_fora_do_portal")

    async def conferir_desafio() -> None:
        captcha = await pagina.locator(_CAPTCHA_VISIVEL).count()
        _conferir_desafio_login(
            captcha, "" if captcha else await pagina.locator("body").inner_text()
        )

    conferir_origem()
    await conferir_desafio()
    formulario = pagina.locator(_FORMULARIO)
    usuario = formulario.locator(_USUARIO)
    senha = formulario.locator(CAMPO_SENHA)
    _conferir_campos(await formulario.count(), await usuario.count(), await senha.count())
    await usuario.click(force=True)
    await senha.click(force=True)
    await pagina.wait_for_timeout(1000)
    conferir_origem()
    await conferir_desafio()
    if not await usuario.evaluate(_AUTOFILL) or not await senha.evaluate(_AUTOFILL):
        raise FalhaLista("login_campo_vazio")
    botao = formulario.locator(f"{_PREENCHIDO} {_BOTAO_ENVIO}")
    if await botao.count() != 1:
        raise FalhaLista("login_recusado")
    reservar_login()
    if canal := codigo_email.canal:
        await asyncio.to_thread(canal.marcar)
        conferir_origem()  # a marcação pode levar minutos
        await conferir_desafio()
    await botao.click(timeout=3000)
    await pagina.wait_for_timeout(10000)
    conferir_origem()
    if canal and motivo_login(await pagina.locator("body").inner_text()) == "login_codigo":
        if motivo := await _digitar_codigo_youse(pagina, portal, canal):
            raise FalhaLista(motivo)
        return
    await conferir_desafio()
    if sem_login(pagina.url) or await pagina.locator(CAMPO_SENHA).count():
        raise FalhaLista("login_recusado")


@contextmanager
def trava_chrome(espera: float = 600, arquivo: Path | None = None) -> Iterator[None]:
    """Uma leitura por vez no Chrome dedicado; desiste depois de `espera` segundos."""
    caminho = arquivo or _TRAVA_CHROME
    caminho.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with caminho.open("a") as trava:
        limite = time.monotonic() + espera
        while True:
            try:
                flock(trava, LOCK_EX | LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= limite:
                    raise FalhaLista("chrome_ocupado") from None
                time.sleep(5)
        yield


def _linha(codigo: object, nome: str, documento: object, status: str) -> Linha:
    doc = normalizar_documento(documento)
    codigo = str(codigo or "").strip()
    if doc.tipo == "pf" and doc.digitos:
        codigo = "pf-" + hashlib.sha256(doc.digitos.encode()).hexdigest()[:12]
    if not codigo or not nome.strip():
        raise FalhaLista("registro_invalido")
    if doc.motivo in {"invalido", "ambiguo"}:
        raise FalhaLista("documento_invalido")
    # spec 043, regra 10: o CPF fica no CSV de 30 dias (pasta 0700) para casar por documento
    return codigo, nome.strip(), doc.digitos or "", status


def _total_texto(pagina: Page, padrao: re.Pattern[str]) -> int:
    texto = pagina.get_by_text(padrao).first.inner_text()
    achou = padrao.search(texto)
    if achou is None:
        raise FalhaLista("total_indisponivel")
    return int(re.sub(r"\D", "", next(g for g in achou.groups() if g is not None)))


def ler_zurich(pagina: Page) -> Coleta:
    _sessao(pagina)
    seletor = "table.results-table.table-sorter tbody tr"
    paginador = ".results-nav-pages"
    usuario = pagina.locator('select:visible:has(option:text-is("Selecione..."))')
    if usuario.count() and not pagina.locator("select[name=perpage]").count():
        # depois do login, a lista só abre com o usuário da assessoria escolhido
        if usuario.count() != 1 or usuario.locator("option").count() != 2:
            raise FalhaLista("escolha_de_usuario")
        usuario.select_option(index=1)
    tamanho = pagina.locator("select[name=perpage], select:has(option:text-is('50'))").last
    tamanho.select_option("50")
    linhas: list[Linha] = []
    padrao = re.compile(r"(\d+)\s+de\s+(\d+)", re.I)

    def posicao() -> tuple[int, int]:
        achou = padrao.search(pagina.locator(paginador).inner_text())
        if achou is None:
            raise FalhaLista("total_indisponivel")
        return int(achou[1]), int(achou[2])

    def esperar(numero: int | None = None) -> None:
        # o número troca na hora; a tabela fica vazia até as linhas chegarem
        pagina.wait_for_function(
            r"""([nav, linhas, n]) => {
                const texto = document.querySelector(nav)?.innerText ?? '';
                const achou = /(\d+)\s+de\s+\d+/i.exec(texto);
                return achou && (n === null || Number(achou[1]) === n)
                    && document.querySelector(linhas);
            }""",
            arg=[paginador, seletor, numero],
        )

    esperar()
    # a aba pode ter ficado numa página adiante: volta à 1 antes de ler
    for _ in range(1000):
        atual, paginas = posicao()
        if atual <= 1:
            break
        pagina.locator("a.results-nav-pages__btn--prev").click()
        esperar(atual - 1)
    if not 1 <= paginas <= 1000:
        raise FalhaLista("total_indisponivel")
    for numero in range(1, paginas + 1):
        _sessao(pagina)
        if posicao() != (numero, paginas):
            raise FalhaLista("paginacao_incompleta")
        dados = pagina.locator(seletor).evaluate_all(
            "rows => rows.map(r => [r.cells[1]?.innerText, r.cells[2]?.innerText])"
        )
        if not 1 <= len(dados) <= 50 or (numero < paginas and len(dados) != 50):
            raise FalhaLista("paginacao_incompleta")
        linhas.extend(_linha(codigo, nome or "", None, "") for codigo, nome in dados)
        if numero < paginas:
            pagina.locator("a.results-nav-pages__btn--next").click()
            esperar(numero + 1)
    return linhas, len({linha[0] for linha in linhas})


def ler_ezze(pagina: Page) -> Coleta:
    _sessao(pagina)
    if urlsplit(pagina.url).fragment != "/home":
        pagina.evaluate("location.hash='#/home'")
        pagina.wait_for_function("location.hash === '#/home'")
        pagina.get_by_text("Nome corretor(a)", exact=True).first.wait_for(state="hidden")
        _sessao(pagina)
    with pagina.expect_response(
        lambda r: (
            urlsplit(r.url).hostname == "bus.ezzeseguros.com.br"
            and urlsplit(r.url).path.endswith("/obter-corretores-assessoria")
            and r.request.method != "OPTIONS"
        ),
        timeout=30000,
    ) as evento:
        pagina.evaluate("location.hash='#/apolices'")
    resposta = evento.value
    _sessao(pagina)
    if resposta.status in (401, 403):
        raise FalhaLista("navegador_sem_login")
    if not resposta.ok:
        raise FalhaLista("erro_portal")
    itens = resposta.json()["objetoRetorno"]["ConsultaCorretoresAssessoria"]
    if not isinstance(itens, list):
        raise FalhaLista("total_indisponivel")
    linhas = []
    for item in itens:
        ativo = str(item["Ativo"]).lower()
        if ativo not in {"true", "false"}:
            raise FalhaLista("registro_invalido")
        linhas.append(
            _linha(
                item["CodigoPessoa"],
                item["NomePessoa"],
                item["NumeroCpfCnpj"],
                "Ativo" if ativo == "true" else "Inativo",
            )
        )
    return linhas, len(itens)


_SUHAI_LISTAR = """async () => {
    const el = document.querySelector('[ng-app],[data-ng-app]') || document.documentElement;
    const inj = angular.element(el).injector() || angular.element(document.body).injector();
    const http = inj.get('$http');
    const linhas = [];
    let total = 0;
    for (const tipo of ['J', 'F']) {
        const ids = new Set();
        for (let pagina = 1; pagina <= 100; pagina++) {
            let dados;
            try {
                dados = (await http.post('api/corretor/getAll', {
                    RowsPage: 100, PageNumber: pagina, cd_TipoPessoa: tipo
                })).data;
            } catch (erro) {
                return {erro: erro.status === 401 || erro.status === 403
                    ? 'navegador_sem_login' : 'erro_portal'};
            }
            let itens = dados;
            for (const chave of ['data', 'Data', 'result', 'Result', 'lista', 'Items', 'items']) {
                if (itens && !Array.isArray(itens) && itens[chave]) itens = itens[chave];
            }
            if (!Array.isArray(itens)) {
                itens = Object.values(dados || {}).find(Array.isArray);
            }
            if (!itens) return {erro: 'resposta_invalida'};
            if (pagina === 1 && itens.length) total += Number(itens[0].count);
            let novos = 0;
            for (const c of itens) {
                if (ids.has(c.id_Corretor)) continue;
                ids.add(c.id_Corretor);
                novos++;
                linhas.push([c.id_Corretor, c.ds_NomeRazaoSocial, c.cd_Cnpj || c.cd_Cpf,
                    c.ds_StatusCorretor || c.ds_Status || c.id_StatusCorretor
                        || c.cd_Status || '']);
            }
            if (!novos) break;
            if (pagina === 100) return {erro: 'paginacao_incompleta'};
        }
    }
    return {linhas, total};
}"""


def ler_suhai(pagina: Page) -> Coleta:
    _sessao(pagina)
    dados = pagina.evaluate(_SUHAI_LISTAR)
    _sessao(pagina)
    if "erro" in dados:
        raise FalhaLista(dados["erro"])
    linhas = [
        _linha(codigo, nome, doc, "Ativo" if str(status) == "1" else str(status))
        for codigo, nome, doc, status in dados["linhas"]
    ]
    # total do servidor; o da tela depende do filtro e de qual lista está aberta
    if dados["total"] != len(linhas):
        raise FalhaLista("total_incompleto")
    return linhas, len(linhas)


_JUSTOS_LISTA = "https://assessorias.justos.com.br/relatorios"
_JUSTOS_TABELA = r"""() => {
    for (const tabela of document.querySelectorAll('table, [role="table"], [role="grid"]')) {
        const cab = [...tabela.querySelectorAll('thead th, [role="columnheader"]')];
        const col = rotulo => cab.findIndex(c => rotulo.test(c.innerText.trim()));
        const nome = col(/^nome(?: da corretora)?$/i);
        const doc = col(/^(?:cnpj\s*\/\s*cpf|cpf\s*\/\s*cnpj|cnpj)$/i);
        const susep = col(/^susep$/i);
        if (nome < 0 || doc < 0) continue;
        const resultado = [];
        for (const linha of tabela.querySelectorAll('tbody tr, [role="row"]')) {
            const cel = linha.querySelectorAll(
                'th, td, [role="rowheader"], [role="cell"], [role="gridcell"]');
            if (!cel.length) continue;
            resultado.push([cel[nome]?.innerText, cel[doc]?.innerText,
                susep < 0 ? '' : cel[susep]?.innerText]);
        }
        return resultado;
    }
    return null;
}"""


# a tabela mostra linhas vazias enquanto a página seguinte carrega
_JUSTOS_TROCOU = f"""anterior => {{
    const atual = ({_JUSTOS_TABELA})();
    return atual?.length && atual.every(([nome, doc]) => (nome || doc || '').trim())
        && JSON.stringify(atual) !== JSON.stringify(anterior);
}}"""


_JUSTOS_API = re.compile(r"https://api\.justos\.com\.br/")


def ler_justos(pagina: Page) -> Coleta:
    _sessao(pagina)
    recusadas: list[str] = []
    pagina.on("response", lambda r: recusadas.append(r.url) if r.status == 401 else None)
    # sempre abre de novo: a coleta da produção usa a mesma aba e pode deixá-la em outra tabela
    pagina.goto(_JUSTOS_LISTA, wait_until="domcontentloaded")
    try:
        pagina.wait_for_function(_JUSTOS_TROCOU, arg=None)
    except PlaywrightError:
        _sessao(pagina)
        # sessão vencida no servidor: a tela abre, o 401 só chega à consulta e a tabela não carrega
        if any(_JUSTOS_API.match(url) for url in recusadas):
            raise FalhaLista("navegador_sem_login") from None
        raise
    total = _total_texto(
        pagina,
        re.compile(
            r"(?:\b\d+\s*[–-]\s*\d+\s+de|\btotal(?: de corretor(?:es|as))?:?)\s*([\d.]+)"
            r"|([\d.]+)\s+corretor(?:es|as)\b|\bver\s+([\d.]+)\s+itens\b",
            re.I,
        ),
    )
    atual = pagina.locator('nav[aria-label="Paginação"] [aria-current="page"]')
    if atual.count() and atual.first.get_attribute("aria-label") != "Página 1":
        anterior = pagina.evaluate(_JUSTOS_TABELA)
        pagina.get_by_role("button", name="Página 1", exact=True).click()
        pagina.wait_for_function(_JUSTOS_TROCOU, arg=anterior)
    linhas: list[Linha] = []
    paginas_vistas: set[tuple[tuple[str | None, ...], ...]] = set()
    while len(linhas) < total:
        _sessao(pagina)
        dados = pagina.evaluate(_JUSTOS_TABELA)
        assinatura = tuple(tuple(linha) for linha in dados or ())
        if not assinatura or assinatura in paginas_vistas:
            raise FalhaLista("paginacao_incompleta")
        paginas_vistas.add(assinatura)
        for nome, doc, susep in dados:
            codigo = re.sub(r"\D", "", susep or doc or "")
            linhas.append(_linha(codigo, nome or "", doc, ""))
        if len(linhas) < total:
            pagina.get_by_role("button", name=re.compile(r"próxim[ao]|next", re.I)).click()
            pagina.wait_for_function(_JUSTOS_TROCOU, arg=dados)
    return linhas, total


# seletor de corretora do robô antigo de consulta (scripts/mapfre_cnpj.py)
_MAPFRE_TELA = "https://negocios.mapfre.com.br/tela-principal"
_MAPFRE_ABRIR = "rounded-select-whith-filter.broker-select-with-icon ion-item"
_MAPFRE_EXPIROU = "ion-modal.session-expired-modal"
_MAPFRE_CODIGO = "ion-modal.broker-internal-code-modal:visible"
_MAPFRE_SAIR = "ion-modal.confirm-modal ion-button:visible"
_MAPFRE_CAMPO = f"{_MAPFRE_CODIGO} select-whith-filter ion-input"
_MAPFRE_ITENS = "ion-list.select-filter__list ion-item"
_MAPFRE_AVISOS = 8  # cliques
_MAPFRE_PRAZO = 45.0  # segundos


def _sessao_mapfre(pagina: Page) -> None:
    _sessao(pagina)
    if "acesso" in urlsplit(pagina.url).path.lower():
        raise FalhaLista("navegador_sem_login")


def ler_mapfre(pagina: Page) -> Coleta:
    """Lê os nomes cortados no seletor, sem código nem documento.

    Depois do login, a janela do código interno cobre a tela e traz a mesma lista no primeiro
    campo: lê ali, sem escolher nem salvar. Fecha a lista com Esc.
    """
    _sessao_mapfre(pagina)
    itens = pagina.locator(_MAPFRE_ITENS)
    abriu = not itens.count()
    if abriu:
        try:
            pagina.goto(_MAPFRE_TELA, wait_until="domcontentloaded")
            _sessao_mapfre(pagina)
            try:
                pagina.locator(_MAPFRE_ABRIR).first.click()
            except PlaywrightError:
                if not pagina.locator(_MAPFRE_CODIGO).count():
                    raise
                try:
                    pagina.locator(_MAPFRE_CAMPO).first.click()
                except PlaywrightError:
                    # sessão vencida no servidor: o 401 só chega à lista e a janela não carrega
                    raise FalhaLista("navegador_sem_login") from None
            itens.first.wait_for()
            pagina.wait_for_timeout(1000)
        except PlaywrightError:
            _sessao_mapfre(pagina)
            # só depois de recarregar: antes disso a janela pode ser de uma sessão já renovada
            if pagina.locator(_MAPFRE_EXPIROU).count():
                raise FalhaLista("navegador_sem_login") from None
            raise FalhaLista("tela_inesperada_ou_incompleta") from None
    nomes = [n.replace("\u200b", "").strip() for n in itens.all_text_contents()]
    if abriu:
        pagina.keyboard.press("Escape")
    # sem o "TODOS" a lista está filtrada ou é outra
    if "TODOS" not in {n.upper() for n in nomes}:
        raise FalhaLista("tela_inesperada_ou_incompleta")
    linhas = [
        # o código sai do nome: estável entre leituras; nunca vai para o vínculo
        _linha("nome-" + hashlib.sha256(normalizar_nome(n).encode()).hexdigest()[:12], n, None, "")
        for n in nomes
        if n.upper() != "TODOS"
    ]
    return linhas, len(linhas)


LEITORES: dict[str, Callable[[Page], Coleta]] = {
    "zurich": ler_zurich,
    "ezze": ler_ezze,
    "suhai": ler_suhai,
    "justos": ler_justos,
    "mapfre": ler_mapfre,
}


def _host_ok(url: str, host: str) -> bool:
    partes = urlsplit(url)
    dominio = partes.hostname or ""
    return partes.scheme == "https" and (dominio == host or dominio.endswith(f".{host}"))


def _ativar_aba(host: str) -> bool:
    """Chrome congela abas em segundo plano; ativar a do host a devolve ao Playwright."""
    try:
        with urlopen(f"{_CDP}/json/list", timeout=3) as resp:  # noqa: S310 — só 127.0.0.1
            abas = json.load(resp)
        for aba in abas:
            if aba.get("type") == "page" and _host_ok(str(aba.get("url", "")), host):
                aba_id = quote(str(aba["id"]), safe="")
                with urlopen(f"{_CDP}/json/activate/{aba_id}", timeout=3):  # noqa: S310
                    pass
                return True
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return False


def _buscar_aba(browser: Browser, host: str) -> Page | None:
    for contexto in browser.contexts:
        for pagina in contexto.pages:
            if _host_ok(pagina.url, host):
                return pagina
    return None


def _target_info(pagina: Page) -> tuple[str, str]:
    try:
        cdp = pagina.context.new_cdp_session(pagina)
    except PlaywrightError:
        return "", ""
    try:
        info = cdp.send("Target.getTargetInfo")
    except PlaywrightError:
        return "", ""
    finally:
        with suppress(PlaywrightError):
            cdp.detach()
    alvo = info.get("targetInfo") if isinstance(info, dict) else None
    if not isinstance(alvo, dict):
        return "", ""
    return str(alvo.get("targetId", "")), str(alvo.get("url", ""))


def _paginas_em_erro(browser: Browser) -> Iterator[Page]:
    for contexto in browser.contexts:
        for pagina in contexto.pages:
            if pagina.url.startswith("chrome-error://"):
                yield pagina


def _buscar_aba_em_erro(browser: Browser, host: str) -> Page | None:
    for pagina in _paginas_em_erro(browser):
        if _host_ok(_target_info(pagina)[1], host):
            return pagina
    return None


def _target_em_erro(browser: Browser, target_id: str | None) -> bool:
    if not target_id:
        return False
    return any(_target_info(pagina)[0] == target_id for pagina in _paginas_em_erro(browser))


def _fechar_target(cdp: CDPSession, target_id: str | None) -> None:
    if target_id:
        with suppress(PlaywrightError):
            cdp.send("Target.closeTarget", {"targetId": target_id})


def _fechar_target_browser(browser: Browser, target_id: str | None) -> None:
    if not target_id:
        return
    with suppress(PlaywrightError):
        cdp = browser.new_browser_cdp_session()
        try:
            _fechar_target(cdp, target_id)
        finally:
            with suppress(PlaywrightError):
                cdp.detach()


def _garantir_aba_do_host(
    browser: Browser, pagina: Page, host: str, target_criado: str | None
) -> None:
    if not _host_ok(pagina.url, host):
        _fechar_target_browser(browser, target_criado)
        raise FalhaLista("aba_nao_abriu")


def _abrir_aba(browser: Browser, host: str, url: str) -> tuple[Page, str | None]:
    try:
        cdp = browser.new_browser_cdp_session()
    except PlaywrightError:
        raise FalhaLista("aba_nao_abriu") from None
    target_id: str | None = None
    try:
        try:
            resposta = cdp.send("Target.createTarget", {"url": url, "background": True})
        except PlaywrightError:
            raise FalhaLista("aba_nao_abriu") from None
        if isinstance(resposta, dict) and isinstance(resposta.get("targetId"), str):
            target_id = resposta["targetId"]
        fim = time.monotonic() + _ESPERA_ABA
        while True:
            if pagina := _buscar_aba(browser, host):
                return pagina, target_id
            if _target_em_erro(browser, target_id):
                raise FalhaLista("aba_nao_abriu")
            resto = fim - time.monotonic()
            if resto <= 0:
                raise FalhaLista("aba_nao_abriu")
            if browser.contexts:
                with suppress(PlaywrightError):
                    browser.contexts[0].wait_for_event("page", timeout=min(500.0, resto * 1000.0))
            else:
                time.sleep(min(0.5, resto))
    except BaseException:
        _fechar_target(cdp, target_id)
        raise
    finally:
        with suppress(PlaywrightError):
            cdp.detach()


def _fechar_avisos_mapfre(pagina: Page, senha: Locator) -> None:
    """A sessão morta empilha avisos, e o "Sair" pode chegar segundos depois: fecha até a senha."""
    sair = pagina.locator(_MAPFRE_SAIR).filter(has_text=re.compile(r"^\s*Sair\s*$"))
    entendido = pagina.locator(f"{_MAPFRE_EXPIROU}:visible ion-button:visible").filter(
        has_text=re.compile(r"^\s*Entendido\s*$")
    )
    fim = time.monotonic() + _MAPFRE_PRAZO
    for _ in range(_MAPFRE_AVISOS):
        resto = fim - time.monotonic()
        if resto <= 0:
            return
        senha.or_(sair).or_(entendido).first.wait_for(timeout=resto * 1000)
        if senha.count():
            return
        for botao in (sair, entendido):
            if botao.count():
                try:
                    botao.last.click(timeout=2000)
                    break
                except PlaywrightError:  # outro aviso na frente: tenta o outro botão
                    pass
        pagina.wait_for_timeout(500)


def _ler[T](
    pagina: Page,
    leitor: Callable[[Page], T],
    reservar_login: Callable[[], None] | None,
    tela_login: str | None = None,
) -> T:
    if reservar_login is None:
        return leitor(pagina)
    for ultima in (False, True):
        try:
            _sessao(pagina)
        except FalhaLista as falha:
            if str(falha) != "navegador_sem_login":
                raise FalhaLista("login_captcha") from None
            # aba parada na tela do código: sem voltar ao login, o envio do dia se perde
            if codigo_email.canal and tela_login and not pagina.locator(CAMPO_SENHA).count():
                pagina.goto(tela_login, wait_until="domcontentloaded")
                with suppress(PlaywrightError):  # sem o campo, `entrar` dá o motivo
                    pagina.locator(CAMPO_SENHA).first.wait_for()
            reservar_login()
            entrar(pagina)
        try:
            try:
                return leitor(pagina)
            except PlaywrightError:  # a tela sumiu: se foi para o login, vale como sessão caída
                _sessao(pagina)
                raise
        except FalhaLista as falha:
            # sessão vencida no servidor: o portal só mostra o login depois da primeira consulta
            if ultima or str(falha) != "navegador_sem_login":
                raise
            if tela_login:
                pagina.goto(tela_login, wait_until="domcontentloaded")
                try:
                    senha = pagina.locator(CAMPO_SENHA).first
                    if tela_login == _TELA_LOGIN["mapfre"]:
                        _fechar_avisos_mapfre(pagina, senha)
                    else:
                        fechar = (
                            pagina.locator(_MAPFRE_SAIR)
                            .filter(has_text=re.compile(r"^\s*Sair\s*$"))
                            .first
                        )
                        senha.or_(fechar).first.wait_for()
                        if fechar.count():
                            fechar.click()
                            senha.wait_for()
                except PlaywrightError:
                    _sessao(pagina)  # sem tela de login, o portal renovou a sessão: lê de novo
            pagina.wait_for_timeout(3000)
    raise AssertionError("inalcançável")


def coletar(seguradora: str, *, reservar_login: Callable[[], None] | None = None) -> Coleta:
    """login: com a sessão caída, tenta uma vez o login pelo preenchimento do Chrome."""
    return ler_na_aba(seguradora, LEITORES[seguradora], reservar_login=reservar_login)


def entrar_na_aba(seguradora: str, reservar_login: Callable[[], None]) -> None:
    """Só o login, sem ler nada: a sessão vencida no servidor só aparece indo à tela de login."""
    conferir = True

    def reservar() -> None:
        nonlocal conferir
        conferir = False
        reservar_login()

    def leitor(_: Page) -> None:
        nonlocal conferir
        if conferir:
            conferir = False
            raise FalhaLista("navegador_sem_login")

    ler_na_aba(seguradora, leitor, reservar_login=reservar)


def ler_na_aba[T](
    seguradora: str,
    leitor: Callable[[Page], T],
    *,
    reservar_login: Callable[[], None] | None = None,
) -> T:
    """Roda o leitor na aba da seguradora (abre uma se faltar); o chamador detém a trava."""
    from app.cadastros.drive_legados import FalhaDrive, _garantir_chrome

    host = _HOSTS[seguradora]
    try:
        _garantir_chrome()
    except (FalhaDrive, OSError, subprocess.SubprocessError):
        raise FalhaLista("navegador_indisponivel") from None
    ativou = _ativar_aba(host)
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.connect_over_cdp(_CDP, timeout=15000)
        except PlaywrightError:
            raise FalhaLista("navegador_indisponivel") from None
        pagina = _buscar_aba(browser, host)
        if pagina is None:
            for _ in range(4):
                time.sleep(0.5)
                if pagina := _buscar_aba(browser, host):
                    break
        target_criado: str | None = None
        recarregada = False
        if pagina is None:
            pagina = _buscar_aba_em_erro(browser, host)
            if pagina is not None:
                pagina.set_default_timeout(15000)
                try:
                    pagina.goto(_URLS_INICIAIS[seguradora], wait_until="domcontentloaded")
                except PlaywrightError:
                    raise FalhaLista("aba_nao_abriu") from None
                recarregada = True
            elif ativou:
                raise FalhaLista("aba_nao_abriu")
            else:
                pagina, target_criado = _abrir_aba(browser, host, _URLS_INICIAIS[seguradora])
                _ativar_aba(host)
                recarregada = True
        pagina.set_default_timeout(15000)
        if recarregada:
            with suppress(PlaywrightError):
                pagina.wait_for_load_state("networkidle", timeout=15000)
            _garantir_aba_do_host(browser, pagina, host, target_criado)
        try:
            pagina.wait_for_function("document.readyState !== 'loading'")
        except PlaywrightError:
            if recarregada:
                _fechar_target_browser(browser, target_criado)
                raise FalhaLista("aba_nao_abriu") from None
            _sessao(pagina)
            raise FalhaLista("tela_inesperada_ou_incompleta") from None
        if recarregada:
            _garantir_aba_do_host(browser, pagina, host, target_criado)
        try:
            return _ler(
                pagina,
                leitor,
                reservar_login,
                _TELA_LOGIN.get(seguradora),
            )
        except FalhaLista:
            if not _host_ok(pagina.url, host):  # sem isso sobraria uma aba por rodada
                _fechar_target_browser(browser, target_criado)
            raise
        except PlaywrightError:
            if target_criado:
                _garantir_aba_do_host(browser, pagina, host, target_criado)
            _sessao(pagina)
            raise FalhaLista("tela_inesperada_ou_incompleta") from None


def processar(
    seguradora: str,
    tenant: UUID,
    dry_run: bool,
    cruzar_arquivo: Callable[[str, Path, UUID], int],
    *,
    pasta: Path = _PASTA,
    coletor: Callable[[str], Coleta] | None = None,
    ensaio: Callable[[list[Linha]], None] | None = None,
) -> int:
    """leitura_arquivo.processar com o Chrome como coletor padrão."""
    return leitura_arquivo.processar(
        seguradora,
        tenant,
        dry_run,
        cruzar_arquivo,
        pasta=pasta,
        coletor=coletor or coletar,
        ensaio=ensaio,
    )


def listas_cli(
    url: str | None,
    seguradora: str,
    tenant: str,
    dry_run: bool,
    cruzar_arquivo: Callable[[str, Path, UUID], int],
) -> int:
    from app.cadastros.vistoria import FalhaVistoria, _tenant

    try:
        engine = abrir_engine(url)
        if engine is None:
            print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
            return 2
        try:
            with engine.begin() as conn:
                tenant_id = _tenant(conn, tenant)
        finally:
            engine.dispose()
        with trava_chrome():
            return processar(seguradora, tenant_id, dry_run, cruzar_arquivo)
    except (FalhaLista, FalhaVistoria) as erro:
        print(str(erro), file=sys.stderr)
    except SQLAlchemyError:
        print("falha_banco", file=sys.stderr)
    except (KeyError, ValueError, TypeError, AttributeError, OSError, csv.Error, PlaywrightError):
        print("falha_na_coleta_ou_no_arquivo", file=sys.stderr)
    return 1
