"""Leitura de portais com o navegador em processo filho sem credencial (spec 057, parte 18).

O filho é um processo de verdade; só a leitura da aba é falsa. Só dados fictícios, sem portal."""

import os
import re
import subprocess
import sys
import time
import uuid
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine

from app.cadastros import leitura_arquivo as la
from app.cadastros import leitura_gravador as lg
from app.cadastros import leitura_portais as lt
from app.cadastros import listas, vistoria
from app.robos.fontes import _MOTIVOS_LEITURA
from tests.base_corretores.test_leitura_portal import NOVA, Falsas, sql
from tests.conftest import criar_inquilino

LINHAS: list[la.Linha] = [
    ("E1", "Omicron Ficticia", NOVA, "Ativo"),
    ("E3", "Tau Exemplo", "", "Ativo"),
]
CREDENCIAIS = {
    "DATABASE_URL": "postgresql://ficticio",
    "ROBO_DATABASE_URL": "postgresql://ficticio",
    "AUTH_DATABASE_URL": "postgresql://ficticio",
    "database_url": "postgresql://ficticio",
    "PGPASSWORD": "senha-ficticia",
    "PGHOST": "host-ficticio",
    "PGPASSFILE": "/arquivo-ficticio",
    "TELEGRAM_BOT_TOKEN": "token-ficticio",
    "JUSTOS_APOLICE_SEGREDO": "segredo-ficticio",
}
CABECA = """
import os, signal, subprocess, sys, time
from unittest.mock import MagicMock
from app.cadastros import leitura_navegador as nav, listas, vistoria
from app.cadastros.listas import FalhaLista
LINHAS = {linhas!r}
def anotar(texto):
    with open({diario!r}, "a") as diario:
        diario.write(texto + "\\n")
def coletar(seguradora, *, reservar_login):
    return LINHAS, len(LINHAS)
"""
RODAPE = """
listas.coletar = coletar
raise SystemExit(nav.main())
"""
SESSAO_CAIDA = """
def coletar(seguradora, *, reservar_login):
    anotar("passada")
    reservar_login()
    anotar("login")
    return LINHAS, len(LINHAS)
"""
# o Youse de verdade, com página e formulário falsos
YOUSE = """
import asyncio
from contextlib import contextmanager
VOLTA = {volta}
@contextmanager
def cliente_youse(reservar_login):
    anotar("passada")
    pagina = MagicMock(url="https://youse-ficticia.invalid/login")
    async def entrar(_pagina, _portal, reservar):
        reservar()
        anotar("login")
        pagina.url = "https://youse-ficticia.invalid/corretoras"
    async def nossas():
        if VOLTA or pagina.url.endswith("/login"):
            pagina.url = "https://youse-ficticia.invalid/login"
            raise vistoria.FalhaVistoria("navegador_sem_login")
        youse.registros = {{{nova!r}: vistoria.CorretoraPortal("Y1", "Omicron Ficticia")}}
        return set(youse.registros)
    vistoria.entrar_youse = entrar
    with asyncio.Runner() as runner:
        youse = vistoria.Youse(pagina, runner, reservar_login)
        youse._nossas = nossas
        yield youse
nav.cliente_youse = cliente_youse
"""


class Cenario:
    """O que o filho faz, o que ele anotou e o que saiu da rodada."""

    def __init__(self, engine: Engine, tenant: uuid.UUID, tmp: Path, mp: pytest.MonkeyPatch):
        self.engine, self.tenant, self.tmp, self.mp = engine, tenant, tmp, mp
        self.diario = tmp / "diario"
        self.avisos: list[tuple[str, str]] = []
        self.batidas: list[str] = []

    def navegador(self, corpo: str = "") -> None:
        codigo = CABECA.format(linhas=LINHAS, diario=str(self.diario)) + corpo + RODAPE
        self.mp.setattr(lt, "_COMANDO", (sys.executable, "-c", codigo))

    def anotado(self) -> list[str]:
        return self.diario.read_text().splitlines() if self.diario.exists() else []

    def rodar(self, *segs: str, dry: bool = False) -> int:
        self.mp.setenv(lt.CHAVE, ",".join(segs))
        return lt.leitura_portais_cli(
            os.environ["MIGRATION_DATABASE_URL"], str(self.tenant), list(segs), dry
        )

    def leituras(self) -> list[tuple[Any, ...]]:
        consulta = (
            "SELECT seguradora, situacao, motivo, novos FROM leituras_portal"
            " WHERE tenant_id = :t ORDER BY id"
        )
        return [tuple(r) for r in sql(self.engine, consulta, t=self.tenant)]

    def logins(self) -> int:
        consulta = "SELECT count(*) FROM controle_leitura_portal WHERE dia_login IS NOT NULL"
        total: int = sql(self.engine, consulta)[0][0]
        return total


