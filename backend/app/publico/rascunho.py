"""Rascunho do cadastro e funil por etapa (spec 020, T20-2).

O texto canônico do aviso LGPD fica aqui: o servidor recalcula o SHA-256 do que o portal exibiu
(mesmo padrão de app.publico.aceite). Cópia exata do texto em portal/src/lib/cadastro.ts (T20-5);
mudou o texto, mude AVISO_RASCUNHO_VERSAO nos dois lados.
"""

import hashlib
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import HTTPException
from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.corretores.schemas import cnpj_valido
from app.publico.pedido import Codigo, Fechado, Opcao, Texto, TokenCompletar

AVISO_RASCUNHO_VERSAO = "2026-12-09"
# mesmos valores de site.* (portal/src/data/site.ts), usados na página /privacidade
SITE_NOME = "Schmid Assessoria de Seguros"
SITE_CNPJ = "44.922.658/0001-26"
SITE_DPO = "suporte@tschmid.com.br"
AVISO_TITULO = "Salvamento dos dados informados até aqui"
AVISO_PARAGRAFOS = (
    f"Para que possamos retomar o contato caso o cadastro não seja concluído, a {SITE_NOME},"
    f" inscrita no CNPJ {SITE_CNPJ}, na qualidade de controladora, salvará os dados informados"
    " neste formulário a partir deste ponto: o CNPJ e a razão social da corretora, o nome, o"
    " e-mail, o telefone e o WhatsApp do contato, e, à medida que as etapas forem concluídas, as"
    " seguradoras escolhidas e os dados cadastrais da corretora.",
    "Esses dados serão tratados com base no seu consentimento (art. 7º, inciso I, da Lei nº"
    " 13.709/2018 – LGPD), exclusivamente para retomar o contato sobre este cadastro e permitir"
    " que você o conclua sem preencher tudo de novo. Eles não serão usados para outra finalidade"
    " nem compartilhados com terceiros, inclusive seguradoras, antes do envio do cadastro.",
    "Dados bancários, chave PIX e documentos não são salvos nesta fase: eles só são recebidos no"
    " envio final do cadastro.",
    "Se o cadastro não for retomado em 90 (noventa) dias, os dados salvos serão eliminados. Você"
    " pode revogar este consentimento e pedir a eliminação a qualquer momento, pelo botão"
    ' "Apagar meus dados salvos" neste formulário ou pelo e-mail'
    f" {SITE_DPO}, sem prejuízo da continuidade do cadastro.",
    "Caso não concorde, você pode continuar o cadastro normalmente, sem que os dados sejam salvos"
    " antes do envio.",
)


def texto_aviso() -> str:
    """Texto exibido: versão, título e os parágrafos, um por linha (sem os botões)."""
    return "\n".join([f"Aviso {AVISO_RASCUNHO_VERSAO}", AVISO_TITULO, *AVISO_PARAGRAFOS])


def sha256_aviso() -> str:
    return hashlib.sha256(texto_aviso().encode()).hexdigest()


CONTATO = ("cnpj", "razao_social", "contato_nome", "email", "telefone", "whatsapp")
# regra 3: nunca no rascunho (o banco também recusa, com CHECK)
PROIBIDOS = ("banco_codigo", "agencia", "conta", "digito", "pix_tipo", "pix_chave", "pagamento")
# nomes (nunca valores) do último campo tocado; fora da lista vira "outro" (igual ao SQL)
CAMPOS_FUNIL = frozenset(
    {
        *CONTATO, "susep", "cep", "logradouro", "numero", "complemento", "bairro", "cidade",
        "uf", "inscricao_municipal", "multicalculo", "foco", "producao_ano", "simples",
        "aliquota_iss", "seguradoras", "documentos", *PROIBIDOS[:-1], "aceite",
    }
)  # fmt: skip

