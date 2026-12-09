from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

Tipo = Literal[
    "parada",
    "queda_mes_ano_anterior",
    "queda_acumulado_ano",
    "renovacao_baixa_auto",
    "renovacao_baixa_re",
    "renovacao_valor_alto",
    "sinistralidade_alta",
]
Situacao = Literal["aberto", "visto", "tratado", "descartado", "resolvido"]
Urgencia = Literal["normal", "alta"]
Acao = Literal["ligou", "visitou", "enviou_proposta", "outro"]
Motivo = Literal["sazonal", "ja_em_tratativa", "corretora_encerrada", "dado_errado", "outro"]


def primeiro_dia(valor: date) -> date:
    if valor.day != 1:
        raise ValueError("Use o primeiro dia do mês")
    return valor


Competencia = Annotated[date, AfterValidator(primeiro_dia)]


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Filtros(Entrada):
    situacao: Situacao | None = None
    tipo: Tipo | None = None
    urgencia: Urgencia | None = None
    competencia: Competencia | None = None
    responsavel_id: UUID | None = None
    limite: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class AlterarSituacao(Entrada):
    situacao: Literal["visto", "tratado", "descartado"]
    acao: Acao | None = None
    motivo: Motivo | None = None

    @model_validator(mode="after")
    def validar_campos(self) -> Self:
        for campo, situacao in (("acao", "tratado"), ("motivo", "descartado")):
            if self.situacao == situacao:
                if getattr(self, campo) is None:
                    raise ValueError(f"Informe {campo} para esta situação")
            elif campo in self.model_fields_set:
                raise ValueError(f"Campo {campo} não permitido para esta situação")
        return self


class Recalcular(Entrada):
    competencia: Competencia | None = None


class ResultadoCalculo(BaseModel):
    gerados: int
    atualizados: int
    resolvidos: int


class AlterarLimiar(Entrada):
    ativo: bool
    limiar: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=4)
    base_minima: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    janela_meses: int | None = Field(default=None, ge=1, le=24)
    marcos_dias: list[Annotated[int, Field(ge=1, le=365)]] | None = Field(
        default=None, min_length=1, max_length=365
    )


class ConfiguracaoAplicada(BaseModel):
    ativo: bool
    limiar: float | None
    base_minima: float | None
    janela_meses: int | None
    marcos_dias: list[int] | None


class Limiar(ConfiguracaoAplicada):
    tipo: Tipo
    atualizado_por: UUID | None
    atualizado_em: datetime


class Identificacao(BaseModel):
    id: UUID
    nome: str


class AlertaComercial(BaseModel):
    id: UUID
    corretor: Identificacao
    responsavel: Identificacao | None
    tipo: Tipo
    urgencia: Urgencia
    competencia: date
    vencimento: date | None
    marco_dias: int | None
    valor_atual: float | None
    valor_referencia: float | None
    variacao: float | None
    limiar_aplicado: ConfiguracaoAplicada
    situacao: Situacao
    motivo: Motivo | None
    acao: Acao | None
    gerado_em: datetime


class ListaAlertas(BaseModel):
    itens: list[AlertaComercial]
    total: int


class ResumoAlertas(BaseModel):
    por_tipo: dict[Tipo, int]
    urgencia_alta: int
