from copy import deepcopy
from typing import Any

import pytest
from pydantic import ValidationError

from app.justos.schemas import PacoteJustos


def pacote() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "insurer": "justos",
        "unit": "BRL_cent",
        "concept": "premio_liquido_por_emissao",
        "generated_at": "2026-02-01T12:00:00Z",
        "start": "2026-01-01",
        "end": "2026-01-31",
        "manifest_sha256": "a" * 64,
        "financial_snapshot_sha256": "b" * 64,
        "state": "conferencia",
        "coverage": "nao_homologada",
        "blockers": {
            "documents": 1,
            "unlinked_movements": 0,
            "source_absences": 0,
            "technical_errors": 0,
        },
        "days": [
            {"date": "2026-01-02", "premium_cents": 10000, "adjustment_cents": 0, "documents": 1}
        ],
        "months": [
            {
                "month": "2026-01-01",
                "premium_cents": 10000,
                "adjustment_cents": 0,
                "documents": 1,
                "movement_cents": 1000,
                "movement_rows": 1,
                "commission_csv_cents": None,
                "commission_panel_cents": 50,
                "commission_provisional": True,
            }
        ],
    }


def test_separate_emission_movement_and_missing_commission() -> None:
    p = PacoteJustos.model_validate(pacote())
    assert p.months[0].premium_cents == 10000
    assert p.months[0].movement_cents == 1000
    assert p.months[0].commission_csv_cents is None
    assert p.ready is False


@pytest.mark.parametrize("value", [100.0, "100", True, -1, 100_000_000_01])
def test_only_exact_integer_cents(value: object) -> None:
    p = pacote()
    p["days"][0]["premium_cents"] = value
    with pytest.raises(ValidationError):
        PacoteJustos.model_validate(p)


@pytest.mark.parametrize(
    "change",
    ["sum", "duplicate_day", "duplicate_month", "outside", "missing_month", "personal_data"],
)
def test_inconsistent_or_extra_payload_is_rejected(change: str) -> None:
    p = deepcopy(pacote())
    if change == "sum":
        p["months"][0]["premium_cents"] += 1
    if change == "duplicate_day":
        p["days"] *= 2
    if change == "duplicate_month":
        p["months"] *= 2
    if change == "outside":
        p["days"][0]["date"] = "2025-12-31"
    if change == "missing_month":
        p["months"] = []
    if change == "personal_data":
        p["cpf"] = "00000000000"
    with pytest.raises(ValidationError):
        PacoteJustos.model_validate(p)


def test_homologation_cannot_hide_pending_documents() -> None:
    p = pacote()
    p.update(state="homologado", coverage="homologada")
    with pytest.raises(ValidationError):
        PacoteJustos.model_validate(p)
    p["blockers"]["documents"] = 0
    assert PacoteJustos.model_validate(p).ready is True


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("start", 1767225600),
        ("end", "2026-01-31T00:00:00"),
        ("generated_at", 1767225600),
        ("generated_at", "1767225600"),
        ("generated_at", "2026-02-01T12:00:00"),
        ("generated_at", None),
    ],
)
def test_datas_so_no_formato_do_contrato(campo: str, valor: object) -> None:
    with pytest.raises(ValidationError):
        PacoteJustos.model_validate(pacote() | {campo: valor})


def test_ajuste_negativo_vale_dentro_do_teto() -> None:
    p = pacote()
    p["days"][0]["adjustment_cents"] = p["months"][0]["adjustment_cents"] = -500
    assert PacoteJustos.model_validate(p).days[0].adjustment_cents == -500
    p["days"][0]["adjustment_cents"] = p["months"][0]["adjustment_cents"] = -100_000_000_01
    with pytest.raises(ValidationError):
        PacoteJustos.model_validate(p)
