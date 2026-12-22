from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel

from app.justos.schemas import ConferenciaJustos
from app.metas.contexto import Contexto, Ctx, router
from app.metas.motor import (
    alvo_recorrente,
    arredondar,
    chave,
    comissao,
    desempenho,
    marco,
    movimentos,
)
from app.producao.ritmo import uteis

Periodo = Literal["mes", "semana", "dia"]


class ResultadoSeguradora(BaseModel):
    seguradora_codigo: str
    meta_id: UUID | None
    mensal: int
    alvo: int
    realizado: int
    percentual: Decimal | None
    percentual_barra: Decimal
    cor: str
    produtos: dict[str, int]


class Progresso(BaseModel):
    id: UUID
    tipo: str
    starts_on: date
    ends_on: date
    alvo: int
    realizado: int


class Recorrencia(BaseModel):
    tipo: str
    inicio: date
    alvo: int
    realizado: int


class Linha(BaseModel):
    usuario_id: UUID
    nome: str
    realizado: int
    comissao: int | None
    seguradoras: list[ResultadoSeguradora]
    desafios: list[Progresso]
    atividades_periodo: dict[str, int]
    recorrencias: list[Recorrencia]
    justos_conferencia: ConferenciaJustos | None = None


class Relatorio(BaseModel):
    competencia: date
    data: date
    estado: str
    linhas: list[Linha]


def _recorrencia(ctx: Contexto, u: UUID, tipo: str, dia: date) -> Recorrencia:
    base, passo = (10, 1) if tipo == "contact" else (5, 7)
    inicio = dia if passo == 1 else dia - timedelta(days=dia.weekday())
    bloco = "data" if passo == 1 else "date_trunc('week',data)::date"
    contagens = ctx.sql(
        f"""SELECT {bloco} AS periodo,count(DISTINCT broker_key) AS quantidade
        FROM metas_atividades WHERE usuario_id=:u AND tipo=:tipo AND data<=:dia
          AND desafio_id IS NULL
        GROUP BY 1 ORDER BY 1""",
        u=u,
        tipo=tipo,
        dia=dia,
    )
    anterior = None
    passados = []
    realizado = 0
    for periodo, qt in contagens:
        # Uma lacuna, independentemente do tamanho, equivale a uma falha.
        if anterior and (periodo - anterior).days > passo:
            passados.append(0)
        if periodo == inicio:
            realizado = qt
        else:
            passados.append(qt)
        anterior = periodo
    if anterior and (inicio - anterior).days > passo:
        passados.append(0)
    return Recorrencia(
        tipo=tipo, inicio=inicio, alvo=alvo_recorrente(base, passados), realizado=realizado
    )


def _linha(
    ctx: Contexto, u: UUID, nome: str, mes: date, dia: date, periodo: Periodo, seg: str | None
) -> Linha:
    metas = {
        r.seguradora_codigo: r
        for r in ctx.sql(
            """SELECT DISTINCT ON (seguradora_codigo) *
        FROM metas_financeiras WHERE usuario_id=:u AND competencia<=:m
        ORDER BY seguradora_codigo,competencia DESC""",
            u=u,
            m=mes,
        )
        if r.ativa
    }
    produtos: defaultdict[str, dict[str, int]] = defaultdict(dict)
    for s, p in ctx.sql(
        """SELECT seguradora_codigo,produto FROM metas_vigencias WHERE tipo='produto'
        AND usuario_id=:u AND active_from<=:d AND (active_until IS NULL OR active_until>=:m)""",
        u=u,
        d=dia,
        m=mes,
    ):
        produtos[s][chave(p)] = 0
    desafios = list(
        ctx.sql(
            """SELECT * FROM metas_desafios WHERE usuario_id=:u AND cancelado_em IS NULL
        AND ends_on>=:m AND starts_on<=:d ORDER BY starts_on,id""",
            u=u,
            m=mes,
            d=dia,
        )
    )
    desde = min([mes] + [d.starts_on.replace(day=1) for d in desafios if d.tipo == "sale"])
    fim_mes = min(ctx.hoje, mes.replace(day=monthrange(mes.year, mes.month)[1]))
    eventos = [
        (d, s, p or "Sem produto informado", v, False)
        for d, s, p, v in ctx.sql(
            """
        SELECT data,seguradora_codigo,produto_key,sum(valor)::numeric FROM metas_vendas
        WHERE usuario_id=:u AND data BETWEEN :inicio AND :fim GROUP BY 1,2,3""",
            u=u,
            inicio=desde,
            fim=fim_mes,
        )
    ]
    from app.justos.rotas import conferencia, eventos_publicados

    eventos.extend(eventos_publicados(ctx, u, desde, fim_mes))
    cortes: defaultdict[tuple[str, date], list[tuple[date, dict[str, int]]]] = defaultdict(list)
    for s, d, ps in ctx.sql(
        """SELECT seguradora_codigo,data,produtos FROM metas_acumulados
        WHERE usuario_id=:u AND data BETWEEN :inicio AND :fim""",
        u=u,
        inicio=desde,
        fim=fim_mes,
    ):
        cortes[s, d.replace(day=1)].append((d, ps))
    for (s, _), leituras in cortes.items():
        eventos.extend((d, s, p, v, b) for d, p, v, b in movimentos(leituras))
    total_mes = 0
    for d, s, p, v, baseline in eventos:
        if d < mes:
            continue
        total_mes += int(v)
        if d > dia:
            continue
        detalhe = produtos[s]
        detalhe.setdefault(p, 0)
        if periodo == "dia" and (baseline or d != dia):
            continue
        detalhe[p] += int(v)
    segmentos = []
    dias_uteis_mes = len(uteis(mes, mes.replace(day=monthrange(mes.year, mes.month)[1])))
    for s in sorted(metas.keys() | produtos.keys()):
        if seg is not None and s != seg:
            continue
        m = metas.get(s)
        detalhe = produtos[s]
        realizado = sum(detalhe.values())
        alvo = 0
        if m:
            bloco = marco(dia)[2]
            alvo = m.mensal
            if periodo == "dia":
                divisor = m.divisor if m.competencia == mes else dias_uteis_mes
                alvo = arredondar(Decimal(m.mensal) / divisor)
            elif periodo == "semana":
                alvo = m.week4 if bloco == 4 else arredondar(Decimal(m.mensal) * bloco / 4)
        pct, cor = desempenho(realizado, alvo)
        segmentos.append(
            ResultadoSeguradora(
                seguradora_codigo=s,
                meta_id=m.id if m else None,
                mensal=m.mensal if m else 0,
                alvo=alvo,
                realizado=realizado,
                produtos=detalhe,
                percentual=pct,
                percentual_barra=max(Decimal(0), pct or Decimal(0)),
                cor=cor,
            )
        )
    progresso = []
    for desafio in desafios:
        if desafio.tipo == "sale":
            qt = sum(
                int(v)
                for d, s, p, v, b in eventos
                if not b and desafio.starts_on <= d <= min(desafio.ends_on, dia)
            )
        else:
            qt = ctx.sql(
                """SELECT count(DISTINCT broker_key) FROM metas_atividades WHERE desafio_id=:id
                AND data BETWEEN :a AND :b""",
                id=desafio.id,
                a=desafio.starts_on,
                b=min(dia, desafio.ends_on),
            ).scalar_one()
        progresso.append(
            Progresso(
                id=desafio.id,
                tipo=desafio.tipo,
                alvo=desafio.alvo,
                starts_on=desafio.starts_on,
                ends_on=desafio.ends_on,
                realizado=qt,
            )
        )
    inicio_atividades = mes if periodo == "mes" else dia
    if periodo == "semana":
        inicio_atividades = dia.replace(day=marco(dia)[0])
    atividades = {
        tipo: qt
        for tipo, qt in ctx.sql(
            """SELECT tipo,count(*) FROM metas_atividades
        WHERE usuario_id=:u AND data BETWEEN :a AND :b GROUP BY tipo""",
            u=u,
            a=inicio_atividades,
            b=dia,
        )
    }
    return Linha(
        justos_conferencia=conferencia(ctx, u, mes, dia, periodo)
        if seg in (None, "justos")
        else None,
        atividades_periodo=atividades,
        usuario_id=u,
        nome=nome,
        realizado=sum(s.realizado for s in segmentos),
        comissao=comissao(total_mes) if ctx.editor or u == ctx.usuario else None,
        seguradoras=segmentos,
        desafios=progresso,
        recorrencias=[_recorrencia(ctx, u, t, dia) for t in ("contact", "visit")],
    )


