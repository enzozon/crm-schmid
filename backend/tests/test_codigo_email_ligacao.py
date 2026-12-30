# ruff: noqa: F811
"""Código do e-mail ligado aos logins da Justos e da Youse (spec 063, item 2).

Caixa IMAP e portais simulados, com o filho em um processo de verdade. Só dados fictícios."""

import asyncio
import json
import math
import subprocess
import sys
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from playwright.async_api import Locator as LocatorAsync
from playwright.async_api import Page as PaginaAsync
from playwright.async_api import async_playwright
from playwright.sync_api import Browser, Locator, Page, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from sqlalchemy import Engine

from app.cadastros import codigo_email, listas
from app.cadastros import leitura_gravador as lg
from app.cadastros import leitura_portais as lt
from app.cadastros.leitura_arquivo import OK
from app.cadastros.listas import FalhaLista
from app.justos import coleta
from app.producao import youse_coleta
from app.robos import avisos
from tests.base_corretores.test_leitura_portal import sql
from tests.test_codigo_email import (  # noqa: F401
    REMETENTE,
    SENHA,
    Caixa,
    caixa,
    config,
    mensagem,
    tls,
)

CODIGO = "123456"
JUSTOS = "https://assessorias.justos.com.br"
YOUSE = "https://youse-ficticia.invalid"

# O portal: login, tela do código e o que vem depois. `anotar` é o único jeito de o filho contar
# o que viu; o pai confere que o código só passou pelo stdin.
FILHO = """
import json, os, sys, time
from urllib.parse import parse_qs, urlsplit
from playwright.async_api import async_playwright, Page as PA, Locator as LA
from playwright.sync_api import sync_playwright, Page as PS, Locator as LS
from app.cadastros import leitura_navegador as nav, listas
from app.producao import youse_coletor
CAMPOS, DEPOIS, BASE = {campos!r}, {depois!r}, {base!r}
def anotar(**dado):
    with open({diario!r}, "a") as diario:
        diario.write(json.dumps(dado | {{"em": time.monotonic()}}) + "\\n")
anotar(args=sys.argv[1:], env=dict(os.environ))
def simular(classe):
    original = classe.locator
    classe.locator = lambda s, sel, **k: original(
        s, sel.replace(":-webkit-autofill", "[data-autofill]"), **k)
for classe in (PS, LS, PA, LA):
    simular(classe)
listas._AUTOFILL = "e => e.hasAttribute('data-autofill')"
for classe in (PS, PA):
    espera = classe.wait_for_timeout
    classe.wait_for_timeout = lambda s, ms, espera=espera: espera(s, min(ms, 700))
    classe.screenshot = lambda *_, **__: anotar(print=True)
LOGIN = ('<form method=post action=/entrar><input name=u data-autofill>'
         '<input name=s type=password data-autofill><button>Entrar</button></form>')
def tela(pedido):
    caminho = urlsplit(pedido.url).path
    if caminho == "/entrar":
        anotar(enviou="login")
        corpo = f"<p>Digite o código de verificação</p><form method=post action=/codigo>{{CAMPOS}}"
        corpo += "<button>Confirmar</button></form>"
    elif caminho == "/codigo":
        anotar(enviou="codigo", valor=parse_qs(pedido.post_data).get("c"))
        corpo = DEPOIS
    else:
        corpo = LOGIN
    return dict(status=200, content_type="text/html; charset=utf-8", body=corpo)
SOBRA = "() => [...document.querySelectorAll('input')].map(e => e.value).join('')"
def ler_na_aba(seguradora, leitor, *, reservar_login):
    with sync_playwright() as pw:
        pagina = pw.chromium.launch().new_page()
        pagina.set_default_timeout(3000)
        pagina.route("**/*", lambda r: r.fulfill(**tela(r.request)))
        pagina.goto(BASE + "/login")
        if {parada!r}:  # o código ficou na tela da rodada anterior, ainda em /login
            pagina.set_content("<p>Digite o código de verificação</p>{parada}")
        try:
            return listas._ler(pagina, leitor, reservar_login, BASE + "/login")
        finally:
            anotar(sobra=pagina.evaluate(SOBRA))
async def entrar_youse():
    async with async_playwright() as pw:
        pagina = await (await pw.chromium.launch()).new_page()
        async def responder(r):
            await r.fulfill(**tela(r.request))
        await pagina.route("**/*", responder)
        await pagina.goto(BASE + "/login")
        try:
            await listas.entrar_youse(pagina, BASE, lambda: None)
        finally:
            anotar(sobra=await pagina.evaluate(SOBRA))
def coletar(_meses, pode, _dias=None):
    import asyncio
    from pathlib import Path
    if not pode:
        return youse_coletor.Resultado("login_necessario")
    Path({diario!r}).with_name("pacote.zip").write_bytes(b"ficticio")
    asyncio.run(entrar_youse())
    return youse_coletor.Resultado("ok")
listas.ler_na_aba = ler_na_aba
youse_coletor.coletar = coletar
raise SystemExit((nav if BASE == {justos!r} else youse_coletor).main())
"""
UM_CAMPO = "<input name=c autocomplete=one-time-code>"
DENTRO = "<p>Bem-vindo</p>"
AINDA_PEDE = f"<p>Código de verificação inválido</p><form>{UM_CAMPO}</form>"
CAPTCHA = f"<iframe title=challenge></iframe><form>{UM_CAMPO}</form>"


