"""Importação e consulta das posições da Justos, sem acessar o portal da seguradora."""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.deps import erros_de_negocio, exige_papel
from app.justos.configuracao import pulados
from app.justos.lembrete import pendentes
from app.justos.schemas import (
    CompetenciaOficial,
    ConferenciaJustos,
    ConsultaJustos,
    ImportarJustos,
    LancamentoManualJustos,
    LembreteJustos,
    MesJustos,
    PacoteJustos,
    PacoteLido,
    PosicaoJustos,
    PublicacaoJustos,
    TipoManual,
    TitularJustos,
)
from app.metas.contexto import Contexto, Ctx, travar

router = APIRouter(
    prefix="/justos/renda",
    tags=["renda-justos"],
    dependencies=[Depends(exige_papel("gestor", "administrativo", "comercial"))],
)
CAMPOS = "id,usuario_id,origem,importado_em,ativa,payload AS pacote"
TOLERANCIA_RELOGIO = timedelta(minutes=5)
CONFIGURACAO_MUDOU = "A configuração da coleta mudou"


def hoje_sp() -> date:
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()


def abertura_justos(db: Session, tenant: UUID) -> date:
    mes: date = db.execute(text("SELECT justos_abertura(:t)"), {"t": tenant}).scalar_one()
    return mes


def _abertura(ctx: Contexto) -> date:
    """Primeira competência da Justos ainda aberta (spec 045, regra 7)."""
    return abertura_justos(ctx.db, ctx.tenant)


def _posicao(ctx: Contexto, ident: UUID) -> PosicaoJustos:
    r = (
        ctx.sql(f"SELECT {CAMPOS} FROM justos_renda_importacoes WHERE id=:i", i=ident)
        .mappings()
        .first()
    )
    if r is None:
        raise HTTPException(404, "Posição não encontrada")
    pacote = PacoteLido.model_validate(r["pacote"])
    publicadas = list(
        ctx.sql(
            "SELECT competencia FROM justos_renda_competencias WHERE importacao_id=:i ORDER BY 1",
            i=ident,
        ).scalars()
    )
    restantes = sorted(m.month for m in pacote.months if m.month not in publicadas)
    abertura = _abertura(ctx)
    return PosicaoJustos.model_validate(
        dict(r)
        | {
            "pacote": pacote,
            "competencias_publicadas": publicadas,
            "competencias_pendentes": [m for m in restantes if m >= abertura],
            "competencias_fora": [m for m in restantes if m < abertura],
        }
    )


def _sem_comissao(mes: MesJustos) -> MesJustos:
    return mes.model_copy(
        update={
            "commission_csv_cents": None,
            "commission_panel_cents": None,
            "commission_provisional": False,
        }
    )


@router.get("/titulares")
def titulares(ctx: Ctx) -> list[TitularJustos]:
    """Comerciais ativos e quem já saiu, mas ainda tem posição a consultar ou despublicar, ou é o
    titular da coleta automática."""
    ctx.exige_editor()
    return [
        TitularJustos.model_validate(dict(r))
        for r in ctx.sql(
            """SELECT u.id,u.nome,m.codigo_comercial,m.comercial_ativo AS ativo
            FROM metas_usuarios m
            JOIN usuarios u ON u.tenant_id=m.tenant_id AND u.id=m.usuario_id
            WHERE m.comercial_ativo OR EXISTS(
                SELECT 1 FROM justos_renda_importacoes i WHERE i.usuario_id=u.id)
                OR EXISTS(SELECT 1 FROM justos_coleta_config c WHERE c.titular_id=u.id)
            ORDER BY u.nome,u.id"""
        ).mappings()
    ]


@router.get("/lembrete")
def lembrete(ctx: Ctx) -> LembreteJustos:
    """Titulares com o mês corrente sem publicar, nos 3 últimos dias úteis. Zero para quem não
    publica: a tela inicial consulta sem saber o papel nas Metas."""
    achados = pendentes(ctx.db, hoje_sp(), ctx.tenant) if ctx.editor else []
    return LembreteJustos(pendentes=len(achados))


