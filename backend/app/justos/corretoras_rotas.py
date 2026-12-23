"""Ranking da Justos por corretora e as que não têm cadastro na nossa base (spec 051)."""

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends

from app.auth.deps import exige_papel
from app.justos.schemas import (
    ComissaoVaziaJustos,
    CorretoraJustos,
    NaoVinculadaJustos,
    NaoVinculadasJustos,
    RankingJustos,
)
from app.metas.contexto import Contexto, Ctx

router = APIRouter(
    prefix="/justos/corretoras",
    tags=["renda-justos"],
    dependencies=[Depends(exige_papel("gestor", "administrativo", "comercial"))],
)
Periodo = Literal["mes", "ano"]

SOMAS = """sum(j.premio_centavos)::bigint AS premio_centavos,
    sum(j.quantidade)::int AS quantidade,
    CASE WHEN :editor THEN sum(j.comissao_centavos)::bigint END AS comissao_centavos"""
# A ligação é feita na leitura: cadastro novo ou corrigido vale na consulta seguinte.
LIGACAO = """corretores c ON c.tenant_id = j.tenant_id AND c.documento = j.documento
    AND c.anonimizado_em IS NULL"""
# Corretora só com parcelas antigas não produziu: aparece apenas para quem vê a comissão.
PRODUZIU = "HAVING sum(j.quantidade) > 0 OR :editor"


def _periodo(ctx: Contexto, competencia: date, periodo: Periodo) -> dict[str, Any]:
    fim = competencia.replace(day=1)
    inicio = fim.replace(month=1) if periodo == "ano" else fim
    gravados = {
        r.competencia: r
        for r in ctx.sql(
            "SELECT competencia,atualizado_em,comissao_vazia FROM justos_corretoras_meses"
            " WHERE competencia BETWEEN :a AND :b ORDER BY competencia",
            a=inicio,
            b=fim,
        )
    }
    meses = [inicio.replace(month=m) for m in range(inicio.month, fim.month + 1)]
    return {
        "inicio": inicio,
        "fim": fim,
        "atualizado_em": min((r.atualizado_em for r in gravados.values()), default=None),
        "competencias_sem_detalhe": [m for m in meses if m not in gravados],
        "comissao_visivel": ctx.editor,
        "comissao_vazia": [
            ComissaoVaziaJustos(competencia=m, motivo=r.comissao_vazia)
            for m, r in gravados.items()
            if ctx.editor and r.comissao_vazia
        ],
    }


@router.get("")
def ranking(ctx: Ctx, competencia: date, periodo: Periodo = "mes") -> RankingJustos:
    """Corretoras da nossa base por prêmio emitido no mês, ou de janeiro até ele. O comercial
    recebe só a própria carteira, com a posição dentro dela; a comissão é só do editor de Metas."""
    p = _periodo(ctx, competencia, periodo)
    linhas = ctx.sql(
        f"""SELECT c.id AS corretor_id,c.nome,{SOMAS}
        FROM justos_corretoras j JOIN {LIGACAO}
        WHERE j.competencia BETWEEN :a AND :b
        GROUP BY c.id,c.nome {PRODUZIU}
        ORDER BY premio_centavos DESC,c.nome,c.id""",
        a=p["inicio"],
        b=p["fim"],
        editor=ctx.editor,
    ).mappings()
    itens = [CorretoraJustos(posicao=n, **r) for n, r in enumerate(linhas, start=1)]
    return RankingJustos(**p, itens=itens)


@router.get("/nao-vinculadas", dependencies=[Depends(exige_papel("gestor", "administrativo"))])
def nao_vinculadas(ctx: Ctx, competencia: date, periodo: Periodo = "mes") -> NaoVinculadasJustos:
    """CNPJs com produção e sem cadastro na nossa base, e a soma das corretoras pessoa física."""
    p = _periodo(ctx, competencia, periodo)
    linhas = ctx.sql(
        f"""SELECT j.documento,{SOMAS}
        FROM justos_corretoras j LEFT JOIN {LIGACAO}
        WHERE j.competencia BETWEEN :a AND :b AND c.id IS NULL
        GROUP BY j.documento {PRODUZIU}
        ORDER BY premio_centavos DESC,j.documento""",
        a=p["inicio"],
        b=p["fim"],
        editor=ctx.editor,
    ).mappings()
    return NaoVinculadasJustos(**p, itens=[NaoVinculadaJustos(**r) for r in linhas])