def _relatorio(
    ctx: Contexto,
    competencia: date | None,
    data: date | None,
    periodo: Periodo,
    usuario_id: UUID | None,
    seguradora: str | None,
    mensal: bool,
) -> Relatorio:
    atual = ctx.hoje.replace(day=1)
    anterior = (atual - timedelta(days=1)).replace(day=1)
    mes = competencia or (data.replace(day=1) if data else anterior if mensal else atual)
    dia = data or min(ctx.hoje, mes.replace(day=monthrange(mes.year, mes.month)[1]))
    if dia.replace(day=1) != mes or dia > ctx.hoje:
        raise HTTPException(422, "Data fora da competência consultada")
    pessoas = ctx.sql("""SELECT u.id,u.nome FROM usuarios u JOIN metas_usuarios m
        ON m.usuario_id=u.id
        AND m.tenant_id=u.tenant_id WHERE m.codigo_comercial IS NOT NULL
        AND (m.comercial_ativo OR EXISTS(SELECT 1 FROM metas_vendas v WHERE v.usuario_id=u.id)
        OR EXISTS(SELECT 1 FROM metas_acumulados a WHERE a.usuario_id=u.id)
        OR EXISTS(SELECT 1 FROM justos_renda_importacoes j WHERE j.usuario_id=u.id)
        OR EXISTS(SELECT 1 FROM justos_renda_eventos(u.id,DATE '2026-01-01',CURRENT_DATE)))
        ORDER BY u.nome,u.id""")
    estado = (
        "Aberto"
        if mes == atual
        else "Em fechamento"
        if mes == anterior and ctx.hoje.day == 1
        else "Fechado"
    )
    return Relatorio(
        competencia=mes,
        data=dia,
        estado=estado,
        linhas=[
            _linha(ctx, u, n, mes, dia, periodo, seguradora)
            for u, n in pessoas
            if usuario_id is None or usuario_id == u
        ],
    )


@router.get("/relatorio")
def relatorio(
    ctx: Ctx,
    competencia: date | None = None,
    data: date | None = None,
    periodo: Periodo = "mes",
    usuario_id: UUID | None = None,
    seguradora: str | None = None,
) -> Relatorio:
    return _relatorio(ctx, competencia, data, periodo, usuario_id, seguradora, True)


@router.get("/equipe")
@router.get("/historico")
def equipe(
    ctx: Ctx,
    competencia: date | None = None,
    data: date | None = None,
    periodo: Periodo = "mes",
    usuario_id: UUID | None = None,
    seguradora: str | None = None,
) -> Relatorio:
    return _relatorio(ctx, competencia, data, periodo, usuario_id, seguradora, False)


@router.get("/minhas")
def minhas(
    ctx: Ctx, competencia: date | None = None, data: date | None = None, periodo: Periodo = "mes"
) -> Relatorio:
    ctx.comercial()
    return _relatorio(ctx, competencia, data, periodo, ctx.usuario, None, False)
