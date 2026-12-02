"""Schemas da carteira (spec 006). Mensagens de validação nunca trazem o valor enviado."""

import re
import uuid
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.auth import seguranca

TipoPessoa = Literal["pf", "pj"]
Etapa = Literal["prospecto", "em_contato", "negociando", "ativo", "inativo", "encerrado", "perdido"]
TipoInteracao = Literal["ligacao", "whatsapp", "email", "reuniao", "visita", "outro"]
TipoConta = Literal["corrente", "poupanca", "pagamento"]
TitularTipo = Literal["corretor", "corretora"]


def so_digitos(valor: str) -> str:
    return re.sub(r"\D", "", valor)


def cpf_valido(d: str) -> bool:
    if len(d) != 11 or not d.isdigit() or d == d[0] * 11:
        return False
    for n in (9, 10):
        soma = sum(int(d[i]) * (n + 1 - i) for i in range(n))
        if soma * 10 % 11 % 10 != int(d[n]):
            return False
    return True


def cnpj_valido(d: str) -> bool:
    if len(d) != 14 or not d.isdigit() or d == d[0] * 14:
        return False
    for pesos in ([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]):
        resto = sum(int(d[i]) * p for i, p in enumerate(pesos)) % 11
        if (0 if resto < 2 else 11 - resto) != int(d[len(pesos)]):
            return False
    return True


_SO_DOCUMENTO = re.compile(r"[\d.\-/ ]+")


def _documento(valor: str) -> str:
    d = so_digitos(valor)
    if not _SO_DOCUMENTO.fullmatch(valor) or not (cpf_valido(d) or cnpj_valido(d)):
        raise ValueError("CPF/CNPJ inválido")
    return d


def _cnpj(valor: str) -> str:
    d = so_digitos(valor)
    if not _SO_DOCUMENTO.fullmatch(valor) or not cnpj_valido(d):
        raise ValueError("CNPJ inválido")
    return d


def _susep(valor: str) -> str:
    d = so_digitos(valor)
    if not re.fullmatch(r"[\d.\-/ ]+", valor) or not 1 <= len(d) <= 20:
        raise ValueError("SUSEP inválida")
    return d


def _cep(valor: str) -> str:
    d = so_digitos(valor)
    if len(d) != 8 or not re.fullmatch(r"[\d.\- ]+", valor):
        raise ValueError("CEP inválido")
    return d


def mascarar_documento(d: str | None) -> str | None:
    if d is None:
        return None
    if len(d) == 11:
        return f"***.{d[3:6]}.{d[6:9]}-**"
    return f"{d[:2]}.***.***/{d[8:12]}-**"


Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
TextoCurto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Documento = Annotated[str, Field(max_length=30), AfterValidator(_documento)]
Cnpj = Annotated[str, Field(max_length=30), AfterValidator(_cnpj)]
Susep = Annotated[str, Field(max_length=30), AfterValidator(_susep)]
Cep = Annotated[str, Field(max_length=10), AfterValidator(_cep)]
Uf = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{2}$", to_upper=True)]
Email = Annotated[
    str,
    Field(max_length=320, pattern=seguranca.EMAIL_PADRAO),
    AfterValidator(seguranca.canonizar_email),
]


def _data_visita(valor: object) -> object:
    if (
        type(valor) is date
        or isinstance(valor, str)
        and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", valor)
    ):
        return valor
    raise PydanticCustomError("data_invalida", "Informe uma data no formato AAAA-MM-DD")


DataVisita = Annotated[date, BeforeValidator(_data_visita)]
IntervaloVisita = Annotated[int, Field(strict=True, gt=0, le=2_147_483_647)]


class _Cadastro(BaseModel):
    """Campos editáveis comuns a criar e editar; extra=forbid barra responsavel_id no PATCH."""

    model_config = ConfigDict(extra="forbid")

    nome_fantasia: Texto | None = None
    susep: Susep | None = None
    nascimento: date | None = None
    email: Email | None = None
    telefone: TextoCurto | None = None
    whatsapp: TextoCurto | None = None
    cep: Cep | None = None
    logradouro: Texto | None = None
    numero: TextoCurto | None = None
    complemento: Texto | None = None
    bairro: Texto | None = None
    cidade: Texto | None = None
    uf: Uf | None = None
    grupo_economico: Texto | None = None
    multicalculo: Texto | None = None
    ultima_visita: DataVisita | None = None
    intervalo_visita_dias: IntervaloVisita | None = None


