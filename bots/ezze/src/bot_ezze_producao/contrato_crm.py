"""Contrato tipado entre o bot e o CRM Schmid (design, seção 7.5).

O CRM só depende deste módulo: qualquer mudança de campo sobe `VERSAO_CONTRATO`. Os nomes
de conta e de corretora podem ser de pessoas: os erros de validação não repetem a entrada.
"""

import hashlib
import json
from collections.abc import Iterable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, ConfigDict, model_validator

VERSAO_CONTRATO: Literal["2"] = "2"

Conferencia = Literal["ok", "nao_confere"]

_FUSO = ZoneInfo("America/Sao_Paulo")


class _Modelo(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class DiaProducao(_Modelo):
    data: date
    valor: Decimal
    quantidade: int


class SemCorretora(_Modelo):
    """As apólices emitidas em que a proposta não diz com clareza qual é a corretora."""

    valor: Decimal
    quantidade: int
    dias: list[DiaProducao]


class CorretoraMes(_Modelo):
    codigo: str
    nome: str
    valor: Decimal
    quantidade: int
    dias: list[DiaProducao]


def codigo_da_conta(nome: str) -> str:
    """Sempre o mesmo código para a mesma conta do portal, sem levar o nome no pacote."""
    normal = " ".join(nome.split()).casefold()
    return "conta-" + hashlib.sha256(normal.encode()).hexdigest()[:12]


def _numero(valor: Decimal) -> str:
    """O mesmo texto para o mesmo número: sem zeros à direita e sem zero negativo."""
    texto = f"{valor:f}"
    if "." in texto:
        texto = texto.rstrip("0").rstrip(".")
    return "0" if texto == "-0" else texto


def _serie(serie: "DiaProducao | SemCorretora | CorretoraMes | MesEzze") -> dict[str, Any]:
    """Valor, quantidade e, se houver, os dias em ordem de data."""
    canonico: dict[str, Any] = {"valor": _numero(serie.valor), "quantidade": serie.quantidade}
    if isinstance(serie, DiaProducao):
        canonico["data"] = serie.data.isoformat()
    else:
        canonico["dias"] = [_serie(dia) for dia in sorted(serie.dias, key=lambda d: d.data)]
    return canonico


class MesEzze(_Modelo):
    competencia: date
    periodo_fim: date
    fechado: bool
    valor: Decimal
    quantidade: int
    dias: list[DiaProducao]
    corretoras: list[CorretoraMes]
    sem_corretora: SemCorretora | None
    conferencia: Conferencia
    avisos: list[str]  # só códigos; não mudam a conferência
    regras_falhas: list[str]  # só códigos
    respostas_sha256: dict[str, str]

    @model_validator(mode="after")
    def _coerencia(self) -> Self:
        if self.competencia.day != 1:
            raise ValueError("competencia começa no dia 1")
        if self.periodo_fim.replace(day=1) != self.competencia:
            raise ValueError("periodo_fim fica no mês da competencia")
        if self.fechado and (self.periodo_fim + timedelta(days=1)).day != 1:
            raise ValueError("mês fechado vai até o último dia")
        if (self.conferencia == "ok") == bool(self.regras_falhas):
            raise ValueError("conferencia não bate com regras_falhas")
        return self

    def conteudo_sha256(self) -> str:
        """Hash do período, do estado e dos números, sem os nomes: igual = "sem novidade".

        Um mês que fecha ou que passa a conferir com os mesmos números é novidade.
        """
        corretoras = [{"codigo": c.codigo, **_serie(c)} for c in self.corretoras]
        canonico = {
            "competencia": self.competencia.isoformat(),
            "periodo_fim": self.periodo_fim.isoformat(),
            "fechado": self.fechado,
            "conferencia": self.conferencia,
            **_serie(self),
            "corretoras": sorted(corretoras, key=lambda c: json.dumps(c, sort_keys=True)),
            "sem_corretora": None if self.sem_corretora is None else _serie(self.sem_corretora),
        }
        texto = json.dumps(canonico, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(texto.encode()).hexdigest()


class Totais(_Modelo):
    valor: Decimal
    quantidade: int


class CorretoraAno(_Modelo):
    codigo: str
    nome: str  # o do mês mais recente
    valor: Decimal
    quantidade: int


class AnoEzze(_Modelo):
    """A soma dos meses do lote. É o ano inteiro só se `meses` for."""

    ano: int
    meses: list[int]
    valor: Decimal
    quantidade: int
    corretoras: list[CorretoraAno]  # da que mais produziu para a que menos produziu
    sem_corretora: Totais | None
    conferencia: Conferencia  # "ok" só se todos os meses conferem


def _soma(partes: "Iterable[SemCorretora | CorretoraMes | MesEzze]") -> dict[str, Any]:
    lista = list(partes)
    return {
        "valor": sum((p.valor for p in lista), Decimal(0)),
        "quantidade": sum(p.quantidade for p in lista),
    }


def somar_corretoras(meses: Iterable[MesEzze]) -> list[CorretoraAno]:
    por_codigo: dict[str, list[CorretoraMes]] = {}
    for mes in sorted(meses, key=lambda m: m.competencia):
        for corretora in mes.corretoras:
            por_codigo.setdefault(corretora.codigo, []).append(corretora)
    somadas = [
        CorretoraAno(codigo=codigo, nome=partes[-1].nome, **_soma(partes))
        for codigo, partes in por_codigo.items()
    ]
    return sorted(somadas, key=lambda c: (-c.valor, c.codigo))


def somar_anos(meses: list[MesEzze]) -> list[AnoEzze]:
    anos = []
    for ano in sorted({mes.competencia.year for mes in meses}):
        do_ano = [mes for mes in meses if mes.competencia.year == ano]
        sem = [mes.sem_corretora for mes in do_ano if mes.sem_corretora is not None]
        anos.append(
            AnoEzze(
                ano=ano,
                meses=sorted(mes.competencia.month for mes in do_ano),
                **_soma(do_ano),
                corretoras=somar_corretoras(do_ano),
                sem_corretora=Totais(**_soma(sem)) if sem else None,
                conferencia="ok" if all(m.conferencia == "ok" for m in do_ano) else "nao_confere",
            )
        )
    return anos


class LoteEzze(_Modelo):
    versao_contrato: Literal["2"] = VERSAO_CONTRATO
    coletado_em: AwareDatetime
    conta: str  # `codigo_da_conta`: o CRM recusa pacote de outra conta
    meses: list[MesEzze]
    anos: list[AnoEzze] = []  # sempre a soma de `meses`; quem monta o lote não precisa informar

    @model_validator(mode="after")
    def _anos(self) -> Self:
        somados = somar_anos(self.meses)
        if "anos" not in self.model_fields_set:
            object.__setattr__(self, "anos", somados)
        elif self.anos != somados:
            raise ValueError("anos não são a soma dos meses")
        return self

    @model_validator(mode="after")
    def _datas(self) -> Self:
        """Nenhum mês vai além do dia da coleta, nem fecha antes de o período passar."""
        try:
            coleta = self.coletado_em.astimezone(_FUSO).date()
        except OverflowError:
            raise ValueError("coletado_em fora do alcance") from None
        if any(mes.periodo_fim > coleta for mes in self.meses):
            raise ValueError("periodo_fim depois do dia da coleta")
        if any(mes.fechado and mes.periodo_fim >= coleta for mes in self.meses):
            raise ValueError("mês só fecha depois do último dia")
        return self
