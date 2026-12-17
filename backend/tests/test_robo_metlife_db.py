"""Conferência MetLife com sessão real e RLS; apenas dados sintéticos."""

import json
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.publico.aceite import sha256_aceite
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites


def test_conferencia_metlife_preserva_rls_e_nao_altera_status(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO seguradora_config (tenant_id,seguradora,requisitos) "
                "VALUES (:t,'metlife',CAST(:r AS jsonb))"
            ),
            {"t": tenant, "r": json.dumps({"campos": [], "documentos": []})},
        )
    payload = pedido(seguradoras=("metlife",))
    payload["aceite"]["texto_sha256"] = sha256_aceite(["MetLife"])
    criado = portal.post("/publico/pedidos", json=payload)
    assert criado.status_code == 201, criado.text
    with owner_engine.connect() as conn:
        id, status = conn.execute(
            text(
                "SELECT pedido_id,status::text FROM pedido_seguradoras "
                "WHERE tenant_id=:t AND seguradora='metlife'"
            ),
            {"t": tenant},
        ).one()
    rota = f"/cadastros/pedidos/{id}/metlife/conferencia"
    for papel in ("gestor", "administrativo"):
        resposta = interno(equipe[papel]).get(rota)
        assert resposta.status_code == 200, resposta.text
        assert resposta.headers["cache-control"] == "no-store"
        assert resposta.json()["envio_real_habilitado"] is False
        assert "PJ_cnpj" in resposta.json()["campos_mapeados"]
        assert "11222333000181" not in resposta.text
    assert interno(equipe["comercial"]).get(rota).status_code == 403
    fora = interno(equipe["gestor_t2"]).get(rota)
    assert (fora.status_code, fora.json()) == (404, {"detail": "Sem permissão"})
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text(
                    "SELECT status::text FROM pedido_seguradoras "
                    "WHERE tenant_id=:t AND pedido_id=:id"
                ),
                {"t": tenant, "id": id},
            ).scalar_one()
            == status
        )
