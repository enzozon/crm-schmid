# ruff: noqa: F811
"""Spec 056 (#415): troca da própria senha e registro de senha errada. Só dados fictícios."""

import logging
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.auth import seguranca
from app.auth.deps import nome_cookie
from tests.conftest import (
    SENHA,
    criar_inquilino,
    criar_sessao,
    criar_usuario,
    logar,
    novo_cliente,
)
from tests.test_auth_api import EspiaoHasher, espiao  # noqa: F401 (fixture)
from tests.test_painel_gestor_db import LISTAR, LISTAR_PADRAO, RESUMO, consultar
from tests.test_portal_db import Mundo, _restaura_termo, mundo, termo_original  # noqa: F401

GESTORA = "gestora@exemplo.test"
NOVA = "senha-nova-ficticia-456"
ERRADA = "senha-errada-1234"


def trocar(cliente: TestClient, atual: str = SENHA, nova: str = NOVA) -> Any:
    return cliente.post("/auth/senha", json={"senha_atual": atual, "senha_nova": nova})


def eventos(owner_engine: Engine, *nomes: str) -> list[Any]:
    with owner_engine.connect() as conn:
        return list(
            conn.execute(
                text(
                    "SELECT tenant_id, usuario_id, evento, email_mascarado, ip_truncado"
                    " FROM auditoria_auth WHERE evento = ANY(:e) ORDER BY id"
                ),
                {"e": list(nomes)},
            ).mappings()
        )


def entra(email: str, senha: str) -> int:
    return novo_cliente().post("/auth/login", json={"email": email, "senha": senha}).status_code


# --- troca ---


