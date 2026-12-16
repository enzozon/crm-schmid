"""Leitura do CRM real, sem endpoint ou esquema de autenticação inventado."""
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine


class LeitorSQL:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def ler(self, tenant: UUID, par: UUID) -> tuple[dict[str, Any], str]:
        with self.engine.begin() as conn:
            row = conn.execute(text(
                "SELECT robo_snapshot(:t, :p) AS snap, "
                "encode(robo_dados_sha256(:t, :p), 'hex') AS hash, "
                "(SELECT status::text FROM pedido_seguradoras "
                " WHERE tenant_id = :t AND id = :p) AS status"
            ), {"t": tenant, "p": par}).mappings().one()
            if not row["snap"] or row["status"] != "pronto_para_envio":
                raise ValueError("par_nao_elegivel")
            snapshot = dict(row["snap"])
            if snapshot["par"]["seguradora"] != "zurich":
                raise ValueError("seguradora_divergente")
            # robo_snapshot contém id/tipo/hash, não MIME/tamanho/situação.
            metas = conn.execute(text(
                "SELECT id, tipo, mime, tamanho, encode(sha256, 'hex') AS sha256, situacao "
                "FROM pedido_documentos WHERE tenant_id = :t AND pedido_id = :pedido "
                "AND situacao = 'ok'"
            ), {"t": tenant, "pedido": UUID(snapshot["pedido"]["id"])}).mappings().all()
            por_id = {str(m["id"]): dict(m) for m in metas}
            documentos = []
            for ref in snapshot["documentos"]:
                meta = por_id.get(str(ref["id"]))
                if meta is None or meta["sha256"] != ref["sha256"] or meta["tipo"] != ref["tipo"]:
                    raise ValueError("documentos_mudaram")
                documentos.append({**meta, "id": str(meta["id"])})
            snapshot["documentos"] = documentos
            return snapshot, str(row["hash"])

    def versao(self, tenant: UUID, par: UUID) -> str:
        with self.engine.connect() as conn:
            linha = conn.execute(text(
                "SELECT encode(robo_dados_sha256(:t, :p), 'hex') AS hash, "
                "CAST(status AS text) AS status "
                "FROM pedido_seguradoras WHERE tenant_id = :t AND id = :p"
            ),
                {"t": tenant, "p": par}).mappings().one_or_none()
        if linha is None or not linha["hash"] or linha["status"] != "pronto_para_envio":
            raise ValueError("par_nao_elegivel")
        return str(linha["hash"])

