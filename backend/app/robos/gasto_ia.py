"""Gasto da IA dos robôs (spec 048, regra 9): um teto mensal para a recuperação e o diagnóstico.

Reserva pelo pior caso antes da chamada e acerta pelo uso real. Aos 80%, um aviso por mês.
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

import httpx
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.ia import orcamento
from app.robos import avisos

log = logging.getLogger(__name__)

TETO = Decimal("20")
AVISO = Decimal("0.8")
# USD por milhão de tokens (entrada, saída), conferido em 23/12/2026 em platform.claude.com.
# O preço do Haiku vale até 100 mil tokens de entrada; o retrato dos robôs não chega a 30 mil.
PRECOS = {
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-sonnet-5-6": (Decimal("2"), Decimal("10")),
}
FOLGA_ENTRADA = 1000  # esquema e marcação que a API soma ao texto enviado


@dataclass(frozen=True)
class Reserva:
    tenant: UUID
    mes: date
    valor: Decimal


def custo(modelo: str, entrada: int, saida: int) -> Decimal:
    preco_entrada, preco_saida = PRECOS[modelo]
    return (preco_entrada * entrada + preco_saida * saida) / Decimal(1_000_000)


def pior_caso(modelo: str, textos: str, max_saida: int) -> Decimal:
    """Um token tem pelo menos um byte: o uso real nunca passa daqui."""
    return custo(modelo, len(textos.encode()) + FOLGA_ENTRADA, max_saida)


def reservar(db: Session, tenant: UUID, valor: Decimal) -> Reserva | None:
    mes = orcamento.reservar(db, tenant, valor, TETO, "recuperacao")
    return Reserva(tenant, mes, valor) if mes else None


def acertar(db: Session, reserva: Reserva, real: Decimal) -> None:
    orcamento.acertar(db, reserva.tenant, reserva.mes, reserva.valor, real, "recuperacao")


def avisar_limite(engine: Engine, tenant: UUID, cliente: httpx.Client | None = None) -> bool:
    """Aviso de 80% do mês corrente. Se o envio falhar, a próxima chamada tenta de novo."""
    try:
        with Session(engine) as db:
            mes = db.execute(
                text(
                    "SELECT mes FROM orcamento_ia WHERE tenant_id = :t AND uso = 'recuperacao'"
                    " AND mes = date_trunc('month', now())::date AND reservado >= teto * :parte"
                ),
                {"t": tenant, "parte": AVISO},
            ).scalar_one_or_none()
        if mes is None:
            return False
        return avisos.avisar(
            engine,
            tenant,
            "cadastro",
            "ia_gasto",
            "",
            cliente,
            chave=f"ia-{mes:%Y-%m}",  # o mês na chave garante um aviso só
            desde=datetime.combine(mes, time.min, tzinfo=avisos.FUSO) - timedelta(days=1),
        )
    except Exception as erro:  # noqa: BLE001 — o aviso nunca derruba o robô
        log.warning("gasto da IA: aviso não enviado (%s)", type(erro).__name__)
        return False
