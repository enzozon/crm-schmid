"""Emitida, cancelada e líquida da Justos por mês e no ano (spec 052)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.auth.deps import exige_papel
from app.justos.schemas import CancelamentosJustos, MesCancelamentosJustos
from app.metas.contexto import Ctx

router = APIRouter(
    prefix="/justos/cancelamentos",
    tags=["renda-justos"],
    dependencies=[Depends(exige_papel("gestor", "administrativo", "comercial"))],
)


@router.get("")
def cancelamentos(
    ctx: Ctx, ano: Annotated[int | None, Query(ge=2026, le=2100)] = None
) -> CancelamentosJustos:
    """Meses do ano com emissão ou cancelamento. A RLS só entrega linhas ao editor de Metas e ao
    titular da posição vigente; para os demais, a resposta vem vazia."""
    ano = ano or ctx.hoje.year
    meses = [
        MesCancelamentosJustos(
            liquida_centavos=r["emitida_centavos"] - r["cancelada_centavos"], **r
        )
        for r in ctx.sql(
            """SELECT date_trunc('month',x.dia)::date AS competencia,
                sum(x.emitida)::bigint AS emitida_centavos,
                sum(x.cancelada)::bigint AS cancelada_centavos,
                sum(x.conferir)::int AS a_conferir
            FROM (
                SELECT emissao AS dia,
                    CASE WHEN a_conferir='fora_do_extrato' THEN 0 ELSE emitido_centavos END
                        AS emitida,
                    0 AS cancelada,(a_conferir IS NOT NULL)::int AS conferir
                FROM justos_apolices
                UNION ALL
                SELECT m.dia,0,m.centavos,0 FROM justos_apolices_movimentos m
                JOIN justos_apolices a ON a.tenant_id=m.tenant_id AND a.codigo=m.codigo
                WHERE a.a_conferir IS DISTINCT FROM 'fora_do_extrato') x
            WHERE extract(year FROM x.dia)=:ano GROUP BY 1 ORDER BY 1""",
            ano=ano,
        ).mappings()
    ]
    emitida = sum(m.emitida_centavos for m in meses)
    cancelada = sum(m.cancelada_centavos for m in meses)
    return CancelamentosJustos(
        ano=ano,
        atualizado_em=ctx.sql("SELECT max(conferida_em) FROM justos_apolices").scalar_one(),
        meses=meses,
        emitida_centavos=emitida,
        cancelada_centavos=cancelada,
        liquida_centavos=emitida - cancelada,
        a_conferir=sum(m.a_conferir for m in meses),
    )