class Ensaio:
    def __init__(self, portal: str, tmp: Path, mp: pytest.MonkeyPatch) -> None:
        self.portal, self.diario, self.mp = portal, tmp / "diario", mp
        self.leituras: list[tuple[str, float]] = []
        for nome in ("marcar", "ler"):
            original = getattr(codigo_email.LeitorCodigoEmail, nome)

            def anotar(leitor: Any, *a: Any, _n: str = nome, _o: Any = original) -> Any:
                self.leituras.append((_n, time.monotonic()))
                return _o(leitor, *a)

            mp.setattr(codigo_email.LeitorCodigoEmail, nome, anotar)

    def preparar(self, campos: str = UM_CAMPO, depois: str = DENTRO, parada: str = "") -> list[str]:
        base = JUSTOS if self.portal == "justos" else YOUSE
        script = FILHO.format(
            campos=campos, depois=depois, base=base, diario=str(self.diario), justos=JUSTOS,
            parada=parada,
        )  # fmt: skip
        comando = [sys.executable, "-c", script]
        self.mp.setattr(youse_coleta, "COMANDO", comando)
        self.mp.setattr(lt, "_COMANDO", tuple(comando))
        return comando

    def rodar(self, campos: str = UM_CAMPO, depois: str = DENTRO, parada: str = "") -> str:
        self.preparar(campos, depois, parada)
        if self.portal == "youse":
            return str(youse_coleta._chamar(["2026-11"], pode_entrar=True)["codigo"])
        return lt._passada(uuid.UUID(int=1), "justos", 0, self.diario.parent, True, so_login=True)

    def anotado(self, campo: str) -> list[Any]:
        linhas = [json.loads(li) for li in self.diario.read_text().splitlines()]
        return [li for li in linhas if campo in li]


