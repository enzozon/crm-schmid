# ruff: noqa: F811, E402
"""Gravador da coleta da Youse (spec 059, parte 3): PostgreSQL com RLS e um coletor falso.

O coletor falso é um processo de verdade, sem navegador: o portal real e a porta 9224 nunca são
tocados. Só valores fictícios.
"""

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import date, datetime, timedelta
from fcntl import LOCK_EX, LOCK_NB, flock
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from bot_youse_renda.rodada import meses_da_rodada

from app import cli
from app.cadastros import listas
from app.producao import segunda_fonte_youse
from app.producao import youse_coleta as gravador
from app.producao.youse import importar_pacote
from app.robos import avisos
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401
from tests.test_youse_coletor import _em_outro_processo, chrome, portal  # noqa: F401
from tests.youse_ficticio import NOV, OUT, PortalFalso, mes, pacote

ESTADO = "producao_youse_coleta_estado"
SEGREDO = "conteudo-ficticio-do-portal 123"

# Cada chamada consome uma resposta: {"saida": ..., "zip": hex ou null, "dorme": s}
FALSO = """
import fcntl, json, os, pathlib, signal, sys, time
raiz = pathlib.Path({raiz!r})
n = len(list(raiz.glob("chamada-*.json")))
trava = open({trava!r}, "a")
try:
    fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
    livre = True
except BlockingIOError:
    livre = False
# com outro nome e depois renomeado: o teste não pode ler o arquivo pela metade
parcial = raiz / f"parcial-{{n}}"
parcial.write_text(
    json.dumps({{"args": sys.argv[1:], "env": dict(os.environ), "trava_livre": livre,
                "pid": os.getpid()}}))
parcial.rename(raiz / f"chamada-{{n}}.json")
r = json.loads((raiz / "respostas.json").read_text())[n]
def parar(*_):
    (raiz / "sigterm").touch()
    if r.get("teimoso"):
        return
    print(json.dumps({{"codigo": "interrompido"}}))
    sys.exit(1)
signal.signal(signal.SIGTERM, parar)
fim = time.monotonic() + r.get("dorme", 0)
while time.monotonic() < fim:
    time.sleep(0.05)
if r.get("zip"):
    pasta = raiz / "pacotes"
    pasta.mkdir(exist_ok=True)
    (pasta / f"youse-{{n}}.zip").write_bytes(bytes.fromhex(r["zip"]))
if r.get("dias_json"):
    pasta = raiz / "pacotes"
    pasta.mkdir(exist_ok=True)
    (pasta / f"dias-{{n}}.json").write_text(json.dumps(r["dias_json"]))
print(r["saida"] if isinstance(r["saida"], str) else json.dumps(r["saida"]))
print({segredo!r}, file=sys.stderr)
"""


class Coletor:
    def __init__(self, raiz: Path) -> None:
        self.raiz = raiz
        self.respostas: list[dict[str, Any]] = []

    def responde(self, *itens: dict[str, Any] | bytes | str, **extra: Any) -> None:
        """bytes: coleta boa com esse pacote; str: só o código; dict: a resposta crua."""
        for item in itens:
            if isinstance(item, bytes):
                item = {"saida": {"codigo": "ok"}, "zip": item.hex()}
            elif isinstance(item, str):
                item = {"saida": {"codigo": item}}
            self.respostas.append(item | extra)
        (self.raiz / "respostas.json").write_text(json.dumps(self.respostas))

    @property
    def chamadas(self) -> list[dict[str, Any]]:
        arquivos = sorted(self.raiz.glob("chamada-*.json"))
        return [json.loads(a.read_text()) for a in arquivos]


@pytest.fixture
def coletor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Coletor:
    trava = tmp_path / "chrome.trava"
    codigo = FALSO.format(raiz=str(tmp_path), trava=str(trava), segredo=SEGREDO)
    monkeypatch.setattr(gravador, "COMANDO", [sys.executable, "-c", codigo])
    monkeypatch.setattr(gravador, "PASTA", tmp_path / "pacotes")
    monkeypatch.setattr(gravador, "ESPERA_CHROME_S", 0)
    monkeypatch.setattr(listas, "_TRAVA_CHROME", trava)
    return Coletor(tmp_path)


