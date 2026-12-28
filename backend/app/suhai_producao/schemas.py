from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

DocumentoSuhai = Literal["apolice", "endosso"]


class NumeroSuhai(BaseModel):
    quantidade: int
    valor_centavos: int


class LinhaSuhai(BaseModel):
    """`fechado` e `ajuste` (atual menos fechado) só existem se uma coleta fechou o mês."""

    documento: DocumentoSuhai
    atual: NumeroSuhai
    fechado: NumeroSuhai | None
    ajuste: NumeroSuhai | None


class LinhaCorretoraSuhai(LinhaSuhai):
    corretor_id: UUID
    nome: str


class LinhaSemCorretoraSuhai(LinhaSuhai):
    codigo: str


class MesSuhai(BaseModel):
    """Encerrado (`aberto` falso) com `fechado_em` nulo: nenhuma coleta viu o mês inteiro."""

    mes: date
    aberto: bool
    dados_em: datetime
    fechado_em: datetime | None
    fechado_depois_do_prazo: bool
    totais: list[LinhaSuhai]
    corretoras: list[LinhaCorretoraSuhai]
    sem_corretora: list[LinhaSemCorretoraSuhai]


class UltimaColetaSuhai(BaseModel):
    coletada_em: datetime
    situacao: Literal["ok", "falha"]
    falha: str | None


class ProducaoSuhai(BaseModel):
    ano: int
    dados_em: datetime | None
    ultima_coleta: UltimaColetaSuhai | None
    meses: list[MesSuhai]