@pytest.fixture
def ligado(config: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    dados = json.loads(config.read_text())
    dados["portais"] = {p: dados["portais"]["teste"] for p in codigo_email.PORTAIS}
    config.write_text(json.dumps(dados))
    monkeypatch.setattr(codigo_email, "CONFIGURACAO", config)
    return config


@pytest.fixture(params=["justos", "youse"])
def ensaio(
    request: pytest.FixtureRequest, tmp_path: Path, ligado: Path, monkeypatch: pytest.MonkeyPatch
) -> Ensaio:
    return Ensaio(request.param, tmp_path, monkeypatch)


# --- pai, filho, caixa e portal ---


@pytest.mark.navegador
def test_pai_marca_antes_le_depois_e_o_codigo_so_vai_pelo_stdin(
    ensaio: Ensaio, caixa: Caixa, ligado: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    caixa.messages = {
        19: mensagem(),
        20: mensagem(("mx.example; dmarc=fail",)),
        21: mensagem(),
    }
    assert ensaio.rodar() == OK
    login, codigo = ensaio.anotado("enviou")
    assert codigo["valor"] == [CODIGO]
    (marcou, antes), (leu, depois) = ensaio.leituras
    assert (marcou, leu) == ("marcar", "ler")
    assert antes < login["em"] < depois < codigo["em"]
    (processo,) = ensaio.anotado("args")
    assert "--codigo-fd" in processo["args"]
    captura = capfd.readouterr()
    visto = json.dumps(processo) + captura.out + captura.err
    for segredo in (CODIGO, SENHA, REMETENTE, str(ligado)):
        assert segredo not in visto


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("caso", "motivo", "enviados"),
    [
        ("dois_autenticos", "login_codigo", 0),
        ("teto", "login_codigo", 0),
        ("varios_campos", "login_codigo", 0),
        ("codigo_recusado", "login_codigo", 1),
        ("captcha_depois", "login_captcha", 1),
    ],
)
def test_falha_para_com_o_campo_limpo_e_sem_print(
    ensaio: Ensaio, caixa: Caixa, monkeypatch: pytest.MonkeyPatch,
    caso: str, motivo: str, enviados: int,
) -> None:  # fmt: skip
    caixa.messages = {20: mensagem()}
    campos, depois = UM_CAMPO, DENTRO
    if caso == "dois_autenticos":
        caixa.messages[21] = mensagem()
    elif caso == "teto":  # nada chega, e o prazo conta desde a marcação
        caixa.messages = {}
        monkeypatch.setattr(codigo_email, "TETO_S", 4.0)
    elif caso == "varios_campos":
        campos = UM_CAMPO * 6
    elif caso == "codigo_recusado":
        # o portal devolve o código digitado na tela: tem de sair do campo
        depois = AINDA_PEDE.replace("<input", f"<input value={CODIGO}")
    else:
        depois = CAPTCHA.replace("<input", f"<input value={CODIGO}")
    assert ensaio.rodar(campos, depois) == motivo
    assert [e["enviou"] for e in ensaio.anotado("enviou")] == ["login"] + ["codigo"] * enviados
    assert ensaio.anotado("sobra")[-1]["sobra"] == ""
    assert not ensaio.anotado("print")
    if caso == "varios_campos":
        assert [n for n, _ in ensaio.leituras] == ["marcar"]  # nem baixou a mensagem


@pytest.mark.navegador
def test_desligado_o_filho_sobe_como_antes(ensaio: Ensaio, ligado: Path) -> None:
    ligado.unlink()
    assert ensaio.rodar() == "login_codigo"
    assert ensaio.leituras == []
    (processo,) = ensaio.anotado("args")
    assert "--codigo-fd" not in processo["args"]


def test_desligado_o_atendente_nao_abre_nada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codigo_email, "CONFIGURACAO", tmp_path / "ausente")
    with codigo_email.AtendenteCodigo("youse", 0.0) as atendente:
        atendente.atender()
        assert (atendente.argumentos, atendente.stdin, atendente.fds) == ([], -3, ())


def test_so_justos_e_youse_ganham_o_canal(ligado: Path) -> None:
    for portal in ("ezze", None):
        with codigo_email.AtendenteCodigo(portal, 0.0) as atendente:
            assert atendente.argumentos == []


def _conversar(script: str, portal: str = "youse") -> str:
    cabeca = """
import subprocess, sys
from app.cadastros import codigo_email
codigo_email.abrir_canal(int(sys.argv[2]))
canal = codigo_email.canal
"""
    with codigo_email.AtendenteCodigo(portal, time.monotonic() + 20) as atendente:
        filho = subprocess.Popen(
            [sys.executable, "-c", cabeca + script, *atendente.argumentos],
            stdin=atendente.stdin, pass_fds=atendente.fds, stdout=subprocess.PIPE, text=True,
        )  # fmt: skip
        atendente.atender()
        return filho.communicate(timeout=20)[0]


def test_neto_nao_herda_o_stdin_do_codigo(caixa: Caixa, ligado: Path) -> None:
    caixa.messages = {20: mensagem()}
    assert _conversar("""
canal.marcar()
print(repr(subprocess.run(["cat"], capture_output=True, timeout=5).stdout), canal.ler())
print(repr(canal.ler()))
""") == f"b'' {CODIGO}\n''\n"  # fmt: skip


