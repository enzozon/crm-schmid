"""Entradas limitadas do fluxo MetLife; identidade e aceite continuam no CRM."""

import re
from typing import Annotated, Literal, Self
from uuid import UUID

from metlife_bot.modelos import Controlador
from metlife_bot.seletores import CAMPOS_PJ
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Acao = Literal[
    "validar_documentos",
    "confirmar_assinaturas",
    "revogar_assinatura",
    "rascunho_provisionamento",
    "gerar",
    "enviar_documentos",
    "acompanhar",
]
EXTERNAS = frozenset({"gerar", "enviar_documentos", "acompanhar"})
TipoDocumento = Literal[
    "formulario_assinado",
    "comprovante_endereco",
    "comprovante_bancario",
    "contrato_social",
    "ultima_alteracao",
    "declaracao_sindical",
    "declaracao_sindicato",
    "comprovante_sindical",
]
# Os campos inequívocos do pedido não têm uma segunda fonte editável.
COMUNS = frozenset(
    {
        "PJ_razao_social",
        "PJ_cnpj",
        "PJ_codigo_susep",
        "PJ_nome_fantasia",
        "PJ_ccm",
        "PJ_cep",
        "PJ_bairro",
        "PJ_cidade",
        "PJ_uf",
        "PJ_telefone_1",
        "PJ_celular",
        "PJ_email",
        "PJ_email_confirmacao",
    }
)


class Complemento(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dados_pj: dict[str, str | bool] = Field(default_factory=dict, max_length=60, repr=False)
    controladores: list[Controlador] = Field(default_factory=list, max_length=4, repr=False)
    optou_contribuicao_sindical: bool | None = Field(default=None, strict=True)

    @field_validator("dados_pj", mode="before")
    @classmethod
    def campos_conhecidos(cls, valor: object) -> object:
        if not isinstance(valor, dict):
            raise ValueError("campos_invalidos")
        for campo, conteudo in valor.items():
            if campo not in CAMPOS_PJ or campo in COMUNS:
                raise ValueError("campo_nao_editavel")
            if type(conteudo) not in (str, bool):
                raise ValueError("tipo_invalido")
            if isinstance(conteudo, str) and (
                len(conteudo) > 2000 or any(ord(c) < 32 or ord(c) == 127 for c in conteudo)
            ):
                raise ValueError("texto_invalido")
        return valor

    @field_validator("controladores")
    @classmethod
    def pessoas_limitadas(cls, pessoas: list[Controlador]) -> list[Controlador]:
        for c in pessoas:
            cpf = re.sub(r"[. -]", "", c.cpf)
            if not re.fullmatch(r"[0-9]{11}", cpf):
                raise ValueError("cpf_invalido")
            if len(c.nome) > 200 or any(
                ord(n) < 32 or ord(n) == 127 for n in c.nome + c.esclarecimento
            ):
                raise ValueError("texto_invalido")
            if len(c.esclarecimento) > 2000:
                raise ValueError("texto_invalido")
            c.cpf = cpf
        return pessoas


class SalvarComplemento(BaseModel):
    model_config = ConfigDict(extra="forbid")
    versao: int = Field(ge=0, strict=True)
    dados: Complemento


class PedidoAcao(BaseModel):
    model_config = ConfigDict(extra="forbid")
    acao: Acao
    versao_fonte: str = Field(pattern=r"^[0-9a-f]{64}$")
    documentos: dict[UUID, TipoDocumento] = Field(default_factory=dict, max_length=30)
    signatarios: list[Annotated[int, Field(strict=True, ge=1, le=4)]] = Field(
        default_factory=list, max_length=4
    )
    confirmar_conferencia: bool = Field(default=False, strict=True)
    registro_assinatura: UUID | None = None
    titularidade_bancaria_conferida: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def atestacao(self) -> Self:
        if self.acao == "confirmar_assinaturas" and (
            not self.confirmar_conferencia
            or not self.signatarios
            or any(type(n) is not int or n not in range(1, 5) for n in self.signatarios)
        ):
            raise ValueError("conferencia_explicita_obrigatoria")
        if self.acao == "revogar_assinatura" and self.registro_assinatura is None:
            raise ValueError("registro_obrigatorio")
        return self
