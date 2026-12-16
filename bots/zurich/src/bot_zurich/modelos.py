"""Dados de entrada; nenhum campo empresarial tem valor padrão fictício."""
from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

TipoDocumento = Literal["contrato_social", "comprovante_bancario", "inscricao_municipal"]


class Modelo(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Evidencia(Modelo):
    valor: str
    trecho: str = Field(min_length=1, max_length=300)
    confianca: float = Field(ge=0, le=1)


class Documento(Modelo):
    id: UUID
    tipo: TipoDocumento
    mime: str
    conteudo: bytes = Field(repr=False)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidencias: dict[str, Evidencia]


class Cadastro(Modelo):
    tenant_id: UUID
    par_id: UUID
    pedido_id: UUID
    versao: str = Field(min_length=1)
    cnpj: str = Field(pattern=r"^\d{14}$")
    dados: dict[str, str] = Field(repr=False)
    # None: sem resposta; lista vazia: a corretora respondeu que ainda não tem ranking.
    ranking: list[dict[str, str]] | None
    aceite: bool

    @property
    def chave(self) -> str:
        return f"{self.tenant_id}:{self.cnpj}:zurich"


class Pendencia(Modelo):
    codigo: str
    campo: str


class Resultado(Modelo):
    situacao: Literal["pendente", "ocupado", "reconciliar", "enviado", "dados_mudaram"]
    protocolo: str | None = None
    pendencias: list[Pendencia] = Field(default_factory=list)


class Validacao(Modelo):
    hoje: date