@router.get("")
def consultar(ctx: Ctx, usuario_id: UUID | None = None) -> ConsultaJustos:
    """Posição vigente e competências oficiais do titular. A comissão da assessoria só sai
    para o editor de Metas."""
    usuario = usuario_id or ctx.usuario
    # O editor também consulta o titular desativado que `titulares` ainda lista.
    if not (
        ctx.editor
        and ctx.sql(
            """SELECT 1 WHERE EXISTS(SELECT 1 FROM justos_renda_importacoes WHERE usuario_id=:u)
            OR EXISTS(SELECT 1 FROM justos_coleta_config WHERE titular_id=:u)""",
            u=usuario,
        ).first()
    ):
        ctx.titular(usuario)
    ident = ctx.sql(
        "SELECT id FROM justos_renda_importacoes WHERE usuario_id=:u AND ativa", u=usuario
    ).scalar_one_or_none()
    vigente = _posicao(ctx, ident) if ident else None
    abertura = _abertura(ctx)
    oficial = [
        CompetenciaOficial(
            importacao_id=r.importacao_id,
            publicado_em=r.publicado_em,
            corte=r.fim,
            aberta=r.competencia >= abertura,
            mes=MesJustos.model_validate(r.mes),
        )
        for r in ctx.sql(
            """SELECT c.competencia,c.importacao_id,c.publicado_em,i.fim,m.mes
            FROM justos_renda_competencias c
            JOIN justos_renda_importacoes i ON i.id=c.importacao_id
            CROSS JOIN LATERAL jsonb_array_elements(i.payload->'months') AS m(mes)
            WHERE i.usuario_id=:u AND CAST(m.mes->>'month' AS date)=c.competencia
            ORDER BY c.competencia""",
            u=usuario,
        )
    ]
    if not ctx.editor:
        for o in oficial:
            o.mes = _sem_comissao(o.mes)
        if vigente:
            vigente.pacote.months = [_sem_comissao(m) for m in vigente.pacote.months]
            vigente.pacote.financial_snapshot_sha256 = None
    return ConsultaJustos(comissao_visivel=ctx.editor, vigente=vigente, oficial=oficial)


def gravar(
    ctx: Contexto, usuario: UUID, p: PacoteJustos, origem: Literal["arquivo", "portal"]
) -> UUID:
    """Grava a posição e devolve o id, ou o da repetida. O filtro por tenant é explícito porque a
    coleta do portal roda como crm_owner, que a RLS não limita."""
    corpo = p.model_dump(mode="json")
    body = json.dumps(corpo, sort_keys=True, separators=(",", ":"))
    sha = hashlib.sha256(body.encode()).hexdigest()
    ctx.sql("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))", k=f"justos:{ctx.tenant}")
    config = ctx.sql(
        "SELECT titular_id,ligada FROM justos_coleta_config WHERE tenant_id=:t", t=ctx.tenant
    ).first()
    coleta_de = config.titular_id if config and config.ligada else None
    if origem == "arquivo" and coleta_de:
        raise HTTPException(
            409, "A coleta automática da Justos está ligada. Desligue-a para importar arquivo"
        )
    if origem == "portal" and coleta_de != usuario:
        raise HTTPException(409, CONFIGURACAO_MUDOU)
    repetida = ctx.sql(
        "SELECT id,ativa FROM justos_renda_importacoes "
        "WHERE tenant_id=:t AND usuario_id=:u AND arquivo_sha256=:s",
        t=ctx.tenant,
        u=usuario,
        s=sha,
    ).first()
    # O pacote é da conta inteira: a coleta mais recente vale entre todos os titulares.
    vigentes = ctx.sql(
        "SELECT id,usuario_id,arquivo_sha256,inicio,fim,gerado_em,payload "
        "FROM justos_renda_importacoes WHERE tenant_id=:t AND ativa",
        t=ctx.tenant,
    ).all()
    anterior = next((v for v in vigentes if v.usuario_id == usuario), None)
    if repetida and (repetida.ativa or anterior):
        return UUID(str(repetida.id))
    if (
        origem == "portal"
        and anterior
        and anterior.payload | {"generated_at": None} == corpo | {"generated_at": None}
    ):
        return UUID(str(anterior.id))
    if any(v.gerado_em > p.generated_at for v in vigentes):
        raise HTTPException(409, "Coleta mais antiga que a posição vigente")
    if anterior and (p.start > anterior.inicio or p.end < anterior.fim):
        raise HTTPException(409, "Posição anterior ou cobertura reduzida")
    # Titular errado: o mesmo arquivo passa ao titular certo depois de despublicado.
    outra = next((v for v in vigentes if v.arquivo_sha256 == sha), None)
    if (
        outra
        and ctx.sql(
            "SELECT 1 FROM justos_renda_competencias "
            "WHERE tenant_id=:t AND importacao_id=:i AND competencia>=:a LIMIT 1",
            t=ctx.tenant,
            i=outra.id,
            a=_abertura(ctx),
        ).first()
    ):
        raise HTTPException(409, "Arquivo publicado para outro titular; despublique antes")
    # A coleta do portal tem um titular só: substitui também a vigente de quem era antes.
    ctx.sql(
        "UPDATE justos_renda_importacoes SET ativa=false "
        "WHERE tenant_id=:t AND ativa AND (:todas OR usuario_id=:u OR arquivo_sha256=:s)",
        t=ctx.tenant,
        todas=origem == "portal",
        u=usuario,
        s=sha,
    )
    if repetida:
        ctx.sql("UPDATE justos_renda_importacoes SET ativa=true WHERE id=:i", i=repetida.id)
        return UUID(str(repetida.id))
    # O crm_app não grava estas colunas: pela API valem os padrões da tabela.
    extras = (
        {"tenant_id": ctx.tenant, "importado_por": ctx.usuario, "origem": origem}
        if origem == "portal"
        else {}
    )
    ident = ctx.sql(
        f"""INSERT INTO justos_renda_importacoes
        ({"".join(f"{c}," for c in extras)}usuario_id,arquivo_sha256,gerado_em,inicio,fim,payload)
        VALUES({"".join(f":{c}," for c in extras)}:u,:s,:g,:a,:b,CAST(:p AS jsonb))
        RETURNING id""",
        u=usuario,
        s=sha,
        g=p.generated_at,
        a=p.start,
        b=p.end,
        p=body,
        **extras,
    ).scalar_one()
    return UUID(str(ident))


