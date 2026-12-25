"""Spec 057, parte 2: guarda da conexão dos robôs e o ponto único que a escolhe."""

import importlib
import inspect
import re
import traceback
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from app.db import PAPEL_SQL, Papel, confere_papel_robo, make_robo_engine
from app.robos import conexao

SENHA = "senha-ficticia"
HOST = "host-ficticio.invalid"
# Socket inexistente: falha na hora, sem rede; a pasta faz o papel do host.
URL_FALHA = f"postgresql://crm_robo:{SENHA}@/ficticio?host=/{HOST}&connect_timeout=2"
SERVICOS = [
    "app.robos.excelsior",
    "app.robos.canario",
    "app.robos.suhai",
    "app.robos.youse",
    "app.robos.bradesco_cadastro",
    "app.robos.mapfre",
    "app.robos.metlife_worker",
    "app.robos.avisos",
    "app.cadastros.leitura_portais",
    "app.cadastros.vistoria",
    "app.cadastros.listas",
]


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch: pytest.MonkeyPatch) -> None:
    for nome in ("CRM_ROBO_PAPEL", "MIGRATION_DATABASE_URL"):
        monkeypatch.delenv(nome, raising=False)


def _recusa(capsys: pytest.CaptureFixture[str], *proibidos: str) -> str:
    """O processo termina com código 2 e nada impresso nem encadeado traz a conexão."""
    with pytest.raises(SystemExit) as saida:
        # a URL do dono é oferecida de propósito: não pode haver volta automática
        conexao.abrir_engine("postgresql://crm_owner@localhost/ficticio")
    assert saida.value.code == 2
    assert saida.value.__cause__ is None and saida.value.__context__ is None
    captura = capsys.readouterr()
    assert captura.out == ""
    for trecho in proibidos:
        assert trecho not in captura.err
    return captura.err


# --- papel ---


def _papel(**mudar: Any) -> Papel:
    base = Papel("crm_robo", False, False, False, False, False, False, False, False, False)
    return base._replace(**mudar)


def test_papel_do_robo_aceito() -> None:
    confere_papel_robo(_papel())


@pytest.mark.parametrize(
    "mudar",
    [
        {"rolname": "crm_owner"},
        {"rolname": "crm_app"},
        {"superuser": True},
        {"bypassrls": True},
        {"createdb": True},
        {"createrole": True},
        {"inherit": True},
        {"dono_public": True},
        {"membro_outro": True},
        {"login_proprio": False},
    ],
)
def test_papel_do_robo_recusado(mudar: dict[str, Any]) -> None:
    with pytest.raises(RuntimeError, match="^Conexão do robô recusada"):
        confere_papel_robo(_papel(**mudar))


def test_consulta_do_papel_ve_participacao_e_set_role(owner_engine: Engine) -> None:
    """O dono do banco participa de pg_database_owner: serve de prova sem o crm_robo local."""
    with owner_engine.connect() as conn:
        dono = Papel(*conn.execute(text(PAPEL_SQL)).one())
        conn.execute(text("SET LOCAL ROLE pg_database_owner"))
        trocado = Papel(*conn.execute(text(PAPEL_SQL)).one())
    assert (dono.membro_outro, dono.login_proprio) == (True, True)
    assert (trocado.rolname, trocado.login_proprio) == ("pg_database_owner", False)


# --- seletor ---


