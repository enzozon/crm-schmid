"""Estado do upload separado do cadastro. Nenhuma tentativa incerta é reenviada."""

import json
import re
import time
from dataclasses import dataclass
from uuid import uuid4

from metlife_bot.diario import OperacaoBloqueada
from metlife_bot.documentos import formulario_assinado


@dataclass(frozen=True)
class EnvioDocumental:
    id: str
    tenant_id: str
    par_id: str
    lote_hash: str
    situacao: str
    trava_ate: float
    recibo_hash: str | None


class DiarioEnvios:
    def __init__(self, diario):
        self.diario = diario
        with diario._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS envios_documentos (
                id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, par_id TEXT NOT NULL,
                lote_hash TEXT NOT NULL, situacao TEXT NOT NULL, trava_ate REAL NOT NULL,
                recibo_hash TEXT, UNIQUE(tenant_id,par_id))""")

    def consultar(self, tenant_id, par_id):
        with self.diario._db() as db:
            row = db.execute(
                "SELECT * FROM envios_documentos WHERE tenant_id=? AND par_id=?",
                (str(tenant_id), str(par_id)),
            ).fetchone()
            return EnvioDocumental(**dict(row)) if row else None

    def reservar(self, snapshot, lote_hash, *, agora=None, lease=900):
        agora = time.time() if agora is None else agora
        if lease <= 0 or not re.fullmatch(r"[0-9a-f]{64}", lote_hash):
            raise ValueError("reserva_invalida")
        with self.diario._db() as db:
            row = db.execute(
                "SELECT * FROM envios_documentos WHERE tenant_id=? AND par_id=?",
                (str(snapshot.tenant_id), str(snapshot.par_id)),
            ).fetchone()
            if row:
                if row["situacao"] == "intencao" and row["trava_ate"] <= agora:
                    db.execute(
                        "UPDATE envios_documentos SET situacao='indeterminado' WHERE id=?",
                        (row["id"],),
                    )
                    db.commit()
                if row["situacao"] not in {"abortado", "reservado"} or (
                    row["situacao"] == "reservado" and row["trava_ate"] > agora
                ):
                    raise OperacaoBloqueada("envio_existente")
                db.execute("DELETE FROM envios_documentos WHERE id=?", (row["id"],))
            op = EnvioDocumental(
                str(uuid4()),
                str(snapshot.tenant_id),
                str(snapshot.par_id),
                lote_hash,
                "reservado",
                agora + lease,
                None,
            )
            db.execute(
                "INSERT INTO envios_documentos VALUES (?,?,?,?,?,?,?)", tuple(op.__dict__.values())
            )
            return op

    def registrar_intencao(self, envio_id, snapshot, manifesto, *, agora=None):
        agora = time.time() if agora is None else agora
        assinado = formulario_assinado(manifesto)
        with self.diario._db() as db:
            valida = db.execute(
                "SELECT 1 FROM assinaturas a JOIN operacoes o ON a.operation_id=o.id "
                "WHERE o.tenant_id=? AND o.par_id=? AND o.hash=? AND o.protocolo=? "
                "AND o.situacao='confirmado' AND o.pdf_sha256=? AND a.original_sha256=o.pdf_sha256 "
                "AND a.snapshot_hash=o.hash AND a.assinado_sha256=? "
                "AND a.signatarios=? AND a.revogada_em IS NULL",
                (
                    str(snapshot.tenant_id),
                    str(snapshot.par_id),
                    manifesto.snapshot_hash,
                    manifesto.protocolo,
                    manifesto.original_pdf_sha256,
                    assinado.sha256,
                    json.dumps(list(range(1, len(snapshot.controladores) + 1))),
                ),
            ).fetchone()
            if not valida:
                raise ValueError("assinatura_ou_original_alterado")
            changed = db.execute(
                "UPDATE envios_documentos SET situacao='intencao' "
                "WHERE id=? AND tenant_id=? AND par_id=? AND situacao='reservado' AND trava_ate>?",
                (envio_id, str(snapshot.tenant_id), str(snapshot.par_id), agora),
            ).rowcount
            if changed != 1:
                raise OperacaoBloqueada("reserva_perdida")

    def confirmar(self, envio_id, recibo_hash):
        if not re.fullmatch(r"[0-9a-f]{64}", recibo_hash):
            raise ValueError("recibo_invalido")
        with self.diario._db() as db:
            if (
                db.execute(
                    "UPDATE envios_documentos SET situacao='confirmado',recibo_hash=? "
                    "WHERE id=? AND situacao='intencao'",
                    (recibo_hash, envio_id),
                ).rowcount
                != 1
            ):
                raise OperacaoBloqueada("intencao_ausente")

    def falhar(self, envio_id):
        with self.diario._db() as db:
            db.execute(
                "UPDATE envios_documentos SET situacao=CASE "
                "WHEN situacao='reservado' THEN 'abortado' "
                "WHEN situacao='intencao' THEN 'indeterminado' ELSE situacao END WHERE id=?",
                (envio_id,),
            )
