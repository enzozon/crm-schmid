"""Migração 0098 (spec 048): o orçamento por uso não muda a extração nem o painel de gasto."""

import threading
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.ia import orcamento
from app.robos import avisos, gasto_ia
from tests.test_cadastro_db import _alembic
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites


def _linhas(owner_engine: Engine, colunas: str) -> list[tuple[Any, ...]]:
    with owner_engine.connect() as conn:
        return [
            tuple(linha)
            for linha in conn.execute(
                text(f"SELECT {colunas} FROM orcamento_ia ORDER BY {colunas}")
            )
        ]


def test_0098_sobe_desce_e_sobe_com_linhas(
    tenant: uuid.UUID, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO orcamento_ia (tenant_id, mes, teto, reservado) VALUES"
                " (:t, '2026-11-01', 20, 3.5), (:t, '2026-12-01', 20, 1.25)"
            ),
            {"t": tenant},
        )
    antes = _linhas(owner_engine, "mes, teto, reservado")
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO orcamento_ia (tenant_id, mes, uso, teto, reservado)"
                " VALUES (:t, '2026-12-01', 'diagnostico', 20, 1)"
            ),
            {"t": tenant},
        )
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    recusa = _alembic("downgrade", "0104")
    assert recusa.returncode != 0 and "0098 recusado" in recusa.stderr
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM orcamento_ia WHERE uso = 'diagnostico'"))
    try:
        desce = _alembic("downgrade", "0104")
        assert desce.returncode == 0, desce.stderr
        assert _linhas(owner_engine, "mes, teto, reservado") == antes
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert _linhas(owner_engine, "mes, teto, reservado") == antes
    assert {uso for (uso,) in _linhas(owner_engine, "uso")} == {"extracao"}


def test_usos_tem_tetos_separados(tenant: uuid.UUID, owner_engine: Engine) -> None:
    um, dois = Decimal(1), Decimal(2)
    with Session(owner_engine) as s, s.begin():
        assert orcamento.reservar(s, tenant, dois, dois)
        assert orcamento.reservar(s, tenant, um, dois) is None
        mes = orcamento.reservar(s, tenant, um, um, "diagnostico")
        assert mes is not None
        orcamento.acertar(s, tenant, mes, um, Decimal("0.25"), "diagnostico")
    assert _linhas(owner_engine, "uso, reservado, liquidado") == [
        ("diagnostico", Decimal("0.25"), Decimal("0.25")),
        ("extracao", dois, Decimal(0)),  # reserva aberta ainda não é gasto
    ]


def test_app_segue_sem_ler_as_colunas_novas(app_engine: Engine) -> None:
    for tabela, coluna in (
        ("orcamento_ia", "uso"),
        ("orcamento_ia", "liquidado"),
    ):
        with app_engine.connect() as conn, pytest.raises(ProgrammingError) as erro:
            conn.execute(text(f"SELECT {coluna} FROM {tabela}"))
        # 42501 é falta de permissão; coluna ausente seria 42703
        assert getattr(erro.value.orig, "sqlstate", None) == "42501", coluna


# --- gasto da IA dos robôs (spec 048, regra 9) ---


def _gastar(owner_engine: Engine, tenant: uuid.UUID, reservado: str, liquidado: str) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO orcamento_ia (tenant_id, mes, uso, teto, reservado, liquidado) VALUES"
                " (:t, date_trunc('month', now())::date, 'diagnostico', 20, :r, :l)"
            ),
            {"t": tenant, "r": reservado, "l": liquidado},
        )


@pytest.fixture
def telegram(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-ficticio")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    estado: dict[str, Any] = {"no_ar": True, "textos": []}

    def enviar(texto: str, cliente: Any = None) -> bool:
        if estado["no_ar"]:
            estado["textos"].append(texto)
        return bool(estado["no_ar"])

    monkeypatch.setattr(avisos, "enviar", enviar)
    return estado


def test_reservas_simultaneas_no_fim_do_saldo(tenant: uuid.UUID, owner_engine: Engine) -> None:
    """Duas chamadas ao mesmo tempo, saldo para uma: só uma reserva."""
    _gastar(owner_engine, tenant, "19.95", "19.95")
    barreira = threading.Barrier(2)
    abertas: list[bool] = []

    def abrir() -> None:
        barreira.wait()
        with Session(owner_engine) as s, s.begin():
            abertas.append(gasto_ia.reservar(s, tenant, Decimal("0.03")) is not None)

    threads = [threading.Thread(target=abrir) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(abertas) == [False, True]
    assert _linhas(owner_engine, "reservado") == [(Decimal("19.98"),)]


def test_aviso_de_80_por_cento_sai_uma_vez_no_mes(
    tenant: uuid.UUID, owner_engine: Engine, telegram: dict[str, Any]
) -> None:
    _gastar(owner_engine, tenant, "19", "15.99")  # chamadas em curso não contam para o aviso
    assert not gasto_ia.avisar_limite(owner_engine, tenant)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE orcamento_ia SET liquidado = 16"))
    telegram["no_ar"] = False
    assert not gasto_ia.avisar_limite(owner_engine, tenant)  # Telegram fora: tenta de novo
    telegram["no_ar"] = True
    assert gasto_ia.avisar_limite(owner_engine, tenant)
    with owner_engine.begin() as conn:  # nem passada a hora de silêncio dos outros avisos
        conn.execute(text("UPDATE robo_avisos SET enviado_em = enviado_em - interval '3 hours'"))
    assert not gasto_ia.avisar_limite(owner_engine, tenant)
    assert len(telegram["textos"]) == 1 and "80%" in telegram["textos"][0]


def test_aviso_vale_para_o_mes_da_reserva(
    tenant: uuid.UUID, owner_engine: Engine, telegram: dict[str, Any]
) -> None:
    """A chamada começa num mês e acerta no seguinte: vale o mês em que o gasto entrou."""
    _gastar(owner_engine, tenant, "16", "15.9995")
    with owner_engine.begin() as conn:
        mes = conn.execute(
            text("UPDATE orcamento_ia SET mes = (mes - interval '1 month')::date RETURNING mes")
        ).scalar_one()
    assert not gasto_ia.avisar_limite(owner_engine, tenant)  # o mês corrente está vazio
    reserva = gasto_ia.Reserva(tenant, mes, Decimal("0.01"))
    with Session(owner_engine) as s, s.begin():
        gasto_ia.acertar(s, reserva, Decimal("0.001"))
    gasto_ia.avisar_acerto(owner_engine, reserva, Decimal("0.001"))
    assert len(telegram["textos"]) == 1 and "80%" in telegram["textos"][0]


def test_uso_acima_da_reserva_entra_inteiro_e_avisa(
    tenant: uuid.UUID, owner_engine: Engine, telegram: dict[str, Any]
) -> None:
    _gastar(owner_engine, tenant, "19.9", "19.9")
    with Session(owner_engine) as s, s.begin():
        reserva = gasto_ia.reservar(s, tenant, Decimal("0.03"))
        assert reserva is not None
        gasto_ia.acertar(s, reserva, Decimal("2"))
    gasto_ia.avisar_acerto(owner_engine, reserva, Decimal("2"))
    assert _linhas(owner_engine, "reservado, liquidado") == [(Decimal("21.9"), Decimal("21.9"))]
    assert len(telegram["textos"]) == 2 and "passou do custo previsto" in telegram["textos"][0]
    with Session(owner_engine) as s, s.begin():  # sem saldo, a próxima não sai
        assert gasto_ia.reservar(s, tenant, Decimal("0.03")) is None
