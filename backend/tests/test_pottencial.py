"""Spec 065: ficha do cadastro assistido na Pottencial. Só dados fictícios."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.cadastros.pottencial import DadoRecusado, montar_ficha
from tests.test_producao_db import Pessoa
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import CNPJ, socio
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_socios import criar, linha
from tests.test_socios import equipe as equipe

SOCIOS = [socio(1, nome="Maria  da Conceição", celular="27999991234"), socio(2)]
AUDITORIA = "SELECT count(*) FROM auditoria_cadastro WHERE acao = 'abrir_pottencial'"
LINHA = {
    "razao_social": "Corretora Fictícia & Filhos Ltda",
    "cnpj": "11.222.333/0001-81",
    "email": "contato@exemplo.com",
    "responsavel_nome": "Maria  da Conceição",
    "responsavel_cpf": "529.982.247-25",
    "responsavel_celular": "+55 (27) 99999-1234",
}


def executar(owner_engine: Engine, sql: str, **params: Any) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text(sql), params)


@pytest.fixture
def url(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> str:
    """O portal de teste não oferece a Pottencial: o par e a ciência entram pelo dono do banco."""
    criar(portal, socios=SOCIOS)
    executar(
        owner_engine,
        "UPDATE pedido_seguradoras SET seguradora = 'pottencial' WHERE seguradora = 'bradesco'",
    )
    executar(
        owner_engine,
        "UPDATE pedido_aceites SET seguradoras_ciencia = ARRAY['excelsior', 'pottencial']",
    )
    executar(
        owner_engine, "UPDATE pedidos_cadastro SET responsavel_id = :id", id=equipe["comercial"].id
    )
    par = linha(owner_engine, "SELECT id FROM pedido_seguradoras WHERE seguradora = 'pottencial'")
    return f"/cadastros/pares/{par[0]}/pottencial"


@pytest.mark.parametrize("papel", ["gestor", "administrativo", "comercial"])
def test_cada_uso_devolve_so_a_ficha_e_vai_para_a_auditoria(
    url: str, owner_engine: Engine, equipe: dict[str, Pessoa], papel: str
) -> None:
    r = interno(equipe[papel]).post(url)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    assert r.json() == {
        "formato": "pottencial-ficha-1",
        "passo1": {"partnerName": "CORRETORA FICTICIA LTDA", "partnerDocument": CNPJ},
        "passo2": {
            "sponsorName": "MARIA DA CONCEICAO",
            "sponsorDocument": SOCIOS[0]["cpf"],
            "sponsorPhone": "27999991234",
            "sponsorEmail": "CONTATO@EXEMPLO.COM",
            "confirmSponsorEmail": "CONTATO@EXEMPLO.COM",
        },
        "passo3": {
            "howArrived": "Assessoria",
            "performedPreviousContact": "Assessoria",
            "busca": "SCHMID",
            "assessoria": "SCHMID ASSESSORIA",
        },
    }
    usos = "SELECT usuario_id, seguradora FROM auditoria_cadastro WHERE acao = 'abrir_pottencial'"
    assert tuple(linha(owner_engine, usos)) == (equipe[papel].id, "pottencial")


@pytest.fixture
def corretora(url: str, owner_engine: Engine, equipe: dict[str, Pessoa]) -> uuid.UUID:
    with owner_engine.begin() as conn:
        corretor_id: uuid.UUID = conn.execute(
            text("""
            INSERT INTO corretores (tenant_id, tipo, nome, documento, responsavel_id)
            SELECT tenant_id, 'pj', razao_social, cnpj, :comercial FROM pedidos_cadastro
            RETURNING id
        """),
            {"comercial": equipe["comercial"].id},
        ).scalar_one()
        conn.execute(
            text("UPDATE pedidos_cadastro SET corretor_id = :id, responsavel_id = NULL"),
            {"id": corretor_id},
        )
    return corretor_id


def test_comercial_responsavel_pela_corretora(
    url: str, owner_engine: Engine, equipe: dict[str, Pessoa], corretora: uuid.UUID
) -> None:
    assert interno(equipe["comercial"]).post(url).status_code == 200
    assert linha(owner_engine, AUDITORIA)[0] == 1


def test_responsavel_do_pedido_prevalece(
    url: str,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretora: uuid.UUID,
    tenant: uuid.UUID,
) -> None:
    outro = Pessoa(owner_engine, tenant, "outro@exemplo.com", "comercial")
    executar(owner_engine, "UPDATE pedidos_cadastro SET responsavel_id = :id", id=outro.id)
    assert interno(equipe["comercial"]).post(url).status_code == 404
    assert linha(owner_engine, AUDITORIA)[0] == 0


def test_pedido_sem_carteira(url: str, owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    executar(owner_engine, "UPDATE pedidos_cadastro SET responsavel_id = NULL, corretor_id = NULL")
    assert interno(equipe["comercial"]).post(url).status_code == 404
    assert linha(owner_engine, AUDITORIA)[0] == 0
    assert interno(equipe["gestor"]).post(url).status_code == 200


def test_corretor_do_portal(
    url: str, owner_engine: Engine, tenant: uuid.UUID, corretora: uuid.UUID
) -> None:
    pessoa = Pessoa(owner_engine, tenant, "portal@exemplo.com", "corretor", corretora)
    assert interno(pessoa).post(url).status_code == 403
    assert linha(owner_engine, AUDITORIA)[0] == 0


def test_conta_desativada(url: str, owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    comercial = equipe["comercial"]
    cliente = interno(comercial)
    executar(owner_engine, "UPDATE usuarios SET ativo = false WHERE id = :id", id=comercial.id)
    assert cliente.post(url).status_code == 401
    assert linha(owner_engine, AUDITORIA)[0] == 0


def test_importado_sem_ciencia(url: str, owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    executar(owner_engine, "UPDATE pedidos_cadastro SET origem = 'importado'")
    executar(owner_engine, "UPDATE pedido_aceites SET seguradoras_ciencia = ARRAY['excelsior']")
    r = interno(equipe["comercial"]).post(url)
    assert (r.status_code, r.json()) == (409, {"detail": "sem_aceite"})
    assert linha(owner_engine, AUDITORIA)[0] == 0


def test_falha_de_auditoria_nao_entrega_ficha(
    url: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    cliente = interno(equipe["comercial"])
    executar(
        owner_engine,
        """ALTER TABLE auditoria_cadastro ADD CONSTRAINT falha_de_teste
             CHECK (acao <> 'abrir_pottencial') NOT VALID""",
    )
    try:
        with TestClient(
            cliente.app, raise_server_exceptions=False, cookies=cliente.cookies
        ) as http:
            r = http.post(url, headers=cliente.headers)
        assert r.status_code == 500
        request_id = uuid.UUID(r.json()["request_id"])
        assert r.json() == {"detail": "Erro interno", "request_id": str(request_id)}
        assert linha(owner_engine, AUDITORIA)[0] == 0
    finally:
        executar(owner_engine, "ALTER TABLE auditoria_cadastro DROP CONSTRAINT falha_de_teste")


def test_quem_nao_pode(url: str, owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    assert interno(equipe["gestor_t2"]).post(url).status_code == 404
    outro = linha(owner_engine, "SELECT id FROM pedido_seguradoras WHERE seguradora = 'excelsior'")
    r = interno(equipe["comercial"]).post(f"/cadastros/pares/{outro[0]}/pottencial")
    assert r.status_code == 404  # o acesso novo não vale para outra seguradora
    executar(owner_engine, "UPDATE pedidos_cadastro SET origem = 'equipe'")
    assert interno(equipe["comercial"]).post(url).status_code == 404
    assert linha(owner_engine, AUDITORIA)[0] == 0


@pytest.mark.parametrize(
    ("sql", "motivo"),
    [
        ("UPDATE pedido_aceites SET seguradoras_ciencia = ARRAY['excelsior']", "sem_aceite"),
        ("UPDATE pedido_socios SET responsavel = false", "sem_responsavel"),
        ("UPDATE pedido_seguradoras SET status = 'concluido'", "cadastro_encerrado"),
        ("UPDATE pedido_seguradoras SET status = 'enviado'", "cadastro_encerrado"),
    ],
)
def test_recusas_nao_leem_os_dados(
    url: str, owner_engine: Engine, equipe: dict[str, Pessoa], sql: str, motivo: str
) -> None:
    executar(owner_engine, sql)
    r = interno(equipe["comercial"]).post(url)
    assert (r.status_code, r.json()) == (409, {"detail": motivo})
    assert linha(owner_engine, AUDITORIA)[0] == 0


def test_dado_que_o_site_recusa(url: str, owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    executar(owner_engine, "UPDATE pedido_socios SET nome = 'Maria' WHERE responsavel")
    r = interno(equipe["comercial"]).post(url)
    assert (r.status_code, r.json()) == (422, {"detail": {"campo": "responsavel_nome"}})


def test_montar_ficha() -> None:
    ficha = montar_ficha(LINHA)
    assert ficha.passo1.partnerName == "CORRETORA FICTICIA & FILHOS LTDA"
    assert ficha.passo1.partnerDocument == "11222333000181"
    assert ficha.passo2.sponsorDocument == "52998224725"
    assert ficha.passo2.sponsorPhone == "27999991234"


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("razao_social", "Corretora / Filial"),
        ("responsavel_nome", "Maria 2"),
        ("responsavel_celular", "2733334444"),
        ("email", "a+b@exemplo.com"),
        ("email", None),
    ],
)
def test_recusa_diz_o_campo_sem_o_valor(campo: str, valor: Any) -> None:
    with pytest.raises(DadoRecusado) as erro:
        montar_ficha(LINHA | {campo: valor})
    assert erro.value.campo == campo
