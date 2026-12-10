"""Spec 020 (T20-2): rotas públicas do rascunho e do funil, e o vínculo no pedido.

Só dados fictícios (CNPJ gerado, @exemplo.com, telefone (27) 90000-0000); siteverify falso.
"""

import hashlib
import json
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.main import app
from app.publico import rotas
from app.publico.rascunho import (
    AVISO_RASCUNHO_VERSAO,
    PROIBIDOS,
    sha256_aviso,
    texto_aviso,
)
from tests.test_publico_pedido import CNPJ, CNPJ_B, PORTAL, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites

CONTATO = {
    "cnpj": CNPJ,
    "razao_social": "Corretora Ficticia Ltda",
    "contato_nome": "Contato Ficticio",
    "email": "contato@exemplo.com",
    "telefone": "(27) 90000-0000",
}


def criar(portal: TestClient, **dados: Any) -> str:
    resposta = portal.post(
        "/publico/rascunhos",
        json={
            "aviso_versao": AVISO_RASCUNHO_VERSAO,
            "aviso_hash": sha256_aviso(),
            "dados": CONTATO | dados,
        },
    )
    assert resposta.status_code == 201, resposta.text
    token: str = resposta.json()["token"]
    return token


def leads(owner_engine: Engine) -> list[dict[str, Any]]:
    with owner_engine.connect() as conn:
        return [dict(r) for r in conn.execute(text("SELECT * FROM cadastro_leads")).mappings()]


def test_aviso_canonico() -> None:
    texto = texto_aviso()
    assert texto.startswith(f"Aviso {AVISO_RASCUNHO_VERSAO}\nSalvamento dos dados")
    assert "Schmid Assessoria de Seguros, inscrita no CNPJ 44.922.658/0001-26" in texto
    assert "pelo e-mail suporte@tschmid.com.br, sem prejuízo" in texto
    assert sha256_aviso() == hashlib.sha256(texto.encode()).hexdigest()


def test_fluxo_completo_e_ler(
    portal: TestClient, owner_engine: Engine, tenant: uuid.UUID, siteverify: list[Any]
) -> None:
    token = criar(portal)
    assert len(token) == 43 and siteverify  # Turnstile só no criar
    sem_turnstile = TestClient(app, headers={"Origin": PORTAL})
    for etapa, dados in (
        (2, {"seguradoras": ["excelsior"]}),
        (3, {"cep": "01001000", "autopreenchimento_falhou": True, "whatsapp": ""}),
        (4, {}),
    ):
        r = sem_turnstile.post(
            "/publico/rascunhos/salvar", json={"token": token, "etapa": etapa, "dados": dados}
        )
        assert r.status_code == 204, r.text
    assert len(siteverify) == 1
    lido = sem_turnstile.post("/publico/rascunhos/ler", json={"token": token})
    assert lido.status_code == 200
    assert lido.headers["cache-control"] == "no-store"
    assert lido.headers["referrer-policy"] == "no-referrer"
    corpo = lido.json()
    assert corpo["etapa_concluida"] == 4 and corpo["contato"]["telefone"] == "(27) 90000-0000"
    assert corpo["dados"] == {
        "seguradoras": ["excelsior"],
        "cep": "01001000",
        "autopreenchimento_falhou": True,
    }
    (linha,) = leads(owner_engine)
    assert linha["status"] == "a_ligar" and linha["etapa_concluida"] == 4
    assert token not in json.dumps(linha, default=str)