@pytest.fixture(autouse=True)
def telegram(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Nenhum teste fala com o Telegram: o envio vira uma lista."""
    textos: list[str] = []

    def enviar(texto: str, cliente: Any = None) -> bool:
        textos.append(texto.removesuffix(f"\n{avisos.LINK}"))
        return True

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:token-ficticio")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(avisos, "enviar", enviar)
    return textos


@pytest.fixture
def rodar(
    coletor: Coletor, time_a: Time, capsys: pytest.CaptureFixture[str]
) -> Callable[..., tuple[int, dict[str, Any]]]:
    def rodar(*opcoes: str, tenant: Any = None) -> tuple[int, dict[str, Any]]:
        capsys.readouterr()
        codigo = cli.main(["youse-coleta", "--tenant", str(tenant or time_a.tenant), *opcoes])
        saida = capsys.readouterr()
        assert SEGREDO not in saida.out + saida.err
        return codigo, json.loads(saida.out) if saida.out else {}

    return rodar


def um(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.begin() as conn:
        return conn.execute(text(sql), params).first()


def estado(engine: Engine, tenant: Any) -> Any:
    return um(engine, f"SELECT * FROM {ESTADO} WHERE tenant_id = :t", t=tenant)


def coletas(engine: Engine) -> int:
    return int(um(engine, "SELECT count(*) FROM producao_youse_coletas")[0])


def situacoes(engine: Engine) -> list[tuple[str, str]]:
    with engine.begin() as conn:
        linhas = conn.execute(
            text(
                "SELECT competencia, situacao FROM producao_youse_mensal"
                " ORDER BY coletado_em, competencia"
            )
        )
        return [(f"{c:%Y-%m}", s) for c, s in linhas]


def outro_dia(engine: Engine) -> None:
    """A rodada anterior foi ontem, inclusive o login."""
    with engine.begin() as conn:
        conn.execute(
            text(
                f"UPDATE {ESTADO} SET ultima_tentativa_em = ultima_tentativa_em - interval '1 day',"
                " ultima_coleta_em = ultima_coleta_em - interval '1 day'"
            )
        )
        conn.execute(text("UPDATE controle_leitura_portal SET dia_login = dia_login - 1"))


# --- publicação ---


def test_pacote_conferido_publica(
    rodar: Any, coletor: Coletor, time_a: Time, owner_engine: Engine
) -> None:
    coletor.responde(pacote(mes(OUT), mes(NOV)))
    codigo, saida = rodar()
    assert (codigo, saida["resultado"]) == (0, "importada")
    assert situacoes(owner_engine) == [("2026-10", "ativo"), ("2026-11", "ativo")]
    e = estado(owner_engine, time_a.tenant)
    assert e.falha is None and e.tentativas_dia == 1
    assert e.ultima_coleta_em >= e.ultima_tentativa_em
    papel = um(
        owner_engine,
        "SELECT u.papel::text FROM producao_youse_coletas JOIN usuarios u ON u.id = importado_por",
    )
    assert papel[0] == "gestor"
    assert um(owner_engine, "SELECT count(*) FROM sessoes")[0] == 0  # a sessão da carga fechou


def test_repetido_sem_mudanca_nao_cria_coleta(
    rodar: Any, coletor: Coletor, time_a: Time, owner_engine: Engine
) -> None:
    coletor.responde(pacote(mes(NOV), idade=60), pacote(mes(NOV), idade=30))
    rodar()
    outro_dia(owner_engine)
    codigo, saida = rodar()
    assert (codigo, saida["resultado"]) == (0, "sem_novidade")
    assert coletas(owner_engine) == 1
    e = estado(owner_engine, time_a.tenant)
    assert e.falha is None and e.ultima_coleta_em >= e.ultima_tentativa_em  # conta como boa


def test_mes_que_nao_confere_vira_previa_e_nao_se_repete(
    rodar: Any, coletor: Coletor, owner_engine: Engine
) -> None:
    ruim = mes(NOV, 5000, confere=False)
    coletor.responde(
        pacote(mes(NOV), idade=60),
        pacote(ruim, idade=40),
        pacote(ruim, idade=30),  # a mesma prévia: sem novidade
        pacote(mes(NOV), idade=20),  # igual ao ativo, mas resolve a prévia
    )
    resultados = []
    for _ in range(4):
        codigo, saida = rodar()
        assert codigo == 0
        resultados.append(saida["resultado"])
        outro_dia(owner_engine)
    assert resultados == ["importada", "importada", "sem_novidade", "importada"]
    assert [s for _, s in situacoes(owner_engine)] == ["substituido", "previa", "ativo"]


@pytest.mark.parametrize("mudar", ["valor", "fechado", "assessoria", "csv"])
def test_qualquer_diferenca_e_novidade(
    rodar: Any, coletor: Coletor, owner_engine: Engine, time_a: Time, mudar: str
) -> None:
    linha, vendas = mes(NOV)
    parcial = linha.model_copy(update={"fechado": False})
    vendas_alteradas = vendas.replace(b"9000000000001", b"9000000000002")
    so_csv = parcial.model_copy(update={"csv_vendas_sha256": sha256(vendas_alteradas).hexdigest()})
    segundo = {
        "csv": pacote((so_csv, vendas_alteradas), idade=30),
        "valor": pacote(mes(NOV, 1100), idade=30),
        "fechado": pacote((linha, vendas), idade=30),
        "assessoria": pacote((parcial, vendas), idade=30, assessoria="OUTRA FICTICIA"),
    }[mudar]
    coletor.responde(pacote((parcial, vendas), idade=60), segundo)
    rodar()
    outro_dia(owner_engine)
    codigo, _ = rodar()
    if mudar == "assessoria":
        assert (codigo, coletas(owner_engine)) == (1, 1)
        assert estado(owner_engine, time_a.tenant).falha == "outra_assessoria"
    else:
        assert (codigo, coletas(owner_engine)) == (0, 2)


# --- falhas ---


@pytest.mark.parametrize(
    ("resposta", "esperado"),
    [
        ({"saida": {"codigo": "card_ausente:renovacoes"}}, "card_ausente:renovacoes"),
        ({"saida": {"codigo": SEGREDO}}, "coletor_sem_codigo"),
        ({"saida": {"codigo": 7}}, "coletor_sem_codigo"),
        ({"saida": SEGREDO}, "coletor_sem_resposta"),
        ({"saida": ""}, "coletor_sem_resposta"),
        ({"saida": "[]"}, "coletor_sem_resposta"),
        ({"saida": {"codigo": "ok"}}, "pacote_ausente"),
        ({"saida": {"codigo": "ok"}, "zip": b"nada".hex()}, "pacote_recusado"),
    ],
)
def test_falha_registra_so_o_codigo_e_nenhum_numero(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    resposta: dict[str, Any],
    esperado: str,
) -> None:
    coletor.responde(resposta)
    assert rodar() == (1, {"resultado": "falha", "motivo": esperado})
    assert coletas(owner_engine) == 0
    e = estado(owner_engine, time_a.tenant)
    assert (e.falha, e.tentativas_dia, e.ultima_coleta_em) == (esperado, 1, None)


def test_importacao_que_falhou_e_refeita(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coletor.responde(pacote(mes(NOV), idade=60), pacote(mes(NOV), idade=30))
    original = importar_pacote

    def quebra(db: Any, *args: Any) -> Any:
        original(db, *args)
        db.execute(text("SELECT 1/0"))

    monkeypatch.setattr(gravador, "importar_pacote", quebra)
    assert rodar() == (1, {"resultado": "falha", "motivo": "falha_banco"})
    assert coletas(owner_engine) == 0
    assert estado(owner_engine, time_a.tenant).falha == "falha_banco"

    monkeypatch.setattr(gravador, "importar_pacote", original)
    assert rodar()[1]["resultado"] == "importada"
    assert coletas(owner_engine) == 1
    e = estado(owner_engine, time_a.tenant)
    assert (e.falha, e.tentativas_dia) == (None, 2)


def test_sem_gestor_ativo_nao_importa(
    rodar: Any, coletor: Coletor, time_a: Time, owner_engine: Engine
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE usuarios SET ativo = false WHERE papel = 'gestor'"))
    coletor.responde(pacote(mes(NOV)))
    assert rodar()[0] == 1
    assert estado(owner_engine, time_a.tenant).falha == "sem_gestor"


def test_prazo_vencido_manda_sigterm(
    rodar: Any, coletor: Coletor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gravador, "PRAZO_COLETOR_S", 1)
    coletor.responde(pacote(mes(NOV)), dorme=30)
    assert rodar()[1]["motivo"] == "prazo_esgotado"
    assert (tmp_path / "sigterm").exists()


def test_coletor_que_ignora_sigterm_e_morto(
    rodar: Any, coletor: Coletor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gravador, "PRAZO_COLETOR_S", 1)
    monkeypatch.setattr(gravador, "ENCERRAR_S", 1)
    coletor.responde(pacote(mes(NOV)), dorme=30, teimoso=True)
    sinais = (signal.SIGTERM, signal.SIGINT)
    antes = [signal.getsignal(s) for s in sinais]
    inicio = time.monotonic()
    assert rodar()[1]["motivo"] == "prazo_esgotado"
    assert time.monotonic() - inicio < 20
    assert [signal.getsignal(s) for s in sinais] == antes


def test_sigterm_no_gravador_encerra_o_coletor(
    coletor: Coletor, time_a: Time, owner_engine: Engine, tmp_path: Path
) -> None:
    coletor.responde(pacote(mes(NOV)), dorme=30)
    codigo = f"""
import sys
from hashlib import sha256
from pathlib import Path
from app import cli
from app.cadastros import listas
from app.producao import youse_coleta as g
g.COMANDO = {gravador.COMANDO!r}
g.PASTA = Path({str(tmp_path / "pacotes")!r})
listas._TRAVA_CHROME = Path({str(tmp_path / "chrome.trava")!r})
sys.exit(cli.main(["youse-coleta", "--tenant", {str(time_a.tenant)!r}]))
"""
    processo = subprocess.Popen([sys.executable, "-c", codigo], stdout=subprocess.DEVNULL)
    try:
        for _ in range(300):
            if coletor.chamadas:
                break
            time.sleep(0.1)
        time.sleep(0.5)
        processo.send_signal(signal.SIGTERM)
        assert processo.wait(20) == 1
    finally:
        processo.kill()
    assert (tmp_path / "sigterm").exists()
    assert estado(owner_engine, time_a.tenant).falha == "interrompida"
    assert coletas(owner_engine) == 0


@pytest.mark.parametrize("segundo", [signal.SIGTERM, signal.SIGINT])
def test_segundo_sinal_nao_solta_a_trava_com_o_coletor_vivo(
    coletor: Coletor, time_a: Time, tmp_path: Path, segundo: signal.Signals
) -> None:
    coletor.responde(pacote(mes(NOV)), dorme=30, teimoso=True)
    codigo = f"""
import sys
from hashlib import sha256
from pathlib import Path
from app import cli
from app.cadastros import listas
from app.producao import youse_coleta as g
g.COMANDO = {gravador.COMANDO!r}
g.PASTA = Path({str(tmp_path / "pacotes")!r})
g.ENCERRAR_S = 3
listas._TRAVA_CHROME = Path({str(tmp_path / "chrome.trava")!r})
sys.exit(cli.main(["youse-coleta", "--tenant", {str(time_a.tenant)!r}]))
"""
    processo = subprocess.Popen(
        [sys.executable, "-c", codigo], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    pid = None
    try:
        for _ in range(300):
            if coletor.chamadas:
                break
            time.sleep(0.1)
        pid = coletor.chamadas[0]["pid"]
        time.sleep(0.5)
        processo.send_signal(signal.SIGTERM)
        for _ in range(100):
            if (tmp_path / "sigterm").exists():
                break
            time.sleep(0.05)
        processo.send_signal(segundo)
        assert processo.wait(20) == 1
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    finally:
        processo.kill()
        if pid:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


@pytest.mark.parametrize("onde", ["trava", "gravacao"])
def test_erro_de_arquivo_vira_codigo_sem_caminho(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    onde: str,
) -> None:
    coletor.responde(pacote(mes(NOV)))
    if onde == "trava":
        monkeypatch.setattr(listas, "_TRAVA_CHROME", tmp_path)  # uma pasta: não abre
    else:

        def sem_disco(*_: Any) -> None:
            raise OSError(28, "sem espaço", "/caminho/ficticio")

        monkeypatch.setattr(gravador, "importar_pacote", sem_disco)
    assert rodar() == (1, {"resultado": "falha", "motivo": "falha_arquivo"})
    assert estado(owner_engine, time_a.tenant).falha == "falha_arquivo"
    assert coletas(owner_engine) == 0


# --- tentativas, trava e login ---


def test_terceira_tentativa_do_dia_e_pulada(
    rodar: Any, coletor: Coletor, time_a: Time, owner_engine: Engine
) -> None:
    coletor.responde("site_fora", "tela_lenta", pacote(mes(NOV)))
    assert [rodar()[0], rodar()[0]] == [1, 1]
    assert rodar() == (0, {"resultado": "pulada", "motivo": "tentativas_esgotadas"})
    assert len(coletor.chamadas) == 2
    assert estado(owner_engine, time_a.tenant).falha == "tela_lenta"
    outro_dia(owner_engine)
    assert rodar()[1]["resultado"] == "importada"  # o dia seguinte recomeça a contagem
    assert estado(owner_engine, time_a.tenant).tentativas_dia == 1


def _dias_nov_completos() -> dict[str, dict[str, str]]:
    zero = {
        "vendas_novas": "0.00",
        "premio_emitido": "0.00",
        "premio_liquido": "0.00",
        "vendas_realizadas": "0",
        "renovacoes": "0",
        "cancelamento_valor": "0.00",
        "cancelamentos_qtd": "0",
    }
    dias = {NOV.replace(day=d).isoformat(): dict(zero) for d in range(1, 31)}
    dias["2026-11-01"] |= {
        "vendas_novas": "100.00",
        "premio_emitido": "1000.00",
        "premio_liquido": "900.00",
        "vendas_realizadas": "1",
    }
    return dias


def test_concluida_pula_a_segunda(rodar: Any, coletor: Coletor) -> None:
    dias = _dias_nov_completos()
    coletor.responde(
        {
            "saida": {"codigo": "ok", "dias": sorted(dias)},
            "zip": pacote(mes(NOV)).hex(),
            "dias_json": dias,
        }
    )
    rodar()
    assert rodar() == (0, {"resultado": "pulada", "motivo": "ja_coletada_hoje"})
    assert len(coletor.chamadas) == 1


def test_chrome_ocupado_registra_sem_gastar_tentativa(
    rodar: Any, coletor: Coletor, time_a: Time, owner_engine: Engine, tmp_path: Path
) -> None:
    with (tmp_path / "chrome.trava").open("a") as trava:
        flock(trava, LOCK_EX | LOCK_NB)
        assert rodar() == (1, {"resultado": "falha", "motivo": "chrome_ocupado"})
    assert coletor.chamadas == []
    e = estado(owner_engine, time_a.tenant)
    assert (e.falha, e.tentativas_dia, e.ultima_tentativa_em) == ("chrome_ocupado", 0, None)


def test_trava_vale_durante_a_coleta_e_o_login(rodar: Any, coletor: Coletor) -> None:
    coletor.responde("login_necessario", pacote(mes(NOV)))
    assert rodar()[0] == 0
    assert [c["trava_livre"] for c in coletor.chamadas] == [False, False]


def test_duas_passadas_de_login(rodar: Any, coletor: Coletor, owner_engine: Engine) -> None:
    coletor.responde("login_necessario", pacote(mes(NOV)))
    assert rodar()[1]["resultado"] == "importada"
    assert ["--pode-entrar" in c["args"] for c in coletor.chamadas] == [False, True]
    assert um(owner_engine, "SELECT seguradora FROM controle_leitura_portal")[0] == "youse"


def test_um_login_por_dia(rodar: Any, coletor: Coletor, time_a: Time, owner_engine: Engine) -> None:
    coletor.responde("login_necessario", "login_captcha", "login_necessario")
    assert rodar()[1]["motivo"] == "login_captcha"
    assert rodar()[1]["motivo"] == "login_bloqueado"
    assert len(coletor.chamadas) == 3  # a segunda rodada não ganhou outra passada
    assert estado(owner_engine, time_a.tenant).falha == "login_bloqueado"


def test_coletor_roda_sem_banco_nem_segredo(
    rodar: Any, coletor: Coletor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TELEGRAM_TOKEN", "ficticio")
    monkeypatch.setenv("PGPASSWORD", "ficticio")
    monkeypatch.setenv("CRM_YOUSE_DL", "/tmp/ficticia")
    coletor.responde(pacote(mes(NOV)))
    rodar()
    (chamada,) = coletor.chamadas
    ambiente = chamada["env"]
    assert set(ambiente) <= {*gravador.AMBIENTE, "APP_ENV", "LC_CTYPE", "PWD", "SHLVL", "_"}
    assert ambiente["CRM_YOUSE_DL"] == "/tmp/ficticia"
    assert not any("postgresql://" in v or "ficticio" in v.split("/") for v in ambiente.values())


# --- meses ---


@pytest.mark.parametrize(
    ("ref", "esperados"),
    [
        (date(2026, 12, 25), ["2026-11", "2026-12", "2026-07", "2026-08", "2026-09", "2026-10"]),
        # coleta de 01/01 ainda vê julho inteiro; a de 02/01, não
        (date(2026, 12, 31), ["2026-11", "2026-12", "2026-07", "2026-08", "2026-09", "2026-10"]),
        (date(2027, 1, 1), ["2026-12", "2027-01", "2026-08", "2026-09", "2026-10", "2026-11"]),
    ],
)
def test_meses_pedidos(ref: date, esperados: list[str]) -> None:
    assert gravador.meses_a_pedir(ref, set()) == esperados
    assert gravador.meses_a_pedir(ref, {date(2026, 9, 1), date(2026, 12, 1)}) == [
        m for m in esperados if m != "2026-09"
    ]


def test_mes_antigo_fechado_e_ativo_nao_e_pedido(
    rodar: Any, coletor: Coletor, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = date(2026, 12, 20)
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: ref)
    linha, vendas = mes(date(2026, 8, 1))
    coletor.responde(
        pacote(
            mes(date(2026, 7, 1)),
            (linha.model_copy(update={"fechado": False}), vendas),  # parcial: pede de novo
            mes(date(2026, 9, 1), confere=False),  # prévia: pede de novo
            mes(OUT),
        ),
        "site_fora",
    )
    rodar()
    outro_dia(owner_engine)
    rodar()
    pedidos = [c["args"][c["args"].index("--meses") + 1] for c in coletor.chamadas]
    assert pedidos == [
        "2026-11,2026-12,2026-07,2026-08,2026-09,2026-10",
        "2026-11,2026-12,2026-08,2026-09",
    ]


def test_mes_antigo_perdido_aparece_na_saida(
    rodar: Any, coletor: Coletor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 12, 20))
    coletor.responde(
        {
            "saida": {
                "codigo": "ok",
                "perdidos": {"2026-07": "fora_da_janela", "2026-08": SEGREDO, SEGREDO: "x"},
            },
            "zip": pacote(mes(NOV)).hex(),
        }
    )
    codigo, saida = rodar()
    assert (codigo, saida["resultado"]) == (1, "importada")
    assert saida["perdidos"] == {"2026-07": "fora_da_janela", "2026-08": "coletor_sem_codigo"}


def _sem_julho(idade: int) -> dict[str, Any]:
    return {
        "saida": {"codigo": "ok", "perdidos": {"2026-07": "tela_lenta"}},
        "zip": pacote(mes(NOV), idade=idade).hex(),
    }


def test_segunda_rodada_traz_o_mes_antigo_perdido(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 12, 20))
    coletor.responde(_sem_julho(60), pacote(mes(date(2026, 7, 1)), mes(NOV), idade=30))
    assert rodar()[0] == 1
    assert situacoes(owner_engine) == [("2026-11", "ativo")]  # os principais saem já
    e = estado(owner_engine, time_a.tenant)
    assert e.falha == "mes_antigo_perdido" and e.ultima_coleta_em is not None
    codigo, saida = rodar()
    assert (codigo, saida["resultado"], saida["perdidos"]) == (0, "importada", {})
    e = estado(owner_engine, time_a.tenant)
    assert (e.falha, e.tentativas_dia) == (None, 2)
    assert rodar() == (0, {"resultado": "pulada", "motivo": "ja_coletada_hoje"})


@pytest.mark.parametrize("segunda", ["sem_julho", "site_fora", "chrome_ocupado", "interrompida"])
def test_mes_antigo_segue_perdido(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    segunda: str,
) -> None:
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 12, 20))
    coletor.responde(_sem_julho(60), _sem_julho(30) if segunda == "sem_julho" else "site_fora")
    rodar()
    if segunda == "chrome_ocupado":
        with (tmp_path / "chrome.trava").open("a") as trava:
            flock(trava, LOCK_EX | LOCK_NB)
            assert rodar()[0] == 1
    elif segunda == "interrompida":  # queda no meio: só a tentativa fica registrada
        assert gravador._iniciar(owner_engine, time_a.tenant) is None
    else:
        codigo, saida = rodar()
        assert codigo == 1
        if segunda == "sem_julho":
            assert (saida["resultado"], list(saida["perdidos"])) == ("sem_novidade", ["2026-07"])
    assert coletas(owner_engine) == 1
    assert estado(owner_engine, time_a.tenant).falha == "mes_antigo_perdido"
    if segunda != "chrome_ocupado":  # as duas do dia foram gastas: continua sem sair 0
        assert rodar() == (1, {"resultado": "pulada", "motivo": "mes_antigo_perdido"})
        assert len(coletor.chamadas) == (1 if segunda == "interrompida" else 2)


# --- ensaio ---


def test_dry_run_mostra_e_nao_grava(
    rodar: Any, coletor: Coletor, time_a: Time, owner_engine: Engine
) -> None:
    linha, vendas = mes(NOV)
    parcial = linha.model_copy(update={"periodo_fim": NOV + timedelta(days=9), "fechado": False})
    coletor.responde("login_necessario", pacote(mes(OUT, confere=False), (parcial, vendas)))
    codigo, saida = rodar("--dry-run")
    assert (codigo, saida) == (
        0,
        {
            "resultado": "ensaio",
            "meses": [
                {
                    "mes": "2026-10",
                    "fechado": True,
                    "confere": False,
                    "motivos": ["renovacoes_x_csv"],
                },
                {"mes": "2026-11", "fechado": False, "confere": True, "motivos": []},
            ],
            "perdidos": {},
        },
    )
    assert coletas(owner_engine) == 0
    assert estado(owner_engine, time_a.tenant) is None
    # o login foi de verdade: o do dia está gasto
    assert um(owner_engine, "SELECT count(*) FROM controle_leitura_portal")[0] == 1


def test_dry_run_com_falha_nao_mexe_no_estado(
    rodar: Any, coletor: Coletor, time_a: Time, owner_engine: Engine
) -> None:
    coletor.responde("site_fora")
    assert rodar("--dry-run") == (1, {"resultado": "falha", "motivo": "site_fora"})
    assert estado(owner_engine, time_a.tenant) is None


# --- avisos ---

LOGIN = "Robô Youse: Entre no portal da Youse no Chrome dos robôs."
MUDOU = "Robô Youse: o portal mudou e a coleta não leu a tela."
FALHOU = "Robô Youse: a coleta de produção falhou."
VOLTOU = "Robô Youse: a coleta voltou a funcionar."


@pytest.mark.parametrize(
    ("codigo", "titulo"),
    [
        ("login_captcha", LOGIN),
        ("login_codigo", LOGIN),
        ("login_senha", LOGIN),
        ("login_recusado", LOGIN),
        ("captcha_no_portal", LOGIN),
        ("navegador_sem_login", LOGIN),
        ("card_ausente:renovacoes", MUDOU),
        ("csv:cabecalho", MUDOU),
        ("janela_ausente", MUDOU),
        ("tela_inesperada", MUDOU),
        ("assessoria_ausente", MUDOU),
        ("site_fora", FALHOU),
    ],
)
def test_falha_avisa_uma_vez_por_dia(
    rodar: Any,
    coletor: Coletor,
    owner_engine: Engine,
    telegram: list[str],
    codigo: str,
    titulo: str,
) -> None:
    coletor.responde(codigo, codigo, codigo)
    rodar()
    with owner_engine.begin() as conn:  # o aviso da primeira hora do dia ainda vale o dia todo
        conn.execute(
            text(
                "UPDATE robo_avisos SET enviado_em = date_trunc('day', now(), 'America/Sao_Paulo')"
            )
        )
    rodar()
    assert telegram == [f"{titulo}\n{codigo}"]
    outro_dia(owner_engine)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE robo_avisos SET enviado_em = enviado_em - interval '1 day'"))
    rodar()
    assert len(telegram) == 2


def test_voltou_sai_uma_vez_por_queda(
    rodar: Any, coletor: Coletor, owner_engine: Engine, telegram: list[str]
) -> None:
    coletor.responde(pacote(mes(NOV), idade=60))
    rodar()
    assert telegram == []  # sem queda, nada a comemorar
    outro_dia(owner_engine)
    coletor.responde("site_fora", pacote(mes(NOV), idade=50), pacote(mes(NOV), idade=40))
    rodar()
    rodar()
    with owner_engine.begin() as conn:  # no outro dia, a queda já encerrada não repete
        conn.execute(text("UPDATE robo_avisos SET enviado_em = enviado_em - interval '1 day'"))
    outro_dia(owner_engine)
    rodar()
    assert telegram == [f"{FALHOU}\nsite_fora", VOLTOU]


def test_previa_avisa_uma_vez_por_mes_e_motivo(
    rodar: Any, coletor: Coletor, owner_engine: Engine, telegram: list[str]
) -> None:
    ruim = mes(NOV, 5000, confere=False)
    coletor.responde(pacote(ruim, idade=60), pacote(ruim, idade=30))
    rodar()
    outro_dia(owner_engine)
    rodar()
    assert telegram == [
        "Robô Youse: um mês não conferiu e ficou em prévia.\n2026-11: renovacoes_x_csv"
    ]


def test_mes_fechado_que_mudou_avisa_uma_vez_por_mudanca(
    rodar: Any, coletor: Coletor, owner_engine: Engine, telegram: list[str]
) -> None:
    coletor.responde(
        pacote(mes(NOV, 1000), idade=60),
        pacote(mes(NOV, 1100), idade=50),
        pacote(mes(NOV, 1100), idade=40),
        pacote(mes(NOV, 1000), idade=30),
    )
    for _ in range(4):
        rodar()
        outro_dia(owner_engine)
    mudou = "Robô Youse: um mês fechado mudou no portal.\n2026-11"
    assert telegram == [mudou, mudou]


def test_mes_mudou_com_envio_que_falhou_avisa_na_rodada_seguinte(
    rodar: Any,
    coletor: Coletor,
    owner_engine: Engine,
    telegram: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coletor.responde(
        pacote(mes(NOV, 1000), idade=60),
        pacote(mes(NOV, 1100), idade=50),
        # outro mês mudou: novembro ganha outra versão, igual à anterior
        pacote(mes(OUT, 500), mes(NOV, 1100), idade=40),
        pacote(mes(OUT, 600), mes(NOV, 1100), idade=30),
    )
    rodar()
    outro_dia(owner_engine)
    with monkeypatch.context() as m:
        m.setattr(avisos, "enviar", lambda *_: False)
        rodar()
    for _ in range(2):
        outro_dia(owner_engine)
        rodar()
    mudou = "Robô Youse: um mês fechado mudou no portal.\n"
    assert telegram == [f"{mudou}2026-11", f"{mudou}2026-10"]
    assert situacoes(owner_engine).count(("2026-11", "substituido")) == 3


@pytest.mark.parametrize("resposta", [pacote(mes(NOV)), "site_fora"])
def test_dry_run_nao_avisa(
    rodar: Any, coletor: Coletor, telegram: list[str], resposta: Any
) -> None:
    coletor.responde(resposta)
    rodar("--dry-run")
    assert telegram == []


@pytest.mark.parametrize(
    ("resposta", "esperado"),
    [("site_fora", "falha"), (pacote(mes(NOV, confere=False)), "importada")],
)
def test_falha_ao_avisar_nao_muda_o_resultado(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    resposta: Any,
    esperado: str,
) -> None:
    def quebra(*_: Any, **__: Any) -> bool:
        raise RuntimeError(SEGREDO)

    monkeypatch.setattr(avisos, "avisar", quebra)
    coletor.responde(resposta)
    codigo, saida = rodar()
    assert (codigo, saida["resultado"]) == (int(esperado == "falha"), esperado)
    falha = "site_fora" if esperado == "falha" else None
    assert estado(owner_engine, time_a.tenant).falha == falha


PERDIDO_HOJE = "Robô Youse: um mês antigo não veio na coleta."
FORA = "Robô Youse: um mês saiu da janela do portal sem versão fechada e não dá mais para baixar."


def _janela_hoje() -> tuple[date, date, date]:
    """(ontem, mês mais antigo da janela de ontem, um dia em que só ele já saiu). Pelo relógio
    real: a hora da coleta guardada não pode ser alterada."""
    ontem = datetime.now(gravador.FUSO).date() - timedelta(days=1)
    antigo = gravador._inicio_janela(ontem)
    n = antigo.year * 12 + antigo.month - 1 + 6
    return ontem, antigo, date(n // 12, n % 12 + 1, 1)


def test_mes_antigo_perdido_avisa_em_cada_rodada_um_por_dia(
    rodar: Any,
    coletor: Coletor,
    owner_engine: Engine,
    telegram: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 12, 20))
    coletor.responde(_sem_julho(60), _sem_julho(50), _sem_julho(40))
    rodar()
    rodar()
    aviso = f"{PERDIDO_HOJE}\n2026-07: tela_lenta"
    assert telegram == [aviso]
    outro_dia(owner_engine)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE robo_avisos SET enviado_em = enviado_em - interval '1 day'"))
    rodar()
    assert telegram == [aviso, aviso]


def test_mes_perdido_avisa_mesmo_se_a_gravacao_falhar(
    rodar: Any,
    coletor: Coletor,
    owner_engine: Engine,
    telegram: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 12, 20))
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE usuarios SET ativo = false WHERE papel = 'gestor'"))
    coletor.responde(_sem_julho(60))
    assert rodar()[1]["motivo"] == "sem_gestor"
    assert telegram == [f"{PERDIDO_HOJE}\n2026-07: tela_lenta", f"{FALHOU}\nsem_gestor"]


@pytest.mark.parametrize("primeira", ["pacote", "site_fora"])
@pytest.mark.parametrize("depois", ["pacote", "site_fora"])
def test_mes_que_saiu_da_janela_sem_fechar_avisa_uma_vez(
    rodar: Any,
    coletor: Coletor,
    owner_engine: Engine,
    telegram: list[str],
    monkeypatch: pytest.MonkeyPatch,
    primeira: str,
    depois: str,
) -> None:
    ontem, antigo, saiu = _janela_hoje()
    respostas: dict[str, Any] = {"pacote": pacote(mes(NOV), idade=30), "site_fora": "site_fora"}
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: ontem)
    coletor.responde(respostas[primeira], respostas[depois], respostas[depois])
    rodar()
    fora = f"{FORA}\n{antigo:%Y-%m}"
    assert fora not in telegram  # ainda cabe na janela
    outro_dia(owner_engine)
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: saiu)
    rodar()
    with owner_engine.begin() as conn:  # no outro dia não repete
        conn.execute(text("UPDATE robo_avisos SET enviado_em = enviado_em - interval '1 day'"))
    rodar()
    assert [t for t in telegram if t.startswith(FORA)] == [fora]


def test_mes_fechado_que_saiu_da_janela_nao_e_perda(
    rodar: Any,
    coletor: Coletor,
    owner_engine: Engine,
    telegram: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ontem, antigo, saiu = _janela_hoje()
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: ontem)
    coletor.responde(pacote(mes(antigo), mes(NOV), idade=60), "site_fora")
    rodar()
    outro_dia(owner_engine)
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: saiu)
    rodar()
    assert telegram == [f"{FALHOU}\nsite_fora"]


def test_dry_run_nao_avisa_mes_fora(
    rodar: Any,
    coletor: Coletor,
    telegram: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ontem, _, saiu = _janela_hoje()
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: ontem)
    coletor.responde(pacote(mes(NOV), idade=60), _sem_julho(30))
    rodar()
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: saiu)
    rodar("--dry-run")
    assert telegram == []


# --- permissões e migração ---


@pytest.mark.parametrize(
    ("dono", "quem", "papel", "visiveis"),
    [
        ("a", "gestor", None, 1),
        ("a", "davi", None, 0),
        ("a", "davi", "administrativo", 0),
        ("b", "gestor", None, 0),
    ],
)
def test_so_o_gestor_do_tenant_le_o_estado(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    time_b: Time,
    owner_engine: Engine,
    app_engine: Engine,
    dono: str,
    quem: str,
    papel: str | None,
    visiveis: int,
) -> None:
    coletor.responde("site_fora")
    rodar()
    pessoa = time_a if dono == "a" else time_b
    if papel:
        with owner_engine.begin() as conn:
            conn.execute(
                text("UPDATE usuarios SET papel = CAST(:p AS papel_usuario) WHERE id = :u"),
                {"p": papel, "u": pessoa.ids[quem]},
            )
    token = criar_sessao(owner_engine, pessoa.tenant, pessoa.ids[quem])
    with app_engine.begin() as conn:
        contexto(conn, pessoa.tenant, token)
        assert conn.execute(text(f"SELECT count(*) FROM {ESTADO}")).scalar_one() == visiveis


@pytest.mark.parametrize(
    "comando",
    [
        f"INSERT INTO {ESTADO} (tenant_id) VALUES (app_current_tenant())",
        f"UPDATE {ESTADO} SET falha = NULL",
        f"DELETE FROM {ESTADO}",
    ],
)
def test_app_nao_escreve_o_estado(
    time_a: Time, owner_engine: Engine, app_engine: Engine, comando: str
) -> None:
    token = criar_sessao(owner_engine, time_a.tenant, time_a.ids["gestor"])
    with pytest.raises(DBAPIError, match="permission denied"), app_engine.begin() as conn:
        contexto(conn, time_a.tenant, token)
        conn.execute(text(comando))


def test_auth_e_publico_nao_leem_o_estado(owner_engine: Engine) -> None:
    """Pelo catálogo: vale mesmo onde esses papéis não existem."""
    with owner_engine.begin() as conn:
        concedidos = conn.execute(
            text(
                "SELECT coalesce(r.rolname, 'PUBLIC'), a.privilege_type FROM pg_class c"
                " CROSS JOIN LATERAL aclexplode(c.relacl) a"
                " LEFT JOIN pg_roles r ON r.oid = a.grantee"
                " WHERE c.oid = CAST(:t AS regclass) AND a.grantee <> c.relowner"
            ),
            {"t": ESTADO},
        ).all()
        por_coluna = conn.execute(
            text(
                "SELECT count(*) FROM pg_attribute"
                " WHERE attrelid = CAST(:t AS regclass) AND attacl IS NOT NULL"
            ),
            {"t": ESTADO},
        ).scalar_one()
        herdado = conn.execute(
            text(
                "SELECT rolname FROM pg_roles WHERE rolname IN ('crm_auth', 'crm_publico')"
                " AND has_table_privilege(oid, :t, 'SELECT')"
            ),
            {"t": ESTADO},
        ).all()
    assert [tuple(c) for c in concedidos] == [("crm_app", "SELECT")]
    assert (por_coluna, herdado) == (0, [])


def test_banco_recusa_falha_que_nao_e_codigo(time_a: Time, owner_engine: Engine) -> None:
    with pytest.raises(DBAPIError, match="falha_check"), owner_engine.begin() as conn:
        conn.execute(
            text(f"INSERT INTO {ESTADO} (tenant_id, falha) VALUES (:t, :f)"),
            {"t": time_a.tenant, "f": SEGREDO},
        )


def test_coleta_de_um_tenant_nao_conta_para_o_outro(
    rodar: Any, coletor: Coletor, time_a: Time, time_b: Time, owner_engine: Engine
) -> None:
    coletor.responde(pacote(mes(NOV), idade=60), pacote(mes(NOV), idade=30))
    rodar()
    assert rodar(tenant=time_b.tenant)[1]["resultado"] == "importada"
    donos = um(owner_engine, "SELECT count(DISTINCT tenant_id) FROM producao_youse_coletas")
    assert donos[0] == 2


def test_tenant_inexistente_sai_sem_coletar(rodar: Any, coletor: Coletor) -> None:
    assert rodar(tenant="00000000-0000-0000-0000-000000000000")[0] == 2
    assert coletor.chamadas == []


@pytest.mark.navegador
def test_com_o_coletor_de_verdade(
    rodar: Any,
    chrome: str,
    portal: PortalFalso,
    owner_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Portal falso local, sem endereço de banco no processo do coletor."""
    monkeypatch.setenv("CRM_YOUSE_DL", str(tmp_path / "win"))
    monkeypatch.setenv("CRM_YOUSE_DL_WIN", str(tmp_path / "win"))
    monkeypatch.setattr(gravador, "MESES_NO_PORTAL", 2)
    monkeypatch.setattr(gravador, "COMANDO", _em_outro_processo(chrome, portal, tmp_path))
    monkeypatch.setattr(gravador, "PASTA", tmp_path / ".local/state/crm/youse-coleta")
    codigo, saida = rodar()
    assert (codigo, saida["resultado"], len(saida["meses"])) == (0, "importada", 2)
    assert [s for _, s in situacoes(owner_engine)] == ["ativo", "ativo"]


def test_migracao_sobe_desce_e_sobe(owner_engine: Engine) -> None:
    def alembic(*args: str) -> None:
        raiz = Path(__file__).resolve().parents[1]
        r = subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    def tabela() -> Any:
        return um(
            owner_engine,
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = :t",
            t=ESTADO,
        )

    assert tuple(tabela()) == (True, True)
    alembic("downgrade", "0119-1")
    assert tabela() is None
    alembic("upgrade", "head")
    assert tuple(tabela()) == (True, True)


def test_padrao_do_coletor_e_o_modulo_da_parte_2() -> None:
    assert gravador.COMANDO[-2:] == ["-m", "app.producao.youse_coletor"]
    assert len(meses_da_rodada(date(2026, 12, 20))) == 2


def test_rodada_15h45_roda_so_para_os_dias_quando_faltar_dia(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 11, 30))
    dias = _dias_nov_completos()
    parte1 = {k: v for k, v in dias.items() if k >= "2026-11-21"}
    parte2 = {k: v for k, v in dias.items() if k < "2026-11-21"}
    coletor.responde(
        {
            "saida": {"codigo": "ok", "dias": sorted(parte1)},
            "zip": pacote(mes(NOV)).hex(),
            "dias_json": parte1,
        },
        {"saida": {"codigo": "ok", "dias": sorted(parte2)}, "dias_json": parte2},
    )
    assert rodar()[1]["resultado"] == "importada"
    codigo, saida = rodar()
    assert (codigo, saida["resultado"]) == (0, "dias_gravados")
    assert len(coletor.chamadas) == 2
    assert "--meses" not in coletor.chamadas[1]["args"]
    pediu_dias = coletor.chamadas[1]["args"][coletor.chamadas[1]["args"].index("--dias") + 1].split(
        ","
    )
    assert pediu_dias == [NOV.replace(day=d).isoformat() for d in range(20, 0, -1)]
    # Agora todos os dias estão conferidos: uma 3ª chamada pula como concluída.
    assert rodar() == (0, {"resultado": "pulada", "motivo": "ja_coletada_hoje"})
    detalhe = time_a.cliente("gestor").get(f"/producao/conferencia/youse?mes={NOV}").json()
    assert detalhe["estado"] == "bate"


