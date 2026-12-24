# ruff: noqa: F811, E402
"""Lembrete do último corte da Justos (#430, item 3). Só dados fictícios, PostgreSQL com RLS."""

import os
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import Engine

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos import lembrete, rotas
from app.robos import avisos
from tests.test_justos_coleta_db import portal  # noqa: F401
from tests.test_justos_db import sql
from tests.test_justos_dois_meses_db import lancar_manual
from tests.test_justos_fechamento_db import Cenario
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401

EMISSOES = {"a": (date(2026, 12, 10), "10.00", 10)}
TERCEIRO = date(2026, 12, 29)  # 29, 30 e 31 são os 3 últimos dias úteis


@pytest.fixture
def pendente(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> Cenario:
    """Dezembro/2026 lido e ainda não publicado."""
    c = Cenario(owner_engine, time_a, portal, monkeypatch)
    assert c.coletar(date(2026, 12, 22), EMISSOES) is True
    return c


def ver(c: Cenario, dia: date, time: Time | None = None, quem: str = "editor") -> int:
    c.mp.setattr(rotas, "hoje_sp", lambda: dia)
    r = (time or c.time).cliente(quem).get("/justos/renda/lembrete")
    assert r.status_code == 200, r.text
    return int(r.json()["pendentes"])


def na_tela(c: Cenario) -> list[str]:
    """O que a tela da Justos usa para dizer "Falta publicar nas Metas"."""
    r = c.time.cliente("editor").get(f"/justos/renda?usuario_id={c.time.ids['lia']}")
    return list(r.json()["vigente"]["competencias_pendentes"])


@pytest.mark.parametrize(
    "dia,dentro",
    [
        (date(2026, 12, 24), False),
        (date(2026, 12, 25), False),
        (date(2026, 12, 28), False),  # 4º último
        (TERCEIRO, True),
        (date(2026, 12, 31), True),  # último
        (date(2029, 12, 26), False),
        (date(2029, 12, 27), True),  # o fim de semana não conta
        (date(2029, 12, 29), False),  # sábado
        (date(2029, 12, 31), True),
        (date(2027, 3, 26), False),  # Sexta Santa
        (date(2027, 3, 29), True),
    ],
)
def test_janela(dia: date, dentro: bool) -> None:
    assert lembrete.na_janela(dia) is dentro


def test_pendente_publicado_e_permissao(pendente: Cenario) -> None:
    c = pendente
    assert na_tela(c) == ["2026-12-01"]
    assert ver(c, date(2026, 12, 28)) == 0
    assert ver(c, TERCEIRO) == 1
    for quem in ("lia", "davi"):
        assert ver(c, TERCEIRO, quem=quem) == 0
    # Sem acesso às Metas: 403, que a tela inicial silencia.
    assert c.time.cliente("gestor").get("/justos/renda/lembrete").status_code == 403
    assert c.publicar() == 200
    assert na_tela(c) == []
    assert ver(c, TERCEIRO) == 0
    # A automática, ligada pela publicação, publica a leitura seguinte: nenhum aviso.
    assert c.coletar(date(2026, 12, 23), EMISSOES | {"b": (date(2026, 12, 22), "5.00", 1)})
    assert na_tela(c) == [] and ver(c, TERCEIRO) == 0


def test_lancamento_manual_bloqueia_e_segue_avisando(pendente: Cenario) -> None:
    c = pendente
    lancar_manual(c)
    assert c.publicar() == 409  # o único mês aberto fica de fora
    assert na_tela(c) == ["2026-12-01"]
    assert ver(c, TERCEIRO) == 1


def test_inquilinos_isolados(pendente: Cenario, time_b: Time) -> None:
    assert ver(pendente, TERCEIRO, time_b) == 0
    assert ver(pendente, TERCEIRO) == 1


def test_telegram_um_por_dia_sem_dados(pendente: Cenario, time_b: Time) -> None:
    c = pendente
    c.mp.setenv("TELEGRAM_BOT_TOKEN", "token-ficticio")
    c.mp.setenv("TELEGRAM_CHAT_ID", "1")
    textos: list[str] = []
    status = 500

    def responder(request: httpx.Request) -> httpx.Response:
        textos.append(request.content.decode())
        return httpx.Response(status)

    cliente = httpx.Client(transport=httpx.MockTransport(responder))

    def rodar(dia: int, hora: int = 9) -> int:
        agora = datetime(2026, 12, dia, hora, tzinfo=avisos.FUSO)
        return avisos._lembrar_justos(c.engine, cliente, agora)

    assert rodar(28) == 0 and textos == []
    assert rodar(29) == 0  # falhou: nada registrado
    status = 200
    assert rodar(29) == 1
    assert rodar(29, 23) == 0
    assert rodar(30) == 1
    assert len(textos) == 3
    assert "1 titular(es)" in textos[-1] and "/producao/justos" in textos[-1]
    assert str(c.time.ids["lia"]) not in textos[-1] and "@exemplo" not in textos[-1]
    donos = sql(c.engine, "SELECT tenant_id FROM robo_avisos WHERE motivo='justos_publicar'")
    assert [UUID(str(d[0])) for d in donos] == [c.time.tenant] * 2
    assert c.publicar() == 200
    assert rodar(31) == 0


def test_telegram_dois_inquilinos_e_fuso(
    pendente: Cenario, time_b: Time, owner_engine: Engine, portal: Any
) -> None:
    c = pendente
    b = Cenario(owner_engine, time_b, portal, c.mp)
    assert b.coletar(date(2026, 12, 22), EMISSOES) is True
    c.mp.setenv("TELEGRAM_BOT_TOKEN", "token-ficticio")
    c.mp.setenv("TELEGRAM_CHAT_ID", "1")
    textos: list[str] = []

    def responder(request: httpx.Request) -> httpx.Response:
        textos.append(request.content.decode())
        return httpx.Response(200)

    cliente = httpx.Client(transport=httpx.MockTransport(responder))
    # 29/12 em UTC ainda é 28/12 em São Paulo
    assert avisos._lembrar_justos(c.engine, cliente, datetime(2026, 12, 29, 2, tzinfo=UTC)) == 0
    # e 01/01 em UTC ainda é 31/12
    virada = datetime(2027, 1, 1, 2, tzinfo=UTC)
    assert avisos._lembrar_justos(c.engine, cliente, virada) == 2
    assert len(textos) == 2 and all("1 titular(es)" in t for t in textos)
    assert avisos._lembrar_justos(c.engine, cliente, virada) == 0
    donos = sql(c.engine, "SELECT tenant_id FROM robo_avisos WHERE motivo='justos_publicar'")
    assert {UUID(str(d[0])) for d in donos} == {c.time.tenant, time_b.tenant}


def test_falha_no_lembrete_nao_segura_os_outros_avisos(
    owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    chamados: list[str] = []

    def falhar(*_: Any) -> int:
        raise RuntimeError

    def vinculos(*_: Any) -> int:
        chamados.append("vinculos")
        return 0

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-ficticio")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(avisos, "pendentes", falhar)
    monkeypatch.setattr(avisos, "_avisar_pendencias", vinculos)
    assert avisos.verificar(owner_engine) == 0
    assert chamados == ["vinculos"]
