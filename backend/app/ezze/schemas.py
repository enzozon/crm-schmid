from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.ezze.juncao import Grupo, Origem
from app.ezze.valor import ClassificacaoRamo

GrupoEzze = Literal[
    "sem_corretora",
    "lider_a_conferir",
    "transporte",
    "a_parte",
    "boleto_a_conferir",
    "fora",
    "cancelada",
    "situacao_a_conferir",
]
FonteEzze = Literal["portal", "cotador"]


class NumeroEzze(BaseModel):
    """Endossos, apólices distintas, valor do portal (com IOF) e prêmio líquido.

    Apólice que só está no Cotador conta um endosso e zero no valor do portal.
    """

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
    """Código de pessoa física não sai: `codigo` nulo com `codigo_pf`. `fonte` diz de que portal
    é o código: o do Cotador não é o do Portal."""

    codigo: str | None
    codigo_pf: bool
    fonte: FonteEzze


class MesEzze(LinhaEzze):
    """Encerrado (`aberto` falso) com `fechado_em` nulo: nenhuma coleta fechou o mês.

    Os três grupos (`corretoras`, `sem_corretora`, `lider_a_conferir`) somam o total do mês
    (só produção: `com_iof` e `sem_iof`). `transporte` e `a_parte` ficam fora do total,
    com `liquido_centavos` igual a 0. `boleto_a_conferir` também fica fora: o líquido dele inclui
    juros. `apolices_fora`, `canceladas_cotador` e `situacao_cotador_a_conferir` não somam em nada.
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
    boleto_a_conferir: LinhaEzze | None
    endossos_divergentes: int
    apolices_a_conferir: int
    apolices_fora_da_lista: int
    apolices_fora: int
    canceladas_cotador: int
    situacao_cotador_a_conferir: int


class UltimaColetaEzze(BaseModel):
    coletada_em: datetime
    situacao: Literal["ok", "incompleta", "falha"]
    falha: str | None


class ProducaoEzze(BaseModel):
    ano: int
    dados_em: datetime | None
    ultima_coleta: UltimaColetaEzze | None
    cotador_em: datetime | None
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


class CotadorEzze(BaseModel):
    """O que o Cotador diz da apólice; o valor já é líquido."""

    emissao: date
    situacao: str
    valor_centavos: int


class ApoliceEzze(BaseModel):
    """A versão atual da apólice; `no_mes` diz quais endossos são do mês pedido.

    Os campos que só o Portal tem ficam nulos com `origem` "cotador".
    """

    numero: str
    origem: Origem
    grupo: Grupo
    fora_motivo: str | None
    cotador: CotadorEzze | None
    produto: str | None
    ramo: str | None
    classificacao_ramo: ClassificacaoRamo | None
    emissao: date
    vigencia_ini: date | None
    vigencia_fim: date | None
    status: str | None
    forma_pagamento: str | None
    valor_total_centavos: int | None
    corretor_id: UUID | None
    corretora: str | None
    codigo: str | None
    codigo_pf: bool
    fonte: FonteEzze | None
    a_conferir: list[str]
    na_lista: bool | None
    endossos: list[EndossoEzze]


class ApolicesEzze(BaseModel):
    total: int
    pagina: int
    por_pagina: int
    apolices: list[ApoliceEzze]
