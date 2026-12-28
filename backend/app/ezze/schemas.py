from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.ezze.valor import ClassificacaoRamo

GrupoEzze = Literal["sem_corretora", "lider_a_conferir", "transporte", "a_parte"]


class NumeroEzze(BaseModel):
    """Endossos, apólices distintas, valor do portal (com IOF) e prêmio líquido."""

    endossos: int
    apolices: int
    valor_total_centavos: int
    liquido_centavos: int


class LinhaEzze(BaseModel):
    """`fechado` e `ajuste` (atual menos fechado) só existem se uma coleta fechou o mês."""

    atual: NumeroEzze
    fechado: NumeroEzze | None
    ajuste: NumeroEzze | None


class LinhaCorretoraEzze(LinhaEzze):
    corretor_id: UUID
    nome: str


class LinhaSemCorretoraEzze(LinhaEzze):
    """Código de pessoa física não sai: `codigo` nulo com `codigo_pf`."""

    codigo: str | None
    codigo_pf: bool


class MesEzze(LinhaEzze):
    """Encerrado (`aberto` falso) com `fechado_em` nulo: nenhuma coleta fechou o mês.

    Os três grupos (`corretoras`, `sem_corretora`, `lider_a_conferir`) somam o total do mês
    (só produção: `com_iof` e `sem_iof`). `transporte` e `a_parte` ficam fora do total,
    com `liquido_centavos` igual a 0.
    """

    mes: date
    aberto: bool
    dados_em: datetime | None
    fechado_em: datetime | None
    fechado_depois_do_prazo: bool
    corretoras: list[LinhaCorretoraEzze]
    sem_corretora: list[LinhaSemCorretoraEzze]
    lider_a_conferir: LinhaEzze | None
    transporte: LinhaEzze | None
    a_parte: LinhaEzze | None
    endossos_divergentes: int
    apolices_a_conferir: int
    apolices_fora_da_lista: int


class UltimaColetaEzze(BaseModel):
    coletada_em: datetime
    situacao: Literal["ok", "incompleta", "falha"]
    falha: str | None


class ProducaoEzze(BaseModel):
    ano: int
    dados_em: datetime | None
    ultima_coleta: UltimaColetaEzze | None
    meses: list[MesEzze]


class ParcelaEzze(BaseModel):
    parcela: int
    vencimento: date
    valor_centavos: int
    status: str


class EndossoEzze(BaseModel):
    endosso: str
    tipo: str
    emissao: date
    valor_total_centavos: int
    situacao_parcela: str | None
    diverge: bool
    no_mes: bool
    parcelas: list[ParcelaEzze]


class ApoliceEzze(BaseModel):
    """A versão atual da apólice; `no_mes` diz quais endossos são do mês pedido."""

    numero: str
    produto: str
    ramo: str
    classificacao_ramo: ClassificacaoRamo
    emissao: date
    vigencia_ini: date
    vigencia_fim: date
    status: str
    forma_pagamento: str
    valor_total_centavos: int
    corretor_id: UUID | None
    corretora: str | None
    codigo: str | None
    codigo_pf: bool
    a_conferir: list[str]
    na_lista: bool
    endossos: list[EndossoEzze]


class ApolicesEzze(BaseModel):
    total: int
    pagina: int
    por_pagina: int
    apolices: list[ApoliceEzze]