@router.post("", max_body_size=2 * 1024 * 1024, responses={413: {}})
def importar(entrada: ImportarJustos, ctx: Ctx) -> PosicaoJustos:
    """Importa o arquivo do bot. Com a coleta automática ligada, 409."""
    ctx.exige_editor()
    ctx.titular(entrada.usuario_id)
    p = entrada.pacote
    if p.end > ctx.hoje:
        raise HTTPException(422, "Corte posterior à data atual")
    if p.generated_at > datetime.now(UTC) + TOLERANCIA_RELOGIO:
        raise HTTPException(422, "Coleta com data futura")
    with erros_de_negocio():
        ident = gravar(ctx, entrada.usuario_id, p, "arquivo")
    return _posicao(ctx, ident)


@router.post("/{ident}/publicar")
def publicar(ident: UUID, ctx: Ctx) -> PublicacaoJustos:
    """Torna oficiais as competências abertas sem conflito e diz quais pulou; as fechadas ficam
    como estão."""
    ctx.exige_editor()
    with erros_de_negocio():
        puladas = ctx.sql("SELECT justos_renda_publicar(:i)", i=ident).scalar_one()
    return PublicacaoJustos(
        **dict(_posicao(ctx, ident)),
        competencias_puladas=pulados(puladas),
    )


@router.post("/{ident}/despublicar")
def despublicar(ident: UUID, ctx: Ctx) -> PosicaoJustos:
    """Tira a posição das competências abertas (auditado); as fechadas ficam como estão."""
    ctx.exige_editor()
    with erros_de_negocio():
        ctx.sql("SELECT justos_renda_despublicar(:i)", i=ident)
    return _posicao(ctx, ident)


@router.get("/manuais")
def manuais(ctx: Ctx) -> list[LancamentoManualJustos]:
    """Lançamentos manuais Justos dos meses abertos, de todos os comerciais: o que impede
    publicar."""
    ctx.exige_editor()
    return [
        LancamentoManualJustos.model_validate(dict(r))
        for r in ctx.sql(
            """SELECT l.id,l.tipo,u.nome AS titular,l.data,l.valor_centavos FROM (
                SELECT id,'venda' AS tipo,usuario_id,data,valor AS valor_centavos
                FROM metas_vendas WHERE seguradora_codigo='justos' AND data>=:a
                UNION ALL
                SELECT id,'acumulado',usuario_id,data,
                    (SELECT coalesce(sum(p.value::numeric),0)::bigint
                     FROM jsonb_each_text(produtos) p)
                FROM metas_acumulados WHERE seguradora_codigo='justos' AND data>=:a) l
            JOIN usuarios u ON u.id=l.usuario_id
            ORDER BY l.data,u.nome,l.tipo,l.id""",
            a=_abertura(ctx),
        ).mappings()
    ]


