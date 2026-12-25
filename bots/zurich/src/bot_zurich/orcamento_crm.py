"""Reserva de orçamento pelo mecanismo já usado pelo CRM."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from importlib import import_module
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .modelos import Documento, Evidencia


@dataclass(frozen=True)
class Reserva:
    tenant_id: UUID
    mes: date
    estimado: Decimal


class Orcamento(Protocol):
    def reservar(self, tenant: UUID, documento: Documento) -> Reserva | None: ...
    def acertar(self, reserva: Reserva, tokens: dict[str, int] | None) -> None: ...


Provedor = Callable[[Documento], tuple[dict[str, Evidencia], dict[str, int]]]


def _nada_transmitido(erro: Exception) -> bool:
    """A conexão nem abriu. Vale porque o cliente não repete sozinho (max_retries=0): com
    repetição do SDK, a última causa não provaria nada sobre as tentativas anteriores."""
    if erro.__cause__ is None:
        return False
    import httpx2  # transporte do SDK anthropic, que é opcional no pacote (extra "ia")

    return isinstance(erro.__cause__, (httpx2.ConnectError, httpx2.ConnectTimeout))


class ExtracaoOrcada:
    def __init__(self, provedor: Provedor, orcamento: Orcamento) -> None:
        self.provedor, self.orcamento = provedor, orcamento

    def __call__(self, tenant: UUID, documento: Documento) -> dict[str, Evidencia]:
        reserva = self.orcamento.reservar(tenant, documento)
        if reserva is None:
            raise ValueError("orcamento_indisponivel")
        try:
            campos, tokens = self.provedor(documento)
        except Exception as erro:
            # Recusa da API (4xx) não gera cobrança e devolve a reserva, como app/ia/extracao.py.
            # Falha sem uso confirmado (408, 5xx, rede) não devolve cobrança potencial ao saldo,
            # a não ser que a conexão nem tenha aberto.
            status = getattr(erro, "status_code", None)
            recusada = isinstance(status, int) and 400 <= status < 500 and status != 408
            gratis = recusada or _nada_transmitido(erro)
            self.orcamento.acertar(reserva, {"entrada": 0, "saida": 0} if gratis else None)
            raise
        self.orcamento.acertar(reserva, tokens)
        return campos


class OrcamentoSchmid:
    def __init__(self, engine: Engine, api: Any = None) -> None:
        self.engine = engine
        self.api = api if api is not None else import_module("app.ia.extracao")
        self.cfg = self.api.config_do_ambiente()

    def reservar(self, tenant: UUID, documento: Documento) -> Reserva | None:
        estimado = self.api.custo(
            self.cfg, self.api.estimar_entrada(documento.mime, documento.conteudo),
            self.api.MAX_TOKENS,
        )
        with Session(self.engine) as sessao, sessao.begin():
            mes = self.api.reservar(sessao, tenant, estimado, self.cfg.teto)
        return Reserva(tenant, mes, estimado) if mes is not None else None

    def acertar(self, reserva: Reserva, tokens: dict[str, int] | None) -> None:
        real = self.api.custo(
            self.cfg, tokens["entrada"], tokens["saida"],
        ) if tokens is not None else reserva.estimado
        with Session(self.engine) as sessao, sessao.begin():
            self.api.acertar(
                sessao, reserva.tenant_id, reserva.mes, reserva.estimado, real,
            )

