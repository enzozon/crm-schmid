"""Importações da produção MAPFRE. A posição oficial só usa coletas completas."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from app.auth.deps import DbDep, UsuarioAtual, exige_papel
from app.producao.mapfre_schemas import ColetaMapfre, PosicaoMapfre

router = APIRouter(prefix="/mapfre", tags=["producao-mapfre"])
GestorDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]


@router.post("/coletas", max_body_size=64 * 1024, responses={409: {}, 422: {}})
def importar(entrada: ColetaMapfre, db: DbDep, usuario: GestorDep) -> ColetaMapfre:
    agora = datetime.now(UTC)
    if entrada.coletado_em > agora + timedelta(minutes=5):
        raise HTTPException(422, "Horário de coleta posterior ao atual.")
    if entrada.fim > entrada.coletado_em.astimezone(ZoneInfo("America/Sao_Paulo")).date():
        raise HTTPException(422, "O período inclui datas posteriores à coleta.")

    db.execute(
        text("""
            INSERT INTO producao_mapfre_coletas (
                tenant_id, execucao_id, competencia, fim, coletado_em, estado,
                importado_por, pacote
            ) VALUES (:t, :i, :a, :b, :c, :e, :u, CAST(:p AS jsonb))
            ON CONFLICT (tenant_id, execucao_id) DO NOTHING
        """),
        {
            "t": usuario.tenant_id,
            "i": entrada.execucao_id,
            "a": entrada.inicio,
            "b": entrada.fim,
            "c": entrada.coletado_em,
            "e": entrada.estado,
            "u": usuario.id,
            "p": entrada.model_dump_json(),
        },
    )
    gravado = db.execute(
        text("""
            SELECT pacote FROM producao_mapfre_coletas
             WHERE tenant_id = :t AND execucao_id = :i
        """),
        {"t": usuario.tenant_id, "i": entrada.execucao_id},
    ).scalar_one()
    coleta = ColetaMapfre.model_validate(gravado)
    if coleta != entrada:
        raise HTTPException(409, "O identificador já foi usado para outro conteúdo.")
    return coleta


@router.get("", dependencies=[Depends(exige_papel("gestor", "administrativo"))])
def consultar(db: DbDep, competencia: date) -> PosicaoMapfre:
    if competencia.day != 1:
        raise HTTPException(422, "Informe o primeiro dia da competência.")

    # Uma única instrução assegura que a posição e a última tentativa sejam lidas
    # no mesmo snapshot, mesmo se outra importação terminar nesta consulta.
    oficial, ultima = db.execute(
        text("""
            SELECT (
                SELECT pacote FROM producao_mapfre_coletas
                 WHERE competencia = :c AND estado = 'completa'
                 ORDER BY fim DESC, coletado_em DESC, execucao_id DESC LIMIT 1
            ), (
                SELECT pacote FROM producao_mapfre_coletas
                 WHERE competencia = :c
                 ORDER BY coletado_em DESC, execucao_id DESC LIMIT 1
            )
        """),
        {"c": competencia},
    ).one()
    return PosicaoMapfre(
        competencia=competencia,
        oficial=ColetaMapfre.model_validate(oficial) if oficial is not None else None,
        ultima_tentativa=ColetaMapfre.model_validate(ultima) if ultima is not None else None,
    )
