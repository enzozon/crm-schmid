"""Hash canônico inspirado em app/robos/previa.py do CRM; sem dependência do app."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from uuid import UUID

from metlife_bot.modelos import CadastroPendente, SnapshotMetlife
from metlife_bot.validacao import validar


@dataclass(frozen=True)
class Previa:
    campos: Mapping[str, str | bool] = field(repr=False)
    hash: str

    def __post_init__(self):
        object.__setattr__(self, "campos", MappingProxyType(dict(self.campos)))

    def operacional(self) -> dict:
        # Valores e rótulos livres podem conter dados pessoais: saída somente estrutural.
        return {"hash": self.hash, "quantidade_campos": len(self.campos)}


def preparar(
    snapshot: SnapshotMetlife, *, tenant_id: UUID | None = None, par_id: UUID | None = None
) -> Previa:
    if (tenant_id is not None and tenant_id != snapshot.tenant_id) or (
        par_id is not None and par_id != snapshot.par_id
    ):
        raise ValueError("identidade_divergente")
    faltas = validar(snapshot)
    if faltas:
        raise CadastroPendente(faltas)
    campos = dict(snapshot.dados_pj)
    for n, c in enumerate(snapshot.controladores, 1):
        campos.update(
            {
                f"PJ_controlador_{n}": c.nome,
                f"PJ_controlador_cpf_{n}": c.cpf,
                f"PJ_controlador_qualificacao_{n}": c.qualificacao,
                f"PJ_controlador_pep_{n}": "1" if c.pep else "0",
            }
        )
        if c.pep:
            campos[f"PJ_controlador_esclarecimento_{n}"] = c.esclarecimento
    payload = {"snapshot": snapshot.model_dump(mode="json"), "campos": campos}
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return Previa(campos, hashlib.sha256(raw).hexdigest())
