"""Ranking da Justos por corretora e as que não têm cadastro na nossa base (spec 051)."""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.auth.deps import UsuarioAtualDep, exige_papel
from app.justos import corretoras_calculo as calculo
from app.justos.coletor import meses_ate
from app.justos.rotas import abertura_justos
from app.justos.schemas import (
    ComissaoVaziaJustos,
    CorretoraJustos,
    CorretoraSemProducaoJustos,
    InsightCorretorasJustos,
    MesCorretoraJustos,
    NaoVinculadaJustos,
    NaoVinculadasJustos,
    RankingJustos,
    ValoresApolicesJustos,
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
# O papel decide a carteira do comercial, além da RLS.
CARTEIRA = "(NOT :comercial OR c.responsavel_id = :usuario)"
# Corretora só com parcelas antigas não produziu: aparece apenas para quem vê a comissão.
PRODUZIU = "HAVING sum(j.quantidade) > 0 OR :editor"


def _meses_da_serie(fim: date) -> list[date]:
    return [mes for mes in meses_ate(fim) if mes >= calculo.INICIO]


def _periodo(ctx: Contexto, competencia: date, periodo: Periodo, editor: bool) -> dict[str, Any]:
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
        "comissao_visivel": editor,
        "comissao_vazia": [
            ComissaoVaziaJustos(competencia=m, motivo=r.comissao_vazia)
            for m, r in gravados.items()
            if editor and r.comissao_vazia
        ],
    }


def _producao_mes(
    ctx: Contexto, mes: date | None, gravados: set[date], comercial: bool
) -> dict[UUID, tuple[str, int]] | None:
    if mes is None or mes not in gravados:
        return None
    return {
        r.corretor_id: (r.nome, r.premio_centavos)
        for r in ctx.sql(
            f"""SELECT c.id AS corretor_id,c.nome,j.premio_centavos
            FROM justos_corretoras j JOIN {LIGACAO}
            WHERE j.competencia = :mes AND {CARTEIRA}""",
            mes=mes,
            comercial=comercial,
            usuario=ctx.usuario,
        )
    }


def _total(ctx: Contexto, inicio: date, fim: date) -> tuple[int, int]:
    r = ctx.sql(
        """SELECT coalesce(sum(premio_centavos),0)::bigint AS premio,
                  coalesce(sum(quantidade),0)::bigint AS quantidade
        FROM justos_corretoras WHERE competencia BETWEEN :a AND :b""",
        a=inicio,
        b=fim,
    ).one()
    return r.premio, r.quantidade


def _ve_apolices(ctx: Contexto, comercial: bool) -> bool:
    """A RLS só entrega apólices ao editor de Metas e ao titular da posição vigente; o comercial
    não vê mesmo sendo o titular, porque aqui ele só tem a própria carteira. Sem nenhuma conferência
    com a lista do portal não há cancelamento a mostrar."""
    return (
        not comercial
        and ctx.sql("SELECT max(conferida_em) FROM justos_apolices").scalar() is not None
    )


def _apolices(ctx: Contexto, inicio: date, fim: date) -> dict[date, calculo.ApolicesMes]:
    """Emitida e cancelada por mês e corretora, com a mesma conta de /justos/cancelamentos. O que
    não casa com cadastro (sem corretora, pessoa física, CNPJ solto, anonimizada) fica em None."""
    meses: dict[date, dict[UUID | None, calculo.Apolices]] = {}
    for r in ctx.sql(
        f"""SELECT date_trunc('month',j.dia)::date AS mes,c.id AS corretor_id,c.nome,
            sum(j.emitida)::bigint AS emitida,sum(j.cancelada)::bigint AS cancelada
        FROM (
            SELECT tenant_id,corretora AS documento,emissao AS dia,
                emitido_centavos AS emitida,0 AS cancelada
            FROM justos_apolices WHERE a_conferir IS DISTINCT FROM 'fora_do_extrato'
            UNION ALL
            SELECT a.tenant_id,a.corretora,m.dia,0,m.centavos
            FROM justos_apolices_movimentos m
            JOIN justos_apolices a ON a.tenant_id=m.tenant_id AND a.codigo=m.codigo
            WHERE a.a_conferir IS DISTINCT FROM 'fora_do_extrato') j
        LEFT JOIN {LIGACAO}
        WHERE date_trunc('month',j.dia)::date BETWEEN :a AND :b
        GROUP BY 1,2,3""",
        a=inicio,
        b=fim,
    ):
        meses.setdefault(r.mes, {})[r.corretor_id] = calculo.Apolices(
            r.nome or "", r.emitida, r.cancelada
        )
    return dict(meses)


