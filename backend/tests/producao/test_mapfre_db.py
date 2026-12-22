"""Importação MAPFRE e isolamento por tenant em PostgreSQL."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.auth.deps import nome_cookie
from tests.conftest import criar_inquilino, criar_sessao, criar_usuario, novo_cliente
from tests.producao.test_mapfre_contract import pacote

pytestmark = pytest.mark.skipif(
    not os.environ.get("MIGRATION_DATABASE_URL"), reason="PostgreSQL isolado não configurado"
)


ROTA = "/producao/mapfre"
MES = "2026-02-01"


def cliente_de(owner_engine: Engine, tenant: UUID, papel: str) -> TestClient:
    ident = criar_usuario(owner_engine, tenant, f"{papel}-{tenant.hex[:8]}@exemplo.test", papel)
    cliente = novo_cliente()
    cliente.cookies.set(nome_cookie(), criar_sessao(owner_engine, tenant, ident))
    return cliente


def test_replay_e_parcial_preservam_uma_unica_posicao_oficial(
    owner_engine: Engine, tenant: UUID
) -> None:
    gestor = cliente_de(owner_engine, tenant, "gestor")
    completa = pacote()
    for _ in range(2):
        assert gestor.post(f"{ROTA}/coletas", json=completa).status_code == 200

    conflito = pacote(valor=9_000) | {"execucao_id": completa["execucao_id"]}
    assert gestor.post(f"{ROTA}/coletas", json=conflito).status_code == 409

    parcial = pacote(valor=600, estado="parcial") | {"coletado_em": "2026-02-21T18:00:00Z"}
    assert gestor.post(f"{ROTA}/coletas", json=parcial).status_code == 200
    posicao = gestor.get(ROTA, params={"competencia": MES}).json()
    assert posicao["oficial"]["premio_liquido_centavos"] == 1_000
    assert posicao["ultima_tentativa"]["estado"] == "parcial"

    reprocessada = pacote(valor=1_100) | {"coletado_em": "2026-02-22T18:00:00Z"}
    assert gestor.post(f"{ROTA}/coletas", json=reprocessada).status_code == 200
    anterior = pacote(valor=500) | {
        "fim": "2026-02-12",
        "coletado_em": "2026-02-23T18:00:00Z",
    }
    assert gestor.post(f"{ROTA}/coletas", json=anterior).status_code == 200
    posicao = gestor.get(ROTA, params={"competencia": MES}).json()
    assert posicao["oficial"]["premio_liquido_centavos"] == 1_100
    assert posicao["oficial"]["apolices_distintas"] == 1


def test_parcial_sem_oficial_e_isolamento_por_tenant(owner_engine: Engine, tenant: UUID) -> None:
    dados = pacote(estado="parcial")
    gestor = cliente_de(owner_engine, tenant, "gestor")
    comercial = cliente_de(owner_engine, tenant, "comercial")
    outro_tenant = cliente_de(owner_engine, criar_inquilino(owner_engine, "Outra"), "gestor")

    assert comercial.post(f"{ROTA}/coletas", json=dados).status_code == 403
    assert comercial.get(ROTA, params={"competencia": MES}).status_code == 403
    assert gestor.post(f"{ROTA}/coletas", json=dados).status_code == 200
    posicao = gestor.get(ROTA, params={"competencia": MES}).json()
    assert posicao["oficial"] is None
    assert posicao["ultima_tentativa"]["execucao_id"] == dados["execucao_id"]

    outro = outro_tenant.get(ROTA, params={"competencia": MES})
    assert outro.status_code == 200
    assert outro.json() == {"competencia": MES, "oficial": None, "ultima_tentativa": None}
    assert outro_tenant.post(f"{ROTA}/coletas", json=dados).status_code == 200


def test_reenvios_concorrentes_sao_idempotentes(owner_engine: Engine, tenant: UUID) -> None:
    dados = pacote()
    gestor = cliente_de(owner_engine, tenant, "gestor")
    outro = novo_cliente()
    outro.cookies.update(gestor.cookies)
    clientes = [gestor, outro]

    def enviar(cliente: TestClient) -> int:
        return int(cliente.post(f"{ROTA}/coletas", json=dados).status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(enviar, clientes, timeout=20)) == [200, 200]
    posicao = clientes[0].get(ROTA, params={"competencia": MES}).json()
    assert posicao["oficial"]["execucao_id"] == dados["execucao_id"]
    assert posicao["oficial"]["apolices_distintas"] == 1

    with owner_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM producao_mapfre_coletas WHERE tenant_id=:t"),
                {"t": tenant},
            )
            == 1
        )
