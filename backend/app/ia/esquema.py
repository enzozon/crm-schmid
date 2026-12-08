"""Esquema da saída da IA (spec 017h). Regra 11: só documentos, só estes campos."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Fora da IA: CNPJ, razão social, endereço e SUSEP (regra 11).
NomeCampo = Literal[
    "banco_codigo",
    "agencia",
    "conta",
    "digito",
    "pix_chave",
    "whatsapp",
    "inscricao_municipal",
    "im_emitida_em",
    "socio",
    "responsavel_tecnico",
    "validade_documento",
]


class CampoExtraido(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campo: NomeCampo
    valor: str = Field(max_length=200)
    confianca: float = Field(ge=0, le=1)
    trecho: str = Field(max_length=300)


class Extracao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campos: list[CampoExtraido] = Field(max_length=40)