def _valores(linhas: Iterable[calculo.Apolices]) -> ValoresApolicesJustos:
    soma = calculo.somar_apolices(linhas)
    return ValoresApolicesJustos(
        emitida_centavos=soma.emitida,
        cancelada_centavos=soma.cancelada,
        liquida_centavos=soma.emitida - soma.cancelada,
        cancelado_bp=calculo.participacao(soma.cancelada, soma.emitida),
    )


def _sem_producao(ctx: Contexto, comercial: bool, fim: date) -> list[CorretoraSemProducaoJustos]:
    return [
        CorretoraSemProducaoJustos(corretor_id=r.id, nome=r.nome)
        for r in ctx.sql(
            f"""SELECT c.id,c.nome FROM corretores c
            WHERE c.tenant_id = :tenant AND c.anonimizado_em IS NULL
              AND c.fim_parceria_em IS NULL AND c.documento ~ '^[0-9]{{14}}$'
              AND {CARTEIRA}
              AND NOT EXISTS (
                SELECT 1 FROM justos_corretoras j
                WHERE j.tenant_id = c.tenant_id AND j.documento = c.documento
                  AND j.competencia BETWEEN :inicio AND :fim AND j.quantidade > 0
              )
            ORDER BY c.nome,c.id""",
            tenant=ctx.tenant,
            comercial=comercial,
            usuario=ctx.usuario,
            inicio=calculo.INICIO,
            fim=fim,
        )
    ]


