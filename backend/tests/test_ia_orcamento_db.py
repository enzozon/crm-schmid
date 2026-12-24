"""Migração 0098 (spec 048): o orçamento por uso não muda a extração nem o painel de gasto."""

import json
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.ia import orcamento
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import equipe as equipe
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import par as par


def _linhas(owner_engine: Engine, colunas: str) -> list[tuple[Any, ...]]:
    with owner_engine.connect() as conn:
        return [
            tuple(linha)
            for linha in conn.execute(
                text(f"SELECT {colunas} FROM orcamento_ia ORDER BY {colunas}")
            )
        ]


def test_0098_sobe_desce_e_sobe_com_linhas(
    par: str, tenant: uuid.UUID, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO orcamento_ia (tenant_id, mes, teto, reservado) VALUES"
                " (:t, '2026-11-01', 20, 3.5), (:t, '2026-12-01', 20, 1.25)"
            ),
            {"t": tenant},
        )
        conn.execute(
            text(
                "INSERT INTO robo_execucoes (tenant_id, par_id, recuperacoes)"
                " VALUES (:t, :p, CAST(:r AS jsonb))"
            ),
            {"t": tenant, "p": par, "r": json.dumps([{"passo": "empresa"}])},
        )
    antes = _linhas(owner_engine, "mes, teto, reservado")
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    recusa = _alembic("downgrade", "0093")
    assert recusa.returncode != 0 and "0098 recusado" in recusa.stderr
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE robo_execucoes SET recuperacoes = NULL"))
    try:
        desce = _alembic("downgrade", "0093")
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
        mes = orcamento.reservar(s, tenant, um, um, "recuperacao")
        assert mes is not None
        orcamento.acertar(s, tenant, mes, um, Decimal("0.25"), "recuperacao")
    assert _linhas(owner_engine, "uso, reservado") == [
        ("extracao", dois),
        ("recuperacao", Decimal("0.25")),
    ]


def test_app_segue_sem_ler_as_colunas_novas(app_engine: Engine) -> None:
    for sql in ("SELECT uso FROM orcamento_ia", "SELECT recuperacoes FROM robo_execucoes"):
        with app_engine.connect() as conn, pytest.raises(ProgrammingError):
            conn.execute(text(sql))