@pytest.mark.parametrize("fora_da_janela", [False, True])
def test_15h45_ignora_dia_divergente_ja_lido_ou_fora_da_janela(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    fora_da_janela: bool,
) -> None:
    ref = NOV.replace(day=30)
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: ref)
    dias = _dias_nov_completos()
    dia = ref.isoformat()
    if fora_da_janela:
        del dias[dia]
    else:
        dias[dia]["renovacoes"] = "1"
    coletor.responde(
        {
            "saida": {"codigo": "ok", "dias": sorted(dias)},
            "zip": pacote(mes(NOV)).hex(),
            "dias_json": dias,
        },
    )
    assert rodar()[1]["resultado"] == "importada"
    if fora_da_janela:
        ref = date(2027, 6, 2)
    assert rodar() == (0, {"resultado": "pulada", "motivo": "ja_coletada_hoje"})
    assert len(coletor.chamadas) == 1
    if not fora_da_janela:
        assert gravador._dias_a_pedir(owner_engine, time_a.tenant, ref, so_dias=False) == [dia]


def test_janela_diaria_descarta_so_os_dias_expirados_do_mes(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    jul = date(2026, 7, 1)
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2027, 1, 1))
    dias = {jul.replace(day=d).isoformat(): _zero_nov() for d in range(3, 32)}
    coletor.responde(
        {
            "saida": {"codigo": "ok", "dias": sorted(dias)},
            "zip": pacote(mes(jul)).hex(),
            "dias_json": dias,
        }
    )
    assert rodar()[1]["resultado"] == "importada"
    faltam = gravador._dias_a_pedir(owner_engine, time_a.tenant, date(2027, 1, 1), so_dias=True)
    assert faltam == ["2026-07-02"]