@router.get("", response_model_exclude_unset=True)
def ranking(
    ctx: Ctx, usuario: UsuarioAtualDep, competencia: date, periodo: Periodo = "mes"
) -> RankingJustos:
    """Prêmio emitido no mês ou no ano e comparação das competências fechadas da Justos."""
    comercial = usuario.papel == "comercial"
    editor = ctx.editor and not comercial
    p = _periodo(ctx, competencia, periodo, editor)
    fim = p["fim"]
    abertura = abertura_justos(ctx.db, ctx.tenant)
    fechado = calculo.fechado(fim, abertura)
    atual, base = calculo.meses_comparacao(fim, abertura)
    fim_historico = max(fim, ctx.hoje.replace(day=1))
    gravados = set(
        ctx.sql(
            "SELECT competencia FROM justos_corretoras_meses WHERE competencia BETWEEN :a AND :b",
            a=calculo.INICIO,
            b=fim_historico,
        ).scalars()
    )
    incompleto = periodo == "ano" and bool(p["competencias_sem_detalhe"])
    producao = _producao_mes(ctx, atual, gravados, comercial) if not incompleto else None
    anterior = _producao_mes(ctx, base, gravados, comercial) if not incompleto else None
    comparar = base is not None and producao is not None and (periodo == "ano" or fechado)
    juncao = "JOIN" if comercial else "LEFT JOIN"
    linhas = {
        r["corretor_id"]: dict(r)
        for r in ctx.sql(
            f"""SELECT c.id AS corretor_id,c.nome,{SOMAS}
            FROM justos_corretoras j {juncao} {LIGACAO}
            WHERE j.competencia BETWEEN :a AND :b AND {CARTEIRA}
            GROUP BY c.id,c.nome""",
            a=p["inicio"],
            b=fim,
            editor=editor,
            comercial=comercial,
            usuario=ctx.usuario,
        ).mappings()
    }
    total = quantidade = None
    if not comercial:
        total = sum(r["premio_centavos"] for r in linhas.values())
        quantidade = sum(r["quantidade"] for r in linhas.values())
    linhas.pop(None, None)
    visiveis = [r for r in linhas.values() if editor or r["quantidade"] > 0]
    if periodo == "mes" and comparar and anterior:
        # Só parcelas antigas no mês também é "parou": aparece zerada para quem não vê a comissão.
        ids = {r["corretor_id"] for r in visiveis}
        visiveis.extend(
            dict(corretor_id=corretor_id, nome=nome, premio_centavos=0, quantidade=0)
            for corretor_id, (nome, premio) in anterior.items()
            if premio > 0 and corretor_id not in ids
        )
    ve_apolices = _ve_apolices(ctx, comercial)
    por_mes = (
        _apolices(ctx, min(p["inicio"], base or fim, atual or fim), fim) if ve_apolices else {}
    )
    apolices: dict[UUID | None, list[calculo.Apolices]] = defaultdict(list)
    for mes, do_mes in por_mes.items():
        if mes >= p["inicio"]:
            for corretor_id, valores in do_mes.items():
                apolices[corretor_id].append(valores)
    # Quem só tem valor nas apólices (cancelou agora o que emitiu antes) também entra na soma.
    ids = {r["corretor_id"] for r in visiveis}
    visiveis.extend(
        dict(corretor_id=corretor_id, nome=valores[0].nome, premio_centavos=0, quantidade=0)
        for corretor_id, valores in apolices.items()
        if corretor_id is not None
        and corretor_id not in ids
        and any(v.emitida or v.cancelada for v in valores)
    )
    ordenadas = sorted(visiveis, key=lambda r: (-r["premio_centavos"], r["nome"], r["corretor_id"]))
    itens = []
    for posicao, r in enumerate(ordenadas, 1):
        if not editor:
            r.pop("comissao_centavos", None)
        item = CorretoraJustos(posicao=posicao, **r)
        if total is not None:
            item.participacao_bp = calculo.participacao(item.premio_centavos, total)
        if comparar and producao is not None:
            valor_atual = producao.get(item.corretor_id, ("", 0))[1]
            registro_base = anterior.get(item.corretor_id) if anterior is not None else None
            valor_base = registro_base[1] if registro_base is not None else None
            item.anterior_premio_centavos = valor_base
            item.situacao = calculo.situacao(
                valor_atual, valor_base, base_gravada=anterior is not None
            )
            item.variacao_bp = calculo.variacao(valor_atual, valor_base)
        if ve_apolices:
            item.apolices = _valores(apolices[item.corretor_id])
        itens.append(item)

    sem_producao = _sem_producao(ctx, comercial, fim_historico) if gravados else []
    faltantes_serie = [m for m in _meses_da_serie(fim_historico) if m not in gravados]
    frases = []
    if not incompleto:
        total_mes = None
        if not comercial and atual is not None and producao is not None:
            total_mes = total if atual == p["inicio"] == fim else _total(ctx, atual, atual)[0]
        faltantes = set(p["competencias_sem_detalhe"])
        faltantes.update(m for m in (atual, base) if m is not None and m not in gravados)
        frases = [
            InsightCorretorasJustos(regra=regra, texto=texto)
            for regra, texto in calculo.insights(
                atual,
                base,
                producao,
                anterior,
                total_mes,
                len(sem_producao) if not comercial and gravados else None,
                faltantes_serie,
                sorted(faltantes),
                fim_historico,
            )
            + calculo.insights_cancelamento(atual, base, por_mes)
        ]
    resultado = RankingJustos(
        **p,
        itens=itens,
        mes_atual=atual,
        mes_base=base,
        fechado=fechado,
        insights=frases,
    )
    if gravados:
        resultado.sem_producao = sem_producao
        resultado.sem_producao_meses_faltantes = faltantes_serie
    if not comercial:
        resultado.total_centavos = total
        resultado.total_quantidade = quantidade
    if ve_apolices:
        resultado.apolices_sem_corretora = _valores(apolices[None])
        resultado.apolices_total = _valores(v for lista in apolices.values() for v in lista)
    return resultado