Email = Annotated[str, StringConstraints(max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
Telefone = Annotated[str, StringConstraints(max_length=200, pattern=r"^\+?[0-9 ()-]+$")]


class DadosRascunho(Fechado):
    """CAMPOS_RASCUNHO: contato da etapa 1 e o resto das etapas 2 a 4. Vazio = null."""

    cnpj: Annotated[str, StringConstraints(pattern=r"^\d{14}$")] | None = None
    razao_social: Texto | None = None
    contato_nome: Texto | None = None
    email: Email | None = None
    telefone: Telefone | None = None
    whatsapp: Telefone | None = None
    susep: Texto | None = None
    cep: Texto | None = None
    logradouro: Texto | None = None
    numero: Texto | None = None
    complemento: Texto | None = None
    bairro: Texto | None = None
    cidade: Texto | None = None
    uf: Texto | None = None
    inscricao_municipal: Texto | None = None
    multicalculo: Annotated[list[Opcao], Field(max_length=30)] | None = None
    foco: Annotated[list[Opcao], Field(max_length=30)] | None = None
    producao_ano: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    simples: bool | None = None
    aliquota_iss: Annotated[float, Field(ge=0, le=5, allow_inf_nan=False)] | None = None
    autopreenchimento_falhou: bool | None = None
    seguradoras: Annotated[list[Codigo], Field(max_length=30)] | None = None

    @model_validator(mode="before")
    @classmethod
    def _vazio_e_null(cls, dados: Any) -> Any:
        if isinstance(dados, dict):
            return {
                k: None if isinstance(v, str) and not v.strip() else v for k, v in dados.items()
            }
        return dados

    @field_validator("cnpj")
    @classmethod
    def _cnpj(cls, valor: str | None) -> str | None:
        if valor is not None and not cnpj_valido(valor):
            raise ValueError("CNPJ inválido")
        return valor

    @field_validator("telefone", "whatsapp")
    @classmethod
    def _digitos(cls, valor: str | None) -> str | None:
        if valor is not None and not 10 <= sum(c.isdigit() for c in valor) <= 13:
            raise ValueError("Telefone inválido")
        return valor


def validar_dados(bruto: dict[str, Any], *, criar: bool = False) -> dict[str, Any]:
    """422 {campo}: chave bancária com o próprio nome, chave desconhecida como `dados` (a chave
    vem do cliente e pode ser um dado pessoal), valor inválido com o nome do campo."""
    for chave in bruto:
        if chave in PROIBIDOS:
            raise HTTPException(422, detail={"campo": chave})
        if chave not in DadosRascunho.model_fields:
            raise HTTPException(422, detail={"campo": "dados"})
    try:
        dados = DadosRascunho.model_validate(bruto)
    except ValidationError as erro:
        loc = erro.errors()[0].get("loc", ())
        campo = loc[0] if loc and isinstance(loc[0], str) else "dados"
        raise HTTPException(422, detail={"campo": campo}) from None
    if criar:
        for campo in ("cnpj", "contato_nome", "email"):
            if getattr(dados, campo) is None:
                raise HTTPException(422, detail={"campo": campo})
    if criar and dados.telefone is None and dados.whatsapp is None:
        raise HTTPException(422, detail={"campo": "telefone"})
    return dados.model_dump(exclude_unset=True)


class RascunhoCriar(Fechado):
    aviso_versao: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    aviso_hash: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    dados: dict[str, Any]


class RascunhoCriado(BaseModel):
    """O token sai só aqui; o banco guarda o SHA-256."""

    token: str


class RascunhoSalvar(Fechado):
    token: TokenCompletar
    etapa: Annotated[int, Field(ge=1, le=4)]
    dados: dict[str, Any]


class RascunhoToken(Fechado):
    token: TokenCompletar


class RascunhoDescartar(Fechado):
    # sem formato estrito: token inexistente ou estranho também dá 204
    token: Annotated[str, StringConstraints(max_length=200)]


class ContatoRascunho(BaseModel):
    cnpj: str
    razao_social: str | None
    contato_nome: str | None
    email: str | None
    telefone: str | None
    whatsapp: str | None


class RascunhoLido(BaseModel):
    etapa_concluida: int
    contato: ContatoRascunho
    dados: dict[str, Any]
    expira_em: datetime


class FunilEvento(Fechado):
    etapa: Annotated[int, Field(ge=1, le=5)]
    acao: Literal["entrou", "concluiu", "saiu"]
    campo: Annotated[str, StringConstraints(max_length=200)] | None = None
    segundos: Annotated[int, Field(ge=0, le=3600)] | None = None

    @field_validator("campo")
    @classmethod
    def _campo(cls, valor: str | None) -> str | None:
        return valor if valor is None or valor in CAMPOS_FUNIL else "outro"

    @field_validator("segundos")
    @classmethod
    def _so_concluiu(cls, valor: int | None, info: ValidationInfo) -> int | None:
        if valor is not None and info.data.get("acao") != "concluiu":
            raise ValueError("segundos só com concluiu")
        return valor