def test_criar_exige_turnstile_aviso_e_contato(
    portal: TestClient, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    corpo = {"aviso_versao": AVISO_RASCUNHO_VERSAO, "aviso_hash": sha256_aviso(), "dados": CONTATO}
    sem = TestClient(app, headers={"Origin": PORTAL})
    assert sem.post("/publico/rascunhos", json=corpo).status_code == 403
    outra_origem = TestClient(app, headers={"Origin": "http://outro.exemplo.test"})
    assert outra_origem.post("/publico/rascunhos", json=corpo).status_code == 403
    for mudar in ({"aviso_versao": "2020-01-01"}, {"aviso_hash": "0" * 64}):
        r = portal.post("/publico/rascunhos", json=corpo | mudar)
        assert (r.status_code, r.json()) == (422, {"detail": {"campo": "aviso"}})
    rotas.LIMITES["rascunho_ip"].limpar()  # 5 por minuto
    sem_tel = {k: v for k, v in CONTATO.items() if k != "telefone"}
    for dados, campo in (
        (sem_tel, "telefone"),
        (CONTATO | {"email": "invalido"}, "email"),
        (CONTATO | {"cnpj": "11111111111111"}, "cnpj"),
        (CONTATO | {"pix_chave": "pix@exemplo.com"}, "pix_chave"),
    ):
        r = portal.post("/publico/rascunhos", json=corpo | {"dados": dados})
        assert (r.status_code, r.json()) == (422, {"detail": {"campo": campo}})
    assert leads(owner_engine) == []


@pytest.mark.parametrize("chave", PROIBIDOS)
def test_salvar_recusa_bancario(
    portal: TestClient, owner_engine: Engine, tenant: uuid.UUID, chave: str
) -> None:
    token = criar(portal)
    antes = leads(owner_engine)
    r = portal.post(
        "/publico/rascunhos/salvar", json={"token": token, "etapa": 2, "dados": {chave: "1"}}
    )
    assert (r.status_code, r.json()) == (422, {"detail": {"campo": chave}})
    assert leads(owner_engine) == antes


def test_salvar_erros_sao_campo(
    portal: TestClient, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    token = criar(portal)
    salvar = "/publico/rascunhos/salvar"
    casos: list[tuple[dict[str, Any], str]] = [
        ({"token": token, "etapa": 2, "dados": {"fulano@exemplo.com": 1}}, "dados"),
        ({"token": token, "etapa": 5, "dados": {}}, "etapa"),
        ({"token": "x" * 43, "etapa": 2, "dados": {}}, "token"),
        ({"token": "curto", "etapa": 2, "dados": {}}, "token"),
        ({"token": token, "etapa": 1, "dados": {"cnpj": CNPJ_B}}, "cnpj"),
        ({"token": token, "etapa": 2, "dados": {"email": "sem-arroba"}}, "email"),
    ]
    for corpo, campo in casos:
        r = portal.post(salvar, json=corpo)
        assert (r.status_code, r.json()) == (422, {"detail": {"campo": campo}}), corpo
    r = portal.post("/publico/rascunhos/ler", json={"token": "x" * 43})
    assert (r.status_code, r.json()) == (422, {"detail": {"campo": "token"}})


def test_descartar(portal: TestClient, owner_engine: Engine, tenant: uuid.UUID) -> None:
    token = criar(portal)
    assert portal.post("/publico/rascunhos/descartar", json={"token": token}).status_code == 204
    assert leads(owner_engine) == []
    assert portal.post("/publico/rascunhos/descartar", json={"token": "nada"}).status_code == 204


def test_funil_text_plain_e_validacao(
    portal: TestClient, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    beacon = portal.post(
        "/publico/funil",
        content=json.dumps({"etapa": 2, "acao": "saiu", "campo": "fulano@exemplo.com"}),
        headers={"Content-Type": "text/plain;charset=UTF-8"},
    )
    assert beacon.status_code == 204, beacon.text
    ok = portal.post("/publico/funil", json={"etapa": 1, "acao": "concluiu", "segundos": 45})
    assert ok.status_code == 204
    for corpo, campo in (
        ({"etapa": 1, "acao": "entrou", "segundos": 10}, "segundos"),
        ({"etapa": 1, "acao": "concluiu", "segundos": 3601}, "segundos"),
        ({"etapa": 0, "acao": "entrou"}, "etapa"),
        ({"etapa": 1, "acao": "voltou"}, "acao"),
        ({"etapa": 1, "acao": "entrou", "ip": "1.2.3.4"}, "corpo"),
    ):
        r = portal.post("/publico/funil", json=corpo)
        assert (r.status_code, r.json()) == (422, {"detail": {"campo": campo}}), corpo
    r = portal.post("/publico/funil", content="{}", headers={"Content-Type": "application/xml"})
    assert r.status_code == 422
    with owner_engine.connect() as conn:
        linhas = conn.execute(
            text("SELECT etapa, acao, campo, faixa, total, segundos_soma FROM funil_etapas_dia")
        ).all()
    assert sorted(tuple(r) for r in linhas) == [
        (1, "concluiu", "", 2, 1, 45),
        (2, "saiu", "outro", 0, 1, 0),
    ]


def test_limites_por_ip_e_globais(portal: TestClient, tenant: uuid.UUID) -> None:
    for rota in ("rascunho", "salvar", "ler", "descartar", "funil"):
        assert {f"{rota}_ip", f"{rota}_global"} <= set(rotas.LIMITES)
    for _ in range(10):
        portal.post("/publico/rascunhos/descartar", json={"token": "nada"})
    assert portal.post("/publico/rascunhos/descartar", json={"token": "nada"}).status_code == 429


def _pedidos(owner_engine: Engine) -> list[str]:
    with owner_engine.connect() as conn:
        return list(
            conn.execute(text("SELECT to_jsonb(c)::text FROM pedidos_cadastro c")).scalars()
        )


def test_pedido_converte_o_rascunho(
    portal: TestClient, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    token = criar(portal)
    r = portal.post("/publico/pedidos", json=pedido(rascunho_token=token))
    assert r.status_code == 201, r.text
    (linha,) = leads(owner_engine)
    assert linha["pedido_id"] is not None and linha["status"] == "retomou"
    assert linha["dados"] == {} and linha["token_hash"] is None
    assert linha["token_expira_em"] is None
    assert all(linha[c] is None for c in ("razao_social", "contato_nome", "email", "telefone"))
    assert token not in "".join(_pedidos(owner_engine))
    with owner_engine.connect() as conn:
        tipos = list(
            conn.execute(text("SELECT tipo FROM cadastro_lead_historico ORDER BY id")).scalars()
        )
    assert tipos == ["status", "conversao"]
    assert portal.post("/publico/rascunhos/ler", json={"token": token}).status_code == 422


@pytest.mark.parametrize("tipo", ["inexistente", "corrompido", "outro_cnpj"])
def test_pedido_com_token_ruim_nao_vincula(
    portal: TestClient, owner_engine: Engine, tenant: uuid.UUID, tipo: str
) -> None:
    token = criar(portal)
    enviado = {
        "inexistente": "y" * 43,
        "corrompido": "não é token \u0000 {}",
        "outro_cnpj": token,
    }[tipo]
    cnpj = CNPJ_B if tipo == "outro_cnpj" else CNPJ
    r = portal.post("/publico/pedidos", json=pedido(cnpj=cnpj, rascunho_token=enviado))
    assert r.status_code == 201, r.text
    (linha,) = leads(owner_engine)
    assert linha["pedido_id"] is None and linha["status"] == "a_ligar"
    assert linha["contato_nome"] == "Contato Ficticio"
    assert len(_pedidos(owner_engine)) == 1 and enviado not in _pedidos(owner_engine)[0]