@router.get(
    "/nao-vinculadas",
    dependencies=[Depends(exige_papel("gestor", "administrativo"))],
    response_model_exclude_unset=True,
)
def nao_vinculadas(ctx: Ctx, competencia: date, periodo: Periodo = "mes") -> NaoVinculadasJustos:
    """CNPJs com produção e sem cadastro na nossa base, e a soma das corretoras pessoa física."""
    p = _periodo(ctx, competencia, periodo, ctx.editor)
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
    itens = [
        NaoVinculadaJustos(**{k: v for k, v in r.items() if ctx.editor or k != "comissao_centavos"})
        for r in linhas
    ]
    return NaoVinculadasJustos(**p, itens=itens)


@router.get("/{corretor_id}/meses", response_model_exclude_unset=True)
def ficha(
    ctx: Ctx, usuario: UsuarioAtualDep, corretor_id: UUID, competencia: date
) -> list[MesCorretoraJustos]:
    """Série mensal do prêmio emitido da Justos para uma corretora da carteira visível."""
    comercial = usuario.papel == "comercial"
    editor = ctx.editor and not comercial
    corretor = ctx.sql(
        """SELECT documento FROM corretores
        WHERE id = :id AND tenant_id = :tenant AND anonimizado_em IS NULL
          AND (NOT :comercial OR responsavel_id = :usuario)""",
        id=corretor_id,
        tenant=ctx.tenant,
        comercial=comercial,
        usuario=ctx.usuario,
    ).first()
    if corretor is None:
        raise HTTPException(404, "Corretora não encontrada")

    fim = competencia.replace(day=1)
    abertura = abertura_justos(ctx.db, ctx.tenant)
    gravados = {
        r.competencia: r
        for r in ctx.sql(
            """SELECT m.competencia,coalesce(j.premio_centavos,0) AS premio,
                coalesce(j.quantidade,0) AS quantidade,
                CASE WHEN :editor THEN j.comissao_centavos END AS comissao
            FROM justos_corretoras_meses m
            LEFT JOIN justos_corretoras j ON j.tenant_id = m.tenant_id
                AND j.competencia = m.competencia AND j.documento = :documento
            WHERE m.tenant_id = :tenant AND m.competencia BETWEEN :inicio AND :fim""",
            editor=editor,
            documento=corretor.documento,
            tenant=ctx.tenant,
            inicio=calculo.INICIO,
            fim=fim,
        )
    }
    ve_apolices = _ve_apolices(ctx, comercial)
    da_corretora = {
        mes: do_mes[corretor_id]
        for mes, do_mes in (_apolices(ctx, calculo.INICIO, fim) if ve_apolices else {}).items()
        if corretor_id in do_mes
    }
    itens = []
    for mes in _meses_da_serie(fim):
        detalhe = gravados.get(mes)
        item = MesCorretoraJustos(
            competencia=mes,
            premio_centavos=detalhe.premio if detalhe is not None else None,
            quantidade=detalhe.quantidade if detalhe is not None else None,
            situacao_mes="ok" if detalhe is not None else "sem_detalhe",
            fechado=calculo.fechado(mes, abertura),
        )
        if editor:
            item.comissao_centavos = detalhe.comissao if detalhe is not None else None
        if ve_apolices:
            item.apolices = _valores(v for m, v in da_corretora.items() if m == mes)
            item.apolices_ano = _valores(
                v for m, v in da_corretora.items() if m.year == mes.year and m <= mes
            )
        itens.append(item)
    return itens
