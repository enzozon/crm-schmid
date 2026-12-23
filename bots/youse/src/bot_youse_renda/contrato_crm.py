"""Contrato tipado entre o bot e o CRM Schmid (design, seção 7.3).

O CRM só depende deste módulo: qualquer mudança de campo sobe `VERSAO_CONTRATO`.
"""

import calendar
import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    model_validator,
)

VERSAO_CONTRATO: Literal["2"] = "2"  # 2: campo `avisos`

FUSO = ZoneInfo("America/Sao_Paulo")

# Os limites são os das colunas do CRM: numeric(14, 2) e integer.
Dinheiro = Annotated[
    Decimal,
    Field(max_digits=14, decimal_places=2),
    PlainSerializer(lambda v: f"{v.quantize(Decimal('0.01'))}", return_type=str),
]
Quantidade = Annotated[int, Field(ge=0, le=2**31 - 1)]
Conferencia = Literal["ok", "nao_confere", "erro"]

CARDS: tuple[str, ...] = (
    "vendas_novas",
    "premio_emitido",
    "premio_liquido",
    "apolices_ativas",
    "vendas_realizadas",
    "cotacoes_realizadas",
    "renovacoes",
    "cancelamento_valor",
    "cancelamentos_qtd",
)
CARDS_DINHEIRO = frozenset(
    {"vendas_novas", "premio_emitido", "premio_liquido", "cancelamento_valor"}
)


class MesYouse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    competencia: date
    periodo_fim: date
    fechado: bool
    vendas_novas: Dinheiro
    premio_emitido: Dinheiro
    premio_liquido: Dinheiro
    apolices_ativas: Quantidade
    vendas_realizadas: Quantidade
    cotacoes_realizadas: Quantidade
    renovacoes: Quantidade
    cancelamento_valor: Dinheiro
    cancelamentos_qtd: Quantidade
    conferencia: Conferencia
    regras_falhas: list[str]
    avisos: list[str]  # não bloqueiam: linhas do CSV que o card não contou
    csv_vendas_sha256: str
    csv_cancelamentos_sha256: str

    @model_validator(mode="after")
    def _periodo(self) -> Self:
        if self.competencia.day != 1:
            raise ValueError("competencia começa no dia 1")
        if self.periodo_fim.replace(day=1) != self.competencia:
            raise ValueError("periodo_fim fica no mês da competencia")
        ultimo = calendar.monthrange(self.periodo_fim.year, self.periodo_fim.month)[1]
        if self.fechado and self.periodo_fim.day != ultimo:
            raise ValueError("mês fechado vai até o último dia")
        return self

    def cards(self) -> dict[str, Decimal | int]:
        return {nome: getattr(self, nome) for nome in CARDS}

    def conteudo_sha256(self) -> str:
        """Hash só dos 9 valores e do período: mesmo conteúdo = "sem novidade"."""
        canonico = {
            "competencia": self.competencia.isoformat(),
            "periodo_fim": self.periodo_fim.isoformat(),
            **{
                nome: (f"{v.quantize(Decimal('0.01'))}" if isinstance(v, Decimal) else v)
                for nome, v in self.cards().items()
            },
        }
        texto = json.dumps(canonico, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(texto.encode()).hexdigest()


class LoteYouse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    versao_contrato: Literal["2"] = VERSAO_CONTRATO
    coletado_em: AwareDatetime
    assessoria: Annotated[str, Field(max_length=200, pattern=r"^[^\x00-\x1f]*$")]
    meses: list[MesYouse]

    @model_validator(mode="after")
    def _coleta(self) -> Self:
        try:
            dia = self.coletado_em.astimezone(FUSO).date()
        except OverflowError as erro:
            raise ValueError("coletado_em fora do calendário") from erro
        if any(mes.periodo_fim > dia for mes in self.meses):
            raise ValueError("periodo_fim depois da coleta")
        return self