class CorretorCriar(_Cadastro):
    tipo: TipoPessoa
    nome: Texto
    documento: Documento
    etapa: Etapa = "prospecto"
    # Ignorado para comercial (responsável = ele mesmo); obrigatório para administrativo/gestor.
    responsavel_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _coerente_com_tipo(self) -> Self:
        if len(self.documento) != (11 if self.tipo == "pf" else 14):
            raise ValueError("documento não corresponde ao tipo (PF usa CPF, PJ usa CNPJ)")
        if self.tipo == "pf" and self.nome_fantasia is not None:
            raise ValueError("nome fantasia só para PJ")
        if self.tipo == "pj" and self.nascimento is not None:
            raise ValueError("nascimento só para PF")
        if self.etapa == "ativo" and self.susep is None:
            raise ValueError("SUSEP obrigatória para corretor ativo")
        return self


class CorretorEditar(_Cadastro):
    """Parcial: só os campos enviados mudam. Coerência com o tipo é checada no banco."""

    tipo: TipoPessoa | None = None
    nome: Texto | None = None
    documento: Documento | None = None
    etapa: Etapa | None = None


class ResponsavelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    responsavel_id: uuid.UUID


class Responsavel(BaseModel):
    id: uuid.UUID
    nome: str
    # falso se o responsável foi desativado ou deixou de ser comercial (redistribuir)
    valido: bool


class CorretorResumo(BaseModel):
    id: uuid.UUID
    tipo: TipoPessoa
    nome: str
    documento: str | None  # mascarado
    susep: str | None
    etapa: Etapa
    responsavel: Responsavel
    atualizado_em: datetime


class Corretor(BaseModel):
    id: uuid.UUID
    tipo: TipoPessoa
    nome: str
    nome_fantasia: str | None
    documento: str | None
    susep: str | None
    nascimento: date | None
    email: str | None
    telefone: str | None
    whatsapp: str | None
    cep: str | None
    logradouro: str | None
    numero: str | None
    complemento: str | None
    bairro: str | None
    cidade: str | None
    uf: str | None
    grupo_economico: str | None = None
    multicalculo: str | None = None
    ultima_visita: date | None = None
    intervalo_visita_dias: int | None = None
    situacao_receita: str | None = None
    etapa: Etapa
    responsavel: Responsavel
    fim_parceria_em: date | None
    anonimizado_em: datetime | None
    criado_em: datetime
    atualizado_em: datetime


class PaginaCorretores(BaseModel):
    itens: list[CorretorResumo]
    total: int
    # contagem por etapa com os mesmos filtros, exceto etapa; etapas sem linhas ficam de fora
    por_etapa: dict[Etapa, int]


class DadosBancariosIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    banco: Annotated[str, StringConstraints(pattern=r"^\d{3}$")] | None = None
    agencia: TextoCurto | None = None
    conta: TextoCurto | None = None
    tipo_conta: TipoConta | None = None
    pix: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]
        | None
    ) = None
    titular_tipo: TitularTipo
    titular_razao_social: Texto | None = None
    titular_cnpj: Cnpj | None = None

    @model_validator(mode="after")
    def _regras(self) -> Self:
        preenchidos = sum(
            v is not None for v in (self.banco, self.agencia, self.conta, self.tipo_conta)
        )
        if preenchidos not in (0, 4):
            raise ValueError("conta incompleta: informe banco, agência, conta e tipo juntos")
        if not preenchidos and self.pix is None:
            raise ValueError("informe a conta completa (banco, agência, conta, tipo) ou o Pix")
        corretora = self.titular_tipo == "corretora"
        tem_dados = self.titular_razao_social is not None or self.titular_cnpj is not None
        if corretora and (self.titular_razao_social is None or self.titular_cnpj is None):
            raise ValueError("titular corretora exige razão social e CNPJ")
        if not corretora and tem_dados:
            raise ValueError("razão social e CNPJ só quando o titular é a corretora")
        return self


class UsuarioResumo(BaseModel):
    id: uuid.UUID
    nome: str


class DadosBancarios(BaseModel):
    banco: str | None
    agencia: str | None
    conta: str | None
    tipo_conta: TipoConta | None
    pix: str | None
    titular_tipo: TitularTipo
    titular_razao_social: str | None
    titular_cnpj: str | None
    atualizado_em: datetime
    atualizado_por: UsuarioResumo


class InteracaoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tipo: TipoInteracao
    em: datetime | None = None
    resumo: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Interacao(BaseModel):
    id: int
    tipo: TipoInteracao
    em: datetime
    resumo: str | None
    autor: UsuarioResumo


class PaginaInteracoes(BaseModel):
    itens: list[Interacao]
    total: int