@router.delete("/manuais/{tipo}/{ident}", status_code=204)
def excluir_manual(
    tipo: TipoManual, ident: UUID, data: date, valor_centavos: int, ctx: Ctx
) -> None:
    """Apaga venda ou acumulado manual Justos de qualquer comercial, só em mês aberto (auditado).
    `data` e `valor_centavos` são os que o editor viu na lista: se mudaram, 409."""
    ctx.exige_editor()
    tabela = "metas_vendas" if tipo == "venda" else "metas_acumulados"
    filtro = "WHERE id=:i AND seguradora_codigo='justos'"
    with erros_de_negocio():
        # Mesma ordem de importar.py: venda, competência e, dentro da função, a do tenant.
        if tipo == "venda":
            vendas = ctx.sql(f"SELECT id_venda FROM metas_vendas {filtro}", i=ident).scalars()
            travar(ctx, "venda", {("justos", v) for v in vendas})
        alvo = ctx.sql(f"SELECT usuario_id,data FROM {tabela} {filtro}", i=ident).first()
        if alvo:
            mes = str(alvo.data.replace(day=1))
            travar(ctx, "competencia", {("justos", mes)}, alvo.usuario_id)
        ctx.sql(
            "SELECT justos_manual_excluir(:t,:i,:d,:v)",
            t=tipo,
            i=ident,
            d=data,
            v=valor_centavos,
        )


def eventos_publicados(
    ctx: Contexto, usuario: UUID, inicio: date, fim: date
) -> list[tuple[Any, ...]]:
    return [
        (r.data, "justos", "auto", r.valor, False)
        for r in ctx.sql("SELECT * FROM justos_renda_eventos(:u,:a,:b)", u=usuario, a=inicio, b=fim)
    ]


def _emissoes(p: PacoteJustos, mes: date) -> dict[date, int]:
    """O que o mês soma nas Metas, por dia; dia zerado não conta."""
    dias = ((d.date, d.premium_cents + d.adjustment_cents) for d in p.days)
    return {dia: valor for dia, valor in dias if valor and dia.replace(day=1) == mes}


def conferencia(
    ctx: Contexto, usuario: UUID, mes: date, dia: date, periodo: str
) -> ConferenciaJustos | None:
    # Competência fechada nunca vira oficial: não há conferência a mostrar.
    if mes < _abertura(ctx):
        return None
    # Mês oficial de outro titular também não está em conferência. O comercial vê a competência,
    # mas a RLS esconde a posição alheia: sem a publicada do próprio titular, não há conferência.
    row = ctx.sql(
        """SELECT i.id,i.payload,p.payload AS publicado FROM justos_renda_importacoes i
        LEFT JOIN justos_renda_competencias c ON c.competencia=:m
        LEFT JOIN justos_renda_importacoes p ON p.id=c.importacao_id AND p.usuario_id=i.usuario_id
        WHERE i.usuario_id=:u AND i.ativa AND (c.importacao_id IS NULL OR p.id<>i.id)""",
        u=usuario,
        m=mes,
    ).first()
    if not row:
        return None
    p = PacoteJustos.model_validate(row.payload)
    if not any(m.month == mes for m in p.months):
        return None
    # A coleta diária cria versão nova só pelo corte: valor igual ao publicado já está nas Metas.
    if row.publicado and _emissoes(p, mes) == _emissoes(
        PacoteJustos.model_validate(row.publicado), mes
    ):
        return None
    value = sum(
        d.premium_cents + d.adjustment_cents
        for d in p.days
        if mes <= d.date <= dia and (periodo != "dia" or d.date == dia)
    )
    return ConferenciaJustos(
        importacao_id=row.id, corte=p.end, valor_centavos=value, bloqueios=p.blockers.total
    )
