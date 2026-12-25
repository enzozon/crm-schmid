"""Contador de aberturas do Google Maps (spec 049): decide antes de entregar a chave."""

import logging

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.producao.schemas import AberturaMapa

logger = logging.getLogger(__name__)


def abrir(db: Session, chave: str | None) -> AberturaMapa:
    if not (chave := (chave or "").strip()):
        return AberturaMapa(pode_abrir=False, motivo="sem_chave", chave=None)
    try:
        # contador travado não pode segurar a tela: sem resposta em 2 s, abre o 3D
        db.execute(text("SELECT set_config('lock_timeout', '2s', true)"))
        pode = db.execute(text("SELECT mapa_abrir()")).scalar_one()
        db.commit()  # a chave só sai com a abertura gravada
    except SQLAlchemyError:
        db.rollback()
        logger.warning("Contador de aberturas do mapa indisponível")
        return AberturaMapa(pode_abrir=False, motivo="indisponivel", chave=None)
    if not pode:
        return AberturaMapa(pode_abrir=False, motivo="limite", chave=None)
    return AberturaMapa(pode_abrir=True, motivo=None, chave=chave)
