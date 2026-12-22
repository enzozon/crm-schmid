"""Contrato de entrada da produção MAPFRE com dados fictícios."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.producao.mapfre_schemas import ColetaMapfre


def pacote(*, valor: int = 1_000, estado: str = "completa") -> dict[str, Any]:
    return {
        "versao": 1,
        "escopo": "todos",
        "execucao_id": str(uuid4()),
        "coletado_em": datetime(2026, 2, 20, 18, tzinfo=UTC).isoformat(),
        "estado": estado,
        "inicio": "2026-02-01",
        "fim": "2026-02-18",
        "propostas_portal": 2 if estado == "parcial" else 1,
        "linhas_verificadas": 1,
        "fora_periodo": 0,
        "apolices_distintas": 1,
        "premio_liquido_centavos": valor,
        "dias": {"2026-02-08": {"emissoes": 1, "premio_liquido_centavos": valor}},
    }


def test_aceita_coleta_completa_parcial_e_vazia() -> None:
    assert ColetaMapfre.model_validate(pacote()).estado == "completa"
    assert ColetaMapfre.model_validate(pacote(estado="parcial")).estado == "parcial"
    dados = pacote() | {
        "propostas_portal": 0,
        "linhas_verificadas": 0,
        "apolices_distintas": 0,
        "premio_liquido_centavos": 0,
        "dias": {},
    }
    assert ColetaMapfre.model_validate(dados).dias == {}


@pytest.mark.parametrize(
    "alteracoes",
    [
        {"propostas_portal": 2},
        {"linhas_verificadas": 2},
        {"premio_liquido_centavos": 9_999},
        {"premio_liquido_centavos": 1000.0},
        {"inicio": "2026-02-02"},
        {"fim": "2026-03-01"},
        {"escopo": "corretora"},
        {"apolices_distintas": 0},
        {"fora_periodo": 1},
        {"dias": {"2026-02-25": {"emissoes": 1, "premio_liquido_centavos": 1_000}}},
    ],
)
def test_recusa_posicao_sem_cobertura_ou_conciliacao(alteracoes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ColetaMapfre.model_validate(pacote() | alteracoes)
