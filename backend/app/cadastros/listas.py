"""Coleta listas no Chrome dedicado, só leitura."""

import csv
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from fcntl import LOCK_EX, LOCK_NB, flock
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urlsplit
from urllib.request import urlopen
from uuid import UUID

from playwright.async_api import Page as PaginaAsync
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page, sync_playwright
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.base_corretores.adapters._portal_csv import ler_coletado
from app.base_corretores.normalizacao import normalizar_documento, normalizar_nome
from app.db import sqlalchemy_url

_CDP = "http://127.0.0.1:9224"
_PASTA = Path.home() / ".local/state/crm/listas"
_CAB = ("codigo", "nome", "cnpj", "status_no_portal")
_ARQUIVO = re.compile(r"(ezze|zurich|suhai|justos|youse|mapfre)_[\w-]+\.csv")
# um processo por vez no Chrome 9224 (listas, vistoria, Drive): spec 043, ajuste 14
_TRAVA_CHROME = Path.home() / ".local/state/crm/chrome-9224.trava"
_HOSTS = {
    "zurich": "zurich.com.br",
    "ezze": "portal.ezzeseguros.com.br",
    "suhai": "suhaiseguradoracotacao.com.br",
    "justos": "assessorias.justos.com.br",
    "mapfre": "negocios.mapfre.com.br",
}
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
_AUTOFILL = "e => e.matches(':-webkit-autofill')"
_PREENCHIDO = f":scope:has({_USUARIO}:-webkit-autofill):has({CAMPO_SENHA}:-webkit-autofill)"
Linha = tuple[str, str, str, str]
Coleta = tuple[list[Linha], int]


class FalhaLista(RuntimeError):
    pass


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
    formulario.locator(f"{preenchido} {CAMPO_SENHA}:-webkit-autofill").press("Enter")
    pagina.wait_for_timeout(10000)
    _conferir_desafio_login(0, pagina.locator("body").inner_text())
    try:
        _sessao(pagina)
    except FalhaLista:
        raise FalhaLista("login_recusado") from None


def _reservar_login(engine: Engine, tenant: UUID, seguradora: str) -> None:
    with engine.begin() as conn:
        if seguradora == "youse":
            # A sessão da Youse é compartilhada pelos serviços e pelos tenants.
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('crm.login.youse'))"))
            if conn.scalar(
                text("""
                SELECT EXISTS (
                    SELECT 1 FROM controle_leitura_portal
                    WHERE seguradora = 'youse'
                      AND dia_login = (now() AT TIME ZONE 'America/Sao_Paulo')::date
                )
            """)
            ):
                raise FalhaLista("login_bloqueado")
        reservado = conn.execute(
            text("""
            INSERT INTO controle_leitura_portal (tenant_id, seguradora, dia_login)
            VALUES (:t, :s, (now() AT TIME ZONE 'America/Sao_Paulo')::date)
            ON CONFLICT (tenant_id, seguradora) DO UPDATE SET dia_login = EXCLUDED.dia_login
            WHERE controle_leitura_portal.dia_login IS DISTINCT FROM EXCLUDED.dia_login
            RETURNING dia_login
        """),
            {"t": tenant, "s": seguradora},
        ).first()
        if reservado is None:
            raise FalhaLista("login_bloqueado")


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
    botao = formulario.locator(
        f'{_PREENCHIDO} :is(button:is([type="submit"], :not([type])), input[type="submit"]):visible'
    )
    if await botao.count() != 1:
        raise FalhaLista("login_recusado")
    reservar_login()
    await botao.click(timeout=3000)
    await pagina.wait_for_timeout(10000)
    conferir_origem()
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


def _ativar_aba(host: str) -> None:
    """Chrome congela abas em segundo plano; ativar a do host a devolve ao Playwright."""
    try:
        with urlopen(f"{_CDP}/json/list", timeout=3) as resp:  # noqa: S310 — só 127.0.0.1
            abas = json.load(resp)
        for aba in abas:
            if aba.get("type") == "page" and _host_ok(str(aba.get("url", "")), host):
                aba_id = quote(str(aba["id"]), safe="")
                with urlopen(f"{_CDP}/json/activate/{aba_id}", timeout=3):  # noqa: S310
                    pass
                return
    except (OSError, ValueError, KeyError, TypeError):
        return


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
                    # MAPFRE: a tela guarda a sessão morta e pede para sair ou avisa que expirou
                    fechar = (
                        pagina.locator(_MAPFRE_SAIR)
                        .filter(has_text=re.compile(r"^\s*Sair\s*$"))
                        .first
                    )
                    if tela_login == _TELA_LOGIN["mapfre"]:
                        entendido = (
                            pagina.locator(f"{_MAPFRE_EXPIROU}:visible ion-button:visible")
                            .filter(has_text=re.compile(r"^\s*Entendido\s*$"))
                            .last
                        )
                        fechar = fechar.or_(entendido).last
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


