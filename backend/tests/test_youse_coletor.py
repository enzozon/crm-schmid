"""Coletor da produção da Youse (spec 059, parte 2), contra o portal falso local.

Um Chromium próprio do teste faz o papel do Chrome dos robôs: o portal real e a porta 9224 nunca
são tocados. Dados fictícios.
"""

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.request import urlopen

import pytest
from bot_youse_renda import relatorios
from bot_youse_renda.pacote import ler_pacote
from bot_youse_renda.relatorios import ErroPortal
from bot_youse_renda.rodada import meses_da_rodada, ultimo_dia
from playwright.sync_api import CDPSession, sync_playwright

from app.cadastros import drive_legados, listas
from app.producao import youse_coletor as coletor
from app.robos import youse as robo
from tests.youse_ficticio import PortalFalso, mes

pytestmark = pytest.mark.navegador

ANTERIOR, CORRENTE = (m[0] for m in meses_da_rodada(ultimo_dia()))
ANTIGO = (ANTERIOR - timedelta(days=1)).replace(day=1)
PRINCIPAIS = f"{ANTERIOR:%Y-%m},{CORRENTE:%Y-%m}"
COM_ANTIGO = f"{ANTIGO:%Y-%m},{PRINCIPAIS}"


@pytest.fixture(scope="module")
def chrome(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Endereço CDP de um Chromium separado, como o Chrome dos robôs."""
    with sync_playwright() as pw:
        executavel = pw.chromium.executable_path
    perfil = tmp_path_factory.mktemp("perfil")
    processo = subprocess.Popen(
        [executavel, "--headless=new", "--no-sandbox", "--no-first-run", "--disable-gpu"]
        + ["--disable-popup-blocking"]  # o pior caso: quem segura o popup é o coletor
        + ["--remote-debugging-port=0", f"--user-data-dir={perfil}", "about:blank"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        arquivo = perfil / "DevToolsActivePort"
        for _ in range(100):
            if arquivo.is_file() and arquivo.read_text():
                break
            time.sleep(0.1)
        yield f"http://127.0.0.1:{arquivo.read_text().splitlines()[0]}"
    finally:
        processo.terminate()
        processo.wait(10)


@pytest.fixture
def portal() -> Iterator[PortalFalso]:
    falso = PortalFalso(
        *(mes(m, total) for m, total in ((ANTIGO, 1000), (ANTERIOR, 2000), (CORRENTE, 3000))),
        minimo=ANTIGO,
        maximo=ultimo_dia(),
    )
    yield falso
    falso.fechar()


@pytest.fixture
def comportamentos(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Os `Browser.setDownloadBehavior` enviados, na ordem."""
    vistos: list[str] = []
    original = CDPSession.send

    def send(self: CDPSession, method: str, params: dict[str, Any] | None = None) -> Any:
        if method == "Browser.setDownloadBehavior":
            vistos.append((params or {})["behavior"])
        return original(self, method, params)

    monkeypatch.setattr(CDPSession, "send", send)
    return vistos


@pytest.fixture(autouse=True)
def ambiente(
    chrome: str,
    portal: PortalFalso,
    comportamentos: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for modulo in (drive_legados, robo):
        monkeypatch.setattr(modulo, "_CDP", chrome)
    monkeypatch.setattr(coletor, "PORTAL", portal.url)
    monkeypatch.setattr(coletor, "PASTA", tmp_path / "privada")
    monkeypatch.setattr(coletor, "DL", tmp_path / "windows")
    monkeypatch.setattr(coletor, "DL_WIN", str(tmp_path / "windows"))
    monkeypatch.setattr(coletor, "ESPERAS", (0, 0))
    monkeypatch.setattr(coletor, "TELA_MS", 4000)
    monkeypatch.setattr(coletor, "PASSO_MS", 100)
    monkeypatch.setattr(relatorios, "ESPERA_CONSULTA_MS", 2000)
    # a marca de preenchimento do Chrome, simulada em campos fictícios
    monkeypatch.setattr(listas, "_AUTOFILL", "e => e.hasAttribute('data-autofill')")
    monkeypatch.setattr(
        listas, "_PREENCHIDO", listas._PREENCHIDO.replace(":-webkit-autofill", "[data-autofill]")
    )


def abas(chrome: str) -> list[str]:
    with urlopen(f"{chrome}/json/list") as resposta:
        return [a["url"] for a in json.load(resposta) if a["type"] == "page"]


@pytest.fixture
def rodar(capsys: pytest.CaptureFixture[str], chrome: str, tmp_path: Path) -> Any:
    def rodar(meses: str, *opcoes: str) -> dict[str, Any]:
        antes = abas(chrome)
        codigo = coletor.main(["--meses", meses, *opcoes])
        linhas = capsys.readouterr().out.splitlines()
        assert len(linhas) == 1
        saida: dict[str, Any] = json.loads(linhas[0])
        assert codigo == (0 if saida["codigo"] == "ok" else 1)
        assert abas(chrome) == antes  # fechou só a própria aba
        pasta = tmp_path / "windows"
        assert not pasta.exists() or not list(pasta.iterdir())  # nenhuma sobra no Windows
        return saida

    return rodar


def pacotes(tmp_path: Path) -> list[Path]:
    pasta = tmp_path / "privada"
    return sorted(pasta.iterdir()) if pasta.exists() else []


def test_gera_pacote_que_o_crm_aceita(
    rodar: Any, portal: PortalFalso, comportamentos: list[str], tmp_path: Path
) -> None:
    saida = rodar(PRINCIPAIS)
    assert saida == {
        "codigo": "ok",
        "meses": [f"{ANTERIOR:%Y-%m}", f"{CORRENTE:%Y-%m}"],
        "publicaveis": 2,
        "nao_conferem": {},
        "perdidos": {},
    }
    (arquivo,) = pacotes(tmp_path)  # nenhum CSV solto
    assert stat.S_IMODE(arquivo.stat().st_mode) == 0o600
    assert stat.S_IMODE(arquivo.parent.stat().st_mode) == 0o700
    pacote = ler_pacote(arquivo.read_bytes())
    assert pacote.lote.assessoria == "ASSESSORIA FICTICIA"
    assert [(m.competencia, m.premio_emitido, m.conferencia) for m in pacote.lote.meses] == [
        (ANTERIOR, Decimal(2000), "ok"),
        (CORRENTE, Decimal(3000), "ok"),
    ]
    assert pacote.lote.meses[1].periodo_fim == ultimo_dia()
    assert comportamentos == ["allow"] * 4 + ["default"]
    assert portal.envios == 0


def test_mes_que_nao_confere_entra_no_pacote(
    rodar: Any, portal: PortalFalso, tmp_path: Path
) -> None:
    portal.meses[f"{ANTERIOR:%Y-%m}"] = mes(ANTERIOR, confere=False)
    saida = rodar(PRINCIPAIS)
    assert (saida["codigo"], saida["publicaveis"]) == ("ok", 1)
    assert saida["nao_conferem"] == {f"{ANTERIOR:%Y-%m}": ["renovacoes_x_csv"]}
    ler_pacote(pacotes(tmp_path)[0].read_bytes())


def test_sessao_caida_devolve_login_necessario_sem_clicar(
    rodar: Any, portal: PortalFalso, comportamentos: list[str], tmp_path: Path
) -> None:
    portal.logado = False
    assert rodar(PRINCIPAIS)["codigo"] == "login_necessario"
    assert portal.envios == 0
    assert pacotes(tmp_path) == []
    assert comportamentos[-1] == "default"


def test_com_permissao_envia_o_formulario_uma_vez_e_coleta(rodar: Any, portal: PortalFalso) -> None:
    portal.logado = False
    assert rodar(PRINCIPAIS, "--pode-entrar")["codigo"] == "ok"
    assert portal.envios == 1


def test_com_permissao_e_sessao_aberta_nao_entra(rodar: Any, portal: PortalFalso) -> None:
    assert rodar(PRINCIPAIS, "--pode-entrar")["codigo"] == "ok"
    assert portal.envios == 0


@pytest.mark.parametrize(
    ("texto", "recusa", "motivo", "envios"),
    [
        ("Marque: não sou um robô", "", "login_captcha", 0),
        ("Digite o código de verificação", "", "login_codigo", 0),
        ("", "Usuário ou senha incorreta", "login_senha", 1),
        ("", "", "login_recusado", 1),
    ],
)
def test_login_que_nao_passa_devolve_o_motivo(
    rodar: Any,
    portal: PortalFalso,
    tmp_path: Path,
    texto: str,
    recusa: str,
    motivo: str,
    envios: int,
) -> None:
    portal.logado = portal.login_aceito = False
    portal.texto_login, portal.texto_recusa = texto, recusa
    assert rodar(PRINCIPAIS, "--pode-entrar")["codigo"] == motivo
    assert portal.envios == envios
    assert pacotes(tmp_path) == []


@pytest.mark.parametrize("opcoes", [(), ("--pode-entrar",)])
def test_mutation_e_barrada(rodar: Any, portal: PortalFalso, opcoes: tuple[str, ...]) -> None:
    portal.escreve = True
    assert rodar(PRINCIPAIS, *opcoes)["codigo"] == "ok"
    assert not [p for p in portal.pedidos if p.startswith("POST")]


@pytest.mark.parametrize(
    ("falha", "motivo"),
    [
        ("sem_card", "card_ausente:renovacoes"),
        ("derruba_sessao", "login_necessario"),
        ("csv_vazio", "csv:cabecalho"),
    ],
)
def test_falha_em_mes_antigo_mantem_os_principais(
    rodar: Any, portal: PortalFalso, tmp_path: Path, falha: str, motivo: str
) -> None:
    getattr(portal, falha).add(f"{ANTIGO:%Y-%m}")
    saida = rodar(COM_ANTIGO)
    assert (saida["codigo"], saida["publicaveis"]) == ("ok", 2)
    assert saida["perdidos"] == {f"{ANTIGO:%Y-%m}": motivo}
    assert len(ler_pacote(pacotes(tmp_path)[0].read_bytes()).lote.meses) == 2
    assert portal.consultas[-1] == f"{ANTIGO:%Y-%m}"  # o antigo fica por último


@pytest.mark.parametrize("falha", ["sem_card", "derruba_sessao", "csv_vazio"])
def test_falha_em_mes_principal_nao_gera_pacote(
    rodar: Any, portal: PortalFalso, comportamentos: list[str], tmp_path: Path, falha: str
) -> None:
    getattr(portal, falha).add(f"{CORRENTE:%Y-%m}")
    saida = rodar(COM_ANTIGO)
    assert saida["codigo"] != "ok" and saida["meses"] == []
    assert pacotes(tmp_path) == []
    assert comportamentos[-1] == "default"


def test_mes_fora_da_janela_e_recusado_antes_de_filtrar(rodar: Any, portal: PortalFalso) -> None:
    portal.minimo = ANTIGO + timedelta(days=1)
    assert rodar(COM_ANTIGO)["perdidos"] == {f"{ANTIGO:%Y-%m}": "fora_da_janela"}
    assert f"{ANTIGO:%Y-%m}" not in portal.consultas

    portal.consultas.clear()
    portal.maximo = ultimo_dia() - timedelta(days=1)
    assert rodar(f"{CORRENTE:%Y-%m}")["codigo"] == "fora_da_janela"
    assert portal.consultas == []


def test_mes_invalido_nem_abre_o_navegador(
    rodar: Any, portal: PortalFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    futuro = date(ultimo_dia().year + 1, 12, 1)
    for meses in ("2026-13", "abc", "", f"{futuro:%Y-%m}"):
        assert rodar(meses)["codigo"] == "mes_invalido"
    assert portal.pedidos == []


def _em_outro_processo(chrome: str, portal: PortalFalso, tmp_path: Path) -> list[str]:
    codigo = f"""
import pathlib, runpy, sys
from app.cadastros import drive_legados, vistoria
drive_legados._CDP = {chrome!r}
vistoria._PORTAL = {portal.url!r}
pathlib.Path.home = classmethod(lambda _: pathlib.Path({str(tmp_path)!r}))
if len(sys.argv) <= 1:
    sys.argv = ["youse_coletor", "--meses", {PRINCIPAIS!r}]
runpy.run_module("app.producao.youse_coletor", run_name="__main__")
"""
    return [sys.executable, "-c", codigo]


def _ambiente_sem_banco(tmp_path: Path) -> dict[str, str]:
    ambiente = {k: v for k, v in os.environ.items() if not k.endswith("DATABASE_URL")}
    return ambiente | {
        "CRM_YOUSE_DL": str(tmp_path / "win"),
        "CRM_YOUSE_DL_WIN": str(tmp_path / "win"),
    }


def test_roda_sem_nenhum_endereco_de_banco(
    chrome: str, portal: PortalFalso, tmp_path: Path
) -> None:
    rodada = subprocess.run(
        _em_outro_processo(chrome, portal, tmp_path),
        env=_ambiente_sem_banco(tmp_path),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert json.loads(rodada.stdout)["codigo"] == "ok", rodada.stderr
    (arquivo,) = (tmp_path / ".local/state/crm/youse-coleta").iterdir()
    ler_pacote(arquivo.read_bytes())


def test_sigterm_fecha_a_aba_e_nao_deixa_arquivo(
    chrome: str, portal: PortalFalso, tmp_path: Path
) -> None:
    antes = abas(chrome)
    # o clique não baixa nada: a rodada fica esperando o arquivo
    portal.script = "addEventListener('load', () => { $('#vendas').onclick = () => 0; });"
    processo = subprocess.Popen(
        _em_outro_processo(chrome, portal, tmp_path),
        env=_ambiente_sem_banco(tmp_path),
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        for _ in range(300):
            if portal.consultas and any((tmp_path / "win").glob("coleta-*")):
                break
            time.sleep(0.1)
        time.sleep(1)
        processo.send_signal(signal.SIGTERM)
        saida, _ = processo.communicate(timeout=60)
    finally:
        processo.kill()
    assert json.loads(saida)["codigo"] == "interrompido"
    assert abas(chrome) == antes
    assert not list((tmp_path / "win").iterdir())
    assert not list((tmp_path / ".local/state/crm/youse-coleta").iterdir())


def test_apaga_sobra_de_rodada_morta(rodar: Any, tmp_path: Path) -> None:
    sobra = tmp_path / "privada" / "tmpmorta"
    sobra.mkdir(parents=True)
    (sobra / "vendas.csv").write_text("x")
    assert rodar(PRINCIPAIS)["codigo"] == "ok"
    assert not sobra.exists()


@pytest.mark.parametrize(
    "script",
    [
        "window.open('/popup');",
        # com o `target` anulado o link abriria na própria aba: segura, para a tela ficar
        """const a = document.createElement('a'); a.href = '/popup'; a.target = '_blank';
           a.onclick = (e) => { if (a.target === '_self') e.preventDefault(); };
           document.body.append(a); a.click();""",
    ],
)
def test_nada_abre_aba_nova(rodar: Any, portal: PortalFalso, script: str) -> None:
    portal.script = script
    assert rodar(PRINCIPAIS)["codigo"] == "ok"
    assert not [p for p in portal.pedidos if p.startswith("POST")]


# Clicado durante a carga da abertura, o portal real troca o período na tela, não consulta e deixa
# os números do mês corrente (visto em 26/12/2026).
_ENGOLE = """let abrindo = true;
document.addEventListener('click', (e) => {
  if (!abrindo || e.target.id !== 'filtrar') return;
  e.stopImmediatePropagation();
  const [ini, fim] = [$('[name="date.from"]').value, $('[name="date.end"]').value];
  mes = ini.slice(0, 7);
  $('#filtros').textContent = `Filtros adicionados ${ini} ${fim}`;
}, true);
"""


def test_espera_a_carga_da_abertura_antes_de_filtrar(rodar: Any, portal: PortalFalso) -> None:
    portal.script = (
        _ENGOLE
        + """$('#filtros').textContent = 'Carregando...';
        setTimeout(() => { abrindo = false; $('#filtros').textContent = ''; }, 1500);"""
    )
    saida = rodar(PRINCIPAIS)
    assert (saida["codigo"], saida["publicaveis"]) == ("ok", 2)


def test_consulta_engolida_nao_vira_mes(rodar: Any, portal: PortalFalso, tmp_path: Path) -> None:
    portal.script = _ENGOLE
    assert rodar(PRINCIPAIS)["codigo"] == "consulta_nao_saiu"
    assert pacotes(tmp_path) == []


def test_consulta_lenta_nao_e_engolida(
    rodar: Any, portal: PortalFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(relatorios, "ESPERA_CONSULTA_MS", 500)
    portal.demora = 1
    assert rodar(PRINCIPAIS)["publicaveis"] == 2


def test_releitura_respondida_do_cache(rodar: Any, portal: PortalFalso) -> None:
    portal.script = """const vistas = {}, buscar = window.fetch;
    window.fetch = async (url, opcoes) =>
      (vistas[url] ??= await buscar(url, opcoes)).clone();"""
    assert rodar(PRINCIPAIS)["publicaveis"] == 2
    assert len(portal.consultas) == 2  # a releitura de cada mês não saiu


# link fora do documento: passa pelo init script, e quem segura é o evento `popup`
_ESCAPA = """const a = document.createElement('a');
a.href = '/nada'; a.target = '_blank'; a.click();"""


def test_popup_que_escapa_para_a_coleta(rodar: Any, portal: PortalFalso, tmp_path: Path) -> None:
    portal.script = _ESCAPA
    assert rodar(PRINCIPAIS)["codigo"] == "popup_bloqueado"
    assert pacotes(tmp_path) == []


def test_popup_no_login_para(rodar: Any, portal: PortalFalso) -> None:
    portal.logado = False
    portal.extra_login = f"<script>window.open('/popup'); {_ESCAPA}</script>"
    assert rodar(PRINCIPAIS, "--pode-entrar")["codigo"] == "popup_bloqueado"
    assert not [p for p in portal.pedidos if p == "POST /escrita-do-popup"]


def test_arquivo_preso_em_mes_antigo_mantem_os_principais(
    rodar: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = shutil.copyfile

    def copiar(origem: Any, destino: Any) -> Any:
        if Path(destino).name.startswith(f"{ANTIGO:%Y-%m}"):
            raise PermissionError
        return original(origem, destino)

    monkeypatch.setattr(shutil, "copyfile", copiar)
    saida = rodar(COM_ANTIGO)
    assert (saida["codigo"], saida["publicaveis"]) == ("ok", 2)
    assert saida["perdidos"] == {f"{ANTIGO:%Y-%m}": "download_falhou"}


@pytest.mark.parametrize(("vence_em", "codigo"), [(ANTIGO, "ok"), (ANTERIOR, "prazo_esgotado")])
def test_prazo_vencido(
    rodar: Any,
    portal: PortalFalso,
    comportamentos: list[str],
    monkeypatch: pytest.MonkeyPatch,
    vence_em: date,
    codigo: str,
) -> None:
    # o relógio salta quando o portal recebe a consulta do mês
    relogio = lambda: 1e9 if f"{vence_em:%Y-%m}" in portal.consultas else 0.0  # noqa: E731
    monkeypatch.setattr(coletor, "time", SimpleNamespace(monotonic=relogio))
    saida = rodar(COM_ANTIGO)
    assert saida["codigo"] == codigo
    assert comportamentos.count("allow") == (4 if codigo == "ok" else 0)
    if codigo == "ok":
        assert saida["perdidos"] == {f"{ANTIGO:%Y-%m}": "prazo_esgotado"}


class _Tela:
    """Só o relógio da espera: a cada passo, `passo` mexe nos arquivos."""

    def __init__(self, passo: Any = lambda n: None) -> None:
        self.passo, self.n = passo, 0

    def wait_for_timeout(self, _: float) -> None:
        self.n += 1
        self.passo(self.n)


@pytest.mark.parametrize("caso", ["crdownload", "dois", "crescendo"])
def test_download_que_nao_terminou_nao_serve(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caso: str
) -> None:
    monkeypatch.setattr(coletor, "DOWNLOAD_MS", 1000)
    pasta = tmp_path / "dl"
    pasta.mkdir()
    nomes = {"crdownload": ["v.csv.crdownload"], "dois": ["v.csv", "outro.csv"]}
    for nome in nomes.get(caso, []):
        (pasta / nome).write_text("meio")

    def crescer(n: int) -> None:
        if caso == "crescendo":
            (pasta / "v.csv").write_text("x" * n)

    with pytest.raises(ErroPortal, match="download_nao_terminou"):
        coletor._esperar_arquivo(_Tela(crescer), pasta, float("inf"))  # type: ignore[arg-type]


def test_espera_o_nome_final(tmp_path: Path) -> None:
    (tmp_path / "v.csv.crdownload").write_text("meio")

    def terminar(n: int) -> None:
        if n == 3:
            (tmp_path / "v.csv.crdownload").rename(tmp_path / "v.csv")

    achado = coletor._esperar_arquivo(_Tela(terminar), tmp_path, float("inf"))  # type: ignore[arg-type]
    assert achado == tmp_path / "v.csv"


@pytest.mark.parametrize(
    "envio",
    [
        "fetch('/envio', {method: 'PUT', body: 'x'}).catch(() => 0);",
        """const f = new FormData(); f.append('a', new Blob(['x']), 'a.txt');
           fetch('/envio', {method: 'POST', body: f}).catch(() => 0);""",
    ],
)
@pytest.mark.parametrize("logado", [True, False])
def test_upload_e_barrado(rodar: Any, portal: PortalFalso, envio: str, logado: bool) -> None:
    portal.logado = logado
    portal.script, portal.extra_login = envio, f"<script>{envio}</script>"
    assert rodar(PRINCIPAIS, "--pode-entrar")["codigo"] == "ok"
    assert not [p for p in portal.pedidos if p.endswith("/envio")]


def test_login_so_envia_para_a_youse_e_o_cognito(rodar: Any, portal: PortalFalso) -> None:
    portal.logado = False
    outro = portal.url.replace("127.0.0.1", "localhost")
    portal.extra_login = (
        f"<script>fetch('{outro}/telemetria', {{method: 'POST', mode: 'no-cors', body: 'x'}})"
        ".catch(() => 0);</script>"
    )
    assert rodar(PRINCIPAIS, "--pode-entrar")["codigo"] == "ok"
    assert "POST /telemetria" not in portal.pedidos
    assert coletor._destino_de_login(f"https://{coletor.COGNITO}/")
    assert coletor._destino_de_login("https://api.youse.com.br/x")
    assert not coletor._destino_de_login("https://cognito-idp.us-east-1.amazonaws.com/")
    assert not coletor._destino_de_login("https://youse.com.br.exemplo.test/")


def test_captcha_por_iframe(rodar: Any, portal: PortalFalso) -> None:
    portal.logado = False
    portal.extra_login = '<iframe title="challenge" srcdoc="x"></iframe>'
    assert rodar(PRINCIPAIS, "--pode-entrar")["codigo"] == "login_captcha"
    assert portal.envios == 0


def test_service_worker_impede_o_login(rodar: Any, portal: PortalFalso) -> None:
    portal.logado = False
    portal.extra_login = """<script>Object.defineProperty(
        navigator.serviceWorker, 'controller', {get: () => ({})});</script>"""
    assert rodar(PRINCIPAIS, "--pode-entrar")["codigo"] == "requisicao_inesperada"
    assert portal.envios == 0


def test_portal_fora_no_login(
    rodar: Any, portal: PortalFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    portal.status = 503
    assert rodar(PRINCIPAIS, "--pode-entrar")["codigo"] == "site_fora"
    monkeypatch.setattr(coletor, "PORTAL", "http://127.0.0.1:1")
    assert rodar(PRINCIPAIS, "--pode-entrar")["codigo"] == "site_fora"


def test_tela_lenta_no_login(
    rodar: Any, portal: PortalFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(coletor, "ABERTURA_MS", 500)
    portal.logado = False
    portal.extra_login = "<style>form { display: none }</style>"
    assert rodar(PRINCIPAIS, "--pode-entrar")["codigo"] == "tela_lenta"
    assert portal.envios == 0


def test_nao_conferem_ignora_regra_unica_mes_ja_veio_do_arquivo(
    rodar: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    so_arquivo = mes(ANTERIOR, confere=False)[0].model_copy(
        update={"regras_falhas": ["mes_ja_veio_do_arquivo"]}
    )
    mista = mes(CORRENTE, confere=False)[0].model_copy(
        update={
            "periodo_fim": ultimo_dia(),
            "fechado": False,
            "regras_falhas": ["renovacoes_x_csv", "mes_ja_veio_do_arquivo"],
        }
    )
    respostas = iter([so_arquivo, mista])
    monkeypatch.setattr(coletor, "_coletar_mes", lambda *_: next(respostas))
    monkeypatch.setattr(coletor, "ler_assessoria", lambda *_: "ASSESSORIA FICTICIA")
    monkeypatch.setattr(coletor, "gravar_pacote", lambda *_: None)
    saida = rodar(PRINCIPAIS)
    assert saida["codigo"] == "ok"
    assert saida["nao_conferem"] == {f"{CORRENTE:%Y-%m}": ["renovacoes_x_csv"]}


def _arquivos_dias(tmp_path: Path) -> list[Path]:
    pasta = tmp_path / "privada"
    return sorted(pasta.glob("dias-*.json")) if pasta.exists() else []


def test_dias_lidos_no_fim_da_sessao_ontem_primeiro_max_10(
    rodar: Any, portal: PortalFalso, tmp_path: Path
) -> None:
    portal.logado = False
    ontem = ultimo_dia()
    # 12 dias: deve ler apenas os 10 mais recentes, do mais novo para o mais antigo.
    pedir = [ontem - timedelta(days=i) for i in range(12)]
    portal.dias[ontem.isoformat()] = {
        "vendas_novas": Decimal("100.00"),
        "premio_emitido": Decimal("1000.00"),
        "premio_liquido": Decimal("900.00"),
        "apolices_ativas": 10,
        "vendas_realizadas": 1,
        "cotacoes_realizadas": 5,
        "renovacoes": 0,
        "cancelamento_valor": Decimal("0.00"),
        "cancelamentos_qtd": 0,
    }
    saida = rodar(PRINCIPAIS, "--pode-entrar", "--dias", ",".join(d.isoformat() for d in pedir))
    esperados = [d.isoformat() for d in pedir[:10]]
    assert saida["codigo"] == "ok"
    assert saida["dias"] == esperados
    assert saida["dias_perdidos"] == {}
    assert portal.consultas_dias == esperados
    assert portal.envios == 1  # nenhum login a mais para os dias
    zips = [p for p in pacotes(tmp_path) if p.suffix == ".zip"]
    assert len(zips) == 1
    (arq_dias,) = _arquivos_dias(tmp_path)
    assert stat.S_IMODE(arq_dias.stat().st_mode) == 0o600
    conteudo = json.loads(arq_dias.read_text())
    assert sorted(conteudo) == sorted(esperados)
    assert conteudo[ontem.isoformat()]["premio_emitido"] == "1000.00"
    assert conteudo[ontem.isoformat()]["vendas_realizadas"] == "1"


def test_so_dias_sem_meses(
    capsys: pytest.CaptureFixture[str], portal: PortalFalso, tmp_path: Path
) -> None:
    d1, d2 = ultimo_dia(), ultimo_dia() - timedelta(days=1)
    codigo = coletor.main(["--dias", f"{d1.isoformat()},{d2.isoformat()}"])
    saida = json.loads(capsys.readouterr().out)
    assert codigo == 0
    assert saida == {
        "codigo": "ok",
        "meses": [],
        "publicaveis": 0,
        "nao_conferem": {},
        "perdidos": {},
        "dias": [d1.isoformat(), d2.isoformat()],
        "dias_perdidos": {},
    }
    assert [p for p in pacotes(tmp_path) if p.suffix == ".zip"] == []
    assert len(_arquivos_dias(tmp_path)) == 1


def test_cards_instaveis_no_dia_recusado_sem_perder_meses(
    rodar: Any, portal: PortalFalso, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(relatorios, "ASSENTAR_MS", 50)
    ontem = ultimo_dia()
    d2 = ontem - timedelta(days=1)
    # Altera o valor entre a 1ª e a 2ª leitura sempre que filtra `ontem`.
    portal.script = f"""addEventListener('load', () => {{
      const el = $('#premio_emitido');
      let valor = el.textContent, leituras = 0;
      Object.defineProperty(el, 'textContent', {{
        configurable: true,
        get() {{
          if ($('[name="date.from"]').value === '{ontem.isoformat()}' && ++leituras > 10)
            return 'R$ 9.999,00';
          return valor;
        }},
        set(v) {{ valor = v; }},
      }});
      const orig = $('#filtrar').onclick;
      $('#filtrar').onclick = async () => {{ leituras = 0; await orig(); }};
    }});"""
    saida = rodar(PRINCIPAIS, "--dias", f"{ontem.isoformat()},{d2.isoformat()}")
    assert saida["codigo"] == "ok"
    assert saida["dias"] == [d2.isoformat()]
    assert saida["dias_perdidos"] == {ontem.isoformat(): "cards_instaveis"}
    assert len([p for p in pacotes(tmp_path) if p.suffix == ".zip"]) == 1


@pytest.mark.parametrize("falha", ["sem_card", "derruba_sessao", "prazo"])
def test_falha_ou_prazo_nos_dias_nao_perde_os_meses(
    rodar: Any,
    portal: PortalFalso,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    falha: str,
) -> None:
    ontem = ultimo_dia()
    d2 = ontem - timedelta(days=1)
    if falha == "prazo":
        relogio = lambda: 1e9 if d2.isoformat() in portal.consultas_dias else 0.0  # noqa: E731
        monkeypatch.setattr(coletor, "time", SimpleNamespace(monotonic=relogio))
    else:
        getattr(portal, falha).add(d2.isoformat())
    saida = rodar(PRINCIPAIS, "--pode-entrar", "--dias", f"{ontem.isoformat()},{d2.isoformat()}")
    assert saida["codigo"] == "ok"
    assert saida["dias"] == [ontem.isoformat()]
    assert d2.isoformat() in saida["dias_perdidos"]
    assert portal.envios == 0  # não tenta login ao cair durante os dias
    (arquivo,) = [p for p in pacotes(tmp_path) if p.suffix == ".zip"]
    assert len(ler_pacote(arquivo.read_bytes()).lote.meses) == 2


def test_dia_invalido_nem_abre_o_navegador(
    capsys: pytest.CaptureFixture[str], portal: PortalFalso
) -> None:
    futuro = (ultimo_dia() + timedelta(days=1)).isoformat()
    for valor in ("", "2026-13-01", "texto", futuro):
        codigo = coletor.main(["--dias", valor])
        assert codigo == 1
        assert json.loads(capsys.readouterr().out)["codigo"] == "dia_invalido"
    assert portal.pedidos == []


def test_ordem_dos_dias_pedidos_e_respeitada(
    rodar: Any, portal: PortalFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quem pede põe os divergentes no fim: eles não tomam a vez dos nunca lidos."""
    monkeypatch.setattr(coletor, "MAX_DIAS", 1)
    nunca_lido = ultimo_dia() - timedelta(days=5)
    saida = rodar(PRINCIPAIS, "--dias", f"{nunca_lido},{ultimo_dia()}")
    assert saida["dias"] == [nunca_lido.isoformat()]


def test_so_dias_fora_da_janela_nao_e_falha(
    capsys: pytest.CaptureFixture[str], portal: PortalFalso
) -> None:
    velho = (ultimo_dia() - timedelta(days=400)).isoformat()
    assert coletor.main(["--dias", velho]) == 0
    saida = json.loads(capsys.readouterr().out)
    assert (saida["codigo"], saida["dias_perdidos"]) == ("ok", {velho: "fora_da_janela"})


def test_erro_ao_gravar_os_dias_nao_perde_os_meses(
    rodar: Any, portal: PortalFalso, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sem_disco(*_: Any) -> None:
        raise OSError("ficticio")

    monkeypatch.setattr(coletor, "_gravar_dias_json", sem_disco)
    dia = ultimo_dia().isoformat()
    saida = rodar(PRINCIPAIS, "--dias", dia)
    assert (saida["codigo"], saida["dias"]) == ("ok", [])
    assert saida["dias_perdidos"] == {dia: "falha_arquivo"}
    assert len([p for p in pacotes(tmp_path) if p.suffix == ".zip"]) == 1


def test_popup_durante_o_dia_descarta_a_leitura_dele(
    rodar: Any, portal: PortalFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    d1, d2 = ultimo_dia(), ultimo_dia() - timedelta(days=1)
    portal.script = f"""addEventListener('load', () => {{
      const orig = $('#filtrar').onclick;
      $('#filtrar').onclick = async () => {{
        if ($('[name="date.from"]').value === '{d2}') {{ {_ESCAPA} }}
        await orig();
      }};
    }});"""
    saida = rodar(PRINCIPAIS, "--dias", f"{d1},{d2}")
    assert saida["dias"] == [d1.isoformat()]
    assert saida["dias_perdidos"] == {d2.isoformat(): "popup_bloqueado"}