def test_ler_sem_marcar_e_filho_que_sai(caixa: Caixa, ligado: Path) -> None:
    caixa.messages = {20: mensagem()}
    assert _conversar("print(repr(canal.ler()))") == "''\n"
    assert _conversar("canal.marcar()\nprint('saiu')") == "saiu\n"
    assert not any("BODY.PEEK[]" in c for c in caixa.commands)


def test_codigo_que_nao_se_digita_vira_falha(caixa: Caixa, ligado: Path) -> None:
    dados = json.loads(ligado.read_text())
    dados["portais"]["youse"]["padrao"] = r"(?s)Código: (?P<codigo>.+)"
    ligado.write_text(json.dumps(dados))
    caixa.messages = {20: mensagem(corpo="Código: 12\r\n34")}
    assert _conversar("canal.marcar()\nprint(repr(canal.ler()))") == "''\n"


# --- tela do código ---


@pytest.fixture(scope="module")
def navegador() -> Iterator[Browser]:
    with sync_playwright() as pw:
        nav = pw.chromium.launch()
        yield nav
        nav.close()


@pytest.fixture
def pagina(navegador: Browser, monkeypatch: pytest.MonkeyPatch) -> Iterator[Page]:
    monkeypatch.setattr(Page, "wait_for_timeout", lambda *_: None)
    pg = navegador.new_page()
    pg.set_default_timeout(1000)
    pg.route("**/*", lambda r: r.fulfill(content_type="text/html", body=UM_CAMPO))
    pg.goto(f"{JUSTOS}/codigo")
    yield pg
    pg.close()


@pytest.mark.navegador
def test_erro_do_playwright_vira_motivo_sem_o_codigo(
    pagina: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    def press(_campo: Locator, _tecla: str) -> None:
        raise PlaywrightError(f'fill("{CODIGO}")')

    monkeypatch.setattr(Locator, "press", press)
    canal = MagicMock()
    canal.ler.return_value = CODIGO
    assert listas._digitar_codigo(pagina, canal) == "login_codigo"
    assert pagina.locator("input").input_value() == ""
    canal.ler.assert_called_once_with()


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("muda", "motivo"),
    [
        ("location.href = 'https://outro.example/codigo'", "login_codigo"),
        ("document.body.innerHTML += '<iframe title=challenge></iframe>'", "login_captcha"),
        ("document.body.innerHTML += '<input type=password>'", "login_codigo"),
    ],
)
def test_tela_que_muda_durante_a_espera_nao_recebe_o_codigo(
    pagina: Page, monkeypatch: pytest.MonkeyPatch, muda: str, motivo: str
) -> None:
    canal = MagicMock()

    def ler() -> str:
        pagina.evaluate(muda)
        pagina.wait_for_load_state()
        if "outro" in muda:
            pagina.wait_for_url("https://outro.example/**")
        return CODIGO

    canal.ler.side_effect = ler
    digitados: list[str] = []
    fill = Locator.fill

    def anotar(campo: Locator, valor: str, **opcoes: Any) -> None:
        digitados.append(valor)
        fill(campo, valor, **opcoes)

    monkeypatch.setattr(Locator, "fill", anotar)
    assert listas._digitar_codigo(pagina, canal) == motivo
    assert CODIGO not in digitados


@pytest.mark.parametrize("caida", [True, False])
def test_so_login_vai_a_tela_de_login_uma_vez(monkeypatch: pytest.MonkeyPatch, caida: bool) -> None:
    """Sessão vencida só no servidor: a primeira leitura força a ida ao login; renovada, basta."""
    pedidos: list[int] = []

    def ler_na_aba(_seg: str, leitor: Any, *, reservar_login: Any) -> None:
        with pytest.raises(FalhaLista, match="navegador_sem_login"):
            leitor(None)
        if caida:
            reservar_login()
        leitor(None)

    monkeypatch.setattr(listas, "ler_na_aba", ler_na_aba)
    listas.entrar_na_aba("justos", lambda: pedidos.append(1))
    assert pedidos == [1] * caida


# --- banco: trava do dia e um aviso por portal ---


