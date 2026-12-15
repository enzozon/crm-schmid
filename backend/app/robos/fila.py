"""Fila de preparo dos cadastros nas seguradoras e meta semanal da equipe."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.cadastros.disparo import recusa_robo

SEGURADORAS = {
    "excelsior": "excelsior",
    "mapfre": "mapfre",
    "suhai": "suhai",
    "bradesco_cadastro": "bradesco",
}


class ItemFila(BaseModel):
    par_id: UUID
    pedido_id: UUID
    protocolo: str
    corretora: str
    desde: datetime
    situacao: Literal["esperando", "na_fila", "rodando", "previa_pronta", "bloqueado"]
    motivo: str | None
    # desfecho da última preparação do par; null se ele nunca foi preparado
    preparo_situacao: str | None
    preparo_motivo: str | None


class Ignorado(BaseModel):
    par_id: UUID
    motivo: str


class Disparo(BaseModel):
    disparados: int
    ignorados: list[Ignorado]


class DiaRobos(BaseModel):
    data: date
    preparados: int


class SemanaRobos(BaseModel):
    inicio: date
    preparados: int
    esperando: int
    dias: list[DiaRobos]


def itens(db: Session, seguradora: str) -> list[ItemFila]:
    rows = db.execute(
        text("SELECT * FROM robos_fila(:s) ORDER BY desde, par_id"), {"s": seguradora}
    ).mappings()
    return [ItemFila.model_validate(row) for row in rows]


def preparar_lote(db: Session, seguradora: str) -> Disparo:
    # Cliques simultâneos do mesmo tenant leem a fila em sequência, inclusive se o
    # worker já concluiu o preparo entre os dois pedidos.
    db.execute(
        text("""
        SELECT pg_advisory_xact_lock(hashtextextended(
            'robos:disparar:' || app_current_tenant()::text || ':' || :seguradora, 0))
    """),
        {"seguradora": seguradora},
    )
    resultado = Disparo(disparados=0, ignorados=[])
    # mesma ordem de trava do conciliar-base (par.id); na ordem da tela os dois se travariam
    for item in sorted(itens(db, seguradora), key=lambda i: i.par_id):
        if item.situacao == "previa_pronta":
            continue
        if item.situacao in ("na_fila", "rodando"):
            resultado.ignorados.append(Ignorado(par_id=item.par_id, motivo="ja_na_fila"))
            continue
        # cadastro_disparar_robo não confere o envio sem reconciliação
        if item.motivo == "envio_sem_reconciliacao":
            resultado.ignorados.append(Ignorado(par_id=item.par_id, motivo=item.motivo))
            continue
        try:
            with db.begin_nested():
                db.execute(text("SELECT cadastro_disparar_robo(:id)"), {"id": item.par_id})
        except DBAPIError as erro:
            motivo = recusa_robo(erro)
            if motivo is None:
                if getattr(erro.orig, "sqlstate", None) != "P0002":
                    raise
                motivo = "par_nao_encontrado"
            resultado.ignorados.append(Ignorado(par_id=item.par_id, motivo=motivo))
        else:
            resultado.disparados += 1
    return resultado


def meta_semanal(db: Session) -> SemanaRobos:
    rows = db.execute(
        text("""
        WITH semana AS (
            SELECT date_trunc('week', now() AT TIME ZONE 'America/Sao_Paulo')::date AS inicio
        ), preparados AS (
            SELECT p.* FROM semana, LATERAL robos_preparados_semana(inicio) p
        ), esperando AS (
            SELECT count(*) AS total FROM robos_fila(NULL) f WHERE situacao='esperando'
              AND NOT EXISTS (SELECT FROM preparados p WHERE p.par_id=f.par_id)
        )
        SELECT inicio, inicio+i AS dia, esperando.total, count(p.par_id) AS preparados
        FROM semana CROSS JOIN generate_series(0,4) i CROSS JOIN esperando
        LEFT JOIN preparados p ON p.dia=inicio+i
        GROUP BY inicio,i,esperando.total ORDER BY i
    """)
    ).all()
    dias = [DiaRobos(data=r.dia, preparados=r.preparados) for r in rows]
    return SemanaRobos(
        inicio=rows[0].inicio,
        esperando=rows[0].total,
        preparados=sum(d.preparados for d in dias),
        dias=dias,
    )
