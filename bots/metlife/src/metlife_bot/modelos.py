from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Modelo(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Controlador(Modelo):
    nome: str = Field(min_length=1)
    cpf: str = Field(min_length=1, repr=False)
    qualificacao: Literal["Controlador", "Administrador", "Procurador"]
    pep: bool | None = None
    esclarecimento: str = Field(default="", repr=False)


class Documento(Modelo):
    id: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    situacao: Literal["ok", "quarentena", "recusado"]


class SnapshotMetlife(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    tenant_id: UUID
    par_id: UUID
    pedido_id: UUID
    versao: str = Field(min_length=1)
    aceite_metlife: bool = Field(strict=True)
    dados_pj: dict[str, str | bool] = Field(repr=False)
    controladores: list[Controlador] = Field(repr=False)
    documentos: list[Documento]
    config: dict = Field(default_factory=dict)


class Pendencia(Modelo):
    campo: str
    codigo: str


class CadastroPendente(ValueError):
    def __init__(self, pendencias: list[Pendencia]):
        self.pendencias = pendencias
        super().__init__("cadastro_pendente")