@pytest.fixture
def telegram(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    textos: list[str] = []
    monkeypatch.setattr(avisos, "configuracao", lambda: ("ficticio", "1"))

    def enviar(texto: str, _cliente: Any = None) -> bool:
        textos.append(texto)
        return True

    monkeypatch.setattr(avisos, "enviar", enviar)
    return textos


class PortalJustos:
    """listas.ler_na_aba do pai: sessão caída até o filho entrar."""

    def __init__(self, engine: Engine, tenant: uuid.UUID, mp: pytest.MonkeyPatch) -> None:
        self.engine, self.tenant = engine, tenant
        self.logado, self.leituras = False, 0
        self.filhos: list[tuple[Any, ...]] = []
        self.resposta = OK
        mp.setattr(listas, "ler_na_aba", self.ler_na_aba)
        mp.setattr(lt, "_passada", self.passada)

    def ler_na_aba(self, _seg: str, _leitor: Any, *, reservar_login: Any) -> str:
        self.leituras += 1
        if not self.logado:
            reservar_login()
            raise AssertionError("o processo com o banco não pode digitar o login")
        return "lido"

    def passada(self, *args: Any, **opcoes: Any) -> str:
        self.filhos.append((*args[1:3], args[4], opcoes))
        self.logado = self.resposta == OK
        return self.resposta

    def ler(self, prazo: float = math.inf) -> Any:
        hoje = date(2026, 11, 30)
        return coleta._ler_portal(self.engine, self.tenant, hoje, False, prazo=prazo)

    def logins(self) -> int:
        total: int = sql(
            self.engine, "SELECT count(*) FROM controle_leitura_portal WHERE seguradora='justos'"
        )[0][0]
        return total


@pytest.fixture
def justos(
    owner_engine: Engine, tenant: uuid.UUID, ligado: Path, monkeypatch: pytest.MonkeyPatch
) -> PortalJustos:
    return PortalJustos(owner_engine, tenant, monkeypatch)


def test_renda_justos_entra_no_filho_com_a_reserva(justos: PortalJustos) -> None:
    assert justos.ler() == "lido"
    assert justos.filhos == [("justos", 0, True, {"so_login": True})]
    assert (justos.leituras, justos.logins()) == (2, 1)


def test_renda_justos_nao_tenta_de_novo_no_dia(justos: PortalJustos) -> None:
    justos.resposta = "login_codigo"
    with pytest.raises(FalhaLista, match="^login_codigo$"):
        justos.ler()
    with pytest.raises(FalhaLista, match="^login_bloqueado$"):
        justos.ler()
    assert len(justos.filhos) == 1
    assert lg.pular([("precisa_login", "login_codigo")]) == "login_bloqueado"


def test_renda_justos_sem_tempo_guarda_o_login(justos: PortalJustos) -> None:
    with pytest.raises(FalhaLista, match="^sem_tempo$"):
        justos.ler(time.monotonic() + codigo_email.TETO_S)
    assert (justos.filhos, justos.logins()) == ([], 0)


def test_renda_justos_desligada_entra_como_antes(justos: PortalJustos, ligado: Path) -> None:
    ligado.unlink()
    with pytest.raises(AssertionError):  # o login segue neste processo, com a reserva feita
        justos.ler()
    assert (justos.filhos, justos.logins()) == ([], 1)


FALHA: dict[str, tuple[str, Counter[str]]] = {
    s: ("precisa_login", Counter()) for s in ("justos", "youse", "ezze")
}


def _renda_falha(engine: Engine, tenant: uuid.UUID, mp: pytest.MonkeyPatch) -> None:
    def coletar(*_: Any) -> None:
        raise FalhaLista("login_codigo")

    mp.setattr(coleta, "_iniciar", lambda *_: (uuid.uuid4(), uuid.uuid4(), True))
    mp.setattr(coleta, "_coletar", coletar)
    mp.setattr(coleta, "_segue_aberto", lambda *_: "")
    assert coleta.rodar(engine, tenant) is False


def test_um_aviso_de_login_por_portal_por_dia(
    owner_engine: Engine, tenant: uuid.UUID, ligado: Path, telegram: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    falha = {"resultado": "falha", "motivo": "login_codigo"}
    for _ in range(2):
        _renda_falha(owner_engine, tenant, monkeypatch)
        lg._avisar(owner_engine, tenant, FALHA)
        youse_coleta._avisar_rodada(owner_engine, tenant, falha)
        # mais tarde no mesmo dia: o silêncio de uma hora dos outros avisos já passou
        sql(
            owner_engine,
            "UPDATE robo_avisos SET enviado_em = greatest(date_trunc('day', now(),"
            " 'America/Sao_Paulo'), enviado_em - interval '2 hours') RETURNING id",
        )
    for portal in ("Justos", "Youse"):
        assert sum(portal in texto for texto in telegram) == 1
    assert any("Ezze" in texto for texto in telegram)
    assert CODIGO not in "".join(telegram)


def test_youse_que_volta_avisa_depois_da_queda(
    owner_engine: Engine, tenant: uuid.UUID, ligado: Path, telegram: list[str]
) -> None:
    youse_coleta._avisar_rodada(
        owner_engine, tenant, {"resultado": "falha", "motivo": "login_codigo"}
    )
    youse_coleta._avisar_rodada(
        owner_engine, tenant, {"resultado": "importada", "meses": [], "perdidos": {}}
    )
    assert len(telegram) == 2


def test_desligado_os_avisos_seguem_os_de_antes(
    owner_engine: Engine, tenant: uuid.UUID, ligado: Path, telegram: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    ligado.unlink()
    _renda_falha(owner_engine, tenant, monkeypatch)
    lg._avisar(owner_engine, tenant, FALHA)
    motivos = sql(owner_engine, "SELECT motivo, chave FROM robo_avisos ORDER BY motivo")
    assert [tuple(m) for m in motivos] == [("justos_login", ""), ("leitura_login", "")]
    assert "Justos, Youse, Ezze" in telegram[1]


# --- ressalvas da revisão ---


@pytest.mark.navegador
@pytest.mark.parametrize("ensaio", ["justos"], indirect=True)
def test_aba_parada_no_codigo_volta_ao_login_e_envia_uma_vez(ensaio: Ensaio, caixa: Caixa) -> None:
    caixa.messages = {20: mensagem()}
    assert ensaio.rodar(parada=UM_CAMPO) == OK
    assert [e["enviou"] for e in ensaio.anotado("enviou")] == ["login", "codigo"]


@pytest.mark.navegador
def test_marcacao_que_falha_ainda_envia_uma_vez_so(
    ensaio: Ensaio, caixa: Caixa, monkeypatch: pytest.MonkeyPatch
) -> None:
    def marcar(_leitor: Any) -> None:
        raise codigo_email.ErroCodigoEmail()

    monkeypatch.setattr(codigo_email.LeitorCodigoEmail, "marcar", marcar)
    assert ensaio.rodar() == "login_codigo"
    assert [e["enviou"] for e in ensaio.anotado("enviou")] == ["login"]


@pytest.mark.navegador
@pytest.mark.parametrize("ensaio", ["youse"], indirect=True)
def test_coletar_youse_com_o_leitor_ligado(
    ensaio: Ensaio, caixa: Caixa, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    caixa.messages = {20: mensagem()}
    ensaio.preparar()
    reservas: list[str] = []
    monkeypatch.setattr(youse_coleta, "PASTA", tmp_path)
    monkeypatch.setattr(listas, "_reservar_login", lambda _e, _t, seg: reservas.append(seg))
    pacote = youse_coleta._coletar(MagicMock(), uuid.UUID(int=1), ["2026-11"])
    assert pacote == (b"ficticio", {}, {}, {})
    assert reservas == ["youse"]
    assert [e["enviou"] for e in ensaio.anotado("enviou")] == ["login", "codigo"]


# o portal desabilita o campo ao enviar e recusa: o valor fica no campo
DESABILITA = (
    '<form onsubmit="event.preventDefault(); this.c.disabled = true;'
    " this.append('Código de verificação inválido')\">"
    "<input name=c autocomplete=one-time-code><button>Confirmar</button></form>"
)


def _na_youse(html: str, fazer: Callable[[PaginaAsync], Awaitable[Any]]) -> Any:
    """Em outra thread: o Playwright síncrono da fixture já ocupa o laço desta."""

    async def rodar() -> Any:
        async with async_playwright() as pw:
            nav = await pw.chromium.launch()
            pg = await nav.new_page()
            pg.set_default_timeout(2000)

            async def responder(rota: Any) -> None:
                await rota.fulfill(content_type="text/html; charset=utf-8", body=html)

            await pg.route("**/*", responder)
            await pg.goto(f"{YOUSE}/tela")
            try:
                return await fazer(pg)
            finally:
                await nav.close()

    with ThreadPoolExecutor(1) as outra:
        return outra.submit(asyncio.run, rodar()).result()


@pytest.mark.navegador
def test_campo_desabilitado_nao_guarda_o_codigo(pagina: Page) -> None:
    pagina.set_content(DESABILITA)
    canal = MagicMock()
    canal.ler.return_value = CODIGO
    assert listas._digitar_codigo(pagina, canal) == "login_codigo"
    assert pagina.locator("input").is_disabled()
    assert pagina.locator("input").input_value() == ""


@pytest.mark.navegador
def test_campo_desabilitado_nao_guarda_o_codigo_na_youse(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PaginaAsync, "wait_for_timeout", AsyncMock())
    canal = MagicMock()
    canal.ler.return_value = CODIGO

    async def fazer(pg: PaginaAsync) -> tuple[str | None, bool, str]:
        motivo = await listas._digitar_codigo_youse(pg, YOUSE, canal)
        campo = pg.locator("input")
        return motivo, await campo.is_disabled(), await campo.input_value()

    assert _na_youse(DESABILITA, fazer) == ("login_codigo", True, "")


@pytest.mark.navegador
def test_erro_ao_digitar_na_youse_vira_motivo_sem_o_codigo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clique = AsyncMock(side_effect=PlaywrightError(f'fill("{CODIGO}")'))
    monkeypatch.setattr(LocatorAsync, "click", clique)
    canal = MagicMock()
    canal.ler.return_value = CODIGO

    async def fazer(pg: PaginaAsync) -> tuple[str | None, str]:
        motivo = await listas._digitar_codigo_youse(pg, YOUSE, canal)
        return motivo, await pg.locator("input").input_value()

    assert _na_youse(DESABILITA, fazer) == ("login_codigo", "")
    clique.assert_awaited_once()


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("muda", "motivo"),
    [
        ("location.href = 'https://outro.example/login'", "login_fora_do_portal"),
        ("document.body.innerHTML += '<iframe title=challenge></iframe>'", "login_captcha"),
    ],
)
def test_tela_que_muda_durante_a_marcacao_nao_envia(
    monkeypatch: pytest.MonkeyPatch, muda: str, motivo: str
) -> None:
    # sem o preenchimento do Chrome: os campos da página simulada já valem
    monkeypatch.setattr(listas, "_AUTOFILL", "e => true")
    monkeypatch.setattr(listas, "_PREENCHIDO", ":scope")
    monkeypatch.setattr(PaginaAsync, "wait_for_timeout", AsyncMock())
    clique = LocatorAsync.click
    cliques: list[str] = []

    async def anotar(alvo: LocatorAsync, **opcoes: Any) -> None:
        cliques.append(await alvo.evaluate("e => e.tagName"))
        await clique(alvo, **opcoes)

    monkeypatch.setattr(LocatorAsync, "click", anotar)
    canal = MagicMock()
    monkeypatch.setattr(codigo_email, "canal", canal)

    async def fazer(pg: PaginaAsync) -> None:
        laco = asyncio.get_running_loop()

        async def trocar() -> None:
            await pg.evaluate(muda)
            if "outro" in muda:
                await pg.wait_for_url("https://outro.example/**")

        canal.marcar.side_effect = lambda: asyncio.run_coroutine_threadsafe(trocar(), laco).result()
        with pytest.raises(FalhaLista, match=f"^{motivo}$"):
            await listas.entrar_youse(pg, YOUSE, lambda: None)

    _na_youse("<form><input name=u><input type=password><button>Entrar</button></form>", fazer)
    canal.marcar.assert_called_once_with()
    assert cliques == ["INPUT", "INPUT"]  # só o foco nos campos; o botão não foi clicado
