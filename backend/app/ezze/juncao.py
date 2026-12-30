"""Junção do Cotador Auto com o Portal do Corretor (spec 060, Dois portais): lê e decide.

Usada pela consulta e pelo ensaio do comando, para os dois contarem igual.
"""

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from typing import Any, Literal, NamedTuple
from uuid import UUID

from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.ezze.valor import _normalizar, classificar_ramo

Origem = Literal["cotador", "portal", "os_dois"]
Grupo = Literal[
    "producao",
    "transporte",
    "a_parte",
    "boleto_a_conferir",
    "fora",
    "cancelada",
    "situacao_a_conferir",
]
NAO_SOMAM = frozenset({"fora", "cancelada", "situacao_a_conferir"})
BOLETO = "ficha de compensacao"
MAX_PARCELAS = 5  # acima disso o boleto do Portal inclui juros
_SITUACOES: dict[str, Grupo] = {
    "emitida": "producao",
    "apolice emitida": "producao",
    "emitido": "producao",
    "cancelada": "cancelada",
    "apolice cancelada": "cancelada",
    "cancelado": "cancelada",
}


class Cotada(NamedTuple):
    """Uma apólice no Cotador; o valor já é líquido."""

    emissao: date
    situacao: str
    valor_centavos: int
    corretor_codigo: str
    corretor_id: UUID | None


class Estado(NamedTuple):
    """O que o CRM sabia até um momento."""

    cotadas: dict[str, Cotada]
    fora: dict[str, str]  # número → motivo
    do_cotador: dict[str, str]  # número → motivo: nela vale a corretora do Cotador


class Cotador(NamedTuple):
    """Todas as versões, da mais antiga para a mais nova."""

    cotadas: list[tuple[datetime, str, Cotada]]
    fora: list[tuple[datetime, str, str]]
    do_cotador: list[tuple[datetime, str, str]]

    def ate(self, corte: datetime) -> Estado:
        return Estado(
            {n: c for em, n, c in self.cotadas if em <= corte},
            {n: motivo for em, n, motivo in self.fora if em <= corte},
            {n: motivo for em, n, motivo in self.do_cotador if em <= corte},
        )

    @property
    def lido_em(self) -> datetime | None:
        return self.cotadas[-1][0] if self.cotadas else None


def ler_cotador(db: Connection | Session, tenant: UUID) -> Cotador:
    def versoes(tabela: str) -> Any:
        return db.execute(
            text(
                f"SELECT l.gravada_em, f.* FROM {tabela} f JOIN ezze_cotador_leituras l"
                " ON (l.tenant_id, l.id) = (f.tenant_id, f.leitura_id)"
                " WHERE f.tenant_id = :t ORDER BY l.gravada_em, f.numero"
            ),
            {"t": tenant},
        )

    return Cotador(
        [
            (r.gravada_em, r.numero, Cotada(*(getattr(r, c) for c in Cotada._fields)))
            for r in versoes("ezze_cotador_apolices")
        ],
        [(r.gravada_em, r.numero, r.motivo) for r in versoes("ezze_fora")],
        [(r.gravada_em, r.numero, r.motivo) for r in versoes("ezze_corretora_cotador")],
    )


def corretoras_ativas(
    db: Connection | Session, tenant: UUID, ids: Iterable[UUID | None]
) -> dict[UUID, str]:
    """Id → nome. A anonimizada fica de fora: conta como sem vínculo."""
    return {
        r.id: r.nome
        for r in db.execute(
            text(
                "SELECT id, nome FROM corretores WHERE tenant_id = :t AND anonimizado_em IS NULL"
                " AND id = ANY(CAST(:ids AS uuid[]))"
            ),
            {"t": tenant, "ids": [i for i in ids if i]},
        )
    }


def situacao(texto: str) -> Grupo:
    """Só a emitida soma; palavra desconhecida não é adivinhada."""
    return _SITUACOES.get(_normalizar(texto).strip(), "situacao_a_conferir")


def origem(no_portal: bool, no_cotador: bool) -> Origem:
    if no_cotador:
        return "os_dois" if no_portal else "cotador"
    return "portal"


def boleto_longo(forma_pagamento: str, parcelas: int) -> bool:
    return parcelas > MAX_PARCELAS and BOLETO in _normalizar(forma_pagamento)


def grupo(numero: str, portal: Mapping[str, Any] | None, estado: Estado) -> Grupo:
    """Onde a apólice conta. `portal` traz ramo, forma_pagamento e parcelas (do maior endosso)."""
    if numero in estado.fora:
        return "fora"
    if cotada := estado.cotadas.get(numero):
        return situacao(cotada.situacao)
    assert portal is not None  # sem Cotador, a apólice veio do Portal
    classe = classificar_ramo(portal["ramo"])
    if classe in ("transporte", "a_parte"):
        return classe
    if boleto_longo(portal["forma_pagamento"], portal["parcelas"]):
        return "boleto_a_conferir"
    return "producao"
