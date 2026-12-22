from calendar import monthrange
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.metas.contexto import Contexto, Ctx, escrita, router
from app.metas.motor import chave
from app.producao.ritmo import uteis

Dinheiro = Annotated[int, Field(ge=0, le=10**15)]
Positivo = Annotated[int, Field(gt=0, le=10**15)]
TipoDesafio = Literal["sale", "contact", "check"]


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Identificador(BaseModel):
    id: UUID


class Meta(Entrada):
    usuario_id: UUID
    competencia: date
    seguradora_codigo: str
    mensal: Dinheiro
    divisor: Annotated[int, Field(gt=0, le=366)]
    week4: Dinheiro | None = None


class MetaPatch(Entrada):
    competencia: date | None = None
    mensal: Dinheiro | None = None
    divisor: Annotated[int, Field(gt=0, le=366)] | None = None
    week4: Dinheiro | None = None


class Desafio(Entrada):
    usuario_id: UUID
    tipo: TipoDesafio
    starts_on: date
    ends_on: date
    alvo: Positivo


class DesafioPatch(Entrada):
    starts_on: date | None = None
    ends_on: date | None = None
    alvo: Positivo | None = None


class Atividade(Entrada):
    tipo: Literal["contact", "visit", "check"]
    data: date
    corretora: Annotated[str, Field(max_length=200)] = ""
    desafio_id: UUID | None = None
    observacao: Annotated[str, Field(max_length=500)] | None = None


@router.post("/metas")
def nova_meta(ctx: Ctx, meta: Meta) -> Identificador:
    ctx.exige_editor()
    ctx.titular(meta.usuario_id)
    ctx.aberto(meta.competencia)
    if meta.competencia.day != 1:
        raise HTTPException(422, "Competência deve começar no dia 1")
    with escrita():
        id = ctx.sql(
            """INSERT INTO metas_financeiras(usuario_id,competencia,seguradora_codigo,
            mensal,divisor,week4) VALUES (:usuario_id,:competencia,:seguradora_codigo,:mensal,
            :divisor,coalesce(:week4,:mensal)) RETURNING id""",
            **meta.model_dump(),
        ).scalar_one()
    return Identificador(id=id)


def _revisao(ctx: Contexto, id: UUID, competencia: date | None) -> UUID:
    atual = ctx.sql("SELECT * FROM metas_financeiras WHERE id=:id FOR UPDATE", id=id).first()
    if atual is None:
        raise HTTPException(404, "Meta não encontrada")
    ctx.titular(atual.usuario_id)
    mes = competencia or atual.competencia
    ctx.aberto(mes)
    if mes == atual.competencia:
        return id
    if mes.day != 1 or mes < atual.competencia:
        raise HTTPException(422, "Competência inválida")
    # Uma meta herdada recebe uma revisão no mês solicitado. O mês de origem é histórico.
    if (
        not atual.ativa
        or ctx.sql(
            """SELECT 1 FROM metas_financeiras
        WHERE usuario_id=:u AND seguradora_codigo=:s AND competencia>:origem
          AND competencia<=:mes""",
            u=atual.usuario_id,
            s=atual.seguradora_codigo,
            origem=atual.competencia,
            mes=mes,
        ).first()
    ):
        raise HTTPException(409, "Revisão superada")
    with escrita():
        novo: UUID = ctx.sql(
            """INSERT INTO metas_financeiras
            (usuario_id,seguradora_codigo,competencia,mensal,divisor,week4)
            SELECT usuario_id,seguradora_codigo,:mes,mensal,:divisor,week4
            FROM metas_financeiras WHERE id=:id RETURNING id""",
            mes=mes,
            # o divisor de origem vale só para o mês dele; o PATCH pode trocar este
            divisor=len(uteis(mes, mes.replace(day=monthrange(mes.year, mes.month)[1]))),
            id=id,
        ).scalar_one()
    return novo


@router.patch("/metas/{id}")
def editar_meta(ctx: Ctx, id: UUID, meta: MetaPatch) -> Identificador:
    id = _revisao(ctx, id, meta.competencia)
    ctx.sql(
        """UPDATE metas_financeiras SET mensal=coalesce(:mensal,mensal),
        divisor=coalesce(:divisor,divisor),week4=coalesce(:week4,:mensal,week4) WHERE id=:id""",
        id=id,
        **meta.model_dump(),
    )
    return Identificador(id=id)


@router.delete("/metas/{id}")
def inativar_meta(ctx: Ctx, id: UUID, competencia: date | None = None) -> Identificador:
    ctx.exige_editor()
    id = _revisao(ctx, id, competencia)
    ctx.sql("UPDATE metas_financeiras SET ativa=false WHERE id=:id", id=id)
    return Identificador(id=id)


