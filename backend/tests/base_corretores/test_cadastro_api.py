"""Cadastro manual pela API com dados fictícios e papéis reais do banco de teste."""

import logging
import uuid

import pytest
from sqlalchemy import Engine, text

from tests import test_corretores_api
from tests.conftest import criar_usuario, logar, novo_cliente
from tests.test_corretores_api import CNPJ, CPF, Equipe, criar

equipe = test_corretores_api.equipe


def test_contatos_permissoes_e_lgpd(
    equipe: Equipe, owner_engine: Engine, tenant: uuid.UUID, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    corretor = criar(equipe["ana"], CNPJ, tipo="pj", etapa="ativo", susep="123")
    cid = corretor["id"]
    rota = f"/base-corretores/{cid}/contatos"
    telefone = "+55 (27) 90000-1234"
    email = "contato-ficticio@exemplo.test"
    corpo = {"telefone": telefone, "email": email, "principal": True}
    for papel in ("gestor", "adm", "ana"):
        r = equipe[papel].post(rota, json=corpo)
        assert r.status_code == 201
        contato = r.json()
        assert contato["telefone"] == telefone and contato["email"] == email
        r = equipe[papel].patch(f"{rota}/{contato['id']}", json={"cargo": "Atendimento"})
        assert r.status_code == 200
        assert r.json()["email"] == email and r.json()["cargo"] == "Atendimento"

    edicao = f"{rota}/{contato['id']}"
    assert equipe["bruno"].post(rota, json=corpo).status_code == 403
    assert equipe["bruno"].patch(edicao, json={"nome": "Fictício"}).status_code == 403
    assert equipe["ana"].patch(f"{rota}/{uuid.uuid4()}", json={}).status_code == 404
    assert equipe["ana"].post(rota, json={"email": "invalido"}).status_code == 422
    assert equipe["ana"].post(rota, json={"telefone": "12"}).status_code == 422
    assert equipe["ana"].post(rota, json={}).status_code == 422
    assert equipe["ana"].patch(edicao, json={"telefone": None, "email": None}).json() == {
        "detail": "dados_invalidos"
    }
    ficha = equipe["ana"].get(f"/base-corretores/{cid}").json()
    assert len(ficha["contatos"]) == 3

    criar_usuario(
        owner_engine, tenant, "portal@exemplo.test", "corretor", corretor_id=uuid.UUID(cid)
    )
    with logar(novo_cliente(), "portal@exemplo.test") as portal:
        assert portal.post(rota, json=corpo).status_code == 403
        assert portal.patch(edicao, json={"nome": "Fictício"}).status_code == 403
        assert (
            portal.put(
                f"/base-corretores/{cid}/vinculos/mapfre", json={"situacao": None}
            ).status_code
            == 403
        )
    for valor in (CNPJ, telefone, email):
        assert valor not in caplog.text


def test_vinculo_manual(equipe: Equipe, owner_engine: Engine) -> None:
    cid = criar(equipe["ana"], CNPJ, tipo="pj")["id"]
    rota = f"/base-corretores/{cid}/vinculos/mapfre"
    for papel, situacao in (("gestor", "filial"), ("adm", "produtor"), ("ana", None)):
        r = equipe[papel].put(rota, json={"situacao": situacao})
        assert r.status_code == 204
        with owner_engine.connect() as conn:
            atual = conn.execute(
                text(
                    "SELECT status_verificado::text, fonte::text FROM vinculos_seguradora"
                    " WHERE corretor_id = :cid AND seguradora = 'mapfre'"
                ),
                {"cid": cid},
            ).one()
        assert atual.fonte == "manual"
        assert atual[0] in ({None, "nao_verificado"} if situacao is None else {situacao})
        ficha = equipe[papel].get(f"/base-corretores/{cid}").json()
        assert next(s for s in ficha["situacoes"] if s["seguradora"] == "mapfre") == {
            "seguradora": "mapfre",
            "situacao": situacao,
            "fonte": "manual",
        }
    # comercial não dono e inexistente: mesmo 404, sem revelar existência
    for alvo in (rota, f"/base-corretores/{uuid.uuid4()}/vinculos/mapfre"):
        r = equipe["bruno"].put(alvo, json={"situacao": "filial"})
        assert r.status_code == 404 and r.json() == {"detail": "corretor_inexistente"}
    r = equipe["ana"].put(f"/base-corretores/{cid}/vinculos/nenhuma", json={"situacao": None})
    assert r.status_code == 404
    assert equipe["ana"].put(rota, json={"situacao": "nao_verificado"}).status_code == 422
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE corretores SET anonimizado_em = now() WHERE id = :c"), {"c": cid})
    r = equipe["gestor"].put(rota, json={"situacao": "filial"})
    assert r.status_code == 409 and r.json() == {"detail": "corretor_anonimizado"}


def test_lista_tag_verificada_e_documento_mascarado(equipe: Equipe, owner_engine: Engine) -> None:
    pj = criar(equipe["ana"], CNPJ, tipo="pj")["id"]
    pf = criar(equipe["ana"])["id"]
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
                " status_planilha, fonte) SELECT tenant_id, id, 'mapfre', 'cadastrado', 'planilha'"
                " FROM corretores WHERE id = :c"
            ),
            {"c": pj},
        )
    rota = f"/base-corretores/{pj}/vinculos/mapfre"
    assert equipe["ana"].put(rota, json={"situacao": "sem_cadastro"}).status_code == 204
    itens = {i["id"]: i for i in equipe["adm"].get("/base-corretores").json()["itens"]}
    assert itens[pj]["documento"] == CNPJ
    assert itens[pj]["vinculos"]["mapfre"]["situacao"] == "sem_cadastro"  # verificado vence
    assert itens[pf]["documento"] == f"***.{CPF[3:6]}.{CPF[6:9]}-**"
    filtro = {"seguradora": "mapfre", "situacao": "sem_cadastro"}
    assert pj in {
        i["id"] for i in equipe["adm"].get("/base-corretores", params=filtro).json()["itens"]
    }