def ler_na_aba[T](
    seguradora: str,
    leitor: Callable[[Page], T],
    *,
    reservar_login: Callable[[], None] | None = None,
) -> T:
    """Roda o leitor na aba já aberta da seguradora; o chamador detém a trava do Chrome."""
    host = _HOSTS[seguradora]
    _ativar_aba(host)
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.connect_over_cdp(_CDP, timeout=15000)
        except PlaywrightError:
            raise FalhaLista("navegador_indisponivel") from None
        for tentativa in range(5):
            for contexto in browser.contexts:
                for pagina in contexto.pages:
                    if not _host_ok(pagina.url, host):
                        continue
                    pagina.set_default_timeout(15000)
                    try:
                        pagina.wait_for_function("document.readyState !== 'loading'")
                        return _ler(
                            pagina,
                            leitor,
                            reservar_login,
                            _TELA_LOGIN.get(seguradora),
                        )
                    except PlaywrightError:
                        _sessao(pagina)
                        raise FalhaLista("tela_inesperada_ou_incompleta") from None
            if tentativa < 4:
                time.sleep(0.5)
    raise FalhaLista("navegador_sem_login")


def _arquivos(pasta: Path, agora: datetime, *, expurgar: bool) -> list[Path]:
    corte = (agora - timedelta(days=30)).timestamp()
    recentes = []
    for arquivo in pasta.glob("*.csv"):
        if not _ARQUIVO.fullmatch(arquivo.name) or arquivo.is_symlink() or not arquivo.is_file():
            continue
        if arquivo.stat().st_mtime < corte:
            if expurgar:
                arquivo.unlink()
        else:
            recentes.append(arquivo)
    return recentes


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
    """coletor: quem lê o portal (a Youse vem da vistoria). ensaio: no dry-run, recebe a lista
    já conferida (travas de total e 80%) sem nada gravado."""
    if not dry_run:
        pasta.mkdir(parents=True, mode=0o700, exist_ok=True)
    descritor = os.open(pasta, os.O_DIRECTORY | os.O_NOFOLLOW) if pasta.exists() else None
    try:
        if descritor is not None:
            flock(descritor, LOCK_EX)
            if not dry_run:
                os.fchmod(descritor, 0o700)
        agora = datetime.now(UTC)
        arquivos = _arquivos(pasta, agora, expurgar=not dry_run)
        prefixo = f"{seguradora}_{tenant}_"
        marcador = pasta / f"{prefixo}total"
        anteriores = [arq for arq in arquivos if arq.name.startswith(prefixo)]
        anterior = 0
        for arquivo in anteriores:
            with arquivo.open(encoding="utf-8", newline="") as fonte:
                anterior = max(anterior, sum(1 for _ in csv.reader(fonte, delimiter=";")) - 1)
        if (
            not anteriores
            and marcador.is_file()
            and marcador.stat().st_mtime >= (agora - timedelta(days=30)).timestamp()
        ):
            anterior = int(marcador.read_text(encoding="ascii"))
        linhas, esperado = (coletor or coletar)(seguradora)
        print(f"coletadas={len(linhas)} esperadas={esperado} anteriores={anterior}")
        if len(linhas) != esperado:
            raise FalhaLista("total_incompleto")
        if not linhas:
            raise FalhaLista("lista_vazia")
        if 5 * len(linhas) < 4 * anterior:
            raise FalhaLista("total_abaixo_de_80_por_cento")
        if dry_run:
            if ensaio is not None:
                ensaio(linhas)
            return 0
        destino = pasta / f"{prefixo}{agora:%Y%m%dT%H%M%S%f}.csv"
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=pasta, delete=False
        ) as temporario:
            rascunho = Path(temporario.name)
            try:
                escritor = csv.writer(temporario, delimiter=";")
                escritor.writerow(_CAB)
                escritor.writerows(linhas)
                temporario.close()
                ler_coletado(rascunho, sem_status=seguradora in {"zurich", "justos"})
                rascunho.replace(destino)
            finally:
                rascunho.unlink(missing_ok=True)
        # lista que não chegou a ser cruzada não pode virar a base dos 80% da próxima
        codigo = 1
        try:
            codigo = cruzar_arquivo(seguradora, destino, tenant)
        finally:
            if codigo != 0:
                destino.unlink(missing_ok=True)
        if codigo != 0:
            return codigo
        with NamedTemporaryFile(mode="w", encoding="ascii", dir=pasta, delete=False) as total:
            rascunho = Path(total.name)
            try:
                total.write(f"{len(linhas)}\n")
                total.close()
                rascunho.replace(marcador)
            finally:
                rascunho.unlink(missing_ok=True)
        return 0
    finally:
        if descritor is not None:
            os.close(descritor)


def listas_cli(
    url: str | None,
    seguradora: str,
    tenant: str,
    dry_run: bool,
    cruzar_arquivo: Callable[[str, Path, UUID], int],
) -> int:
    from app.cadastros.vistoria import FalhaVistoria, _tenant

    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    try:
        engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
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
