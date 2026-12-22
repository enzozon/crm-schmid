"""Contrato agregado do bot Justos; moedas nunca passam por float."""

from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

Centavos = Annotated[int, Field(strict=True, ge=-9007199254740991, le=9007199254740991)]
Contagem = Annotated[int, Field(strict=True, ge=0, le=10000000)]
Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Estrito(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BloqueiosJustos(Estrito):
    documents: Contagem
    unlinked_movements: Contagem
    source_absences: Contagem
    technical_errors: Contagem

    @property
    def total(self) -> int:
        return sum(self.model_dump().values())


class DiaJustos(Estrito):
    date: date
    premium_cents: Centavos
    adjustment_cents: Centavos
    documents: Contagem


class MesJustos(Estrito):
    month: date
    premium_cents: Centavos
    adjustment_cents: Centavos
    documents: Contagem
    movement_cents: Centavos
    movement_rows: Contagem
    commission_csv_cents: Centavos | None
    commission_panel_cents: Centavos | None
    commission_provisional: bool = Field(strict=True)


class PacoteJustos(Estrito):
    schema_version: Literal[1]
    insurer: Literal["justos"]
    unit: Literal["BRL_cent"]
    concept: Literal["premio_liquido_por_emissao"]
    start: date
    end: date
    manifest_sha256: Hash
    financial_snapshot_sha256: Hash
    state: Literal["conferencia", "homologado"]
    coverage: Literal["nao_homologada", "homologada"]
    blockers: BloqueiosJustos
    days: list[DiaJustos] = Field(max_length=2000)
    months: list[MesJustos] = Field(min_length=1, max_length=60)

    @property
    def ready(self) -> bool:
        return (
            self.state == "homologado"
            and self.coverage == "homologada"
            and self.blockers.total == 0
        )

    @model_validator(mode="after")
    def conferir(self) -> Self:
        if self.start < date(2026, 1, 1) or self.end < self.start:
            raise ValueError("Intervalo Justos inválido")
        expected = []
        current = self.start.replace(day=1)
        while current <= self.end:
            expected.append(current)
            if len(expected) > 60:
                raise ValueError("Intervalo Justos excessivo")
            current = date(current.year + (current.month == 12), current.month % 12 + 1, 1)
        if sorted(m.month for m in self.months) != expected:
            raise ValueError("Competências incompletas ou repetidas")
        if len({d.date for d in self.days}) != len(self.days):
            raise ValueError("Data de emissão repetida")
        if any(not self.start <= d.date <= self.end for d in self.days):
            raise ValueError("Emissão fora do corte")
        for month in self.months:
            days = [d for d in self.days if d.date.replace(day=1) == month.month]
            if any(
                sum(getattr(d, key) for d in days) != getattr(month, key)
                for key in ("premium_cents", "adjustment_cents", "documents")
            ):
                raise ValueError("Soma diária diverge da competência")
        if self.state == "homologado" and not self.ready:
            raise ValueError("Homologação com bloqueios ou cobertura incompleta")
        return self


class ImportarJustos(Estrito):
    usuario_id: UUID
    pacote: PacoteJustos


class PosicaoJustos(BaseModel):
    id: UUID
    usuario_id: UUID
    importado_em: datetime
    ativa: bool
    publicada: bool
    pacote: PacoteJustos


class ConferenciaJustos(BaseModel):
    importacao_id: UUID
    corte: date
    valor_centavos: int
    bloqueios: int
