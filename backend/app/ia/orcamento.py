"""Orçamento mensal da IA por tenant e uso: reserva atômica antes da chamada, acerto depois."""

from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

Uso = Literal["extracao", "recuperacao"]


def reservar(
    conn: Session, tenant: UUID, valor: Decimal, teto: Decimal, uso: Uso = "extracao"
) -> date | None:
    """Reserva atômica no mês corrente; None se o teto estoura."""
    mes: date = conn.execute(text("SELECT date_trunc('month', now())::date")).scalar_one()
    conn.execute(
        text(
            "INSERT INTO orcamento_ia (tenant_id, mes, uso, teto) VALUES (:t, :m, :uso, :teto)"
            " ON CONFLICT DO NOTHING"
        ),
        {"t": tenant, "m": mes, "uso": uso, "teto": teto},
    )
    ok = conn.execute(
        text(
            "UPDATE orcamento_ia SET reservado = reservado + :v"
            " WHERE tenant_id = :t AND mes = :m AND uso = :uso AND reservado + :v <= teto"
            " RETURNING 1"
        ),
        {"t": tenant, "m": mes, "uso": uso, "v": valor},
    ).first()
    return mes if ok else None


def acertar(
    conn: Session,
    tenant: UUID,
    mes: date,
    reservado: Decimal,
    real: Decimal,
    uso: Uso = "extracao",
) -> None:
    """Troca a reserva pelo uso real, inteiro mesmo se passar da reserva ou do teto."""
    conn.execute(
        text(
            "UPDATE orcamento_ia SET reservado = greatest(reservado - :r + :real, 0),"
            " liquidado = liquidado + :real"
            " WHERE tenant_id = :t AND mes = :m AND uso = :uso"
        ),
        {"t": tenant, "m": mes, "uso": uso, "r": reservado, "real": real},
    )
