"""Fila de revisão da leitura dos portais (spec 043): Nova no portal (criar, ligar, descartar) e
Saiu do portal (sem cadastro ou manter). Só dados fictícios."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import Engine

from tests.base_corretores.test_api import clientes as clientes
from tests.base_corretores.test_importador_db import consultar, corretor
from tests.base_corretores.test_leitura_portal import CPF, NOVA
from tests.base_corretores.test_revisao_db import item
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA

ROTA = "/base-corretores/revisao"


def _novo(owner_engine: Engine, tenant: uuid.UUID, doc: str, codigo: str = "E9") -> int:
    return item(
        owner_engine,
        tenant,
        "novo_no_portal",
        None,
        seguradora="Ezze",
        codigo=codigo,
        nome_na_seguradora="Omicron Ficticia",
        motivo="nome_parecido",
        documento=doc,
    )


def _decidir(c: TestClient, fila: int, **corpo: str) -> int:
    return c.post(f"{ROTA}/{fila}/decisao", json=corpo).status_code


def test_nova_cria_com_origem_portal_e_resumo_mascarado(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    fila = _novo(owner_engine, tenant, NOVA)
    resumo = clientes["adm"].get(ROTA, params={"tipo": "novo_no_portal"}).json()["itens"][0]
    assert NOVA not in resumo["resumo"] and NOVA[-2:] in resumo["resumo"]
    assert _decidir(clientes["gestor"], fila, acao="nova") == 200
    criado = corretor(owner_engine, NOVA)
    assert (criado.origem, criado.etapa) == ("portal", "prospecto")  # sem SUSEP: prospecto
    vinculo = consultar(
        owner_engine,
        "SELECT status_verificado::text AS s, fonte::text AS f FROM vinculos_seguradora"
        " WHERE corretor_id = :c AND seguradora = 'ezze'",
        c=criado.id,
    )
    assert [(v.s, v.f) for v in vinculo] == [("cadastrado", "portal")]
    assert consultar(
        owner_engine,
        "SELECT 1 FROM aliases_seguradora WHERE corretor_id = :c AND codigo = 'E9'"
        " AND status_revisao = 'aprovado'",
        c=criado.id,
    )
    assert (
        consultar(owner_engine, "SELECT corretor_id FROM fila_revisao WHERE id = :f", f=fila)[
            0
        ].corretor_id
        == criado.id
    )


def test_nova_com_documento_na_base_recusa(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    fila = _novo(owner_engine, tenant, ALFA)
    assert _decidir(clientes["gestor"], fila, acao="nova") == 409
    assert (
        consultar(owner_engine, "SELECT resolvido_em FROM fila_revisao WHERE id = :f", f=fila)[
            0
        ].resolvido_em
        is None
    )


def test_ligar_a_existente_mantem_fonte_portal(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    fila = _novo(owner_engine, tenant, NOVA, codigo="E10")
    beta = corretor(owner_engine, BETA)
    assert _decidir(clientes["gestor"], fila, acao="trocar", corretor_id=str(beta.id)) == 200
    assert consultar(
        owner_engine,
        "SELECT 1 FROM vinculos_seguradora WHERE corretor_id = :c AND seguradora = 'ezze'"
        " AND fonte = 'portal' AND codigo_na_seguradora = 'E10'",
        c=beta.id,
    )
    assert consultar(
        owner_engine,
        "SELECT 1 FROM aliases_seguradora WHERE corretor_id = :c AND codigo = 'E10'"
        " AND status_revisao = 'aprovado'",
        c=beta.id,
    )


def test_descartar_pf_apaga_o_cpf_do_item(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    fila = _novo(owner_engine, tenant, CPF, codigo="pf-abc")
    antes = consultar(owner_engine, "SELECT count(*) AS n FROM corretores")[0].n
    assert _decidir(clientes["adm"], fila, acao="ignorar") == 403  # decisão segue com o gestor
    assert _decidir(clientes["gestor"], fila, acao="ignorar") == 200
    payload = consultar(owner_engine, "SELECT payload FROM fila_revisao WHERE id = :f", f=fila)
    assert "documento" not in payload[0].payload
    assert consultar(owner_engine, "SELECT count(*) AS n FROM corretores")[0].n == antes


def test_saiu_do_portal_marca_sem_cadastro_ou_mantem(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    alfa = corretor(owner_engine, ALFA)
    sai, fica = (
        item(
            owner_engine,
            tenant,
            "saiu_do_portal",
            ALFA,
            seguradora="Mapfre",
            codigo="100",
            motivo="ausente_na_fonte",
            desde=desde,
        )
        for desde in ("2026-12-01", "2026-12-02")
    )
    assert _decidir(clientes["gestor"], fica, acao="ignorar") == 200
    status = "SELECT status_verificado::text AS s FROM vinculos_seguradora"
    status += " WHERE corretor_id = :c AND seguradora = 'mapfre'"
    assert consultar(owner_engine, status, c=alfa.id)[0].s == "cadastrado"
    assert _decidir(clientes["gestor"], sai, acao="aprovar") == 200
    assert consultar(owner_engine, status, c=alfa.id)[0].s == "sem_cadastro"
    # desfazível: volta ao estado de antes
    assert clientes["gestor"].post(f"{ROTA}/{sai}/desfazer").status_code in (200, 204)
    assert consultar(owner_engine, status, c=alfa.id)[0].s == "cadastrado"
