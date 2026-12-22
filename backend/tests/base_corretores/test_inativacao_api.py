"""Aprovação das solicitações de inativação (spec 011, #388): só o gestor decide, recusa exige
motivo, decisão final com autoria e efeito na etapa. Só dados fictícios."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from tests.base_corretores.test_importador_db import carregar, consultar, corretor
from tests.conftest import criar_inquilino, criar_usuario, logar, novo_cliente
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA

ROTA = "/base-corretores/inativacoes"


@pytest.fixture
def ids(owner_engine: Engine, tenant: uuid.UUID) -> dict[str, uuid.UUID]:
    carregar(owner_engine, tenant)
    return {
        p: criar_usuario(owner_engine, tenant, f"{p}@exemplo.test", p)
        for p in ("gestor", "administrativo", "comercial")
    }


def pedir(owner: Engine, tenant: uuid.UUID, documento: str, autor: uuid.UUID) -> str:
    [linha] = consultar(
        owner,
        "INSERT INTO solicitacoes_inativacao (tenant_id, corretor_id, motivo, criado_por)"
        " VALUES (:t, :c, 'Receita: BAIXADA', :u) RETURNING id",
        t=tenant,
        c=corretor(owner, documento).id,
        u=autor,
    )
    return str(linha.id)


def cliente(papel: str) -> TestClient:
    return logar(novo_cliente(), f"{papel}@exemplo.test")


def decidir(c: TestClient, pedido: str, decisao: str, motivo: str | None = None) -> Any:
    return c.post(f"{ROTA}/{pedido}/decisao", json={"decisao": decisao, "motivo": motivo})


def test_gestor_aprova_e_corretor_fica_inativo(
    owner_engine: Engine, tenant: uuid.UUID, ids: dict[str, uuid.UUID]
) -> None:
    pedido = pedir(owner_engine, tenant, ALFA, ids["gestor"])
    etapa = corretor(owner_engine, ALFA).etapa
    for papel in ("comercial", "administrativo"):
        c = cliente(papel)
        assert [i["id"] for i in c.get(ROTA).json()] == [pedido]  # leitura: papéis internos
        assert decidir(c, pedido, "aprovada").status_code == 403
    assert corretor(owner_engine, ALFA).etapa == etapa
    gestor = cliente("gestor")
    assert decidir(gestor, pedido, "aprovada").status_code == 204
    assert corretor(owner_engine, ALFA).etapa == "inativo"
    assert gestor.get(ROTA).json() == []
    [feita] = gestor.get(ROTA, params={"status": "aprovada"}).json()
    assert feita["id"] == pedido and feita["etapa"] == "inativo"
    assert feita["decidido_por_nome"] and feita["decidido_em"]
    [linha] = consultar(owner_engine, "SELECT * FROM solicitacoes_inativacao")
    assert (linha.decidido_por, linha.etapa_anterior) == (ids["gestor"], etapa)
    # decisão final
    assert decidir(gestor, pedido, "rejeitada", "Engano").status_code == 409
    assert decidir(gestor, str(uuid.uuid4()), "aprovada").status_code == 404


def test_recusa_exige_motivo_e_nao_muda_etapa(
    owner_engine: Engine, tenant: uuid.UUID, ids: dict[str, uuid.UUID]
) -> None:
    pedido = pedir(owner_engine, tenant, ALFA, ids["gestor"])
    etapa = corretor(owner_engine, ALFA).etapa
    gestor = cliente("gestor")
    for motivo in (None, "  ", "x" * 501):
        assert decidir(gestor, pedido, "rejeitada", motivo).status_code == 422
    assert decidir(gestor, pedido, "rejeitada", "Voltou a operar").status_code == 204
    assert corretor(owner_engine, ALFA).etapa == etapa
    [feita] = gestor.get(ROTA, params={"status": "rejeitada"}).json()
    assert feita["motivo_decisao"] == "Voltou a operar"


def test_aprovar_preserva_retencao_de_encerrado(
    owner_engine: Engine, tenant: uuid.UUID, ids: dict[str, uuid.UUID]
) -> None:
    pedido = pedir(owner_engine, tenant, BETA, ids["gestor"])
    consultar(
        owner_engine,
        "UPDATE corretores SET etapa = 'encerrado' WHERE documento = :d RETURNING id",
        d=BETA,
    )
    antes = corretor(owner_engine, BETA)
    assert decidir(cliente("gestor"), pedido, "aprovada").status_code == 204
    depois = corretor(owner_engine, BETA)
    assert depois.etapa == "encerrado" and depois.fim_parceria_em == antes.fim_parceria_em


def test_outro_inquilino_nao_ve_nem_decide(
    owner_engine: Engine, tenant: uuid.UUID, ids: dict[str, uuid.UUID]
) -> None:
    pedido = pedir(owner_engine, tenant, ALFA, ids["gestor"])
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    criar_usuario(owner_engine, outro, "gestor-b@exemplo.test", "gestor")
    b = logar(novo_cliente(), "gestor-b@exemplo.test")
    assert b.get(ROTA).json() == []
    assert decidir(b, pedido, "aprovada").status_code == 404
