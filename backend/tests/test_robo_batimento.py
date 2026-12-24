"""Batimento durante a execução (spec 047, regra 13): só o próprio trabalho bate."""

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


def test_passo_so_atualiza_a_presenca(owner_engine: Engine) -> None:
    def linha() -> Any:
        with owner_engine.connect() as conn:
            return conn.execute(
                text("SELECT * FROM robo_batimentos WHERE robo = 'excelsior'")
            ).one_or_none()

    @batimento.durante("excelsior")
    def executar(_engine: Engine) -> None:
        batimento.passo()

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