def test_sem_novidade_ainda_grava_dias_e_nao_rele_conferido(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 11, 30))
    dias = _dias_nov_completos()
    parte1 = {k: v for k, v in dias.items() if k >= "2026-11-21"}
    parte2 = {k: v for k, v in dias.items() if k < "2026-11-21"}
    coletor.responde(
        {
            "saida": {"codigo": "ok", "dias": sorted(parte1)},
            "zip": pacote(mes(NOV), idade=60).hex(),
            "dias_json": parte1,
        },
        {
            "saida": {"codigo": "ok", "dias": sorted(parte2)},
            "zip": pacote(mes(NOV), idade=30).hex(),
            "dias_json": parte2,
        },
    )
    assert rodar()[1]["resultado"] == "importada"
    outro_dia(owner_engine)
    codigo, saida = rodar()
    assert (codigo, saida["resultado"]) == (0, "sem_novidade")
    assert len(saida["dias"]) == 20
    pediu_dias = coletor.chamadas[1]["args"][coletor.chamadas[1]["args"].index("--dias") + 1].split(
        ","
    )
    assert all(d < "2026-11-21" for d in pediu_dias)
    detalhe = time_a.cliente("gestor").get(f"/producao/conferencia/youse?mes={NOV}").json()
    assert detalhe["estado"] == "bate"


