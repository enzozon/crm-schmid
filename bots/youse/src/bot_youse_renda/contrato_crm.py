"""Contrato tipado entre o bot e o CRM Schmid (design, seção 7.3).

O CRM só depende deste módulo: qualquer mudança de campo sobe `VERSAO_CONTRATO`.
"""

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, PlainSerializer

VERSAO_CONTRATO: Literal["2"] = "2"  # 2: campo `avisos`

Dinheiro = Annotated[
    Decimal, PlainSerializer(lambda v: f"{v.quantize(Decimal('0.01'))}", return_type=str)
]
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
    apolices_ativas: int
    vendas_realizadas: int
    cotacoes_realizadas: int
    renovacoes: int
    cancelamento_valor: Dinheiro
    cancelamentos_qtd: int
    conferencia: Conferencia
    regras_falhas: list[str]
    avisos: list[str]  # não bloqueiam: linhas do CSV que o card não contou
    csv_vendas_sha256: str
    csv_cancelamentos_sha256: str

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
    coletado_em: datetime
    assessoria: str
    meses: list[MesYouse]
