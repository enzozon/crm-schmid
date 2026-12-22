"""Importação e consulta de posições do bot externo, sem acessar o portal da seguradora."""

import hashlib
import json
from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.auth.deps import erros_de_negocio, exige_papel
from app.justos.schemas import ConferenciaJustos, ImportarJustos, PacoteJustos, PosicaoJustos
from app.metas.contexto import Contexto, Ctx

router = APIRouter(
    prefix="/justos/renda",
    tags=["renda-justos"],
    dependencies=[Depends(exige_papel("gestor", "administrativo", "comercial"))],
)
CAMPOS = "id,usuario_id,importado_em,ativa,publicada,payload AS pacote"


def _posicao(ctx: Contexto, ident: UUID) -> PosicaoJustos:
    r = (
        ctx.sql(f"SELECT {CAMPOS} FROM justos_renda_importacoes WHERE id=:i", i=ident)
        .mappings()
        .first()
    )
    if r is None:
        raise HTTPException(404, "Posição não encontrada")
    return PosicaoJustos.model_validate(dict(r))


@router.get("")
def consultar(ctx: Ctx, usuario_id: UUID | None = None) -> PosicaoJustos | None:
    usuario = usuario_id or ctx.usuario
    ctx.titular(usuario)
    ident = ctx.sql(
        "SELECT id FROM justos_renda_importacoes WHERE usuario_id=:u AND ativa", u=usuario
    ).scalar_one_or_none()
    return _posicao(ctx, ident) if ident else None


@router.post("", max_body_size=2 * 1024 * 1024)
def importar(entrada: ImportarJustos, ctx: Ctx) -> PosicaoJustos:
    ctx.exige_editor()
    ctx.titular(entrada.usuario_id)
    p = entrada.pacote
    if p.end > ctx.hoje:
        raise HTTPException(422, "Corte posterior à data atual")
    body = json.dumps(p.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    sha = hashlib.sha256(body.encode()).hexdigest()
    with erros_de_negocio():
        ctx.sql(
            "SELECT pg_advisory_xact_lock(hashtextextended(:k,0))",
            k=f"justos:{ctx.tenant}:{entrada.usuario_id}",
        )
        ctx.sql(
            "SELECT pg_advisory_xact_lock(hashtextextended(:k,0))",
            k=f"justos-artifact:{ctx.tenant}:{sha}",
        )
        existing = ctx.sql(
            "SELECT id,usuario_id FROM justos_renda_importacoes WHERE arquivo_sha256=:s", s=sha
        ).first()
        if existing:
            if existing.usuario_id != entrada.usuario_id:
                raise HTTPException(409, "Artefato já atribuído a outro titular")
            return _posicao(ctx, existing.id)
        previous = ctx.sql(
            "SELECT inicio,fim FROM justos_renda_importacoes "
            "WHERE usuario_id=:u AND ativa FOR UPDATE",
            u=entrada.usuario_id,
        ).first()
        if previous and (p.start > previous.inicio or p.end < previous.fim):
            raise HTTPException(409, "Posição anterior ou cobertura reduzida")
        ctx.sql(
            "UPDATE justos_renda_importacoes SET ativa=false WHERE usuario_id=:u AND ativa",
            u=entrada.usuario_id,
        )
        ident = ctx.sql(
            """INSERT INTO justos_renda_importacoes
        (usuario_id,arquivo_sha256,inicio,fim,payload)
        VALUES(:u,:s,:a,:b,CAST(:p AS jsonb)) RETURNING id""",
            u=entrada.usuario_id,
            s=sha,
            a=p.start,
            b=p.end,
            p=body,
        ).scalar_one()
    return _posicao(ctx, ident)


@router.post("/{ident}/publicar")
def publicar(ident: UUID, ctx: Ctx) -> PosicaoJustos:
    ctx.exige_editor()
    with erros_de_negocio():
        ctx.sql("SELECT justos_renda_publicar(:i)", i=ident)
    return _posicao(ctx, ident)


def eventos_publicados(
    ctx: Contexto, usuario: UUID, inicio: date, fim: date
) -> list[tuple[Any, ...]]:
    return [
        (r.data, "justos", "auto", r.valor, False)
        for r in ctx.sql("SELECT * FROM justos_renda_eventos(:u,:a,:b)", u=usuario, a=inicio, b=fim)
    ]


def conferencia(
    ctx: Contexto, usuario: UUID, mes: date, dia: date, periodo: str
) -> ConferenciaJustos | None:
    row = ctx.sql(
        "SELECT id,payload FROM justos_renda_importacoes "
        "WHERE usuario_id=:u AND ativa AND NOT publicada",
        u=usuario,
    ).first()
    if not row:
        return None
    p = PacoteJustos.model_validate(row.payload)
    if not any(m.month == mes for m in p.months):
        return None
    value = sum(
        d.premium_cents + d.adjustment_cents
        for d in p.days
        if mes <= d.date <= dia and (periodo != "dia" or d.date == dia)
    )
    return ConferenciaJustos(
        importacao_id=row.id, corte=p.end, valor_centavos=value, bloqueios=p.blockers.total
    )