def test_troca_mantem_a_sessao_atual_derruba_as_outras_e_audita(
    gestor_logado: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    gestor: uuid.UUID,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    outra = logar(novo_cliente(), GESTORA)
    colega = criar_usuario(owner_engine, tenant, "colega@exemplo.test")
    sessao_colega = criar_sessao(owner_engine, tenant, colega)

    r = trocar(gestor_logado)
    assert (r.status_code, r.content) == (204, b"")

    assert gestor_logado.get("/auth/me").status_code == 200
    assert outra.get("/auth/me").status_code == 401
    do_colega = novo_cliente()
    do_colega.cookies.set(nome_cookie(), sessao_colega)
    assert do_colega.get("/auth/me").status_code == 200
    assert entra(GESTORA, SENHA) == 401
    assert entra(GESTORA, NOVA) == 202

    [registro] = eventos(owner_engine, "senha_trocada")
    assert (registro["tenant_id"], registro["usuario_id"]) == (tenant, gestor)
    assert registro["email_mascarado"] == "g***@e***.test"
    with owner_engine.connect() as conn:
        auditoria = str(conn.execute(text("SELECT * FROM auditoria_auth")).all())
        novo_hash = conn.execute(
            text("SELECT senha_hash FROM usuarios WHERE id = :u"), {"u": gestor}
        ).scalar_one()
    for segredo in (SENHA, NOVA, novo_hash, GESTORA):
        assert segredo not in auditoria
    for segredo in (SENHA, NOVA, novo_hash):
        assert segredo not in caplog.text


def test_login_em_andamento_com_a_senha_antiga_deixa_de_valer(gestor_logado: TestClient) -> None:
    meio = novo_cliente()
    r = meio.post("/auth/login", json={"email": GESTORA, "senha": SENHA})
    assert r.json()["etapa"] == "cadastrar"
    assert trocar(gestor_logado).status_code == 204
    assert meio.post("/auth/2fa/adiar").status_code == 401


def test_senha_atual_errada_nao_muda_nada_e_conta_no_limite(
    gestor_logado: TestClient, owner_engine: Engine, gestor: uuid.UUID, espiao: EspiaoHasher
) -> None:
    outra = logar(novo_cliente(), GESTORA)
    espiao.hashes.clear()
    for _ in range(5):
        r = trocar(gestor_logado, atual=ERRADA)
        assert r.status_code == 401
        assert ERRADA not in r.text and NOVA not in r.text
    bloqueada = trocar(gestor_logado)
    assert bloqueada.status_code == 429 and int(bloqueada.headers["retry-after"]) >= 1
    assert len(espiao.hashes) == 5
    assert outra.get("/auth/me").status_code == 200
    assert eventos(owner_engine, "senha_trocada") == []
    # o bloqueio não gera registro: o volume tem o teto do limite de tentativas
    falhas = eventos(owner_engine, "senha_falha")
    assert [f["usuario_id"] for f in falhas] == [gestor] * 5
    assert {f["email_mascarado"] for f in falhas} == {"g***@e***.test"}


@pytest.mark.parametrize(
    "atual,nova",
    [(SENHA, SENHA), (SENHA, "curta"), (SENHA, "x" * 257)],
    ids=["igual", "curta", "longa"],
)
def test_senha_nova_recusada(gestor_logado: TestClient, atual: str, nova: str) -> None:
    r = trocar(gestor_logado, atual, nova)
    assert r.status_code == 422
    assert atual not in r.text and nova not in r.text
    assert entra(GESTORA, SENHA) == 202


def test_troca_exige_sessao(cliente: TestClient) -> None:
    assert trocar(cliente).status_code == 401


@pytest.mark.parametrize("papel", ["administrativo", "comercial"])
def test_outros_papeis_internos_trocam(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, papel: str
) -> None:
    criar_usuario(owner_engine, tenant, "interna@exemplo.test", papel)
    assert trocar(logar(cliente, "interna@exemplo.test")).status_code == 204


def test_corretor_do_portal_troca_pelo_mesmo_login(mundo: Mundo, auth_engine: Engine) -> None:
    email = "corretor.a@exemplo.test"
    with novo_cliente() as c:
        assert trocar(logar(c, email)).status_code == 204
        assert c.get("/auth/me").status_code == 200
    assert entra(email, NOVA) == 202


@pytest.mark.parametrize(
    "mudanca,status",
    [
        ("UPDATE usuarios SET credencial_versao = credencial_versao + 1 WHERE id = :u", 409),
        ("DELETE FROM sessoes WHERE usuario_id = :u", 401),
    ],
    ids=["credencial", "sessao"],
)
def test_mudanca_durante_a_troca_nao_grava(
    gestor_logado: TestClient,
    owner_engine: Engine,
    gestor: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
    mudanca: str,
    status: int,
) -> None:
    real = seguranca.gerar_hash_senha

    def gerar(senha: str) -> str:
        with owner_engine.begin() as conn:
            conn.execute(text(mudanca), {"u": gestor})
        return real(senha)

    monkeypatch.setattr(seguranca, "gerar_hash_senha", gerar)
    assert trocar(gestor_logado).status_code == status
    assert eventos(owner_engine, "senha_trocada") == []
    assert entra(GESTORA, SENHA) == 202


# --- senha errada no login ---


def test_login_errado_registra_so_conta_real_com_a_mesma_resposta(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, espiao: EspiaoHasher
) -> None:
    ativa = criar_usuario(owner_engine, tenant, "ativa@exemplo.test")
    inativa = criar_usuario(owner_engine, tenant, "inativa@exemplo.test", ativo=False)
    respostas = [
        cliente.post("/auth/login", json={"email": e, "senha": ERRADA})
        for e in (" Ativa@Exemplo.TEST ", "ninguem@exemplo.test", "inativa@exemplo.test")
    ]
    assert {(r.status_code, r.text) for r in respostas} == {(401, respostas[0].text)}
    assert len(espiao.hashes) == 3
    falhas = eventos(owner_engine, "login_falha")
    assert [(f["tenant_id"], f["usuario_id"], f["email_mascarado"]) for f in falhas] == [
        (tenant, ativa, "a***@e***.test"),
        (tenant, inativa, "i***@e***.test"),
    ]


def test_login_bloqueado_nao_aumenta_a_auditoria(
    cliente: TestClient, gestor: uuid.UUID, owner_engine: Engine
) -> None:
    status = [
        cliente.post("/auth/login", json={"email": GESTORA, "senha": ERRADA}).status_code
        for _ in range(9)
    ]
    assert status == [401] * 5 + [429] * 4
    assert len(eventos(owner_engine, "login_falha")) == 5


def test_login_certo_nao_registra_falha(gestor_logado: TestClient, owner_engine: Engine) -> None:
    assert eventos(owner_engine, "login_falha", "senha_falha") == []


# --- banco: isolamento, privilégios e migração ---


def test_registros_isolados_por_inquilino_e_visiveis_ao_gestor(
    owner_engine: Engine,
    app_engine: Engine,
    auth_engine: Engine,
    tenant: uuid.UUID,
    gestor: uuid.UUID,
) -> None:
    outro = criar_inquilino(owner_engine, "Outra")
    gestor_b = criar_usuario(owner_engine, outro, "gestor.b@exemplo.test", "gestor")
    with auth_engine.begin() as conn:
        for evento in ("login_falha", "senha_falha"):
            conn.execute(
                text("SELECT auth_senha_errada(:e, :ev, '10.0.0.0/24')"),
                {"e": GESTORA, "ev": evento},
            )
    token_a = criar_sessao(owner_engine, tenant, gestor)
    token_b = criar_sessao(owner_engine, outro, gestor_b)
    for evento in ("login_falha", "senha_falha"):
        filtro = {**LISTAR_PADRAO, "ev": evento}
        [linha] = consultar(app_engine, tenant, token_a, LISTAR, **filtro)
        assert linha["usuario_id"] == gestor
        assert consultar(app_engine, outro, token_b, LISTAR, **filtro) == []
    filtro = {**LISTAR_PADRAO, "ev": "senha_trocada"}
    assert consultar(app_engine, tenant, token_a, LISTAR, **filtro) == []
    [resumo] = consultar(app_engine, tenant, token_a, RESUMO, d=7)
    assert resumo["eventos_seguranca"] == 2
    [resumo] = consultar(app_engine, outro, token_b, RESUMO, d=7)
    assert resumo["eventos_seguranca"] == 0


def test_so_aceita_os_eventos_de_falha(auth_engine: Engine, gestor: uuid.UUID) -> None:
    with pytest.raises(DBAPIError) as erro, auth_engine.begin() as conn:
        conn.execute(text("SELECT auth_senha_errada(:e, 'login_ok', NULL)"), {"e": GESTORA})
    assert getattr(erro.value.orig, "sqlstate", None) == "CR422"


@pytest.mark.parametrize(
    "chamada",
    [
        "SELECT auth_senha_errada('x@exemplo.test', 'login_falha', NULL)",
        "SELECT auth_trocar_senha('\\x00', 0, 'x', NULL)",
    ],
)
def test_crm_app_nao_executa(app_engine: Engine, chamada: str) -> None:
    with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
        conn.execute(text(chamada))
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_migracao_desce_e_sobe(limpa_auth: None, owner_engine: Engine, volta_ao_head: None) -> None:
    def definicoes() -> dict[str, str]:
        with owner_engine.connect() as conn:
            return {
                nome: f"{corpo}|{acl}"
                for nome, corpo, acl in conn.execute(
                    text(
                        "SELECT p.oid::regprocedure::text, pg_get_functiondef(p.oid),"
                        " p.proacl::text FROM pg_proc p WHERE p.proname IN ('auth_trocar_senha',"
                        " 'auth_senha_errada', 'auditoria_auth_listar', 'painel_gestor_resumo')"
                    )
                )
            }

    def alembic(*args: str) -> None:
        subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
            capture_output=True,
        )

    antes = definicoes()
    assert len(antes) == 4
    alembic("downgrade", "0099")
    alembic("downgrade", "-1")
    embaixo = definicoes()
    assert len(embaixo) == 2
    assert not any("senha" in d for d in embaixo.values())
    alembic("upgrade", "0099")
    assert definicoes() == antes
