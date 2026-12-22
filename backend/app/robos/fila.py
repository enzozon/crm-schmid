"""Fila de preparo dos cadastros nas seguradoras."""

from collections.abc import Iterable
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.cadastros.disparo import enfileirar, recusa_robo
from app.robos.campos import CampoComErro, ler_campos
from app.robos.catalogo import Robo
from app.robos.conferencia import ConferenciaIndisponivel, Falta, conferir_par

SEGURADORAS: dict[Robo, str] = {
    "excelsior": "excelsior",
    "mapfre": "mapfre",
    "suhai": "suhai",
    "bradesco_cadastro": "bradesco",
    "zurich": "zurich",
    "metlife": "metlife",
    "youse": "youse",
}
_POR_SEGURADORA: dict[str, Robo] = {seg: robo for robo, seg in SEGURADORAS.items()}


class ItemFila(BaseModel):
    par_id: UUID
    pedido_id: UUID
    protocolo: str
    corretora: str
    desde: datetime
    etapa: Literal["falta_dado", "pronto", "previa", "esperando"]
    faltas: list[str]
    situacao: Literal["esperando", "na_fila", "rodando", "previa_pronta", "bloqueado"] | None
    motivo: str | None
    # desfecho da última preparação do par; null se ele nunca foi preparado
    preparo_situacao: str | None
    preparo_motivo: str | None
    campos: list[CampoComErro]


class Ignorado(BaseModel):
    par_id: UUID
    motivo: str
    faltas: list[Falta] | None = None


class Disparo(BaseModel):
    disparados: int
    ignorados: list[Ignorado]


class Selecao(BaseModel):
    par_ids: list[UUID] = Field(min_length=1, max_length=100)


def _itens_query(db: Session, seguradora: str | None) -> list[tuple[str, ItemFila]]:
    # Os eventos ligam o diagnóstico ao par. Exclui as execuções da etapa de envio.
    rows = db.execute(
        text("""
            WITH fila AS MATERIALIZED (SELECT * FROM robos_pedidos(:s)),
            envios AS MATERIALIZED (SELECT id::text FROM cadastro_envios_robo()),
            eventos AS (
                SELECT DISTINCT ON (e.par_id) e.par_id, e.origem, e.id, e.codigo
                FROM robos_eventos() e
                JOIN fila f ON f.par_id = e.par_id
                WHERE e.origem = 'execucao' AND NOT EXISTS (SELECT FROM envios WHERE id = e.id)
                ORDER BY e.par_id, e.em DESC, e.id DESC
            )
            SELECT f.*, d.diagnostico FROM fila f
            LEFT JOIN eventos e ON e.par_id = f.par_id AND e.codigo = f.preparo_motivo
            LEFT JOIN robos_diagnosticos() d ON (d.origem, d.id) = (e.origem, e.id)
            ORDER BY f.desde, f.par_id
        """),
        {"s": seguradora},
    ).mappings()
    return [
        (
            str(row["seguradora"]),
            ItemFila.model_validate(dict(row) | {"campos": ler_campos(row["diagnostico"])}),
        )
        for row in rows
    ]


def itens(db: Session, seguradora: str) -> list[ItemFila]:
    return [item for _, item in _itens_query(db, seguradora)]


def todas_filas(db: Session, robos: Iterable[Robo]) -> dict[Robo, list[ItemFila]]:
    """Fila de todos os robôs numa única leitura (P3, #390)."""
    resultado: dict[Robo, list[ItemFila]] = {robo: [] for robo in robos}
    for seguradora, item in _itens_query(db, None):
        robo = _POR_SEGURADORA.get(seguradora)
        if robo is not None and robo in resultado:
            resultado[robo].append(item)
    return resultado


def preparar_lote(db: Session, seguradora: str, par_ids: list[UUID]) -> Disparo:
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
    if db.scalar(
        text(
            "SELECT robo_pausado_motivo FROM seguradora_config "
            "WHERE tenant_id=app_current_tenant() AND seguradora=:s"
        ),
        {"s": seguradora},
    ):
        raise HTTPException(409, "robo_pausado")
    db.execute(text("SELECT robos_travar_selecao(:s,:ids)"), {"s": seguradora, "ids": par_ids})
    fila = {item.par_id: item for item in itens(db, seguradora)}
    for par_id in sorted(set(par_ids)):
        item = fila.get(par_id)
        motivo: str | None = None
        if item is None:
            motivo = "par_nao_encontrado"
        elif item.situacao in ("na_fila", "rodando"):
            motivo = "ja_na_fila"
        elif item.situacao != "esperando" and item.motivo not in (
            "faltam_documentos",
            "sem_relacionamento",
            "divergencia_bloqueia",
        ):
            # Em faltam_documentos o disparo volta a mesma execução, que só anexa.
            motivo = item.motivo or item.situacao or "status_invalido"
        if motivo:
            resultado.ignorados.append(Ignorado(par_id=par_id, motivo=motivo))
            continue
        try:
            conferencia = conferir_par(db, par_id, seguradora)
            if not conferencia.pronto:
                resultado.ignorados.append(
                    Ignorado(
                        par_id=par_id,
                        motivo="falta_dado",
                        faltas=conferencia.faltas,
                    )
                )
                continue
            enfileirar(db, par_id)
        except ConferenciaIndisponivel:
            resultado.ignorados.append(Ignorado(par_id=par_id, motivo="conferencia_indisponivel"))
        except DBAPIError as erro:
            if getattr(erro.orig, "sqlstate", None) == "42501":
                raise HTTPException(403, "Sem permissão") from None
            motivo = recusa_robo(erro)
            if motivo in ("robo_pausado", "robo_parado"):
                raise HTTPException(409, motivo) from erro
            if motivo is None:
                if getattr(erro.orig, "sqlstate", None) != "P0002":
                    raise
                motivo = "par_nao_encontrado"
            resultado.ignorados.append(Ignorado(par_id=par_id, motivo=motivo))
        else:
            resultado.disparados += 1
    return resultado