@router.post("/desafios")
def novo_desafio(ctx: Ctx, desafio: Desafio) -> Identificador:
    ctx.exige_editor()
    ctx.titular(desafio.usuario_id)
    ctx.aberto(desafio.starts_on)
    with escrita():
        id = ctx.sql(
            """INSERT INTO metas_desafios(usuario_id,tipo,starts_on,ends_on,alvo)
            VALUES (:usuario_id,:tipo,:starts_on,:ends_on,:alvo) RETURNING id""",
            **desafio.model_dump(),
        ).scalar_one()
    return Identificador(id=id)


def _alterar_desafio(ctx: Contexto, id: UUID, patch: DesafioPatch | None) -> Identificador:
    ctx.exige_editor()
    ctx.sql("SELECT pg_advisory_xact_lock(hashtextextended(CAST(:id AS text),1))", id=id)
    antigo = ctx.sql(
        "SELECT *,to_jsonb(d)::text AS anterior FROM metas_desafios d WHERE id=:id FOR UPDATE",
        id=id,
    ).first()
    if antigo is None:
        raise HTTPException(404, "Desafio não encontrado")
    ctx.aberto(antigo.starts_on)
    if antigo.cancelado_em:
        raise HTTPException(409, "Desafio cancelado")
    if patch is None:
        ctx.sql(
            "UPDATE metas_desafios SET cancelado_em=now(),"
            "cancelado_por=app_current_usuario() WHERE id=:id",
            id=id,
        )
    else:
        ctx.aberto(patch.starts_on or antigo.starts_on)
        with escrita():
            ctx.sql(
                """UPDATE metas_desafios SET starts_on=coalesce(:starts_on,starts_on),
            ends_on=coalesce(:ends_on,ends_on),alvo=coalesce(:alvo,alvo) WHERE id=:id""",
                id=id,
                **patch.model_dump(),
            )
    ctx.sql(
        """INSERT INTO metas_desafio_historico(desafio_id,usuario_id,antes,depois)
        SELECT id,usuario_id,CAST(:antes AS jsonb),to_jsonb(d) FROM metas_desafios d
        WHERE id=:id""",
        id=id,
        antes=antigo.anterior,
    )
    return Identificador(id=id)


@router.patch("/desafios/{id}")
def editar_desafio(ctx: Ctx, id: UUID, patch: DesafioPatch) -> Identificador:
    return _alterar_desafio(ctx, id, patch)


@router.delete("/desafios/{id}")
def cancelar_desafio(ctx: Ctx, id: UUID) -> Identificador:
    return _alterar_desafio(ctx, id, None)


@router.post("/atividades")
def atividade(ctx: Ctx, evento: Atividade) -> Identificador:
    ctx.comercial()
    if not ctx.hoje.replace(day=1) <= evento.data <= ctx.hoje:
        raise HTTPException(422, "Data fora da competência aberta")
    broker = chave(evento.corretora) if evento.tipo != "check" else ""
    if evento.tipo != "check" and not broker:
        raise HTTPException(422, "Informe a corretora")
    if evento.desafio_id:
        # A mesma trava na edição serializa cancelamento e lançamento sem UPDATE pelo comercial.
        ctx.sql(
            "SELECT pg_advisory_xact_lock(hashtextextended(CAST(:id AS text),1))",
            id=evento.desafio_id,
        )
        desafio = ctx.sql(
            "SELECT * FROM metas_desafios WHERE id=:id AND usuario_id=app_current_usuario()",
            id=evento.desafio_id,
        ).first()
        if desafio is None:
            raise HTTPException(404, "Desafio não encontrado")
        if desafio.cancelado_em:
            raise HTTPException(409, "Desafio cancelado")
        if evento.tipo != desafio.tipo or not desafio.starts_on <= evento.data <= desafio.ends_on:
            raise HTTPException(422, "Evento fora da janela ou tipo de desafio")
    elif evento.tipo == "check":
        raise HTTPException(422, "Informe o desafio")
    with escrita():
        id = ctx.sql(
            """INSERT INTO metas_atividades(data,tipo,broker_key,desafio_id,observacao)
            VALUES (:data,:tipo,:broker,:desafio_id,:observacao) RETURNING id""",
            broker=broker,
            **evento.model_dump(exclude={"corretora"}),
        ).scalar_one()
    return Identificador(id=id)


@router.delete("/atividades/{id}")
def apagar_atividade(ctx: Ctx, id: UUID) -> Identificador:
    ctx.comercial()
    dia = ctx.sql(
        "SELECT data FROM metas_atividades WHERE id=:id AND usuario_id=app_current_usuario()",
        id=id,
    ).scalar_one_or_none()
    if dia is None:
        raise HTTPException(404, "Atividade não encontrada")
    ctx.aberto(dia)
    ctx.sql("DELETE FROM metas_atividades WHERE id=:id", id=id)
    return Identificador(id=id)
