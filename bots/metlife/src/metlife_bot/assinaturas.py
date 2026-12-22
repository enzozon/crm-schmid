"""Registro de conferência humana. Não verifica assinaturas criptograficamente."""

import json
import time
from dataclasses import dataclass
from uuid import UUID, uuid4

from metlife_bot.documentos import TETO, formulario_assinado, ler_conferido, vinculo


@dataclass(frozen=True)
class RegistroAssinatura:
    id: str
    revisor_id: str
    confirmada_em: float


class ControleAssinaturas:
    def __init__(self, diario):
        self.diario = diario
        with diario._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS assinaturas (
                id TEXT PRIMARY KEY, operation_id TEXT NOT NULL,
                snapshot_hash TEXT NOT NULL, original_sha256 TEXT NOT NULL,
                assinado_sha256 TEXT NOT NULL, signatarios TEXT NOT NULL,
                revisor_id TEXT NOT NULL, confirmada_em REAL NOT NULL,
                revogada_em REAL, revogada_por TEXT)""")

    def confirmar(
        self, snapshot, manifesto, leitor, *, revisor_id: UUID, signatarios: list[int]
    ) -> RegistroAssinatura:
        snapshot, manifesto = snapshot.model_copy(deep=True), manifesto.model_copy(deep=True)
        op = vinculo(snapshot, manifesto, self.diario)
        esperados = list(range(1, len(snapshot.controladores) + 1))
        if sorted(signatarios) != esperados or any(type(s) is not int for s in signatarios):
            raise ValueError("signatarios_incompletos")
        documento = formulario_assinado(manifesto)
        ler_conferido(documento, leitor, TETO)
        if documento.sha256 == manifesto.original_pdf_sha256:
            raise ValueError("pdf_assinado_igual_ao_original")
        registro = RegistroAssinatura(str(uuid4()), str(UUID(str(revisor_id))), time.time())
        with self.diario._db() as db:
            # Rechecar dentro da transação: PDF original pode ter sido regenerado.
            atual = db.execute("SELECT * FROM operacoes WHERE id=?", (op.id,)).fetchone()
            if (
                not atual
                or atual["situacao"] != "confirmado"
                or atual["hash"] != manifesto.snapshot_hash
                or atual["pdf_sha256"] != manifesto.original_pdf_sha256
            ):
                raise ValueError("formulario_original_divergente")
            db.execute(
                "UPDATE assinaturas SET revogada_em=?, revogada_por=? "
                "WHERE operation_id=? AND revogada_em IS NULL",
                (registro.confirmada_em, registro.revisor_id, op.id),
            )
            db.execute(
                "INSERT INTO assinaturas VALUES (?,?,?,?,?,?,?,?,NULL,NULL)",
                (
                    registro.id,
                    op.id,
                    manifesto.snapshot_hash,
                    manifesto.original_pdf_sha256,
                    documento.sha256,
                    json.dumps(esperados),
                    registro.revisor_id,
                    registro.confirmada_em,
                ),
            )
        return registro

    def valida(self, snapshot, manifesto) -> bool:
        try:
            op = vinculo(snapshot, manifesto, self.diario)
            documento = formulario_assinado(manifesto)
        except ValueError:
            return False
        with self.diario._db() as db:
            row = db.execute(
                "SELECT 1 FROM assinaturas a JOIN operacoes o ON o.id=a.operation_id "
                "WHERE a.operation_id=? AND a.snapshot_hash=? "
                "AND a.original_sha256=? AND a.assinado_sha256=? AND a.signatarios=? "
                "AND a.revogada_em IS NULL AND o.situacao='confirmado' "
                "AND o.hash=a.snapshot_hash AND o.pdf_sha256=a.original_sha256",
                (
                    op.id,
                    manifesto.snapshot_hash,
                    manifesto.original_pdf_sha256,
                    documento.sha256,
                    json.dumps(list(range(1, len(snapshot.controladores) + 1))),
                ),
            ).fetchone()
            return row is not None

    def revogar(self, registro_id: str, *, revisor_id: UUID, tenant_id: UUID, par_id: UUID):
        with self.diario._db() as db:
            changed = db.execute(
                "UPDATE assinaturas SET revogada_em=?, revogada_por=? WHERE id=? "
                "AND revogada_em IS NULL AND operation_id IN "
                "(SELECT id FROM operacoes WHERE tenant_id=? AND par_id=?)",
                (time.time(), str(UUID(str(revisor_id))), registro_id, str(tenant_id), str(par_id)),
            ).rowcount
            if changed != 1:
                raise ValueError("assinatura_nao_encontrada")
