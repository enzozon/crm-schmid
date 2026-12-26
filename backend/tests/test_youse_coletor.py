"""Coletor da produção da Youse (spec 059, parte 2), contra o portal falso local.

Um Chromium próprio do teste faz o papel do Chrome dos robôs: o portal real e a porta 9224 nunca
são tocados. Dados fictícios.
"""

import json
import os
import stat
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import pytest
from bot_youse_renda import relatorios
from bot_youse_renda.pacote import ler_pacote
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


def test_roda_sem_nenhum_endereco_de_banco(
    chrome: str, portal: PortalFalso, tmp_path: Path
) -> None:
    ambiente = {k: v for k, v in os.environ.items() if not k.endswith("DATABASE_URL")}
    ambiente |= {"CRM_YOUSE_DL": str(tmp_path / "win"), "CRM_YOUSE_DL_WIN": str(tmp_path / "win")}
    codigo = f"""
import pathlib, runpy, sys
from app.cadastros import drive_legados, vistoria
drive_legados._CDP = {chrome!r}
vistoria._PORTAL = {portal.url!r}
pathlib.Path.home = classmethod(lambda _: pathlib.Path({str(tmp_path)!r}))
sys.argv = ["youse_coletor", "--meses", {PRINCIPAIS!r}]
runpy.run_module("app.producao.youse_coletor", run_name="__main__")
"""
    rodada = subprocess.run(
        [sys.executable, "-c", codigo], env=ambiente, capture_output=True, text=True, timeout=120
    )
    assert json.loads(rodada.stdout)["codigo"] == "ok", rodada.stderr
    (arquivo,) = (tmp_path / ".local/state/crm/youse-coleta").iterdir()
    ler_pacote(arquivo.read_bytes())
