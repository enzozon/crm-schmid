"""Cotações da Justos e conversão em apólices, por corretora e mês (#564). Só leitura."""

from datetime import date, datetime
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth.deps import UsuarioAtualDep, exige_papel
from app.justos.corretoras_rotas import CARTEIRA
from app.justos.cotacoes import REGRA_CONVERSAO, conversao
from app.metas.contexto import Ctx

router = APIRouter(
    prefix="/justos/cotacoes",
    tags=["renda-justos"],
    dependencies=[Depends(exige_papel("gestor", "administrativo", "comercial"))],
)
# Lida antes de o mês acabar (horário de São Paulo), a contagem ainda ia crescer.
PRODUCAO_FECHADA = (
    "atualizado_em AT TIME ZONE 'America/Sao_Paulo' >= competencia + interval '1 month'"
)


class CotacoesCorretoraJustos(BaseModel):
    corretor_id: UUID
    nome: str
    cotacoes: int | None  # soma dos slugs do CNPJ; None se algum deles nunca foi lido
    emitidas: int | None  # None se a produção do mês não foi lida
    conversao_bp: int | None  # None é "sem taxa", nunca 0%
    lida_em: datetime | None  # a leitura mais antiga entre as somadas


class CotacoesJustos(BaseModel):
    competencia: date
    completo: bool  # cotações e produção lidas sem falha, depois de o mês acabar
    regra: str
    itens: list[CotacoesCorretoraJustos]
    cotam_e_nao_vendem: list[CotacoesCorretoraJustos]
    sem_cotacao: list[CotacoesCorretoraJustos]
    sem_dado: list[CotacoesCorretoraJustos]  # sem leitura; no mês incompleto, todas


@router.get("")
def cotacoes(ctx: Ctx, usuario: UsuarioAtualDep, competencia: date) -> CotacoesJustos:
    """Cotações, apólices emitidas e conversão no mês, na carteira de quem consulta. Traz as
    corretoras ativas e as que cotaram ou emitiram no mês."""
    mes = competencia.replace(day=1)
    lido = ctx.sql(
        f"""SELECT
            (SELECT NOT incompleto FROM justos_cotacoes_meses
              WHERE tenant_id = :tenant AND competencia = :mes) AS cotacoes,
            (SELECT {PRODUCAO_FECHADA} FROM justos_corretoras_meses
              WHERE tenant_id = :tenant AND competencia = :mes) AS producao""",
        tenant=ctx.tenant,
        mes=mes,
    ).one()
    completo = bool(lido.cotacoes and lido.producao)
    itens = [
        CotacoesCorretoraJustos(
            conversao_bp=conversao(r["emitidas"] or 0, r["cotacoes"], incompleto=not completo), **r
        )
        for r in ctx.sql(
            f"""SELECT c.id AS corretor_id,c.nome,q.cotacoes,q.lida_em,
                CASE WHEN :producao_lida THEN coalesce(j.quantidade,0) END AS emitidas
            FROM corretores c
            LEFT JOIN justos_corretoras j ON j.tenant_id = c.tenant_id
                AND j.documento = c.documento AND j.competencia = :mes
            LEFT JOIN (
                SELECT documento,
                    CASE WHEN bool_and(total IS NOT NULL) THEN sum(total) END AS cotacoes,
                    CASE WHEN bool_and(total IS NOT NULL) THEN min(lida_em) END AS lida_em
                FROM justos_cotacoes
                WHERE tenant_id = :tenant AND competencia = :mes AND documento IS NOT NULL
                GROUP BY documento) q ON q.documento = c.documento
            WHERE c.tenant_id = :tenant AND c.anonimizado_em IS NULL
              AND c.documento ~ '^[0-9]{{14}}$' AND {CARTEIRA}
              AND (c.fim_parceria_em IS NULL OR q.cotacoes > 0 OR j.quantidade > 0)
            ORDER BY q.cotacoes DESC NULLS LAST,c.nome,c.id""",
            tenant=ctx.tenant,
            mes=mes,
            producao_lida=lido.producao is not None,
            comercial=usuario.papel == "comercial",
            usuario=ctx.usuario,
        ).mappings()
    ]
    return CotacoesJustos(
        competencia=mes,
        completo=completo,
        regra=REGRA_CONVERSAO,
        itens=itens,
        cotam_e_nao_vendem=[i for i in itens if completo and i.cotacoes and i.emitidas == 0],
        sem_cotacao=[i for i in itens if completo and i.cotacoes == 0],
        sem_dado=[i for i in itens if not completo or i.cotacoes is None],
    )
