"""Gasto da IA dos robôs (spec 048, regra 9): um teto mensal para a recuperação e o diagnóstico.

Reserva pelo pior caso antes da chamada e acerta pelo uso real. Aos 80% já gastos, um aviso por
mês; se o uso passar da reserva, o excedente entra inteiro no gasto e sai outro aviso.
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
    """`textos` é tudo o que o pedido leva. Um token tem pelo menos um byte e a saída para em
    max_tokens: o uso real não deve passar daqui. Se passar, `avisar_acerto` avisa."""
    return custo(modelo, len(textos.encode()) + FOLGA_ENTRADA, max_saida)


def reservar(db: Session, tenant: UUID, valor: Decimal) -> Reserva | None:
    mes = orcamento.reservar(db, tenant, valor, TETO, "recuperacao")
    return Reserva(tenant, mes, valor) if mes else None


def acertar(db: Session, reserva: Reserva, real: Decimal) -> None:
    orcamento.acertar(db, reserva.tenant, reserva.mes, reserva.valor, real, "recuperacao")


def avisar_acerto(
    engine: Engine, reserva: Reserva, real: Decimal, cliente: httpx.Client | None = None
) -> None:
    """Depois do acerto gravado: o aviso de 80% e, se o uso passou da reserva, o do excedente."""
    if real > reserva.valor:
        log.error("gasto da IA: uso real US$ %.6f acima da reserva US$ %.6f", real, reserva.valor)
        _avisar(engine, reserva.tenant, reserva.mes, "ia_excedente", cliente)
    avisar_limite(engine, reserva.tenant, reserva.mes, cliente)


def avisar_limite(
    engine: Engine, tenant: UUID, mes: date | None = None, cliente: httpx.Client | None = None
) -> bool:
    """Aviso de 80% do gasto liquidado no mês da reserva (sem mês, o corrente); reserva aberta não
    conta. Se o envio falhar, a próxima chamada tenta de novo."""
    try:
        with Session(engine) as db:
            passou = db.execute(
                text(
                    "SELECT mes FROM orcamento_ia WHERE tenant_id = :t AND uso = 'recuperacao'"
                    " AND mes = coalesce(CAST(:mes AS date), date_trunc('month', now())::date)"
                    " AND liquidado >= teto * :parte"
                ),
                {"t": tenant, "mes": mes, "parte": AVISO},
            ).scalar_one_or_none()
    except Exception as erro:  # noqa: BLE001 — o aviso nunca derruba o robô
        log.warning("gasto da IA: limite não conferido (%s)", type(erro).__name__)
        return False
    return passou is not None and _avisar(engine, tenant, passou, "ia_gasto", cliente)


def _avisar(
    engine: Engine, tenant: UUID, mes: date, motivo: str, cliente: httpx.Client | None
) -> bool:
    try:
        return avisos.avisar(
            engine,
            tenant,
            "cadastro",
            motivo,
            "",
            cliente,
            chave=f"ia-{mes:%Y-%m}",  # o mês na chave garante um aviso só
            desde=datetime.combine(mes, time.min, tzinfo=avisos.FUSO) - timedelta(days=1),
        )
    except Exception as erro:  # noqa: BLE001 — o aviso nunca derruba o robô
        log.warning("gasto da IA: aviso não enviado (%s)", type(erro).__name__)
        return False
