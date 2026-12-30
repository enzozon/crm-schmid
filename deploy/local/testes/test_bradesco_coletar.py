"""Testes do bradesco_coletar.py (spec 022) com página falsa; nunca acessa o portal.

Rode: uv run --no-project --with playwright==1.65.3 --with pytest pytest deploy/local/testes
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import signal
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any, Self
from urllib.parse import urlencode

import pytest

_ARQ = Path(__file__).resolve().parent.parent / "bradesco_coletar.py"
_spec = importlib.util.spec_from_file_location("bradesco_coletar", _ARQ)
assert _spec and _spec.loader
bc: Any = importlib.util.module_from_spec(_spec)
sys.modules["bradesco_coletar"] = bc
_spec.loader.exec_module(bc)


class PaginaFalsa:
    def __init__(self, texto: str = "") -> None:
        self.texto = texto
        self.prints: list[str] = []

    async def evaluate(self, _js: str) -> str:
        return self.texto

    async def screenshot(self, path: str, full_page: bool = False) -> None:
        assert full_page, "print da tela inteira, sem máscara (#370)"
        Path(path).write_bytes(b"png")
        self.prints.append(path)

    def locator(self, seletor: str) -> str:
        return seletor


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[float]:
    esperas: list[float] = []

    async def dormir(segundos: float) -> None:
        esperas.append(segundos)

    monkeypatch.setattr(bc.asyncio, "sleep", dormir)
    monkeypatch.setattr(bc, "FALHAS", tmp_path / "robo-falhas")
    monkeypatch.setattr(bc, "SO_CONSULTA", False)  # o main() liga; volta no fim
    return esperas


def rodar(coro: Any) -> Any:
    return asyncio.run(coro)


def test_rede_se_recupera_na_segunda_tentativa(sem_espera: list[float]) -> None:
    chamadas = 0

    async def passo() -> str:
        nonlocal chamadas
        chamadas += 1
        if chamadas == 1:
            raise RuntimeError(
                "Page.goto: net::ERR_EMPTY_RESPONSE at https://portal.invalid/"
            )
        return "ok"

    tentativas: dict[str, int] = {}
    assert rodar(bc.com_tentativas(passo, "mapa", tentativas)) == "ok"
    assert tentativas == {"mapa": 2}
    assert sem_espera == [30]


@pytest.mark.parametrize(
    "erro",
    [
        "Page.wait_for_timeout: Target page, context or browser has been closed",
        "Frame.evaluate: TypeError: Cannot read properties of null (reading 'innerText')",
        "portal respondeu HTTP 503",
        "Timeout 90000ms exceeded.",
    ],
)
def test_transitorio_esgota_tres_tentativas(sem_espera: list[float], erro: str) -> None:
    async def passo() -> None:
        raise RuntimeError(erro)

    tentativas: dict[str, int] = {}
    with pytest.raises(RuntimeError):
        rodar(bc.com_tentativas(passo, "pa", tentativas))
    assert tentativas == {"pa": 3}
    assert sem_espera == [30, 120]


def test_erro_definitivo_e_login_nao_repetem(sem_espera: list[float]) -> None:
    async def seletor() -> None:
        raise RuntimeError("tabela do Mapa não encontrada")

    async def login() -> None:
        raise bc.PrecisaLogin("token")

    tentativas: dict[str, int] = {}
    with pytest.raises(RuntimeError):
        rodar(bc.com_tentativas(seletor, "mapa", tentativas))
    with pytest.raises(bc.PrecisaLogin):
        rodar(bc.com_tentativas(login, "pa", tentativas))
    assert tentativas == {"mapa": 1, "pa": 1}
    assert sem_espera == []


@pytest.mark.parametrize(
    ("texto", "motivo"),
    [
        ("Digite o token enviado ao seu celular", "token"),
        ("Informe o código de verificação", "token"),
        ("Confirme que você não é um robô (reCAPTCHA)", "captcha"),
        ("Sua senha expirou. Crie uma nova senha", "senha"),
        ("Usuário ou senha inválida. Tente novamente", "senha"),
        ("Senha incorreta", "senha"),
        ("CPF/CNPJ  Continuar  Esqueci minha senha", "desconhecido"),
        (
            "NOME NÃO ENCONTRADO  Nenhum conteúdo localizado para: portal site",
            "sessao_meia",
        ),
        ("NOME NÃO ENCONTRADO", "desconhecido"),
        ("Nenhum conteúdo localizado", "desconhecido"),
        ("Corretora: X  Nome não encontrado", "sessao_meia"),
        (
            "Nome não encontrado  Nenhum conteúdo localizado  informe o captcha",
            "captcha",
        ),
        ("Nome não encontrado  Nenhum conteúdo localizado  digite o token", "token"),
        ("", "desconhecido"),
    ],
)
def test_motivo_login(texto: str, motivo: str) -> None:
    assert bc.motivo_login(texto) == motivo


def test_relogin_tenta_duas_vezes_e_guarda_print(
    monkeypatch: pytest.MonkeyPatch, sem_espera: list[float], tmp_path: Path
) -> None:
    chamadas = 0

    async def entrar(_pg: Any) -> None:
        nonlocal chamadas
        chamadas += 1
        raise bc.PrecisaLogin

    monkeypatch.setattr(bc, "entrar", entrar)
    pg = PaginaFalsa("Entrar  CPF/CNPJ  Continuar")
    with pytest.raises(bc.PrecisaLogin) as erro:
        rodar(bc.garantir_login(pg))
    assert erro.value.motivo == "desconhecido"
    assert chamadas == 2
    assert sem_espera == [120]
    assert len(pg.prints) == 1
    pasta = Path(pg.prints[0]).parent
    assert pasta.name.startswith("bradesco-")
    assert pasta.stat().st_mode & 0o777 == 0o700
    assert (tmp_path / "robo-falhas").stat().st_mode & 0o777 == 0o700


def test_relogin_para_no_token(
    monkeypatch: pytest.MonkeyPatch, sem_espera: list[float]
) -> None:
    chamadas = 0

    async def entrar(_pg: Any) -> None:
        nonlocal chamadas
        chamadas += 1
        raise bc.PrecisaLogin

    monkeypatch.setattr(bc, "entrar", entrar)
    pg = PaginaFalsa("Digite o token de acesso")
    with pytest.raises(bc.PrecisaLogin) as erro:
        rodar(bc.garantir_login(pg))
    assert erro.value.motivo == "token"
    assert chamadas == 1
    assert sem_espera == []


def test_relogin_recupera_na_segunda(
    monkeypatch: pytest.MonkeyPatch, sem_espera: list[float]
) -> None:
    chamadas = 0

    async def entrar(_pg: Any) -> None:
        nonlocal chamadas
        chamadas += 1
        if chamadas == 1:
            raise bc.PrecisaLogin

    monkeypatch.setattr(bc, "entrar", entrar)
    pg = PaginaFalsa("")
    rodar(bc.garantir_login(pg))
    assert chamadas == 2
    assert pg.prints == []


def test_limpar_prints_apaga_so_os_antigos(tmp_path: Path) -> None:
    falhas = tmp_path / "robo-falhas"
    velha, nova = falhas / "bradesco-2026-11-01", falhas / "bradesco-2026-11-03"
    velha.mkdir(parents=True)
    nova.mkdir()
    agora = time.time()
    os.utime(velha, (agora - 31 * 86400, agora - 31 * 86400))
    os.utime(nova, (agora - 29 * 86400, agora - 29 * 86400))
    bc.limpar_prints(agora)
    assert not velha.exists()
    assert nova.exists()


def test_falha_guarda_a_pagina_para_o_diagnostico(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    class ComHtml(PaginaFalsa):
        async def content(self) -> str:
            return "<html><button id='x'>Baixar</button></html>"

    async def coletar(
        _fontes: set[str], tentativas: dict[str, int]
    ) -> dict[str, object]:
        tentativas["mapa"] = 1
        await bc.guardar_pagina(ComHtml())
        raise RuntimeError("tabela do Mapa não encontrada")

    monkeypatch.setattr(bc, "PAGINA", None)
    monkeypatch.setattr(bc, "coletar", coletar)
    monkeypatch.setattr(sys, "argv", ["bradesco_coletar.py"])
    assert bc.main() == 1
    saida = json.loads(capsys.readouterr().out)
    assert saida["passo"] == "mapa"
    pagina = Path(saida["pagina"])
    assert pagina.parent.parent == tmp_path / "robo-falhas"
    assert pagina.read_text(encoding="utf-8").startswith("<html>")
    assert pagina.stat().st_mode & 0o777 == 0o600


class PaginaComBanner:
    """Página falsa: o primeiro evaluate do aceite encontra o banner; os seguintes, não."""

    def __init__(self, banner: bool = True, quebra: bool = False) -> None:
        self.banner = banner
        self.quebra = quebra
        self.aceites = 0
        self.esperas: list[int] = []

    async def goto(self, _url: str, **_kw: Any) -> None:
        return None

    async def evaluate(self, js: str) -> bool:
        assert js == bc.ACEITAR_COOKIES
        if self.quebra:
            raise RuntimeError("Execution context was destroyed (navigation)")
        if self.banner:
            self.banner = False
            self.aceites += 1
            return True
        return False

    async def wait_for_timeout(self, ms: int) -> None:
        self.esperas.append(ms)


def test_ir_aceita_banner_de_cookies() -> None:
    pg = PaginaComBanner()
    rodar(bc.ir(pg, "https://portal.invalid/"))
    assert pg.aceites == 1
    assert pg.esperas == [1500]
    rodar(bc.ir(pg, "https://portal.invalid/"))  # sem banner: não clica nem espera
    assert pg.aceites == 1
    assert pg.esperas == [1500]


def test_aceite_de_cookies_nunca_derruba_a_navegacao() -> None:
    pg = PaginaComBanner(quebra=True)
    rodar(bc.ir(pg, "https://portal.invalid/"))
    assert pg.esperas == []


_CLICA = 'onclick="window.clicou=(window.clicou||0)+1"'
_DOMS = {
    "banner": (
        f"<div><p>Usamos cookies.</p><div><button {_CLICA}>Aceitar</button></div></div>",
        1,
    ),
    "termos": (
        f"<div><p>Termos de uso do portal</p><button {_CLICA}>Aceito</button></div>",
        0,
    ),
    "onetrust": (
        f"<div><button id=onetrust-accept-btn-handler {_CLICA}>Accept</button></div>",
        1,
    ),
    "onetrust_oculto": (
        f"<div hidden><button id=onetrust-accept-btn-handler {_CLICA}>Accept</button></div>",
        0,
    ),
    "tela_grande": (
        f"<div><p>{'texto do portal ' * 120} cookies</p><button {_CLICA}>Concordo</button></div>",
        0,
    ),
}


@pytest.mark.parametrize("caso", list(_DOMS))
def test_script_de_aceite_num_dom_real(caso: str) -> None:
    from playwright.async_api import async_playwright

    html, cliques = _DOMS[caso]

    async def rodar_js() -> int:
        async with async_playwright() as p:
            try:
                navegador = await p.chromium.launch()
            except Exception as erro:  # CI sem Chromium instalado
                pytest.skip(f"Chromium indisponível: {erro}")
            pg = await navegador.new_page()
            await pg.set_content(html)
            await pg.evaluate(bc.ACEITAR_COOKIES)
            total = int(await pg.evaluate("window.clicou || 0"))
            await navegador.close()
            return total

    assert rodar(rodar_js()) == cliques


class PaginaMeiaLogada:
    """Cabeçalho logado sem conteúdo; só depois de "Sair" a tela de login (senha) aparece."""

    url = "https://portal.invalid/arealogada/home"

    def __init__(
        self,
        sair: list[tuple[str, bool]] | None = None,
        texto: str = "NOME NÃO ENCONTRADO Nenhum conteúdo localizado",
    ) -> None:
        self.saiu = False
        self.relogin = False
        self.sair = [("link", True)] if sair is None else sair
        self.texto = texto
        self.raiz = False
        self.home = False

    async def evaluate(self, js: str) -> Any:
        if "autofill" in js:
            self.relogin = True
            return False  # sem autofill: nada é enviado
        return "Entrar" if self.saiu else self.texto

    async def wait_for_timeout(self, _ms: int) -> None:
        return None

    def get_by_text(self, texto: str, exact: bool = False) -> Any:
        return self._alvo([])  # "Entrar" não existe nesta página

    def get_by_role(self, papel: str, name: str = "", exact: bool = False) -> Any:
        if name != "Sair" or not exact or self.saiu:
            return self._alvo([])
        return self._alvo([v for p, v in self.sair if p == papel])

    def _alvo(self, visiveis: list[bool]) -> Any:
        pg = self

        class Alvo:
            async def count(self) -> int:
                return len(visiveis)

            def nth(self, i: int) -> Any:
                alvo = Alvo()
                alvo.i = i  # type: ignore[attr-defined]
                return alvo

            async def is_visible(self) -> bool:
                return visiveis[self.i]  # type: ignore[attr-defined]

            async def click(self, timeout: int = 0) -> None:
                assert timeout, "clique do Sair leva timeout curto"
                pg.saiu = True

        alvo = Alvo()
        alvo.first = alvo  # type: ignore[attr-defined]
        return alvo

    def locator(self, seletor: str) -> Any:
        pg = self

        class Loc:
            async def count(self) -> int:
                return 1 if pg.saiu and "password" in seletor else 0

            async def evaluate(self, js: str) -> bool:
                return await pg.evaluate(js)

        loc = Loc()
        loc.first = loc  # type: ignore[attr-defined]
        return loc


def test_meio_logado_forca_o_login_e_chama_o_relogin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def sem_navegar(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(bc, "ir", sem_navegar)
    monkeypatch.setattr(bc, "aceitar_cookies", sem_navegar)
    pg = PaginaMeiaLogada()
    with pytest.raises(bc.PrecisaLogin):
        rodar(bc.entrar(pg))
    assert pg.saiu, "o estado meio logado força o logout"
    assert pg.relogin, "depois do logout o caminho de relogin (autofill) é tentado"


def _entrar_meia(monkeypatch: pytest.MonkeyPatch, pg: PaginaMeiaLogada) -> None:
    async def sem_navegar(_pg: Any, url: str = "", *_a: Any, **_k: Any) -> None:
        if url and url != bc.HOME:
            pg.raiz = True
            pg.saiu = True  # a raiz pública abre o login

    async def nada(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(bc, "ir", sem_navegar)
    monkeypatch.setattr(bc, "aceitar_cookies", nada)
    with pytest.raises(bc.PrecisaLogin):
        rodar(bc.entrar(pg))


@pytest.mark.parametrize(
    "texto",
    [
        "NOME NÃO ENCONTRADO Nenhum conteúdo localizado",
        "Acesso Proibido!",
        "Error 403: AuthorizationFailed",
    ],
)
def test_sem_sair_visivel_vai_ao_logout_e_depois_a_home(
    monkeypatch: pytest.MonkeyPatch, texto: str
) -> None:
    pg = PaginaMeiaLogada(sair=[], texto=texto)
    visitas: list[str] = []

    async def ir_falso(_pg: Any, url: str = "", *_a: Any, **_k: Any) -> None:
        visitas.append(url)

    async def nada(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(bc, "ir", ir_falso)
    monkeypatch.setattr(bc, "aceitar_cookies", nada)
    with pytest.raises(bc.PrecisaLogin):
        rodar(bc.entrar(pg))
    assert visitas == [bc.HOME, bc.LOGOUT, bc.HOME]


def test_captcha_e_token_nao_vao_ao_logout(monkeypatch: pytest.MonkeyPatch) -> None:
    for texto in ("Acesso proibido captcha", "Acesso proibido token de verificação"):
        pg = PaginaMeiaLogada(sair=[], texto=texto)
        _entrar_meia(monkeypatch, pg)
        assert not pg.raiz


def test_sair_oculto_e_ignorado(monkeypatch: pytest.MonkeyPatch) -> None:
    pg = PaginaMeiaLogada(sair=[("link", False), ("button", False)])
    _entrar_meia(monkeypatch, pg)
    assert pg.raiz


def test_sair_visivel_e_clicado_sem_ir_a_raiz(monkeypatch: pytest.MonkeyPatch) -> None:
    pg = PaginaMeiaLogada(sair=[("link", False), ("button", True)])
    _entrar_meia(monkeypatch, pg)
    assert pg.saiu and not pg.raiz


@pytest.mark.parametrize(
    "texto", ["NOME NÃO ENCONTRADO", "Nenhum conteúdo localizado para: portal site"]
)
def test_frase_isolada_nao_e_meia_sessao(
    monkeypatch: pytest.MonkeyPatch, texto: str
) -> None:
    pg = PaginaMeiaLogada(texto=texto)
    _entrar_meia(monkeypatch, pg)
    assert not pg.saiu and not pg.raiz


def test_meio_logado_que_nao_loga_avisa_sessao_meia(
    monkeypatch: pytest.MonkeyPatch, sem_espera: list[float]
) -> None:
    async def entrar(_pg: Any) -> None:
        raise bc.PrecisaLogin

    monkeypatch.setattr(bc, "entrar", entrar)
    pg = PaginaFalsa("NOME NÃO ENCONTRADO Nenhum conteúdo localizado")
    with pytest.raises(bc.PrecisaLogin) as erro:
        rodar(bc.garantir_login(pg))
    assert erro.value.motivo == "sessao_meia"
    assert sem_espera == [120] and len(pg.prints) == 1  # 2 tentativas e print


@pytest.mark.parametrize(
    ("texto", "casa"),
    [
        ("cabeçalho\nAcesso Proibido!\nrodapé", True),
        ("o aviso: acesso proibido a menores de idade", False),
        ("acesso proibido!\ncaptcha", False),
        ("acesso proibido!\ntoken de verificação", False),
        ("error 403: authorizationfailed", True),
        ("error  403 :authorizationfailed\n", True),
        ("error 403: authorizationfailed\ncaptcha", False),
    ],
)
def test_acesso_proibido_casa_so_a_linha_inteira(texto: str, casa: bool) -> None:
    assert bc.acesso_proibido(texto.lower()) is casa


def test_logout_com_5xx_vira_precisa_login(monkeypatch: pytest.MonkeyPatch) -> None:
    pg = PaginaMeiaLogada(sair=[])

    async def ir_falso(_pg: Any, url: str = "", *_a: Any, **_k: Any) -> None:
        if url == bc.LOGOUT:
            raise RuntimeError("HTTP 503 em AGLogout")

    monkeypatch.setattr(bc, "ir", ir_falso)
    with pytest.raises(bc.PrecisaLogin):
        rodar(bc.forcar_login(pg))


class AbaDoMapa:
    """Aba falsa: registra viewport emulado e fechamento."""

    def __init__(self) -> None:
        self.viewport: dict[str, int] | None = None
        self.fechada = False
        self.url = "about:blank"
        self.ouvintes: list[Any] = []
        self.largura = 1600  # window.innerWidth: muda com o zoom do perfil

    def on(self, evento: str, ouvinte: Any) -> None:
        assert evento == "popup"
        self.ouvintes.append(ouvinte)

    def abrir_popup(self) -> AbaDoMapa:
        nova = AbaDoMapa()
        for ouvinte in self.ouvintes:
            ouvinte(nova)
        return nova

    async def set_viewport_size(self, tamanho: dict[str, int]) -> None:
        self.viewport = tamanho

    async def evaluate(self, js: str) -> list[int]:
        assert "innerWidth" in js
        return [self.largura, 1]

    async def content(self) -> str:
        return "<html>mapa</html>"

    async def close(self) -> None:
        self.fechada = True


class AbaDoLogin(AbaDoMapa):
    def __init__(self, nova: type[AbaDoMapa] = AbaDoMapa) -> None:
        super().__init__()
        self.nova = nova
        self.viewport = {"width": 1600, "height": 1000}
        self.novas: list[AbaDoMapa] = []
        self.context = self

    @property
    def pages(self) -> list[AbaDoMapa]:
        return [self, *(a for a in self.novas if not a.fechada)]

    async def new_page(self) -> AbaDoMapa:
        self.novas.append(self.nova())
        return self.novas[-1]


@pytest.mark.parametrize("falha", [False, True])
def test_mapa_roda_em_aba_nova_sem_viewport_e_a_fecha(
    monkeypatch: pytest.MonkeyPatch, falha: bool
) -> None:
    usadas: list[Any] = []

    async def fluxo(pg: Any) -> dict[str, str]:
        usadas.append(pg)
        if falha:
            raise RuntimeError("tabela do Mapa não encontrada")
        return {"fonte": "bi_xlsx"}

    monkeypatch.setattr(bc, "_mapa", fluxo)
    monkeypatch.setattr(bc, "PAGINA", None)
    login = AbaDoLogin()
    if falha:
        with pytest.raises(RuntimeError, match="tabela do Mapa"):
            rodar(bc.mapa(login))
        assert bc.PAGINA is not None  # o diagnóstico é o HTML da aba do Mapa
        assert bc.PAGINA.read_text() == "<html>mapa</html>"
    else:
        assert rodar(bc.mapa(login)) == {"fonte": "bi_xlsx"}
    (aba,) = login.novas
    assert usadas == [aba]
    assert aba.viewport is None and aba.fechada
    assert not login.fechada


class FrameDoMenu:
    """Frame falso do Power BI: o menu abre só depois de `abre_no` cliques."""

    def __init__(self, pg: MouseFalso, abre_no: int, tarde: bool = False) -> None:
        self.pg = pg
        self.abre_no = abre_no
        self.tarde = tarde  # abre logo depois de a espera estourar
        self.clicado = False

    async def evaluate(self, _js: str) -> list[float]:
        return [804.0, 20.0]

    def get_by_role(self, papel: str, name: str = "") -> Any:
        assert (papel, name) == ("menuitem", "Exportar dados")
        frame = self

        class Item:
            async def wait_for(self, timeout: int = 0) -> None:
                assert timeout == 15000
                if len(frame.pg.cliques) < frame.abre_no:
                    raise bc.PlaywrightTimeout("menu fechado")

            async def is_visible(self) -> bool:
                return frame.tarde

            async def click(self) -> None:
                frame.clicado = True

        return Item()


class MouseFalso:
    def __init__(self) -> None:
        self.cliques: list[tuple[float, float]] = []
        self.teclas: list[str] = []
        self.mouse = self
        self.keyboard = self

    async def press(self, tecla: str) -> None:
        self.teclas.append(tecla)

    async def move(self, _x: float, _y: float) -> None:
        pass

    async def click(self, x: float, y: float) -> None:
        self.cliques.append((x, y))

    async def wait_for_timeout(self, _ms: int) -> None:
        pass


@pytest.mark.parametrize("abre_no", [1, 2])
def test_menu_de_exportacao_abre_com_ate_uma_nova_tentativa(abre_no: int) -> None:
    pg = MouseFalso()
    f = FrameDoMenu(pg, abre_no)
    rodar(bc._abrir_exportar(pg, f, {"x": 10, "y": 100}, [0, 0, 900, 400]))
    assert pg.cliques == [(814.0, 120.0)] * abre_no and f.clicado
    # fecha o meio-menu antes de reclicar
    assert pg.teclas == ["Escape"] * (abre_no - 1)


def test_menu_que_abre_tarde_e_usado_sem_reclicar() -> None:
    pg = MouseFalso()
    f = FrameDoMenu(pg, abre_no=99, tarde=True)
    rodar(bc._abrir_exportar(pg, f, {"x": 10, "y": 100}, [0, 0, 900, 400]))
    assert len(pg.cliques) == 1 and pg.teclas == [] and f.clicado


def test_menu_de_exportacao_que_nao_abre_falha_claro() -> None:
    pg = MouseFalso()
    f = FrameDoMenu(pg, abre_no=99)
    with pytest.raises(RuntimeError, match="menu de exportação do Mapa não abriu"):
        rodar(bc._abrir_exportar(pg, f, {"x": 10, "y": 100}, [0, 0, 900, 400]))
    assert len(pg.cliques) == 2 and not f.clicado


class PlaywrightFalso:
    """connect_over_cdp falso: a aba aberta pelo _na_aba é uma AbaDoLogin."""

    def __init__(self) -> None:
        self.aba = AbaDoLogin()
        self.entregue = False
        self.outras: list[AbaDoMapa] = []
        self.ancoras: list[AbaDoMapa] = []
        self.chromium = self
        self.contexts = [self]

    async def connect_over_cdp(self, _url: str) -> PlaywrightFalso:
        return self

    async def new_browser_cdp_session(self) -> PlaywrightFalso:
        return self

    async def send(self, *_a: Any) -> None:
        pass

    @property
    def pages(self) -> list[AbaDoMapa]:
        return [a for a in (*self.outras, self.aba, *self.ancoras) if not a.fechada]

    async def new_page(self) -> AbaDoMapa:
        if not self.entregue:
            self.entregue = True
            return self.aba
        self.ancoras.append(AbaDoMapa())
        return self.ancoras[-1]


class AbaSemHtml(AbaDoMapa):
    async def content(self) -> str:
        raise RuntimeError("aba do Mapa travou")


@pytest.mark.parametrize("veio_do_mapa", [True, False])
def test_na_aba_so_pula_o_diagnostico_quando_o_erro_vem_do_mapa(
    monkeypatch: pytest.MonkeyPatch, veio_do_mapa: bool
) -> None:
    async def nada(*_a: Any) -> None:
        pass

    async def fluxo(_pg: Any) -> dict[str, str]:
        raise RuntimeError("menu de exportação do Mapa não abriu")

    async def premio(_pg: Any) -> None:
        raise RuntimeError("lista do Prêmio Aceito não carregou")

    p = PlaywrightFalso()
    p.aba.nova = AbaSemHtml
    monkeypatch.setattr(bc, "garantir_chrome", lambda: None)
    monkeypatch.setattr(bc, "garantir_login", nada)
    monkeypatch.setattr(bc, "_mapa", fluxo)
    monkeypatch.setattr(bc, "PAGINA", None)
    with pytest.raises(RuntimeError):
        rodar(bc._na_aba(p, bc.mapa if veio_do_mapa else premio))
    if veio_do_mapa:  # guardar a aba do Mapa falhou: a aba do PA não vira diagnóstico
        assert bc.PAGINA is None
    else:
        assert bc.PAGINA is not None and bc.PAGINA.read_text() == "<html>mapa</html>"
    assert p.aba.fechada


SEM_MAPA = "<html><body><div>Não há relatórios disponíveis</div></body></html>"


class PowerBiVazio:
    """Portal sem relatório: nenhum frame do Power BI, só o aviso na página."""

    def __init__(self, html: str) -> None:
        self.frames = [self]
        self.url = "https://portal.invalid/"
        self.html = html

    async def evaluate(self, _js: str) -> str:
        return self.html

    async def wait_for_timeout(self, _ms: int) -> None:
        pass


@pytest.mark.parametrize(
    ("html", "erro"),
    [
        (SEM_MAPA, "MapaSemDados"),
        ("<html>outra página</html>", "RuntimeError"),
        (
            "<html>Não há dados disponíveis</html>",
            "RuntimeError",
        ),  # só com evidência real
        ("<html>Não há dados para exibir</html>", "RuntimeError"),
    ],
)
def test_mapa_sem_relatorios_nao_e_erro_de_seletor(html: str, erro: str) -> None:
    with pytest.raises(Exception) as achado:
        rodar(bc._frame_powerbi(PowerBiVazio(html)))
    assert type(achado.value).__name__ == erro


@pytest.mark.parametrize(
    ("falha", "aviso"),
    [
        (bc.MapaSemDados(), "sem_dados"),
        (RuntimeError("tabela do Mapa não encontrada"), "erro"),
    ],
)
def test_falha_do_mapa_nao_descarta_o_premio_aceito(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, falha: Exception, aviso: str
) -> None:
    premio = {"fonte": "premio_aceito_xls", "caminho": "x", "referencia": "2026-12-01"}

    async def na_aba(
        _p: Any, acao: Any, login_aberto: bool = True, final: bool = False
    ) -> Any:
        if acao is bc.mapa:
            raise falha
        return [premio]

    class SemPlaywright:
        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *_a: object) -> None:
            pass

    monkeypatch.setattr(bc, "DL", tmp_path)
    monkeypatch.setattr(bc, "PAGINA", None)
    monkeypatch.setattr(bc, "_na_aba", na_aba)
    monkeypatch.setattr(bc, "async_playwright", SemPlaywright)
    saida = rodar(bc.coletar({"mapa", "pa"}, {}))
    assert saida["situacao"] == "ok" and saida["arquivos"] == [premio]
    assert saida["mapa"] == aviso
    if aviso == "erro":
        assert saida["passo"] == "mapa" and "tabela" in saida["erro"]
        with pytest.raises(RuntimeError):  # só o Mapa pedido: nada a importar, erro
            rodar(bc.coletar({"mapa"}, {}))


def test_so_o_mapa_sem_dados_conclui_com_aviso_e_sem_arquivos(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def na_aba(
        _p: Any, _acao: Any, login_aberto: bool = True, final: bool = False
    ) -> Any:
        raise bc.MapaSemDados

    class SemPlaywright:
        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *_a: object) -> None:
            pass

    monkeypatch.setattr(bc, "DL", tmp_path)
    monkeypatch.setattr(bc, "_na_aba", na_aba)
    monkeypatch.setattr(bc, "async_playwright", SemPlaywright)
    saida = rodar(bc.coletar({"mapa"}, {}))
    assert saida == {
        "situacao": "ok",
        "arquivos": [],
        "erro": None,
        "mapa": "sem_dados",
    }


@pytest.mark.parametrize(
    ("html", "esperado"), [(SEM_MAPA, "MapaSemDados"), ("<html/>", "RuntimeError")]
)
def test_timeout_na_segunda_tentativa_da_lista_do_mapa(
    monkeypatch: pytest.MonkeyPatch, html: str, esperado: str
) -> None:
    visitas: list[int] = []

    class Linha:
        @property
        def first(self) -> Linha:
            return self

        async def wait_for(self, state: str, timeout: int) -> None:
            raise bc.PlaywrightTimeout("lista")

    class Pg(PowerBiVazio):
        def locator(self, *_a: Any, **_k: Any) -> Linha:
            return Linha()

    async def ir(_pg: Any, _url: str) -> None:
        visitas.append(1)

    async def sem_modal(_pg: Any) -> None:
        pass

    monkeypatch.setattr(bc, "ir", ir)
    monkeypatch.setattr(bc, "_sem_modal", sem_modal)
    with pytest.raises(Exception) as achado:
        rodar(bc._mapa(Pg(html)))
    assert len(visitas) == 2 and type(achado.value).__name__ == esperado


def aba_em(url: str) -> AbaDoMapa:
    aba = AbaDoMapa()
    aba.url = url
    return aba


@pytest.mark.parametrize(
    "erro", [None, RuntimeError, bc.PrecisaLogin, asyncio.CancelledError]
)
def test_na_aba_fecha_aba_e_popups_e_deixa_ancora(
    monkeypatch: pytest.MonkeyPatch, erro: type[BaseException] | None
) -> None:
    popups: list[AbaDoMapa] = []

    async def login(pg: Any) -> None:
        popups.append(pg.abrir_popup())
        popups.append(popups[0].abrir_popup())  # popup do popup
        if erro:
            raise erro()

    async def nada(_pg: Any) -> None:
        pass

    p = PlaywrightFalso()
    monkeypatch.setattr(bc, "garantir_chrome", lambda: None)
    monkeypatch.setattr(bc, "garantir_login", login)
    if erro:
        with pytest.raises(erro):
            rodar(bc._na_aba(p, nada))
    else:
        rodar(bc._na_aba(p, nada))
    assert p.aba.fechada and all(a.fechada for a in popups)
    (ancora,) = p.ancoras
    assert not ancora.fechada


@pytest.mark.parametrize("falha", [False, True])
def test_na_aba_tira_print_final_so_na_coleta(
    monkeypatch: pytest.MonkeyPatch, falha: bool
) -> None:
    """Spec 031: print da tela final no histórico, no sucesso e na falha; keep-alive não tira."""
    prints: list[str] = []

    async def nada(*_a: Any) -> None:
        pass

    async def acao(_pg: Any) -> None:
        if falha:
            raise RuntimeError("tela inesperada")

    async def guardar_print(_pg: Any, prefixo: str = "login") -> None:
        prints.append(prefixo)

    monkeypatch.setattr(bc, "garantir_chrome", lambda: None)
    monkeypatch.setattr(bc, "garantir_login", nada)
    monkeypatch.setattr(bc, "guardar_pagina", nada)
    monkeypatch.setattr(bc, "guardar_print", guardar_print)
    for final in (False, True):
        try:
            rodar(bc._na_aba(PlaywrightFalso(), acao, final=final))
        except RuntimeError:
            assert falha
    assert prints == ["final"]


@pytest.mark.parametrize("largura", [1600, 1200])
def test_na_aba_recusa_chrome_com_zoom(
    monkeypatch: pytest.MonkeyPatch, largura: int
) -> None:
    feitas: list[Any] = []

    async def nada(_pg: Any) -> None:
        pass

    async def acao(pg: Any) -> None:
        feitas.append(pg)

    p = PlaywrightFalso()
    p.aba.largura = largura
    monkeypatch.setattr(bc, "garantir_chrome", lambda: None)
    monkeypatch.setattr(bc, "garantir_login", nada)
    if largura == 1600:
        rodar(bc._na_aba(p, acao))
        assert feitas == [p.aba]
    else:
        with pytest.raises(RuntimeError, match=r"largura visível 1200 .*Ctrl\+0"):
            rodar(bc._na_aba(p, acao))
        assert not feitas
    assert p.aba.fechada


@pytest.mark.parametrize("so_conferir", [False, True])
def test_faxina_fecha_toda_aba_da_instancia_dedicada(
    monkeypatch: pytest.MonkeyPatch, so_conferir: bool
) -> None:
    async def nada(_pg: Any) -> None:
        pass

    p = PlaywrightFalso()
    portal = aba_em(bc.HOME)
    demais = [
        aba_em("chrome://newtab/"),
        aba_em("chrome://whats-new/"),
        aba_em("about:blank"),
        aba_em("https://falsobradescoseguros.com.br/"),
    ]
    p.outras = [portal, *demais]
    monkeypatch.setattr(bc, "SO_CONFERIR", so_conferir)
    monkeypatch.setattr(bc, "garantir_chrome", lambda: None)
    monkeypatch.setattr(bc, "garantir_login", nada)
    rodar(bc._na_aba(p, nada))
    assert all(a.fechada for a in demais)
    assert portal.fechada  # sessão ok: é sobra, mesmo no --so-conferir
    assert len(p.pages) == 1  # a âncora


@pytest.mark.parametrize("so_conferir", [False, True])
@pytest.mark.parametrize("sessao_ok", [True, False])
def test_faxina_so_poupa_login_com_a_sessao_caida(
    monkeypatch: pytest.MonkeyPatch, sessao_ok: bool, so_conferir: bool
) -> None:
    async def nada(_pg: Any) -> None:
        pass

    async def login(_pg: Any) -> None:
        if not sessao_ok:
            raise bc.PrecisaLogin("desconhecido")

    p = PlaywrightFalso()
    tela = aba_em("https://login.exemplo.invalid/nidp/idff/sso")
    guias = [aba_em("chrome://newtab/"), aba_em("chrome://new-tab-page/")]
    p.outras = [tela, *guias]
    monkeypatch.setattr(bc, "SO_CONFERIR", so_conferir)
    monkeypatch.setattr(bc, "garantir_chrome", lambda: None)
    monkeypatch.setattr(bc, "garantir_login", login)
    if sessao_ok:
        rodar(bc._na_aba(p, nada))
    else:
        with pytest.raises(bc.PrecisaLogin):
            rodar(bc._na_aba(p, nada))
    assert all(a.fechada for a in guias)
    assert tela.fechada is sessao_ok
    assert len(p.pages) == 1  # a âncora, ou a tela de login


def test_faxina_nao_toca_em_chrome_fora_da_porta_dedicada(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def nada(_pg: Any) -> None:
        pass

    p = PlaywrightFalso()
    alheia = aba_em("https://exemplo.com.br/")
    p.outras = [alheia]
    monkeypatch.setattr(bc, "CDP", "http://127.0.0.1:9222")
    monkeypatch.setattr(bc, "garantir_chrome", lambda: None)
    monkeypatch.setattr(bc, "garantir_login", nada)
    rodar(bc._na_aba(p, nada))
    assert not alheia.fechada


@pytest.mark.parametrize(
    "url",
    [
        "https://sso.exemplo.invalid/",
        "https://portal.invalid/nidp/idff/sso?id=1",
        "https://login.exemplo.invalid/",
    ],
)
def test_faxina_poupa_aba_de_login(url: str) -> None:
    assert not bc.orfa(url)
    assert bc.orfa(bc.HOME.replace("/home", "/painel-do-usuario/assessorias/"))


def rodar_main(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    manter: Any,
) -> dict[str, Any]:
    monkeypatch.setattr(bc, "manter", manter)
    monkeypatch.setattr(sys, "argv", ["bradesco_coletar.py", "--manter"])
    assert bc.main() == 1
    return dict(json.loads(capsys.readouterr().out))


def test_segundo_coletor_nao_roda_nem_faz_faxina(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def manter() -> dict[str, object]:
        raise AssertionError("não pode rodar")

    with bc.travar():
        saida = rodar_main(monkeypatch, capsys, manter)
    assert saida["situacao"] == "erro" and "em andamento" in saida["erro"]
    bc.travar().close()  # liberada


def test_sigterm_fecha_o_que_abriu_e_sai_como_interrompido(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fechou: list[Any] = []

    async def manter() -> dict[str, object]:
        try:
            os.kill(os.getpid(), signal.SIGTERM)
            await asyncio.get_running_loop().create_future()
        finally:
            # o 1º SIGTERM tira o handler: o 2º mata na hora
            fechou.append(signal.getsignal(signal.SIGTERM))
        return {}

    saida = rodar_main(monkeypatch, capsys, manter)
    assert (saida["situacao"], saida["erro"]) == ("erro", "interrompido")
    assert fechou == [signal.SIG_DFL]


def test_mapa_fecha_so_a_propria_aba(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fluxo(_pg: Any) -> dict[str, str]:
        return {}

    monkeypatch.setattr(bc, "_mapa", fluxo)
    login, alheia = AbaDoLogin(), AbaDoMapa()
    login.novas.append(alheia)
    rodar(bc.mapa(login))
    assert login.novas[-1].fechada
    assert not alheia.fechada and not login.fechada


def test_close_com_erro_nao_para_a_limpeza() -> None:
    class Quebrada(AbaDoMapa):
        async def close(self) -> None:
            raise RuntimeError("Target closed")

    contexto, boa = AbaDoLogin(), AbaDoMapa()
    rodar(bc.fechar_abas(contexto, [Quebrada(), boa]))
    assert boa.fechada


def test_so_conferir_escolhe_vinculo_de_sessao_logada(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import AsyncMock

    class Pagina:
        url = bc.PORTAL + "/painel-do-usuario/alterarvinculo/"
        wait_for_timeout = AsyncMock()

    escolher = AsyncMock()
    relogar = AsyncMock()
    monkeypatch.setattr(bc, "ir", AsyncMock())
    monkeypatch.setattr(bc, "aceitar_cookies", AsyncMock())
    monkeypatch.setattr(bc, "logado", AsyncMock(side_effect=[False, True]))
    monkeypatch.setattr(bc, "SO_CONFERIR", True)
    monkeypatch.setattr(bc, "escolher_vinculo", escolher)
    monkeypatch.setattr(bc, "forcar_login", relogar)
    pg = Pagina()
    rodar(bc.entrar(pg))
    escolher.assert_awaited_once_with(pg)
    relogar.assert_not_awaited()


def test_falha_do_premio_preserva_o_mapa(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mapa = {"fonte": "bi_xlsx", "caminho": "x", "referencia": "2026-12-01"}

    async def na_aba(_p: Any, acao: Any, final: bool = False) -> Any:
        if acao is bc.mapa:
            return mapa
        raise RuntimeError("timeout")

    class SemPlaywright:
        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *_a: object) -> None:
            pass

    monkeypatch.setattr(bc, "DL", tmp_path)
    monkeypatch.setattr(bc, "PAGINA", None)
    monkeypatch.setattr(bc, "ESPERAS", ())
    monkeypatch.setattr(bc, "_na_aba", na_aba)
    monkeypatch.setattr(bc, "async_playwright", SemPlaywright)
    saida = rodar(bc.coletar({"mapa", "pa"}, {}))
    assert saida["situacao"] == "ok" and saida["arquivos"] == [mapa]
    assert saida["pa"] == "erro" and saida["passo"] == "pa"


_ALT = (
    "Aviso. Olá, Corretor(a)! Informamos que o Portal de Negócios passará por uma manutenção "
    "programada e ficará indisponível a partir das 18h do dia 24/12/2026 até o dia 27/12/2026. "
    "Agradecemos a compreensão!"
)
_CONTADOR = (
    '<div class="cronometro" role="timer"><p class="cronometro__titulo">'
    "Tempo restante para o fim da manutenção</p><span>02</span></div>"
)
_AVISO = "<p>Aviso: manutenção programada no sábado.</p>"
_PAGINAS = {
    "com_data": (f'<img src="x.jpeg" alt="{_ALT}">{_CONTADOR}', "2026-12-27"),
    "sem_data": (_CONTADOR, None),
    "login_comum": ("<input><input type=password><button>Entrar</button>", "nao"),
    "portal_normal": (f'<p>Corretora: Fictícia</p><img src="x" alt="{_ALT}">', "nao"),
    "login_com_aviso": (
        f'{_AVISO}<input type=password><img src="x" alt="{_ALT}">',
        "nao",
    ),
    "cpf_com_aviso": (
        f'<img src="x" alt="{_ALT}"><input><button>Continuar</button>',
        "nao",
    ),
    "entrada_com_aviso": (f'<img src="x" alt="{_ALT}"><a href="#">Entrar</a>', "nao"),
    "aviso_oculto": (f'<img hidden src="x" alt="{_ALT}"><p>Carregando</p>', "nao"),
}


@pytest.mark.parametrize("caso", list(_PAGINAS))
def test_reconhece_manutencao_num_dom_real(caso: str) -> None:
    from playwright.async_api import async_playwright

    html, esperado = _PAGINAS[caso]

    async def conferir() -> str | None:
        async with async_playwright() as p:
            try:
                navegador = await p.chromium.launch()
            except Exception as erro:  # CI sem Chromium instalado
                pytest.skip(f"Chromium indisponível: {erro}")
            pg = await navegador.new_page()
            await pg.set_content(html)
            try:
                await bc.conferir_manutencao(pg)
                return "nao"
            except bc.Manutencao as manutencao:
                return manutencao.ate
            finally:
                await navegador.close()

    assert rodar(conferir()) == esperado


def test_data_invalida_no_aviso_vira_sem_data() -> None:
    assert bc.fim_manutencao("até o dia 31/02/2026") is None


@pytest.mark.parametrize("so_conferir", [False, True])
def test_manutencao_sai_sem_login_nem_espera(
    monkeypatch: pytest.MonkeyPatch, sem_espera: list[float], so_conferir: bool
) -> None:
    async def nada(*_a: Any, **_k: Any) -> None:
        return None

    async def proibido(*_a: Any, **_k: Any) -> None:
        raise AssertionError("não pode tentar login")

    class Pagina:
        wait_for_timeout = staticmethod(nada)

        async def evaluate(self, _js: str) -> dict[str, str]:
            return {"aviso": _ALT}

    monkeypatch.setattr(bc, "ir", nada)
    monkeypatch.setattr(bc, "aceitar_cookies", proibido)
    monkeypatch.setattr(bc, "forcar_login", proibido)
    monkeypatch.setattr(bc, "SO_CONFERIR", so_conferir)

    async def passo() -> None:
        await bc.garantir_login(Pagina())

    tentativas: dict[str, int] = {}
    with pytest.raises(bc.Manutencao) as erro:
        rodar(bc.com_tentativas(passo, "mapa", tentativas))
    assert erro.value.ate == "2026-12-27"
    assert tentativas == {"mapa": 1}
    assert sem_espera == []


@pytest.mark.parametrize("args", [["--manter"], ["--so-conferir"]])
def test_saida_do_coletor_em_manutencao(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], args: list[str]
) -> None:
    from contextlib import nullcontext

    async def fora(*_a: Any, **_k: Any) -> None:
        raise bc.Manutencao("2026-12-27")

    monkeypatch.setattr(bc, "travar", nullcontext)
    monkeypatch.setattr(bc, "manter", fora)
    monkeypatch.setattr(bc, "coletar", fora)
    monkeypatch.setattr(bc, "SO_CONFERIR", False)
    monkeypatch.setattr(sys, "argv", ["bc", *args])
    bc.main()
    saida = json.loads(capsys.readouterr().out)
    assert (saida["situacao"], saida["ate"]) == ("manutencao", "2026-12-27")


# ---- Consulta Expressa (spec 067): portal só simulado ----

HOJE = date(2026, 12, 29)


def test_periodos_em_metades_ate_ontem_com_a_ponta() -> None:
    meses = [
        [(f"{a:%d/%m}", f"{b:%d/%m}") for a, b in m] for m in bc.periodos_consulta(HOJE)
    ]
    assert meses[0] == [("01/12", "15/12"), ("16/12", "28/12")]
    assert meses[1] == [("01/11", "15/11"), ("16/11", "30/11")]
    assert meses[-2] == [("01/08", "15/08"), ("16/08", "31/08")]
    assert meses[-1] == [("03/07", "15/07"), ("16/07", "31/07")]
    assert len(meses) == 6
    # no dia 1º o corrente não tem ontem; ponta depois do dia 15 é uma página só
    assert bc.periodos_consulta(date(2026, 12, 1))[0][-1][1] == date(2026, 11, 30)
    assert bc.periodos_consulta(date(2027, 1, 20))[-1] == [
        (date(2026, 7, 25), date(2026, 7, 31))
    ]
    assert bc.periodos_consulta(date(2026, 12, 10))[0] == [
        (date(2026, 12, 1), date(2026, 12, 9))
    ]


class DialogoFalso:
    def __init__(self, tipo: str) -> None:
        self.type, self.feito = tipo, ""

    async def accept(self) -> None:
        self.feito = "accept"

    async def dismiss(self) -> None:
        self.feito = "dismiss"


class RespostaFalsa:
    status = 200
    url = "https://portal.invalid/AUTO-AssessoriasConsulta/pesquisa.do"

    def __init__(self, frame: Any, periodo: list[str]) -> None:
        self.request, self.frame = self, frame
        self.post_data = urlencode({"ini": periodo[0], "fim": periodo[1]})

    def is_navigation_request(self) -> bool:
        return True


class Portal:
    """Página, frame e mouse do portal falso: só o que a leitura usa."""

    def __init__(self, sem_item: bool = False, cai_na: int = 0) -> None:
        self.sem_item, self.cai_na = sem_item, cai_na
        self.pesquisas: list[list[str]] = []
        self.caiu = False
        self.url = "https://portal.invalid/AUTO-AssessoriasConsulta/consultaexpressa.do"
        self.frames = [self]
        self.pages = [self]
        self.context = self
        self.mouse = self
        self.periodo_devolvido: list[str] | None = None
        self.errado = ""  # filtro que a página devolvida não confirma
        self.resposta_de: Any = self  # frame da resposta; None: nenhuma resposta
        self.dialogo = ""
        self.dialogos: list[Any] = []
        self.ouvintes: dict[str, Any] = {}
        self.respostas: list[Any] = []

    def expect_response(self, casa: Any, **_k: Any) -> Any:
        portal = self

        class Espera:
            async def __aenter__(self) -> Self:
                portal.respostas = []
                return self

            async def __aexit__(self, tipo: object, *_a: object) -> None:
                if tipo:
                    return
                achadas = [r for r in portal.respostas if casa(r)]
                if not achadas:
                    raise bc.PlaywrightTimeout("Timeout 60000ms exceeded")

                async def valor() -> Any:
                    return achadas[0]

                self.value = valor()

        return Espera()

    async def click(self, *_a: Any, **_k: Any) -> None:
        pass

    async def wait_for_timeout(self, _ms: int) -> None:
        pass

    def on(self, evento: str, ouvinte: Any) -> None:
        self.ouvintes[evento] = ouvinte

    def get_by_text(self, texto: str, exact: bool = True) -> Any:
        some = texto != bc.MENU_CONSULTA or self.sem_item

        class Item:
            first: Any

            async def count(self) -> int:
                return 0 if some else 1

            async def click(self, **_k: Any) -> None:
                if some:
                    raise RuntimeError("sem item")

        item = Item()
        item.first = item
        return item

    def locator(self, _s: str) -> Any:
        portal = self

        class Senha:
            async def count(self) -> int:
                return int(portal.caiu)

        return Senha()

    async def select_option(self, *_a: Any, **_k: Any) -> None:
        pass

    async def evaluate(self, js: str, arg: Any = None) -> Any:
        if "innerText" in js:
            return "Corretora: fictícia"
        if "options" in js:
            return [
                ["", "Selecione"],
                ["1", "TODOS" if arg == "codigoCorretor" else "Fictício"],
            ]
        if "pesquisar()" in js:
            self.pesquisas.append(arg)
            self.caiu = len(self.pesquisas) == self.cai_na
            if self.dialogo:
                d = DialogoFalso(self.dialogo)
                self.dialogos.append(d)
                await self.ouvintes["dialog"](d)
            if self.resposta_de is not None:
                velha = self.resposta_de == "velha"  # mesmo frame, outro período
                self.respostas.append(
                    RespostaFalsa(self, ["01/01/2020", "02/01/2020"])
                    if velha
                    else RespostaFalsa(self.resposta_de, arg)
                )
            return None
        if "iniPeriodo.value==a" in js:
            if self.errado and self.errado in js:
                return False
            return arg[:2] == (self.periodo_devolvido or self.pesquisas[-1])
        return "readyState" in js  # formulário pronto

    async def content(self) -> str:
        return "<html>Seguros Emitidos</html>"


def test_le_tudo_em_metades_com_arquivos_0600(tmp_path: Path) -> None:
    portal = Portal()
    lidos: list[Any] = []
    rodar(bc.consulta(portal, tmp_path, lidos, HOJE))
    assert [m["mes"] for m in lidos] == [f"2026-{n:02d}" for n in range(12, 6, -1)]
    assert portal.pesquisas[0] == ["01/12/2026", "15/12/2026"]
    arquivos = list(tmp_path.glob("*.html"))
    assert len(arquivos) == 12
    assert {a.stat().st_mode & 0o777 for a in arquivos} == {0o600}
    assert lidos[0]["paginas"][1]["de"] == "2026-12-16"


@pytest.mark.parametrize(
    ("opcoes", "erro", "meses"),
    [
        ({"sem_item": True}, RuntimeError, []),
        ({"cai_na": 4}, bc.PrecisaLogin, ["2026-12"]),  # novembro ficou pela metade
    ],
    ids=["menu_sem_o_item", "sessao_cai_no_meio"],
)
def test_para_sem_mes_pela_metade_e_sem_guardar_a_tela(
    opcoes: dict[str, Any], erro: type[Exception], meses: list[str], tmp_path: Path
) -> None:
    lidos: list[Any] = []
    with pytest.raises(erro) as achado:
        rodar(bc.consulta(Portal(**opcoes), tmp_path, lidos, HOJE))
    assert achado.value.pagina_do_mapa  # type: ignore[attr-defined]
    assert [m["mes"] for m in lidos] == meses


def test_periodo_devolvido_diferente_do_pedido(tmp_path: Path) -> None:
    portal = Portal()
    portal.periodo_devolvido = ["01/01/2020", "02/01/2020"]
    with pytest.raises(RuntimeError, match="resposta estranha"):
        rodar(bc.consulta(portal, tmp_path, [], HOJE))


def test_fonte_consulta_nao_tenta_login_e_devolve_os_meses_lidos(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    async def cai(destino: Path, lidos: list[Any]) -> dict[str, object]:
        assert bc.SO_CONFERIR
        lidos.append({"mes": "2026-12", "paginas": []})
        raise bc.PrecisaLogin("captcha")

    monkeypatch.setattr(bc, "SO_CONFERIR", False)
    monkeypatch.setattr(bc, "coletar_consulta", cai)
    argv = ["bradesco_coletar.py", "--fontes", "consulta", "--destino", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", argv)
    assert bc.main() == 1
    saida = json.loads(capsys.readouterr().out)
    assert (saida["situacao"], saida["motivo"]) == ("precisa_login", "captcha")
    assert [m["mes"] for m in saida["meses"]] == ["2026-12"]
    monkeypatch.setattr(sys, "argv", ["x", "--fontes", "mapa,consulta", *argv[3:]])
    with pytest.raises(SystemExit):
        bc.main()


@pytest.mark.parametrize("filtro", ["iniPeriodo", "tipoConsulta", "codigoCorretor"])
def test_pagina_devolvida_com_filtro_diferente_para(
    filtro: str, tmp_path: Path
) -> None:
    portal = Portal()
    portal.errado = filtro
    with pytest.raises(RuntimeError, match="resposta estranha"):
        rodar(bc.consulta(portal, tmp_path, [], HOJE))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("de_onde", [None, "outro frame", "velha"])
def test_sem_a_resposta_da_propria_pesquisa_para(
    de_onde: str | None, tmp_path: Path
) -> None:
    portal = Portal()
    portal.resposta_de = de_onde
    with pytest.raises(bc.PlaywrightTimeout):
        rodar(bc.consulta(portal, tmp_path, [], HOJE))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("status", [None, 500], ids=["sem_resposta", "http_500"])
def test_sessao_que_cai_durante_a_pesquisa_diz_precisa_login(
    status: int | None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    portal = Portal(cai_na=4)
    evaluate = portal.evaluate

    async def cai(js: str, arg: Any = None) -> Any:
        valor = await evaluate(js, arg)
        if portal.caiu and "pesquisar()" in js:
            if status is None:
                portal.respostas = []
            else:
                portal.respostas[0].status = status
        return valor

    monkeypatch.setattr(portal, "evaluate", cai)
    lidos: list[Any] = []
    with pytest.raises(bc.PrecisaLogin):
        rodar(bc.consulta(portal, tmp_path, lidos, HOJE))
    assert [m["mes"] for m in lidos] == ["2026-12"]


def test_popup_sem_formulario_nao_esconde_a_propria_aba(tmp_path: Path) -> None:
    propaganda = AbaAberta("https://portal.invalid/propaganda")

    class Clica(Portal):
        async def click(self, *_a: Any, **_k: Any) -> None:
            if not propaganda.fechada:
                self.ouvintes["popup"](propaganda)

    portal = Clica()
    rodar(bc.consulta(portal, tmp_path, [], HOJE))
    assert portal.pesquisas and not propaganda.pesquisas and propaganda.fechada


def test_alerta_e_aceito_e_a_leitura_segue(tmp_path: Path) -> None:
    portal = Portal()
    portal.dialogo = "alert"
    lidos: list[Any] = []
    rodar(bc.consulta(portal, tmp_path, lidos, HOJE))
    assert len(lidos) == 6 and {d.feito for d in portal.dialogos} == {"accept"}


@pytest.mark.parametrize("tipo", ["confirm", "prompt", "beforeunload"])
def test_outro_dialogo_e_dispensado_e_para(tipo: str, tmp_path: Path) -> None:
    portal = Portal()
    portal.dialogo = tipo
    with pytest.raises(RuntimeError, match="diálogo inesperado") as achado:
        rodar(bc.consulta(portal, tmp_path, [], HOJE))
    assert bc.codigo_consulta(achado.value) == "dialogo"
    assert [d.feito for d in portal.dialogos] == ["dismiss"]
    assert not list(tmp_path.iterdir())


class AbaAberta(Portal):
    def __init__(self, url: str = "") -> None:
        super().__init__()
        self.url = url or self.url
        self.fechada = False

    async def close(self) -> None:
        self.fechada = True


@pytest.mark.parametrize("abre", [True, False])
def test_usa_a_aba_do_clique_e_nao_fecha_aba_alheia(abre: bool, tmp_path: Path) -> None:
    sem_form = AbaAberta("https://portal.invalid/propaganda")
    da_consulta, alheia = AbaAberta(), AbaAberta()

    class Clica(Portal):
        def get_by_text(self, texto: str, exact: bool = True) -> Any:
            item = super().get_by_text(texto, exact)
            clicar = item.click

            async def click(**k: Any) -> None:
                await clicar(**k)
                if abre and texto == bc.MENU_CONSULTA and not k.get("trial"):
                    self.ouvintes["popup"](sem_form)
                    self.ouvintes["popup"](da_consulta)

            item.click = click
            return item

    portal = Clica()
    portal.pages = [portal, alheia, sem_form, da_consulta]
    rodar(bc.consulta(portal, tmp_path, [], HOJE))
    assert bool(da_consulta.pesquisas) is abre
    assert bool(portal.pesquisas) is not abre
    assert not alheia.pesquisas and not alheia.fechada
    assert sem_form.fechada is abre and da_consulta.fechada is abre


def test_consulta_nao_guarda_print_nem_pagina_antes_do_menu(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    class ComHtml(PaginaFalsa):
        async def content(self) -> str:
            return "<html>fictício</html>"

    pg = ComHtml()

    async def caiu(_pg: Any) -> None:
        raise bc.PrecisaLogin

    async def coletar(_destino: Path, _lidos: list[Any]) -> dict[str, object]:
        await bc.guardar_pagina(pg)
        await bc.garantir_login(pg)
        return {}

    monkeypatch.setattr(bc, "entrar", caiu)
    monkeypatch.setattr(bc, "coletar_consulta", coletar)
    monkeypatch.setattr(bc, "SO_CONFERIR", False)
    monkeypatch.setattr(bc, "PAGINA", None)
    argv = ["x", "--fontes", "consulta", "--destino", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", argv)
    assert bc.main() == 1
    assert json.loads(capsys.readouterr().out)["situacao"] == "precisa_login"
    assert not pg.prints and bc.PAGINA is None
    assert not (tmp_path / "robo-falhas").exists()


def test_consulta_sem_vinculo_para_sem_tocar_na_tela(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class SemVinculo(PaginaFalsa):
        url = f"{bc.PORTAL}/painel-do-usuario/alterarvinculo/"

        async def wait_for_timeout(self, _ms: int) -> None:
            pass

        def locator(self, seletor: str) -> Any:
            raise AssertionError(f"mexeu no vínculo: {seletor}")

    async def nada(*_a: Any) -> None:
        pass

    for nome in ("ir", "conferir_manutencao", "aceitar_cookies"):
        monkeypatch.setattr(bc, nome, nada)
    monkeypatch.setattr(bc, "VINCULO", "CORRETORA FICTICIA")
    monkeypatch.setattr(bc, "SO_CONFERIR", True)
    monkeypatch.setattr(bc, "SO_CONSULTA", True)
    with pytest.raises(bc.PrecisaLogin):
        rodar(bc.entrar(SemVinculo()))


@pytest.mark.parametrize(
    ("texto", "codigo"),
    [
        ("Page.goto: net::ERR_EMPTY_RESPONSE TELA", "rede"),
        ("connect ECONNREFUSED 127.0.0.1:9223 TELA", "chrome"),
        ("Locator.click: Timeout 4000ms exceeded. TELA", "timeout"),
        ("opção TODOS não encontrada TELA", "seletor"),
        ("strict mode violation: TELA", "coletor"),
    ],
)
def test_erro_da_consulta_sai_so_como_codigo(
    texto: str,
    codigo: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    async def cai(*_a: Any) -> dict[str, object]:
        raise RuntimeError(texto)

    monkeypatch.setattr(bc, "coletar_consulta", cai)
    monkeypatch.setattr(bc, "SO_CONFERIR", False)
    argv = ["x", "--fontes", "consulta", "--destino", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", argv)
    assert bc.main() == 1
    saida = capsys.readouterr()
    assert json.loads(saida.out)["erro"] == codigo
    assert "TELA" not in saida.out + saida.err
