"""#650: aviso de muitas fichas da Pottencial abertas em sequência. Só dados fictícios."""

import json
import logging
import uuid
from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import Connection, Engine, text

from app.cadastros import pottencial
from app.robos import avisos
from tests.conftest import criar_inquilino
from tests.test_producao_db import Pessoa

Enviados = list[str]


@pytest.fixture
def telegram(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[httpx.Client, Enviados]]:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-ficticio")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    textos: Enviados = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        textos.append(json.loads(pedido.content)["text"])
        return httpx.Response(200, json={"ok": True})

    with httpx.Client(transport=httpx.MockTransport(responder)) as cliente:
        yield cliente, textos


def pessoa(owner_engine: Engine, tenant: uuid.UUID, nome: str) -> Pessoa:
    return Pessoa(owner_engine, tenant, f"{nome}-{uuid.uuid4().hex[:8]}@exemplo.com", "comercial")


def abrir(owner_engine: Engine, quem: Pessoa, tenant: uuid.UUID, pedidos: int, ha: int = 1) -> None:
    with owner_engine.begin() as conn:
        for _ in range(pedidos):
            _registrar(conn, quem, tenant, uuid.uuid4(), ha)


def _registrar(
    conn: Connection, quem: Pessoa, tenant: uuid.UUID, pedido: uuid.UUID, ha: int
) -> None:
    conn.execute(
        text("""
            INSERT INTO auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, em)
            VALUES (:t, :u, 'abrir_pottencial', :p, now() - make_interval(mins => :ha))
        """),
        {"t": tenant, "u": quem.id, "p": pedido, "ha": ha},
    )


def fichas(textos: Enviados) -> Enviados:
    return [t for t in textos if "Pottencial" in t]


@pytest.fixture
def tenant(owner_engine: Engine, limpa_auth: None) -> uuid.UUID:
    return criar_inquilino(owner_engine, "Aviso Pottencial")


def test_nove_nao_avisa_e_dez_avisa_uma_vez(
    owner_engine: Engine, tenant: uuid.UUID, telegram: tuple[httpx.Client, Enviados]
) -> None:
    cliente, textos = telegram
    quem = pessoa(owner_engine, tenant, "um")
    abrir(owner_engine, quem, tenant, 9)
    avisos.verificar(owner_engine, cliente)
    assert fichas(textos) == []
    abrir(owner_engine, quem, tenant, 1)
    avisos.verificar(owner_engine, cliente)
    abrir(owner_engine, quem, tenant, 1)
    avisos.verificar(owner_engine, cliente)
    # texto inteiro: só quantidade, janela e onde está o registro, sem dado pessoal
    assert fichas(textos) == [
        "Cadastro: um usuário abriu a ficha da Pottencial de 10 pedidos diferentes em 60 "
        "minutos.\nQuem abriu e quando está registrado no banco; a tela Auditoria ainda não mostra."
    ]


def test_mesma_ficha_e_fora_da_janela_nao_contam(
    owner_engine: Engine, tenant: uuid.UUID, telegram: tuple[httpx.Client, Enviados]
) -> None:
    cliente, textos = telegram
    quem = pessoa(owner_engine, tenant, "um")
    pedido = uuid.uuid4()
    with owner_engine.begin() as conn:
        for _ in range(10):
            _registrar(conn, quem, tenant, pedido, 1)
    abrir(owner_engine, quem, tenant, 8)
    abrir(owner_engine, quem, tenant, 5, ha=62)
    avisos.verificar(owner_engine, cliente)
    assert fichas(textos) == []


