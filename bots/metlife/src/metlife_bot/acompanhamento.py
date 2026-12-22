"""Histórico privado do retorno bruto; nenhuma inferência de aprovação por cor."""

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from metlife_bot.previa import preparar


@dataclass(frozen=True)
class SituacaoMetlife:
    id: str
    consultado_em: str
    fases: tuple[str, ...] = field(repr=False)
    cores: tuple[str, ...] = field(repr=False)
    observacao: str = field(repr=False)
    classificacao: str = "revisao_manual"


def acompanhar(snapshot, diario, portal) -> SituacaoMetlife:
    snapshot = snapshot.model_copy(deep=True)
    op = diario.consultar(snapshot.tenant_id, snapshot.par_id)
    if op is None or op.situacao != "confirmado" or not op.protocolo:
        raise ValueError("protocolo_pendente")
    if preparar(snapshot).hash != op.hash:
        raise ValueError("snapshot_divergente")
    data = portal.consultar(snapshot, op.protocolo)
    campos = [data.get(f"Fase{i}") for i in range(1, 4)]
    cores = [data.get(f"Cor{i}") for i in range(1, 4)]
    obs = data.get("Observacao", "")
    if (
        not all(isinstance(f, str) and len(f) <= 1000 for f in campos)
        or not all(isinstance(c, str) and len(c) <= 30 for c in cores)
        or not isinstance(obs, str)
        or len(obs) > 4000
    ):
        raise ValueError("status_inconclusivo")
    result = SituacaoMetlife(
        str(uuid4()), datetime.now(UTC).isoformat(), tuple(campos), tuple(cores), obs
    )
    with diario._db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS consultas_metlife (
            id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, par_id TEXT NOT NULL,
            operation_id TEXT NOT NULL, consultado_em TEXT NOT NULL, resultado TEXT NOT NULL)""")
        db.execute(
            "INSERT INTO consultas_metlife VALUES (?,?,?,?,?,?)",
            (
                result.id,
                str(snapshot.tenant_id),
                str(snapshot.par_id),
                op.id,
                result.consultado_em,
                json.dumps(asdict(result), ensure_ascii=False),
            ),
        )
    return result