def test_mes_fechado_na_janela_pede_dias_com_csv_guardado(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 12, 20))
    jul = date(2026, 7, 1)
    zero = {
        "vendas_novas": "0.00",
        "premio_emitido": "0.00",
        "premio_liquido": "0.00",
        "vendas_realizadas": "0",
        "renovacoes": "0",
        "cancelamento_valor": "0.00",
        "cancelamentos_qtd": "0",
    }
    dias_jul = {jul.replace(day=d).isoformat(): dict(zero) for d in range(1, 32)}
    dias_jul["2026-07-01"] |= {
        "vendas_novas": "100.00",
        "premio_emitido": "1000.00",
        "premio_liquido": "900.00",
        "vendas_realizadas": "1",
    }
    coletor.responde(
        pacote(mes(jul), idade=60),
        {
            "saida": {"codigo": "ok", "dias": sorted(dias_jul)},
            "zip": pacote(mes(NOV), idade=30).hex(),
            "dias_json": dias_jul,
        },
    )
    rodar()
    outro_dia(owner_engine)
    rodar()
    meses_2 = coletor.chamadas[1]["args"][coletor.chamadas[1]["args"].index("--meses") + 1]
    assert "2026-07" not in meses_2  # fechado: não pede o mês de novo
    dias_2 = coletor.chamadas[1]["args"][coletor.chamadas[1]["args"].index("--dias") + 1]
    assert "2026-07-15" in dias_2  # mas pede os dias dele
    detalhe = time_a.cliente("gestor").get(f"/producao/conferencia/youse?mes={jul}").json()
    assert detalhe["estado"] == "bate"


