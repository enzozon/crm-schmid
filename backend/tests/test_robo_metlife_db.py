"""Conferência MetLife com sessão real e RLS; apenas dados sintéticos."""

import json
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.publico.aceite import sha256_aceite
from app.robos.batimento import bater
from app.robos.metlife_worker import preparar_um, processar_acao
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


# Continuação: fila comum, worker e ações sem navegador.


def criar_metlife(portal: TestClient, tenant: UUID, engine: Engine) -> UUID:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO seguradora_config (tenant_id,seguradora,requisitos) "
                "VALUES (:t,'metlife',CAST(:r AS jsonb))"
            ),
            {"t": tenant, "r": json.dumps({"campos": [], "documentos": []})},
        )
    payload = pedido(seguradoras=("metlife",))
    payload["aceite"]["texto_sha256"] = sha256_aceite(["MetLife"])
    assert portal.post("/publico/pedidos", json=payload).status_code == 201
    with engine.begin() as conn:
        return UUID(
            str(
                conn.execute(
                    text(
                        "UPDATE pedido_seguradoras SET status='pronto_para_envio' "
                        "WHERE tenant_id=:t AND seguradora='metlife' RETURNING id"
                    ),
                    {"t": tenant},
                ).scalar_one()
            )
        )


def test_fila_worker_dados_e_isolamento(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    gestor = interno(equipe["gestor"])
    admin = interno(equipe["administrativo"])
    outra = interno(equipe["gestor_t2"])
    rota = f"/cadastros/pares/{par}/metlife"
    assert gestor.post(f"/cadastros/pares/{par}/robo").json() == {"detail": "robo_parado"}
    bater(owner_engine, "metlife", "ok")
    assert gestor.get(rota + "/dados").json() == {"versao": 0, "dados": {}}
    dados = {"versao": 0, "dados": {"dados_pj": {"PJ_banco": "Banco Fictício"}}}
    fonte = gestor.get(rota + "/estado").json()["fonte"]
    assert gestor.put(rota + "/dados", json=dados).json() == {"versao": 1}
    assert gestor.get(rota + "/estado").json()["fonte"] != fonte
    assert gestor.put(rota + "/dados", json=dados).status_code == 409
    assert admin.get(rota + "/dados").status_code == 403
    assert outra.get(rota + "/dados").status_code == 404
    assert outra.get(rota + "/estado").status_code == 404
    assert admin.post(f"/cadastros/pares/{par}/robo").status_code == 201
    assert preparar_um(owner_engine) == "revisao_manual"
    assert preparar_um(owner_engine) is None
    previa = gestor.get(f"/cadastros/pares/{par}/previa").json()
    assert previa["situacao"] == "revisao_manual"
    assert gestor.get("/robos/metlife/fila").status_code == 200
    assert (
        next(c for c in gestor.get("/robos").json() if c["robo"] == "metlife")["envio_real"]
        is False
    )


def test_acoes_locais_cancelamento_expiracao_e_bloqueio_portal(
    portal: TestClient,
    tenant: UUID,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    par = criar_metlife(portal, tenant, owner_engine)
    bater(owner_engine, "metlife", "ok")
    gestor = interno(equipe["gestor"])
    rota = f"/cadastros/pares/{par}/metlife"
    fonte = gestor.get(rota + "/estado").json()["fonte"]
    payload = {"acao": "validar_documentos", "versao_fonte": fonte}
    job = gestor.post(rota + "/acoes", json=payload)
    assert job.status_code == 202, job.text
    assert gestor.post(rota + "/acoes", json=payload).status_code == 409
    with owner_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="robo_em_andamento"), conn.begin_nested():
            conn.execute(
                text(
                    "UPDATE pedidos_cadastro SET contato_nome='Ficticio' WHERE id="
                    "(SELECT pedido_id FROM pedido_seguradoras WHERE id=:p)"
                ),
                {"p": par},
            )
    assert processar_acao(owner_engine) == "concluida"
    assert processar_acao(owner_engine) is None
    estado = gestor.get(rota + "/estado").json()
    assert estado["acoes"][0]["resultado"]["situacao"] == "documentacao_pendente"
    assert gestor.get(rota + f"/acoes/{job.json()['id']}/arquivo").status_code == 404
    for acao in ("gerar", "enviar_documentos", "acompanhar"):
        assert gestor.post(rota + "/acoes", json={**payload, "acao": acao}).json() == {
            "detail": "homologacao_metlife_pendente"
        }
    cancelar = gestor.post(rota + "/acoes", json=payload).json()["id"]
    assert gestor.post(rota + f"/acoes/{cancelar}/cancelar").status_code == 204
    assert processar_acao(owner_engine) is None
    with owner_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="homologacao_metlife_pendente"), conn.begin_nested():
            conn.execute(
                text(
                    "UPDATE seguradora_config SET envio_real_ativo=true "
                    "WHERE tenant_id=:t AND seguradora='metlife'"
                ),
                {"t": tenant},
            )
        with pytest.raises(DBAPIError, match="homologacao_metlife_pendente"), conn.begin_nested():
            conn.execute(
                text(
                    "INSERT INTO metlife_acoes(tenant_id,par_id,usuario_id,acao,fonte,parametros)"
                    " VALUES(:t,:p,:u,'gerar',:f,'{}')"
                ),
                {"t": tenant, "p": par, "u": equipe["gestor"].id, "f": fonte},
            )
    assert (
        gestor.put("/cadastros/config/metlife/robo", json={"envio_real_ativo": True}).status_code
        == 409
    )