@pytest.mark.parametrize("papel", [None, "crm_owner"])
def test_caminho_do_dono_igual_ao_de_hoje(
    papel: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    if papel:
        monkeypatch.setenv("CRM_ROBO_PAPEL", papel)
    monkeypatch.setenv("ROBO_DATABASE_URL", URL_FALHA)  # ignorada
    chamadas: list[tuple[Any, ...]] = []
    monkeypatch.setattr(conexao, "create_engine", lambda *a, **k: chamadas.append((a, k)))
    monkeypatch.setattr(conexao, "make_robo_engine", lambda _: pytest.fail("usou crm_robo"))
    conexao.abrir_engine("postgresql://crm_owner@localhost/ficticio")
    assert chamadas == [
        (("postgresql+psycopg://crm_owner@localhost/ficticio",), {"hide_parameters": True})
    ]
    assert conexao.abrir_engine(None) is None
    assert conexao.abrir_engine("") is None


@pytest.mark.parametrize("papel", ["", "CRM_ROBO", "crm_app", URL_FALHA])
def test_seletor_invalido(
    papel: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CRM_ROBO_PAPEL", papel)
    assert "CRM_ROBO_PAPEL inválido" in _recusa(capsys, SENHA, HOST)


@pytest.mark.parametrize("url", [None, ""])
def test_crm_robo_sem_url(
    url: str | None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CRM_ROBO_PAPEL", "crm_robo")
    monkeypatch.delenv("ROBO_DATABASE_URL", raising=False)
    if url is not None:
        monkeypatch.setenv("ROBO_DATABASE_URL", url)
    assert "ROBO_DATABASE_URL não definida" in _recusa(capsys)


@pytest.mark.parametrize("nome", ["MIGRATION_DATABASE_URL", "migration_database_url"])
@pytest.mark.parametrize("valor", ["", f"postgresql://crm_owner:{SENHA}@{HOST}/ficticio"])
def test_crm_robo_com_a_credencial_do_dono_no_processo(
    nome: str, valor: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CRM_ROBO_PAPEL", "crm_robo")
    monkeypatch.setenv("ROBO_DATABASE_URL", URL_FALHA)
    monkeypatch.setenv(nome, valor)
    assert "retire MIGRATION_DATABASE_URL" in _recusa(capsys, SENHA, HOST)


@pytest.mark.parametrize(
    "url",
    [
        URL_FALHA,
        f"postgresql://crm_robo:{SENHA}@{HOST}:porta/ficticio",
        f"{SENHA} {HOST}",
        f"postgresql://crm_robo:{SENHA}@/ficticio?host=/{HOST}&opcao_inexistente={SENHA}",
    ],
)
def test_url_invalida_nao_vaza(
    url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CRM_ROBO_PAPEL", "crm_robo")
    monkeypatch.setenv("ROBO_DATABASE_URL", url)
    assert _recusa(capsys, SENHA, HOST) == "ROBO_DATABASE_URL: falha ao conectar\n"


def test_queda_depois_da_subida_nao_vaza_no_traceback() -> None:
    engine = make_robo_engine(URL_FALHA)
    with pytest.raises(OperationalError) as erro:
        engine.connect()
    inteiro = "".join(traceback.format_exception(erro.value))
    assert "falha ao conectar" in inteiro
    assert SENHA not in inteiro and HOST not in inteiro


# --- com banco ---


def test_papel_do_dono_na_url_do_robo_e_recusado(
    migration_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CRM_ROBO_PAPEL", "crm_robo")
    monkeypatch.setenv("ROBO_DATABASE_URL", migration_url)
    assert "Conexão do robô recusada: papel 'crm_owner'" in _recusa(capsys, migration_url)


def test_sobe_como_crm_robo(robo_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """Papel de verdade: só no CI; aqui a fixture pula e diz o motivo."""
    monkeypatch.setenv("CRM_ROBO_PAPEL", "crm_robo")
    monkeypatch.setenv("ROBO_DATABASE_URL", robo_engine.url.render_as_string(hide_password=False))
    engine = conexao.abrir_engine(None)
    assert engine is not None
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT current_user")) == "crm_robo"
    finally:
        engine.dispose()


# --- serviços ---


@pytest.mark.parametrize("nome", SERVICOS)
def test_servico_nao_monta_conexao_por_fora(nome: str) -> None:
    fonte = Path(inspect.getfile(importlib.import_module(nome))).read_text(encoding="utf-8")
    assert "abrir_engine(" in fonte
    assert not re.search(r"\bcreate_engine\b", fonte)


def _main(nome: str, monkeypatch: pytest.MonkeyPatch) -> Any:
    modulo = importlib.import_module(nome)
    monkeypatch.setattr(
        modulo,
        "get_settings",
        lambda: SimpleNamespace(migration_database_url=None, app_env="test"),
    )
    monkeypatch.setattr("sys.argv", ["robo"])
    return modulo.main


@pytest.mark.parametrize("nome", SERVICOS[:8])
def test_robo_sem_url_do_dono_sai_com_2_como_hoje(
    nome: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _main(nome, monkeypatch)() == 2


@pytest.mark.parametrize("nome", SERVICOS[:8])
def test_robo_nao_sobe_com_configuracao_recusada(
    nome: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CRM_ROBO_PAPEL", "crm_robo")
    monkeypatch.setenv("ROBO_DATABASE_URL", URL_FALHA)
    with pytest.raises(SystemExit) as saida:
        _main(nome, monkeypatch)()
    assert saida.value.code == 2
    assert capsys.readouterr().err == "ROBO_DATABASE_URL: falha ao conectar\n"


def test_zurich_nao_sobe_com_configuracao_recusada(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from bot_zurich.preparar_schmid import main

    monkeypatch.setenv("CRM_ROBO_PAPEL", "crm_robo")
    monkeypatch.setenv("ROBO_DATABASE_URL", URL_FALHA)
    monkeypatch.setattr("sys.argv", ["robo", "--habilitar-ia"])
    with pytest.raises(SystemExit) as saida:
        main()
    assert saida.value.code == 2
    assert capsys.readouterr().err == "ROBO_DATABASE_URL: falha ao conectar\n"


def test_comandos_manuais_nao_sobem_com_configuracao_recusada(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import cli
    from app.cadastros import leitura_portais, listas, vistoria

    monkeypatch.setenv("CRM_ROBO_PAPEL", "crm_robo")
    monkeypatch.setenv("ROBO_DATABASE_URL", URL_FALHA)
    chamadas: list[Callable[[], int]] = [
        lambda: leitura_portais.leitura_portais_cli(None, "t", None, True),
        lambda: vistoria.vistoria_cli(None, "youse", "t", True, None, 0),
        lambda: listas.listas_cli(None, "ezze", "t", True, lambda *_: 0),
        lambda: cli.baixar_documentos_legados_cli(1, 0),
    ]
    for chamada in chamadas:
        with pytest.raises(SystemExit) as saida:
            chamada()
        assert saida.value.code == 2


def test_so_o_ponto_unico_le_as_variaveis_do_robo() -> None:
    app = Path(conexao.__file__).parents[1]
    leem = {
        p.relative_to(app).as_posix()
        for p in app.rglob("*.py")
        if re.search(r"environ.*(CRM_ROBO_PAPEL|ROBO_DATABASE_URL)", p.read_text(encoding="utf-8"))
    }
    assert leem == {"robos/conexao.py"}
