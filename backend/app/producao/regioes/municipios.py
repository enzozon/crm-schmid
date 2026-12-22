import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.producao.consultas import linhas
from app.producao.importadores.normalizacao import normalizar


def normalizar_cidade(texto: str | None) -> str:
    return normalizar(re.sub(r"[-/]\s*ES\s*$", "", texto or "", flags=re.I))


@dataclass(frozen=True)
class Municipio:
    codigo_ibge: int
    nome: str
    microrregiao: str
    intermediaria: str
    lat: float
    lng: float


def carregar_municipios(db: Session) -> dict[str, Municipio]:
    rows = linhas(
        db,
        """SELECT codigo_ibge,nome,nome_normalizado,microrregiao,intermediaria,
 lat::float AS lat,lng::float AS lng FROM municipios_es""",
    )
    return {r.pop("nome_normalizado"): Municipio(**r) for r in rows}
