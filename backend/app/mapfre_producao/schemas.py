from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class LinhaMapfre(BaseModel):
    codigo: str
    nome: str
    lancamentos: int
    valor_centavos: int


class LinhaPreviaMapfre(LinhaMapfre):
    corretor_id: UUID | None


class ResumoMapfre(BaseModel):
    mes: date
    total_centavos: int
    lancamentos: int


class PreviaMapfre(ResumoMapfre):
    linhas: list[LinhaPreviaMapfre]
    conferencias: tuple[str, ...]
    avisos: list[str]
    sha256: str
    substitui: UUID | None
    total_atual_centavos: int | None
    diferenca_centavos: int | None


class PublicacaoMapfre(ResumoMapfre):
    relatorio_id: UUID
    status: Literal["publicado", "ja_publicado"]


class CorretoraMapfre(BaseModel):
    corretor_id: UUID
    nome: str
    lancamentos: int
    valor_centavos: int


class MesMapfre(ResumoMapfre):
    corretoras: list[CorretoraMapfre]
    sem_corretora: list[LinhaMapfre]


class ProducaoMapfre(BaseModel):
    ano: int
    meses: list[MesMapfre]
    meses_faltantes: list[date]
    meses_publicados: int
    total_centavos: int