@pytest.fixture
def cenario(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Cenario:
    c = Cenario(owner_engine, tenant, tmp_path, monkeypatch)
    monkeypatch.setattr(la, "_ENTREGAS", tmp_path / "entregas")
    monkeypatch.setattr(la, "_PASTA", tmp_path / "listas")
    monkeypatch.setattr(listas, "_TRAVA_CHROME", tmp_path / "chrome.trava")
    monkeypatch.setattr(lt, "Consultas", lambda _http, **_: Falsas())
    monkeypatch.setattr(
        "app.robos.avisos.avisar",
        lambda _e, _t, _r, motivo, codigo, **_: c.avisos.append((motivo, codigo)),
    )
    monkeypatch.setattr(
        "app.robos.batimento.bater", lambda _e, _r, situacao, _p: c.batidas.append(situacao)
    )
    monkeypatch.setattr("app.robos.batimento.proxima_do_timer", lambda _t: None)
    return c


def _livre(cenario: Cenario) -> bool:
    with listas.trava_chrome(0):
        return not list((cenario.tmp / "entregas").glob("*"))


def test_filho_nao_recebe_credencial_nem_abre_conexao(cenario: Cenario) -> None:
    assert os.environ["MIGRATION_DATABASE_URL"]
    for nome, valor in CREDENCIAIS.items():
        cenario.mp.setenv(nome, valor)
    cenario.navegador("""
import psycopg
psycopg.connect = lambda *_, **__: anotar("CONECTOU")
for nome in os.environ:
    anotar(nome)
""")
    assert cenario.rodar("ezze") == 0
    recebidas = set(cenario.anotado())
    assert "PATH" in recebidas and "HOME" in recebidas
    assert not recebidas & (CREDENCIAIS.keys() | {"MIGRATION_DATABASE_URL", "CONECTOU", lt.CHAVE})
    assert not [n for n in recebidas if n.upper().endswith("DATABASE_URL") or n.startswith("PG")]
    assert cenario.leituras()[0][:3] == ("ezze", "concluida", None)


def test_modulo_do_navegador_sobe_no_ambiente_reduzido() -> None:
    feito = subprocess.run(
        [*lt._COMANDO, "--help"],
        cwd=Path(lt.__file__).parents[2],
        env=lt.ambiente_navegador(),
        capture_output=True,
        check=False,
    )
    assert feito.returncode == 0


def test_mesmo_resultado_do_caminho_no_mesmo_processo(cenario: Cenario) -> None:
    outro = criar_inquilino(cenario.engine, "Outro inquilino fictício")
    antes = lg.aplicar_coleta(
        cenario.engine, outro, "ezze", Falsas(), False, lambda _: (LINHAS, len(LINHAS)),
        processar=lambda *a, **kw: la.processar(*a, pasta=cenario.tmp / "atual", **kw),
    )  # fmt: skip
    cenario.navegador()
    leitura, _ = lg.reservar(
        cenario.engine, cenario.tenant, "ezze", entregas=cenario.tmp / "entregas"
    )
    assert leitura is not None
    agora = lt.ler_uma(cenario.engine, cenario.tenant, "ezze", Falsas(), leitura)
    assert agora == antes and agora[0] == "concluida"
    base = "SELECT nome, documento, susep, etapa::text FROM corretores WHERE tenant_id=:t"
    assert sql(cenario.engine, base, t=cenario.tenant) == sql(cenario.engine, base, t=outro) != []


def test_comando_passa_o_prazo_da_rodada_as_consultas(cenario: Cenario) -> None:
    prazos: list[float] = []

    def consultas(_http: Any, *, prazo: float = 0) -> Falsas:
        prazos.append(prazo)
        return Falsas()

    cenario.mp.setattr(lt, "Consultas", consultas)
    cenario.navegador()
    antes = time.monotonic()
    assert cenario.rodar("ezze") == 0
    assert antes + lt._PRAZO_RODADA_S <= prazos[0] <= time.monotonic() + lt._PRAZO_RODADA_S


def test_sessao_caida_reserva_e_entra_uma_vez(cenario: Cenario) -> None:
    cenario.navegador(SESSAO_CAIDA)
    assert cenario.rodar("ezze") == 0
    assert cenario.anotado() == ["passada", "passada", "login"]
    assert cenario.logins() == 1
    assert cenario.leituras()[0][:3] == ("ezze", "concluida", None)


@pytest.mark.parametrize("tela", ["de_dentro", "de_login"])
def test_portal_que_devolve_ao_login_nao_entra_de_novo(cenario: Cenario, tela: str) -> None:
    # listas._ler de verdade: a sessão continua caída depois de entrar
    cenario.navegador(f"""
def sem_sessao(*_):
    raise FalhaLista("navegador_sem_login")
telas = iter([{tela == "de_login"}])
listas._sessao = lambda _: sem_sessao() if next(telas, True) else None
listas.entrar = lambda _pagina: anotar("login")
def coletar(seguradora, *, reservar_login):
    return listas._ler(MagicMock(), sem_sessao, reservar_login)
""")
    assert cenario.rodar("ezze") == 1
    assert cenario.anotado() == ["login"]
    assert cenario.leituras() == [("ezze", "precisa_login", "navegador_sem_login", 0)]
    # não bloqueia o dia: alguém pode ter entrado à mão. O login automático segue gasto.
    cenario.navegador()
    assert cenario.rodar("ezze") == 0
    assert cenario.leituras()[1][:3] == ("ezze", "concluida", None)
    assert cenario.anotado() == ["login"]


def test_sessao_em_dia_nao_gasta_o_login(cenario: Cenario) -> None:
    cenario.navegador()
    assert cenario.rodar("ezze") == 0
    assert cenario.logins() == 0


def test_reserva_negada_nao_abre_a_segunda_passada(cenario: Cenario) -> None:
    lg._reservar_login(cenario.engine, cenario.tenant, "ezze")
    cenario.navegador(SESSAO_CAIDA)
    assert cenario.rodar("ezze") == 1
    assert cenario.anotado() == ["passada"]
    assert cenario.leituras() == [("ezze", "precisa_login", "login_bloqueado", 0)]


def test_youse_entra_uma_vez(cenario: Cenario) -> None:
    cenario.navegador(YOUSE.format(volta=False, nova=NOVA))
    assert cenario.rodar("youse") == 0
    assert cenario.anotado() == ["passada", "passada", "login"]
    assert cenario.leituras()[0][:3] == ("youse", "concluida", None)


def test_youse_devolvida_ao_login_nao_entra_de_novo(cenario: Cenario) -> None:
    cenario.navegador(YOUSE.format(volta=True, nova=NOVA))
    assert cenario.rodar("youse") == 1
    assert cenario.anotado() == ["passada", "passada", "login"]
    assert cenario.leituras() == [("youse", "precisa_login", "navegador_sem_login", 0)]


def test_youse_com_login_gasto_por_outro_inquilino(cenario: Cenario) -> None:
    outro = criar_inquilino(cenario.engine, "Outro inquilino fictício")
    lg._reservar_login(cenario.engine, outro, "youse")
    cenario.navegador(YOUSE.format(volta=False, nova=NOVA))
    assert cenario.rodar("youse") == 1
    assert cenario.anotado() == ["passada"]
    # não bloqueia o dia: a segunda leitura ainda tenta
    assert cenario.leituras() == [("youse", "precisa_login", "navegador_sem_login", 0)]
    assert cenario.rodar("youse") == 1
    assert len(cenario.leituras()) == 2


FALHAS = {
    "morre": ("os.kill(os.getpid(), signal.SIGKILL)", "falha", "navegador_caiu"),
    "sai_com_erro": ("os._exit(3)", "falha", "navegador_caiu"),
    "erro_solto": ("raise RuntimeError('dado do portal')", "falha", "erro_inesperado"),
    "erro_previsto": ("raise KeyError('x')", "falha", "falha_na_coleta_ou_no_arquivo"),
    "motivo_desconhecido": (
        "raise FalhaLista('Pessoa Inventada 123')",
        "falha",
        "navegador_resposta_invalida",
    ),
    "lixo": ("os.write(1, b'\\xff' * 5000); os._exit(0)", "falha", "navegador_resposta_invalida"),
    "calado": ("os._exit(0)", "falha", "navegador_resposta_invalida"),
    "ok_sem_arquivo": ("os.write(1, b'ok\\n'); os._exit(0)", "falha", "arquivo_ausente"),
    "captcha": ("raise FalhaLista('captcha_no_portal')", "precisa_login", "captcha_no_portal"),
    "pede_login_ja_reservado": (
        "raise FalhaLista('login_necessario')",
        "falha",
        "navegador_resposta_invalida",
    ),
}


@pytest.mark.parametrize("caso", FALHAS)
def test_falha_do_filho_encerra_so_a_seguradora_dele(
    cenario: Cenario, caso: str, capfd: pytest.CaptureFixture[str]
) -> None:
    acao, situacao, motivo = FALHAS[caso]
    cenario.navegador(f"""
def coletar(seguradora, *, reservar_login):
    if seguradora == "ezze":
        {acao}
    return LINHAS, len(LINHAS)
""")
    assert cenario.rodar("ezze", "suhai") == 1
    lidas = {seg: (sit, mot) for seg, sit, mot, _ in cenario.leituras()}
    assert lidas == {"ezze": (situacao, motivo), "suhai": ("concluida", None)}
    assert _livre(cenario)
    captura = capfd.readouterr()
    assert "Inventada" not in captura.out + captura.err
    assert "dado do portal" not in captura.out + captura.err


def test_erro_inesperado_registra_so_a_classe(
    cenario: Cenario, capfd: pytest.CaptureFixture[str]
) -> None:
    cenario.navegador("""
def coletar(seguradora, *, reservar_login):
    raise RuntimeError("Pessoa Inventada")
""")
    assert cenario.rodar("ezze") == 1
    assert cenario.leituras() == [("ezze", "falha", "erro_inesperado", 0)]
    erro = capfd.readouterr().err
    assert "ezze: erro_inesperado RuntimeError\n" in erro
    assert "Inventada" not in erro and "Traceback" not in erro


def test_queda_ao_subir_registra_so_a_classe(
    cenario: Cenario, capfd: pytest.CaptureFixture[str]
) -> None:
    # o módulo de verdade, com um Playwright que não importa: nunca chega ao Chrome
    falso = cenario.tmp / "falso" / "playwright"
    falso.mkdir(parents=True)
    (falso / "__init__.py").write_text(
        "class ModuloQuebrado(Exception): pass\nraise ModuloQuebrado('Pessoa Inventada')\n"
    )
    cenario.mp.setenv("PYTHONPATH", str(falso.parent))
    assert cenario.rodar("ezze") == 1
    assert cenario.leituras() == [("ezze", "falha", "navegador_caiu", 0)]
    erro = capfd.readouterr().err
    assert "ezze: navegador_caiu ModuloQuebrado\n" in erro
    assert "Inventada" not in erro and "Traceback" not in erro


@pytest.mark.parametrize(
    ("codigo", "resposta", "motivo"),
    [
        (0, "erro_inesperado Pessoa Inventada", "navegador_resposta_invalida"),
        (0, "erro_inesperado " + "A" * 61, "navegador_resposta_invalida"),
        (0, "erro_inesperado Inventação", "navegador_resposta_invalida"),
        (0, "erro_inesperado A\nB", "navegador_resposta_invalida"),
        (0, "erro_inesperado ", "navegador_resposta_invalida"),
        (0, "timeout Inventada", "navegador_resposta_invalida"),
        (0, "ok Inventada", "navegador_resposta_invalida"),
        (3, "navegador_caiu Pessoa Inventada", "navegador_caiu"),
        (3, "erro_inesperado Inventada", "navegador_caiu"),
        (3, "Inventada", "navegador_caiu"),
    ],
)
def test_nome_de_classe_fora_da_regra_nao_chega_ao_log(
    cenario: Cenario, capfd: pytest.CaptureFixture[str], codigo: int, resposta: str, motivo: str
) -> None:
    cru = (resposta + "\n").encode()
    cenario.mp.setattr(
        lt,
        "_COMANDO",
        (sys.executable, "-c", f"import os; os.write(1, {cru!r}); os._exit({codigo})"),
    )
    assert lt._passada(cenario.tenant, "ezze", 1, cenario.tmp, False) == motivo
    assert capfd.readouterr().err == ""


def _vivo(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


def _espera(condicao: Callable[[], bool]) -> bool:
    limite = time.monotonic() + 20
    while not condicao():
        if time.monotonic() > limite:
            return False
        time.sleep(0.05)
    return True


@pytest.mark.parametrize("surdo", [False, True])
def test_filho_travado_e_encerrado_com_os_netos(cenario: Cenario, surdo: bool) -> None:
    cenario.mp.setattr(lt, "_PRAZO_NAVEGADOR_S", 6.0)
    cenario.mp.setattr(lt, "_PRAZO_ENCERRAR_S", 1.0)
    cenario.navegador(f"""
def coletar(seguradora, *, reservar_login):
    if {surdo}:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    neto = subprocess.Popen(["sleep", "300"])
    anotar(str(os.getpid()))
    anotar(str(neto.pid))
    try:
        time.sleep(300)
    finally:
        anotar("fechou a aba")
""")
    assert cenario.rodar("ezze") == 1
    assert cenario.leituras() == [("ezze", "falha", "navegador_travado", 0)]
    filho, neto, *resto = cenario.anotado()
    assert resto == ([] if surdo else ["fechou a aba"])
    assert _espera(lambda: not _vivo(int(filho)) and not _vivo(int(neto)))
    assert _livre(cenario)


def test_rodada_sem_tempo_pula_sem_gastar_nada(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    esperas: list[float] = []
    original = listas.trava_chrome

    def trava(espera: float) -> Any:
        esperas.append(espera)
        return original(espera)

    cenario.mp.setattr(listas, "trava_chrome", trava)
    cenario.navegador(SESSAO_CAIDA)
    with cenario.mp.context() as curto:
        curto.setattr(lt, "_PRAZO_RODADA_S", 60.0)
        assert cenario.rodar("ezze", "suhai") == 1
    saida = capsys.readouterr().out
    assert "ezze: pulada sem_tempo" in saida and "suhai: pulada sem_tempo" in saida
    assert cenario.anotado() == [] and cenario.leituras() == [] and cenario.logins() == 0
    assert cenario.batidas == ["falha"] and cenario.avisos == []
    assert cenario.rodar("ezze") == 0  # a rodada seguinte lê normalmente
    assert 0 < esperas[0] <= 60 and esperas[1] == 600


@pytest.mark.parametrize("dry", [False, True])
def test_sem_tempo_para_o_login_nao_reserva(cenario: Cenario, dry: bool) -> None:
    cenario.mp.setattr(lt, "_PRAZO_NAVEGADOR_S", 20.0)
    cenario.mp.setattr(lt, "_PRAZO_ENCERRAR_S", 1.0)
    cenario.navegador("import time; time.sleep(5)" + SESSAO_CAIDA)
    with cenario.mp.context() as curto:
        curto.setattr(lt, "_PRAZO_RODADA_S", 25.0)
        assert cenario.rodar("ezze", dry=dry) == 1
    assert cenario.anotado() == ["passada"] and cenario.logins() == 0
    assert cenario.leituras() == [] and _livre(cenario)  # não conta entre as duas do dia
    assert cenario.batidas == ([] if dry else ["falha"])


def test_passada_usa_no_maximo_o_que_resta(cenario: Cenario) -> None:
    cenario.navegador("time.sleep(300)")
    inicio = time.monotonic()
    resposta = lt._passada(cenario.tenant, "ezze", 1, cenario.tmp, False, inicio + 1)
    assert resposta == "navegador_travado" and time.monotonic() - inicio < 15


@pytest.mark.parametrize("fase", ["lendo", "subindo"])
def test_gravador_morto_leva_o_navegador(cenario: Cenario, fase: str) -> None:
    lendo = """
def coletar(seguradora, *, reservar_login):
    anotar(str(os.getpid()))
    time.sleep(300)
"""
    # o pai morre depois de abrir o filho e antes do prctl, que já não vale para ele
    subindo = """
pai = os.getppid()
anotar(str(os.getpid()))
while os.getppid() == pai:
    time.sleep(0.05)
def coletar(seguradora, *, reservar_login):
    anotar("usou o Chrome")
    return LINHAS, len(LINHAS)
"""
    cenario.navegador(lendo if fase == "lendo" else subindo)
    codigo = f"""
import uuid
from pathlib import Path
from app.cadastros import leitura_portais as lt
lt._COMANDO = {lt._COMANDO!r}
lt._passada(uuid.uuid4(), "ezze", 1, Path({str(cenario.tmp)!r}), False)
"""
    pai = subprocess.Popen([sys.executable, "-c", codigo], cwd=Path(lt.__file__).parents[2])
    try:
        assert _espera(lambda: bool(cenario.anotado()))
    finally:
        pai.kill()
        pai.wait()
    assert _espera(lambda: not _vivo(int(cenario.anotado()[0])))
    assert len(cenario.anotado()) == 1


def test_erro_do_gravador_nao_impede_a_proxima(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    original = lg.aplicar_coleta

    def quebrar(engine: Engine, tenant: uuid.UUID, seguradora: str, *a: Any, **kw: Any) -> Any:
        if seguradora == "ezze":
            raise RuntimeError("Pessoa Inventada")
        return original(engine, tenant, seguradora, *a, **kw)

    cenario.mp.setattr(lg, "aplicar_coleta", quebrar)
    cenario.navegador()
    assert cenario.rodar("ezze", "suhai") == 1
    lidas = {seg: (sit, mot) for seg, sit, mot, _ in cenario.leituras()}
    assert lidas == {"ezze": ("falha", "erro_inesperado"), "suhai": ("concluida", None)}
    assert "Inventada" not in "".join(capsys.readouterr())


def test_um_aviso_so_no_fim_da_rodada(cenario: Cenario) -> None:
    chamadas: list[dict[str, Any]] = []
    original = lg._avisar

    def avisar(engine: Engine, tenant: uuid.UUID, resultados: dict[str, Any]) -> None:
        chamadas.append(dict(resultados))
        original(engine, tenant, resultados)

    cenario.mp.setattr(lt, "_avisar", avisar)
    cenario.navegador("""
def coletar(seguradora, *, reservar_login):
    raise FalhaLista("login_captcha")
""")
    assert cenario.rodar("ezze", "suhai") == 1
    assert [set(c) for c in chamadas] == [{"ezze", "suhai"}]
    [(motivo, nomes)] = cenario.avisos
    assert motivo == "leitura_login" and set(nomes.split(", ")) == {"Ezze", "Suhai"}
    assert cenario.batidas == ["falha"]


def test_ensaio_nao_grava_nem_reserva_leitura(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    for nome, valor in CREDENCIAIS.items():
        cenario.mp.setenv(nome, valor)
    cenario.navegador("""
for nome in os.environ:
    anotar(nome)
""")
    assert cenario.rodar("ezze", dry=True) == 0
    assert "ezze: concluida" in capsys.readouterr().out
    assert not [n for n in cenario.anotado() if n in CREDENCIAIS or n.endswith("DATABASE_URL")]
    for tabela in ("corretores", "leituras_portal", "fila_revisao", "controle_leitura_portal"):
        assert sql(cenario.engine, f"SELECT count(*) FROM {tabela}")[0][0] == 0  # noqa: S608
    assert not (cenario.tmp / "entregas").exists() and not (cenario.tmp / "listas").exists()
    assert cenario.avisos == [] and cenario.batidas == []


def test_ensaio_com_sessao_caida_tambem_conta_o_login_do_dia(cenario: Cenario) -> None:
    cenario.navegador(SESSAO_CAIDA)
    assert cenario.rodar("ezze", dry=True) == 0
    assert cenario.rodar("ezze", dry=True) == 1
    assert cenario.anotado().count("login") == 1
    assert cenario.leituras() == []


def test_ler_uma_ensaio_devolve_as_contagens(cenario: Cenario) -> None:
    cenario.navegador()
    sit, motivo, total, contagem = lt.ler_uma(
        cenario.engine, cenario.tenant, "ezze", Falsas(), None
    )
    assert (sit, motivo, total, contagem["novos"]) == ("concluida", None, 2, 1)
    assert isinstance(contagem, Counter)


def test_lista_fechada_tem_todos_os_motivos_do_navegador() -> None:
    """Motivo novo num leitor sem entrar na lista viraria resposta inválida."""
    fontes = "".join(Path(str(m.__file__)).read_text() for m in (listas, vistoria))
    levantados = set(re.findall(r'Falha(?:Lista|Vistoria)\("([a-z_]+)"', fontes))
    # do gravador ou da consulta de CNPJ da vistoria
    fora = {"chrome_ocupado", "papel_invalido", "tenant_inexistente", "cnpj_invalido_susep"}
    assert levantados - fora <= la.MOTIVOS_NAVEGADOR


def test_motivos_novos_tem_texto_na_tela() -> None:
    fonte = Path(lg.__file__).read_text() + Path(la.__file__).read_text()
    fonte += Path(lt.__file__).read_text()
    novos = set(re.findall(r'"((?:arquivo|navegador)_[a-z_]+|erro_inesperado)"', fonte))
    assert {"arquivo_ausente", "navegador_travado", "navegador_caiu"} <= novos
    assert novos <= _MOTIVOS_LEITURA.keys()
