"""Diário transacional independente; padrão de intenção/retomada inspirado no CRM."""

import hashlib
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4


class OperacaoBloqueada(ValueError):
    pass


@dataclass(frozen=True)
class Operacao:
    id: str
    tenant_id: str
    par_id: str
    tipo: str
    versao: str
    hash: str
    situacao: str
    trava_ate: float
    protocolo: str | None
    pdf_sha256: str | None


class Diario:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS operacoes (
                id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, par_id TEXT NOT NULL,
                tipo TEXT NOT NULL, versao TEXT NOT NULL, hash TEXT NOT NULL,
                situacao TEXT NOT NULL, trava_ate REAL NOT NULL,
                protocolo TEXT, pdf_sha256 TEXT,
                UNIQUE(tenant_id,par_id,tipo))""")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def consultar(self, tenant_id: UUID, par_id: UUID) -> Operacao | None:
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM operacoes WHERE tenant_id=? AND par_id=? AND tipo='cadastro'",
                (str(tenant_id), str(par_id)),
            ).fetchone()
            return Operacao(**dict(row)) if row else None

    def reservar(
        self,
        tenant_id: UUID,
        par_id: UUID,
        tipo: str,
        versao: str,
        hash: str,
        *,
        agora: float | None = None,
        lease: float = 900,
    ) -> Operacao:
        if tipo != "cadastro" or lease <= 0 or not re.fullmatch(r"[0-9a-f]{64}", hash):
            raise ValueError("reserva_invalida")
        agora = time.time() if agora is None else agora
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM operacoes WHERE tenant_id=? AND par_id=? AND tipo=?",
                (str(tenant_id), str(par_id), tipo),
            ).fetchone()
            if row:
                if row["situacao"] == "intencao" and row["trava_ate"] <= agora:
                    db.execute(
                        "UPDATE operacoes SET situacao='indeterminado' WHERE id=?", (row["id"],)
                    )
                    db.commit()
                if row["situacao"] not in {"reservado", "abortado"} or (
                    row["situacao"] == "reservado" and row["trava_ate"] > agora
                ):
                    raise OperacaoBloqueada("operacao_existente")
                db.execute("DELETE FROM operacoes WHERE id=?", (row["id"],))
            op = Operacao(
                str(uuid4()),
                str(tenant_id),
                str(par_id),
                tipo,
                versao,
                hash,
                "reservado",
                agora + lease,
                None,
                None,
            )
            db.execute(
                "INSERT INTO operacoes VALUES (?,?,?,?,?,?,?,?,?,?)", tuple(op.__dict__.values())
            )
            return op

    def registrar_intencao(self, operation_id: str, *, agora: float | None = None) -> None:
        agora = time.time() if agora is None else agora
        with self._db() as db:
            changed = db.execute(
                "UPDATE operacoes SET situacao='intencao' WHERE id=? "
                "AND situacao='reservado' AND trava_ate>?",
                (operation_id, agora),
            ).rowcount
            if changed != 1:
                raise OperacaoBloqueada("reserva_perdida")

    def confirmar(self, operation_id: str, protocolo: str) -> None:
        if not re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{8}", protocolo):
            raise ValueError("protocolo_invalido")
        with self._db() as db:
            changed = db.execute(
                "UPDATE operacoes SET situacao='confirmado', protocolo=? "
                "WHERE id=? AND situacao='intencao'",
                (protocolo, operation_id),
            ).rowcount
            if changed != 1:
                raise OperacaoBloqueada("intencao_ausente")

    def falhar(self, operation_id: str) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE operacoes SET situacao=CASE WHEN situacao='reservado' THEN 'abortado' "
                "WHEN situacao='intencao' THEN 'indeterminado' ELSE situacao END WHERE id=?",
                (operation_id,),
            )

    def registrar_pdf(self, operation_id: str, sha256: str) -> None:
        if not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError("hash_invalido")
        with self._db() as db:
            self._invalidar_assinaturas_pdf(db, operation_id, sha256)
            changed = db.execute(
                "UPDATE operacoes SET pdf_sha256=? WHERE id=? AND situacao='confirmado'",
                (sha256, operation_id),
            ).rowcount
            if changed != 1:
                raise OperacaoBloqueada("protocolo_ausente")

    def publicar_pdf(self, operation_id: str, temporario: Path, destino: Path) -> None:
        sha256 = hashlib.sha256(temporario.read_bytes()).hexdigest()
        with self._db() as db:
            row = db.execute(
                "SELECT situacao FROM operacoes WHERE id=?", (operation_id,)
            ).fetchone()
            if row is None or row["situacao"] != "confirmado":
                raise OperacaoBloqueada("protocolo_ausente")
            self._invalidar_assinaturas_pdf(db, operation_id, sha256)
            # Serializar a troca do arquivo e o registro do hash na mesma trava SQLite.
            os.replace(temporario, destino)
            db.execute("UPDATE operacoes SET pdf_sha256=? WHERE id=?", (sha256, operation_id))

    @staticmethod
    def _invalidar_assinaturas_pdf(db, operation_id: str, novo_hash: str) -> None:
        op = db.execute(
            "SELECT pdf_sha256 FROM operacoes WHERE id=? AND situacao='confirmado'",
            (operation_id,),
        ).fetchone()
        tabela = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='assinaturas'"
        ).fetchone()
        if op and tabela and op["pdf_sha256"] != novo_hash:
            db.execute(
                "UPDATE assinaturas SET revogada_em=?, revogada_por=? "
                "WHERE operation_id=? AND revogada_em IS NULL",
                (time.time(), "sistema:pdf_original_alterado", operation_id),
            )
