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
LIDA_DEPOIS_DO_FIM = "AT TIME ZONE 'America/Sao_Paulo' >= competencia + interval '1 month'"


class CotacoesCorretoraJustos(BaseModel):
    corretor_id: UUID
    nome: str
    cotacoes: int | None  # soma dos slugs do CNPJ; None se algum deles nunca foi lido
    emitidas: int | None  # None se a produção do mês não foi lida
    conversao_bp: int | None  # None é "sem taxa", nunca 0%
    lida_em: datetime | None  # a leitura mais antiga entre as somadas


class CotacoesJustos(BaseModel):
    competencia: date
    # Cotações e produção lidas sem falha, depois de o mês acabar, com `sem_dado` vazia e sem
    # nada em `tem_sem_ligacao` nem em `sem_cadastro`.
    completo: bool
    # Produção lida antes de o mês acabar: `emitidas` ainda pode crescer. None se não foi lida.
    producao_parcial: bool | None
    regra: str
    itens: list[CotacoesCorretoraJustos]
    cotam_e_nao_vendem: list[CotacoesCorretoraJustos]  # vazia sem a produção do mês fechado
    sem_cotacao: list[CotacoesCorretoraJustos]
    sem_dado: list[CotacoesCorretoraJustos]  # sem leitura boa feita depois de o mês acabar
    # Cadastros da Justos no mês sem ligação segura a um CNPJ; None para o comercial e sem leitura.
    sem_ligacao: int | None
    tem_sem_ligacao: bool | None  # o mesmo aviso, também para o comercial; None sem leitura
    sem_cadastro: int | None  # ligados a um CNPJ fora da nossa base; mesma regra do None
    pessoas_fisicas: int | None  # nunca se ligam a CNPJ: fora de `sem_ligacao`, mesma regra do None


@router.get("")
def cotacoes(ctx: Ctx, usuario: UsuarioAtualDep, competencia: date) -> CotacoesJustos:
    """Cotações, apólices emitidas e conversão no mês, na carteira de quem consulta. Traz as
    corretoras ativas e as que cotaram ou emitiram no mês. Cada corretora é julgada por si: a falha
    de uma não tira as outras das listas."""
    mes = competencia.replace(day=1)
    comercial = usuario.papel == "comercial"
    lido = ctx.sql(
        f"""SELECT
            (SELECT NOT incompleto FROM justos_cotacoes_meses
              WHERE tenant_id = :tenant AND competencia = :mes) AS cotacoes,
            (SELECT tem_sem_ligacao FROM justos_cotacoes_meses
              WHERE tenant_id = :tenant AND competencia = :mes) AS tem_sem_ligacao,
            (SELECT atualizado_em {LIDA_DEPOIS_DO_FIM} FROM justos_corretoras_meses
              WHERE tenant_id = :tenant AND competencia = :mes) AS producao,
            (SELECT count(*) FROM justos_cotacoes
              WHERE tenant_id = :tenant AND competencia = :mes
                AND a_conferir <> 'pessoa_fisica') AS sem_ligacao,
            (SELECT count(*) FROM justos_cotacoes q
              WHERE q.tenant_id = :tenant AND q.competencia = :mes AND q.documento IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM corretores c
                    WHERE c.tenant_id = q.tenant_id AND c.documento = q.documento
                      AND c.anonimizado_em IS NULL)) AS sem_cadastro,
            (SELECT count(*) FROM justos_cotacoes
              WHERE tenant_id = :tenant AND competencia = :mes
                AND a_conferir = 'pessoa_fisica') AS pessoas_fisicas""",
        tenant=ctx.tenant,
        mes=mes,
    ).one()
    sem_contagem = comercial or lido.cotacoes is None
    lidas = [
        (
            r["lida"],
            CotacoesCorretoraJustos(
                corretor_id=r["corretor_id"],
                nome=r["nome"],
                cotacoes=r["cotacoes"],
                emitidas=r["emitidas"],
                conversao_bp=conversao(
                    r["emitidas"] or 0, r["cotacoes"], incompleto=not (r["lida"] and lido.producao)
                ),
                lida_em=r["lida_em"],
            ),
        )
        for r in ctx.sql(
            f"""SELECT c.id AS corretor_id,c.nome,q.cotacoes,q.lida_em,
                coalesce(q.lida,false) AS lida,
                CASE WHEN :producao_lida THEN coalesce(j.quantidade,0) END AS emitidas
            FROM corretores c
            LEFT JOIN justos_corretoras j ON j.tenant_id = c.tenant_id
                AND j.documento = c.documento AND j.competencia = :mes
            LEFT JOIN (
                SELECT documento,
                    CASE WHEN bool_and(total IS NOT NULL) THEN sum(total) END AS cotacoes,
                    CASE WHEN bool_and(total IS NOT NULL) THEN min(lida_em) END AS lida_em,
                    -- lida_em é da última leitura boa: a falha posterior não a invalida
                    bool_and(coalesce(lida_em {LIDA_DEPOIS_DO_FIM}, false)) AS lida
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
            comercial=comercial,
            usuario=ctx.usuario,
        ).mappings()
    ]
    sem_dado = [i for lida, i in lidas if not lida]
    return CotacoesJustos(
        competencia=mes,
        completo=bool(lido.cotacoes and lido.producao)
        and not (sem_dado or lido.tem_sem_ligacao or lido.sem_cadastro),
        producao_parcial=None if lido.producao is None else not lido.producao,
        regra=REGRA_CONVERSAO,
        itens=[i for _, i in lidas],
        cotam_e_nao_vendem=[
            i for lida, i in lidas if lida and lido.producao and i.cotacoes and i.emitidas == 0
        ],
        sem_cotacao=[i for lida, i in lidas if lida and i.cotacoes == 0],
        sem_dado=sem_dado,
        sem_ligacao=None if sem_contagem else lido.sem_ligacao,
        tem_sem_ligacao=lido.tem_sem_ligacao,
        sem_cadastro=None if sem_contagem else lido.sem_cadastro,
        pessoas_fisicas=None if sem_contagem else lido.pessoas_fisicas,
    )