def test_um_aviso_por_usuario_e_tenants_nao_se_somam(
    owner_engine: Engine, tenant: uuid.UUID, telegram: tuple[httpx.Client, Enviados]
) -> None:
    cliente, textos = telegram
    outro = criar_inquilino(owner_engine, "Outro")
    abrir(owner_engine, pessoa(owner_engine, tenant, "um"), tenant, 5)
    abrir(owner_engine, pessoa(owner_engine, outro, "dois"), outro, 5)
    avisos.verificar(owner_engine, cliente)
    assert fichas(textos) == []
    a, b = pessoa(owner_engine, tenant, "tres"), pessoa(owner_engine, tenant, "quatro")
    abrir(owner_engine, a, tenant, 10)
    abrir(owner_engine, b, tenant, 10)
    avisos.verificar(owner_engine, cliente)
    assert len(fichas(textos)) == 2
    with owner_engine.connect() as conn:
        registrados = conn.execute(
            text("SELECT tenant_id, chave FROM robo_avisos WHERE motivo = 'fichas_pottencial'")
        ).all()
    assert sorted(map(tuple, registrados)) == sorted([(tenant, str(a.id)), (tenant, str(b.id))])


def test_falha_na_leitura_nao_derruba_os_outros(
    owner_engine: Engine,
    telegram: tuple[httpx.Client, Enviados],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def quebrar(_: object) -> list[object]:
        raise RuntimeError("falha fictícia")

    depois: list[bool] = []
    monkeypatch.setattr(pottencial, "muitas_fichas", quebrar)

    def lembrar(*_: object) -> int:
        depois.append(True)
        return 0

    monkeypatch.setattr(avisos, "_lembrar_justos", lembrar)
    with caplog.at_level(logging.WARNING):
        avisos.verificar(owner_engine, telegram[0])
    assert depois == [True]
    assert "fichas da Pottencial falhou (RuntimeError)" in caplog.text


def test_segundo_aviso_so_depois_de_24_horas(
    owner_engine: Engine, tenant: uuid.UUID, telegram: tuple[httpx.Client, Enviados]
) -> None:
    cliente, textos = telegram
    abrir(owner_engine, pessoa(owner_engine, tenant, "um"), tenant, 10)
    avisos.verificar(owner_engine, cliente)
    for horas, total in ((23, 1), (25, 2)):
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE robo_avisos SET enviado_em = now() - make_interval(hours => :h)"
                    " WHERE motivo = 'fichas_pottencial'"
                ),
                {"h": horas},
            )
        avisos.verificar(owner_engine, cliente)
        assert len(fichas(textos)) == total


def test_rajada_antiga_sai_quando_o_telegram_volta(
    owner_engine: Engine, tenant: uuid.UUID, telegram: tuple[httpx.Client, Enviados]
) -> None:
    _, textos = telegram
    quem = pessoa(owner_engine, tenant, "um")
    abrir(owner_engine, quem, tenant, 10, ha=5 * 60)
    fora = httpx.MockTransport(lambda _: httpx.Response(500))
    with httpx.Client(transport=fora) as caido:
        avisos.verificar(owner_engine, caido)
    with owner_engine.connect() as conn:
        assert not conn.execute(
            text("SELECT 1 FROM robo_avisos WHERE motivo = 'fichas_pottencial'")
        ).all()
    avisos.verificar(owner_engine, telegram[0])
    assert len(fichas(textos)) == 1


def test_rajada_de_mais_de_24_horas_nao_avisa(
    owner_engine: Engine, tenant: uuid.UUID, telegram: tuple[httpx.Client, Enviados]
) -> None:
    abrir(owner_engine, pessoa(owner_engine, tenant, "um"), tenant, 10, ha=25 * 60)
    avisos.verificar(owner_engine, telegram[0])
    assert fichas(telegram[1]) == []


def test_falha_nas_outras_etapas_nao_cala_este_aviso(
    owner_engine: Engine,
    tenant: uuid.UUID,
    telegram: tuple[httpx.Client, Enviados],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    abrir(owner_engine, pessoa(owner_engine, tenant, "um"), tenant, 10)
    monkeypatch.setattr(avisos, "RECENTES", text("SELECT 1 / 0"))
    assert avisos.verificar(owner_engine, telegram[0]) == 1
    assert len(fichas(telegram[1])) == 1