@pytest.mark.navegador
def test_fluxo_completo_prioriza_dias_sem_leitura_antes_de_divergente(
    rodar: Any,
    chrome: str,
    portal: PortalFalso,
    time_a: Time,
    owner_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No portal simulado: divergência num dia aparece só nele, e é relido quando muda."""
    from bot_youse_renda.rodada import ultimo_dia

    from tests.test_youse_coletor import ANTERIOR, CORRENTE

    monkeypatch.setenv("CRM_YOUSE_DL", str(tmp_path / "win"))
    monkeypatch.setenv("CRM_YOUSE_DL_WIN", str(tmp_path / "win"))
    monkeypatch.setattr(gravador, "MESES_NO_PORTAL", 2)
    monkeypatch.setattr(gravador, "COMANDO", _em_outro_processo(chrome, portal, tmp_path))
    monkeypatch.setattr(gravador, "PASTA", tmp_path / ".local/state/crm/youse-coleta")
    alvo = ultimo_dia()
    # A primeira leitura diária diverge do CSV.
    portal.dias[alvo.isoformat()] = {
        "vendas_novas": 0,
        "premio_emitido": 123,
        "premio_liquido": 0,
        "apolices_ativas": 0,
        "vendas_realizadas": 0,
        "cotacoes_realizadas": 0,
        "renovacoes": 0,
        "cancelamento_valor": 0,
        "cancelamentos_qtd": 0,
    }
    codigo, saida = rodar()
    assert (codigo, saida["resultado"]) == (0, "importada")
    assert len(saida["dias"]) == 10
    detalhe = time_a.cliente("gestor").get(f"/producao/conferencia/youse?mes={CORRENTE}").json()
    assert [d["dia"] for d in detalhe["diferencas"] if d["tipo"] == "dia"] == [alvo.isoformat()]

    # Na rodada seguinte, há mais de 10 dias sem leitura. A divergência espera.
    portal.consultas_dias.clear()
    portal.dias[alvo.isoformat()]["premio_emitido"] = 0
    outro_dia(owner_engine)
    codigo, saida = rodar()
    assert codigo == 0
    assert alvo.isoformat() not in portal.consultas_dias
    # Os 9 dias conferidos da 1ª rodada ficam fora da lista.
    ja_conferidos = {(alvo - timedelta(days=i)).isoformat() for i in range(1, 10)}
    assert ja_conferidos.isdisjoint(portal.consultas_dias)
    assert len(portal.consultas_dias) <= 10
    detalhe2 = time_a.cliente("gestor").get(f"/producao/conferencia/youse?mes={CORRENTE}").json()
    assert [d["dia"] for d in detalhe2["diferencas"] if d["tipo"] == "dia"] == [alvo.isoformat()]
    assert [s for _, s in situacoes(owner_engine)] == ["ativo", "ativo"]
    assert ANTERIOR != CORRENTE


def _zero_nov() -> dict[str, str]:
    return dict(_dias_nov_completos()["2026-11-30"])


def test_falha_ao_calcular_os_dias_nao_derruba_os_meses(
    rodar: Any, coletor: Coletor, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def quebra(*_: Any) -> None:
        raise ValueError("ficticio")

    monkeypatch.setattr(segunda_fonte_youse, "dias_faltantes", quebra)
    coletor.responde(pacote(mes(NOV)))
    codigo, saida = rodar()
    assert (codigo, saida["resultado"]) == (0, "importada")
    assert "--dias" not in coletor.chamadas[0]["args"]


@pytest.mark.parametrize("arquivo", ["ausente", "ilegivel"])
def test_json_dos_dias_ruim_nao_derruba_os_meses(
    rodar: Any, coletor: Coletor, arquivo: str
) -> None:
    resposta: dict[str, Any] = {
        "saida": {"codigo": "ok", "dias": ["2026-11-30"]},
        "zip": pacote(mes(NOV)).hex(),
    }
    if arquivo == "ilegivel":
        resposta["dias_json"] = ["nao", "e", "objeto"]
    coletor.responde(resposta)
    codigo, saida = rodar()
    assert (codigo, saida["resultado"]) == (0, "importada")


def _duas_rodadas(rodar: Any, coletor: Coletor, segunda: dict[str, Any]) -> tuple[int, Any]:
    """Coleta boa com um dia lido e depois a rodada só dos dias."""
    coletor.responde(
        {
            "saida": {"codigo": "ok", "dias": ["2026-11-30"]},
            "zip": pacote(mes(NOV)).hex(),
            "dias_json": {"2026-11-30": _zero_nov()},
        },
        segunda,
    )
    assert rodar()[1]["resultado"] == "importada"
    resultado: tuple[int, Any] = rodar()
    return resultado


def test_erro_ao_gravar_so_os_dias_nao_vira_dias_gravados(
    rodar: Any, coletor: Coletor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 11, 30))
    codigo, saida = _duas_rodadas(
        rodar,
        coletor,
        {
            "saida": {"codigo": "ok", "dias": ["2026-11-29"]},
            "dias_json": {"2026-11-29": {"premio_emitido": "0.00"}},  # faltam medidas
        },
    )
    assert (codigo, saida["resultado"]) == (0, "dias_nao_gravados")


@pytest.mark.parametrize("valor", ["ficticio-invalido", "1E100", "99999999999999999999"])
def test_dia_invalido_na_coleta_preserva_os_dias_bons(
    rodar: Any,
    coletor: Coletor,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    valor: str,
) -> None:
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: NOV.replace(day=30))
    bom, ruim = "2026-11-29", "2026-11-28"
    assert (
        _duas_rodadas(
            rodar,
            coletor,
            {
                "saida": {"codigo": "ok", "dias": [bom, ruim]},
                "dias_json": {bom: _zero_nov(), ruim: _zero_nov() | {"premio_emitido": valor}},
            },
        )[1]["resultado"]
        == "dias_gravados"
    )
    with owner_engine.connect() as conn:
        dias = (
            conn.execute(
                text("SELECT DISTINCT item FROM conferencia_segunda_fonte WHERE item_tipo = 'dia'")
            )
            .scalars()
            .all()
        )
    assert set(dias) == {bom, "2026-11-30"}
    assert "indicadores inválidos" in caplog.text
    assert valor not in caplog.text


@pytest.mark.parametrize("motivo", ["login_necessario", "tela_inesperada"])
def test_rodada_so_dos_dias_que_falha_nao_entra_nem_avisa(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    telegram: list[str],
    monkeypatch: pytest.MonkeyPatch,
    motivo: str,
) -> None:
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 11, 30))
    codigo, saida = _duas_rodadas(rodar, coletor, {"saida": {"codigo": motivo}})
    assert (codigo, saida) == (0, {"resultado": "dias_nao_lidos", "motivo": motivo})
    assert len(coletor.chamadas) == 2
    assert "--pode-entrar" not in coletor.chamadas[1]["args"]
    assert telegram == []
    assert estado(owner_engine, time_a.tenant).falha is None


def test_previa_mais_nova_nao_descarta_os_dias_ate_o_corte(
    rodar: Any, coletor: Coletor, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """O mês ativo vai até 29/11; o dia 30 veio de uma coleta que não publicou."""
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: date(2026, 11, 30))
    lidos = {d: _zero_nov() for d in ("2026-11-30", "2026-11-29")}
    parcial, relatorios = mes(NOV)
    parcial = parcial.model_copy(update={"periodo_fim": date(2026, 11, 29), "fechado": False})
    coletor.responde(
        {
            "saida": {"codigo": "ok", "dias": sorted(lidos)},
            "zip": pacote((parcial, relatorios)).hex(),
            "dias_json": lidos,
        }
    )
    assert rodar()[1]["resultado"] == "importada"
    with owner_engine.connect() as conn:
        dias = conn.execute(
            text("SELECT DISTINCT item FROM conferencia_segunda_fonte WHERE item_tipo = 'dia'")
        ).scalars()
        assert list(dias) == ["2026-11-29"]


@pytest.mark.parametrize("so_previa", [False, True])
def test_pedido_de_dias_respeita_o_mes_ativo_e_seu_corte(
    rodar: Any,
    coletor: Coletor,
    time_a: Time,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    so_previa: bool,
) -> None:
    ref, corte = NOV.replace(day=30), NOV.replace(day=29)
    monkeypatch.setattr(gravador, "ultimo_dia", lambda: ref)
    parcial, relatorios = mes(NOV, confere=not so_previa)
    parcial = parcial.model_copy(update={"periodo_fim": corte, "fechado": False})
    coletor.responde(pacote((parcial, relatorios)))
    assert rodar()[1]["resultado"] == "importada"

    pedido = gravador._dias_a_pedir(
        owner_engine, time_a.tenant, ref, so_dias=False, meses_pedidos=["2026-11"]
    )
    ate_o_corte = [NOV.replace(day=d).isoformat() for d in range(corte.day, 0, -1)]
    # o mês pedido vai até ontem: sem isso a rodada das 15h45 entraria de novo no portal
    assert pedido == ([] if so_previa else [ref.isoformat(), *ate_o_corte])
    assert gravador._dias_a_pedir(owner_engine, time_a.tenant, ref, so_dias=True) == (
        [] if so_previa else ate_o_corte
    )
