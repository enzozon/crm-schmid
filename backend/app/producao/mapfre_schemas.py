"""Contrato agregado do bot de produção MAPFRE para a homologação no CRM."""

from datetime import date
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Centavos = Annotated[int, Field(strict=True, ge=-(2**53 - 1), le=2**53 - 1)]
Quantidade = Annotated[int, Field(strict=True, ge=0, le=10_000_000)]


class Estrito(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DiaMapfre(Estrito):
    emissoes: Annotated[int, Field(strict=True, gt=0, le=10_000_000)]
    premio_liquido_centavos: Centavos


class ColetaMapfre(Estrito):
    versao: Literal[1]
    escopo: Literal["todos"]
    execucao_id: UUID
    coletado_em: AwareDatetime
    estado: Literal["completa", "parcial"]
    inicio: date
    fim: date
    propostas_portal: Quantidade
    linhas_verificadas: Quantidade
    fora_periodo: Quantidade
    apolices_distintas: Quantidade
    premio_liquido_centavos: Centavos
    dias: Annotated[dict[date, DiaMapfre], Field(max_length=31)]

    @model_validator(mode="after")
    def conferir(self) -> Self:
        if self.inicio.day != 1 or self.fim.replace(day=1) != self.inicio:
            raise ValueError("Envie uma posição acumulada desde o primeiro dia da competência.")
        if self.linhas_verificadas > self.propostas_portal:
            raise ValueError("Mais linhas verificadas que propostas no portal.")
        if self.fora_periodo > self.linhas_verificadas:
            raise ValueError("Contagem de linhas fora do período inválida.")
        if self.estado == "completa" and self.linhas_verificadas != self.propostas_portal:
            raise ValueError("Uma coleta completa exige todos os documentos verificados.")
        if any(not self.inicio <= dia <= self.fim for dia in self.dias):
            raise ValueError("Emissão fora do intervalo.")
        emissoes = sum(dia.emissoes for dia in self.dias.values())
        if emissoes != self.linhas_verificadas - self.fora_periodo:
            raise ValueError("As emissões diárias não fecham com a contagem verificada.")
        if self.apolices_distintas > emissoes or bool(self.apolices_distintas) != bool(emissoes):
            raise ValueError("Contagem de apólices distintas inválida.")
        if sum(dia.premio_liquido_centavos for dia in self.dias.values()) != (
            self.premio_liquido_centavos
        ):
            raise ValueError("O prêmio diário não fecha com o total da coleta.")
        return self


class PosicaoMapfre(Estrito):
    competencia: date
    oficial: ColetaMapfre | None
    ultima_tentativa: ColetaMapfre | None
