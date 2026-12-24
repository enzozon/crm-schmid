"""Batimento durante a execução (spec 047, regra 13): só o próprio trabalho bate."""

import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, text

from app.robos import batimento


@pytest.fixture
def engine() -> Iterator[Engine]:
    banco = create_engine("sqlite://")
    yield banco
    banco.dispose()


def test_robo_travado_nao_bate(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    batidas: list[str] = []
    monkeypatch.setattr(batimento, "presenca", lambda _e, robo: batidas.append(robo))

    @batimento.durante("suhai")
    def executar(_engine: Engine) -> None:
        assert batidas == []  # começar não bate: a fila vazia também passa por aqui
        etapas = batimento.Passos()
        etapas.append("abrir")
        etapas.append("preencher")
        assert batidas == ["suhai"] * 2 and etapas == ["abrir", "preencher"]
        # travado dentro do passo: nenhuma thread bate por ele
        assert threading.active_count() == threads
        time.sleep(0.05)
        assert batidas == ["suhai"] * 2

    threads = threading.active_count()
    executar(engine)
    batimento.passo()  # fora da execução não há de quem bater
    assert batidas == ["suhai"] * 2


def test_batimento_que_falha_nao_muda_a_execucao(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fora(*_args: Any) -> None:
        raise RuntimeError("detalhe do banco")

    monkeypatch.setattr(batimento, "presenca", fora)

    @batimento.durante("youse")
    def executar(_engine: Engine) -> str:
        batimento.passo()
        return "enviado"

    assert executar(engine) == "enviado"
    assert "RuntimeError" in caplog.text and "detalhe do banco" not in caplog.text


def test_engine_por_posicao_ou_por_nome(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    usados: list[Engine] = []
    monkeypatch.setattr(batimento, "presenca", lambda e, _robo: usados.append(e))

    @batimento.durante("excelsior")
    def executar(engine: Engine, extra: int) -> int:
        batimento.passo()
        return extra

    assert executar(engine, 1) == 1
    assert executar(engine, extra=2) == 2
    assert executar(engine=engine, extra=3) == 3
    assert usados == [engine] * 3


def _passo_cronometrado(engine: Engine) -> float:
    @batimento.durante("suhai")
    def executar(_engine: Engine) -> str:
        batimento.passo()
        return "seguiu"

    inicio = time.monotonic()
    assert executar(engine) == "seguiu"
    return time.monotonic() - inicio


def test_batida_presa_na_trava_solta_o_robo(
    owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    batimento.bater(owner_engine, "suhai", "ok")
    with owner_engine.connect() as conn:
        prazos = conn.execute(text("SHOW statement_timeout")).scalar_one()
    with owner_engine.begin() as trava:
        trava.execute(text("SELECT 1 FROM robo_batimentos WHERE robo = 'suhai' FOR UPDATE"))
        assert 1 < _passo_cronometrado(owner_engine) < 5
    assert "batimento falhou" in caplog.text
    with owner_engine.connect() as conn:  # as consultas do robô ficam com o prazo de sempre
        assert conn.execute(text("SHOW statement_timeout")).scalar_one() == prazos


def test_banco_que_nao_responde_solta_o_robo(caplog: pytest.LogCaptureFixture) -> None:
    with socket.create_server(("127.0.0.1", 0)) as mudo:  # aceita a conexão e nunca responde
        porta = mudo.getsockname()[1]
        banco = create_engine(f"postgresql+psycopg://ninguem@127.0.0.1:{porta}/nada")
        assert 1 < _passo_cronometrado(banco) < 5
        banco.dispose()
    assert "batimento falhou" in caplog.text


def test_passo_so_atualiza_a_presenca(owner_engine: Engine) -> None:
    def linha() -> Any:
        with owner_engine.connect() as conn:
            return conn.execute(
                text("SELECT * FROM robo_batimentos WHERE robo = 'excelsior'")
            ).one_or_none()

    @batimento.durante("excelsior")
    def executar(_engine: Engine) -> None:
        batimento.passo()

    with owner_engine.begin() as conn:  # o teste se repete no mesmo banco
        conn.execute(text("DELETE FROM robo_batimentos WHERE robo = 'excelsior'"))
    executar(owner_engine)  # o primeiro ponto da história do robô
    primeira = linha()
    assert primeira is not None and primeira.resultado == "ok"
    batimento.bater(owner_engine, "excelsior", "erro", primeira.ultimo_em)
    antes = linha()
    executar(owner_engine)
    depois = linha()
    assert depois.ultimo_em > antes.ultimo_em
    assert depois.resultado == "erro" and depois.proxima_em == antes.proxima_em
    assert depois.resultado_desde == antes.resultado_desde
