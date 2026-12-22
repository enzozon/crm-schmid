"""Contrato HTTP da base de corretores (telas da spec 011)."""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator
from pydantic_core import PydanticCustomError

from app.corretores.schemas import Cnpj, Email, Texto, so_digitos

Estado = Literal[
    "confirmado", "nao_achado_portal", "so_planilha", "outra_assessoria", "sem_cadastro"
]
# status_vinculo da 0008 menos nao_verificado (que vira null / "vazio")
Situacao = Literal[
    "cadastrado", "filial", "em_processo", "outra_assessoria", "nao_tem_interesse",
    "sem_cadastro", "nao_aprovado", "produtor",
]  # fmt: skip
FiltroSituacao = Situacao | Literal["vazio"]
SusepAlerta = Literal["suspensa", "nao_encontrada"]
Acao = Literal["aprovar", "trocar", "nova", "ignorar"]


class Vinculo(BaseModel):
    estado: Estado
    fonte: str | None = None
    texto_planilha: str | None = None
    situacao: Situacao | None = None


class CorretoraBase(BaseModel):
    id: uuid.UUID
    razao_social: str
    nome_fantasia: str | None
    documento: str | None  # CNPJ inteiro; CPF mascarado (***.XXX.XXX-**)
    susep: str | None
    cidade: str | None
    uf: str | None
    susep_alerta: SusepAlerta | None
    vinculos: dict[str, Vinculo]


class PaginaBase(BaseModel):
    itens: list[CorretoraBase]
    total: int
    contagem_situacao: dict[str, int]


class SituacaoFicha(BaseModel):
    seguradora: str
    situacao: Situacao | None
    fonte: str | None


class Contato(BaseModel):
    id: uuid.UUID
    nome: str | None
    telefone: str | None
    email: str | None
    cargo: str | None
    principal: bool


Telefone = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=40, pattern=r"^\+?[0-9(). -]+$")
]


class ContatoEditar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: Texto | None = None
    telefone: Telefone | None = None
    email: Email | None = None
    cargo: Texto | None = None
    principal: StrictBool = False

    @model_validator(mode="after")
    def validar_telefone(self) -> Self:
        if self.telefone is not None and not 8 <= len(so_digitos(self.telefone)) <= 15:
            raise PydanticCustomError("telefone_invalido", "Telefone inválido")
        return self


class ContatoCriar(ContatoEditar):
    @model_validator(mode="after")
    def validar_identificacao(self) -> Self:
        if self.nome is None and self.telefone is None and self.email is None:
            raise PydanticCustomError(
                "contato_sem_identificacao", "Informe nome, telefone ou e-mail"
            )
        return self


class VinculoEditar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    situacao: Situacao | None


class Ficha(BaseModel):
    id: uuid.UUID
    situacoes: list[SituacaoFicha]
    contatos: list[Contato]
    ultima_visita: date | None
    intervalo_visita_dias: int | None
    proxima_visita: date | None


class Seguradora(BaseModel):
    codigo: str
    nome: str
    ordem: int | None


class Candidato(BaseModel):
    corretor_id: uuid.UUID
    nome: str | None
    score: float | None


class ItemRevisao(BaseModel):
    id: int
    tipo: str
    corretor_id: uuid.UUID | None
    corretor_nome: str | None
    resumo: str
    candidato: Candidato | None
    pre_aprovado: bool


class FilaRevisao(BaseModel):
    abas: dict[str, int]
    itens: list[ItemRevisao]
    total: int


class DecisaoEntrada(BaseModel):
    """trocar: `corretor_id` (match_nome/contato) ou `valor` (CNPJ de sem_cnpj, número SUSEP)."""

    model_config = ConfigDict(extra="forbid")
    acao: Acao
    corretor_id: uuid.UUID | None = None
    valor: str | None = Field(default=None, max_length=30)


class PedidosConcluidos(BaseModel):
    """Pedidos de cadastro fechados pela situação gravada (spec 033, regra 5)."""

    pedidos_concluidos: int
    pedidos_com_robo: int  # continuam abertos


class DecisaoSaida(PedidosConcluidos):
    id: int
    decisao: str


class ErroLote(BaseModel):
    id: int
    codigo: str


class LoteSaida(PedidosConcluidos):
    aplicados: int
    erros: list[ErroLote]


StatusInativacao = Literal["pendente", "aprovada", "rejeitada"]


class SolicitacaoInativacao(BaseModel):
    id: uuid.UUID
    corretor_id: uuid.UUID
    corretor_nome: str
    etapa: str
    motivo: str
    seguradoras: list[str]
    data_pedido: date
    status: StatusInativacao
    criado_por_nome: str | None
    decidido_por_nome: str | None
    decidido_em: datetime | None
    motivo_decisao: str | None


class InativacaoDecisao(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decisao: Literal["aprovada", "rejeitada"]
    motivo: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
        | None
    ) = None

    @model_validator(mode="after")
    def _recusa_com_motivo(self) -> Self:
        if self.decisao == "rejeitada" and self.motivo is None:
            raise PydanticCustomError("motivo_obrigatorio", "Informe o motivo da recusa")
        return self


class ReceitaEntrada(BaseModel):
    cnpj: Cnpj


class ReceitaSaida(BaseModel):
    razao_social: str | None
    nome_fantasia: str | None
    municipio: str | None
    bairro: str | None
    uf: str | None
    situacao: str | None
