"""Grava e resume a leitura independente de um mês."""

import json
from collections.abc import Sequence
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

Situacao = Literal["confere", "explicada", "sem_explicacao", "sem_prova"]
TipoItem = Literal["mes", "dia", "corretora", "apolice"]


class ItemSegundaFonte(BaseModel):
    item_tipo: TipoItem
    item: str
    medida: str
    dia: date | None = None
    valor_crm: int | None = None
    valor_fonte: int | None = None
    situacao: Situacao
    motivo: str | None = None
    precisao_reais: bool = False


class ResumoSegundaFonte(BaseModel):
    nome: str | None = None
    situacao: Situacao = "sem_prova"
    motivo: str | None = "segunda_fonte_ausente"
    lida_em: datetime | None = None
    itens: int = 0
    sem_explicacao: int = 0
    precisao_reais: bool = False


def gravar(
    db: Session,
    *,
    tenant: UUID,
    seguradora: str,
    fonte: str,
    mes: date,
    corte: date,
    base: str,
    lida_em: datetime,
    itens: Sequence[ItemSegundaFonte],
) -> None:
    """Substitui a leitura na transação do chamador."""
    db.execute(
        text(
            "SELECT trocar_conferencia_segunda_fonte("
            ":tenant, :seguradora, :fonte, :mes, :corte, :base, :lida_em, CAST(:itens AS jsonb))"
        ),
        {
            "tenant": tenant,
            "seguradora": seguradora,
            "fonte": fonte,
            "mes": mes,
            "corte": corte,
            "base": base,
            "lida_em": lida_em,
            "itens": json.dumps([i.model_dump(mode="json") for i in itens]),
        },
    )


def ler(
    db: Session,
    tenant: UUID,
    seguradora: str,
    mes: date,
    *,
    base: str | None,
    corte: date | None,
    sem_prova: str | None = None,
) -> tuple[ResumoSegundaFonte, list[ItemSegundaFonte]]:
    rows = (
        db.execute(
            text(
                "SELECT * FROM conferencia_segunda_fonte"
                " WHERE tenant_id = :t AND seguradora = :s AND mes = :m"
                " ORDER BY item_tipo, item, medida, fonte"
            ),
            {"t": tenant, "s": seguradora, "m": mes},
        )
        .mappings()
        .all()
    )
    if not rows:
        return ResumoSegundaFonte(motivo=sem_prova or "segunda_fonte_ausente"), []
    resumo = ResumoSegundaFonte(nome=rows[0]["fonte"], lida_em=rows[0]["lida_em"], itens=len(rows))
    if any(row["corte"] != corte for row in rows):
        resumo.motivo = "corte_diferente"
        return resumo, []
    if any(row["base"] != base for row in rows):
        resumo.motivo = "conferencia_antiga"
        return resumo, []

    itens = [ItemSegundaFonte.model_validate(row) for row in rows]
    resumo.precisao_reais = any(i.precisao_reais for i in itens)
    resumo.sem_explicacao = sum(i.situacao == "sem_explicacao" for i in itens)
    for situacao in ("sem_explicacao", "sem_prova"):
        item = next((i for i in itens if i.situacao == situacao), None)
        if item:
            resumo.situacao, resumo.motivo = item.situacao, item.motivo
            break
    else:
        explicada = next((i for i in itens if i.situacao == "explicada"), None)
        resumo.situacao = "confere" if not explicada else "explicada"
        resumo.motivo = explicada.motivo if explicada else None

    if sem_prova and resumo.situacao != "sem_explicacao":
        resumo.situacao, resumo.motivo = "sem_prova", sem_prova
    return resumo, itens
