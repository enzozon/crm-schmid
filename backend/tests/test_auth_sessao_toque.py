"""P4: auth_sessao grava ultimo_uso no máximo 1x por minuto, sem afrouxar nenhuma recusa."""

import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.auth.deps import nome_cookie
from app.auth.seguranca import hash_token
from tests.conftest import criar_sessao, criar_usuario, novo_cliente


def _sql(owner_engine: Engine, sql: str, token: str) -> None:
    with owner_engine.begin() as conn:
        assert conn.execute(text(sql), {"h": hash_token(token)}).rowcount == 1


def _usada_ha(owner_engine: Engine, token: str, idade: str) -> datetime:
    with owner_engine.begin() as conn:
        uso: datetime = conn.execute(
            text(
                "UPDATE sessoes SET ultimo_uso = now() - CAST(:i AS interval)"
                " WHERE token_hash = :h RETURNING ultimo_uso"
            ),
            {"i": idade, "h": hash_token(token)},
        ).scalar_one()
    return uso


def _ultimo_uso(owner_engine: Engine, token: str) -> datetime:
    with owner_engine.connect() as conn:
        uso: datetime = conn.execute(
            text("SELECT ultimo_uso FROM sessoes WHERE token_hash = :h"), {"h": hash_token(token)}
        ).scalar_one()
    return uso


def _valida(app_engine: Engine, token: str) -> bool:
    with app_engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '500ms'"))
        return (
            conn.execute(text("SELECT * FROM auth_sessao(:h)"), {"h": hash_token(token)}).first()
            is not None
        )


@pytest.fixture
def sessao(owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID) -> str:
    return criar_sessao(owner_engine, tenant, gestor)


def test_dentro_de_60s_so_le(app_engine: Engine, owner_engine: Engine, sessao: str) -> None:
    antes = _usada_ha(owner_engine, sessao, "50 seconds")
    assert _valida(app_engine, sessao)
    assert _ultimo_uso(owner_engine, sessao) == antes


def test_leitura_nao_espera_a_linha_travada(
    app_engine: Engine, owner_engine: Engine, sessao: str
) -> None:
    _usada_ha(owner_engine, sessao, "10 seconds")
    with owner_engine.begin() as conn:
        conn.execute(
            text("SELECT 1 FROM sessoes WHERE token_hash = :h FOR UPDATE"),
            {"h": hash_token(sessao)},
        )
        assert _valida(app_engine, sessao)


@pytest.mark.parametrize("idade", ["61 seconds", "11 hours 59 minutes"])
def test_depois_de_60s_grava(
    app_engine: Engine, owner_engine: Engine, sessao: str, idade: str
) -> None:
    antes = _usada_ha(owner_engine, sessao, idade)
    assert _valida(app_engine, sessao)
    assert _ultimo_uso(owner_engine, sessao) > antes


def test_expira_por_inatividade_e_nao_renova(
    app_engine: Engine, owner_engine: Engine, sessao: str
) -> None:
    antes = _usada_ha(owner_engine, sessao, "12 hours 1 second")
    assert not _valida(app_engine, sessao)
    assert _ultimo_uso(owner_engine, sessao) == antes


# Cada condição de auth_sessao, na janela que só lê e na que grava.
RECUSAS = {
    "revogada": "DELETE FROM sessoes WHERE token_hash = :h",
    "expirada": "UPDATE sessoes SET expira_em_absoluto = now() WHERE token_hash = :h",
    "sem_2fa": "WITH i AS (UPDATE inquilinos SET mfa_exigido = true),"
    " u AS (UPDATE usuarios SET mfa_carencia_ate = NULL)"
    " UPDATE sessoes SET mfa_verificado_em = NULL WHERE token_hash = :h",
    "desativado": "UPDATE usuarios SET ativo = false"
    " WHERE id = (SELECT usuario_id FROM sessoes WHERE token_hash = :h)",
    "sem_senha": "UPDATE usuarios SET senha_hash = NULL"
    " WHERE id = (SELECT usuario_id FROM sessoes WHERE token_hash = :h)",
}


@pytest.mark.parametrize("idade", ["5 seconds", "5 minutes"])
@pytest.mark.parametrize("motivo", RECUSAS)
def test_recusa_na_hora(
    app_engine: Engine, owner_engine: Engine, sessao: str, idade: str, motivo: str
) -> None:
    assert _valida(app_engine, sessao)
    _usada_ha(owner_engine, sessao, idade)
    _sql(owner_engine, RECUSAS[motivo], sessao)
    assert not _valida(app_engine, sessao)


def _logado(token: str) -> TestClient:
    cliente = novo_cliente()
    cliente.cookies.set(nome_cookie(), token)
    return cliente


@pytest.mark.parametrize("acao", ["logout", "desativar", "redefinir"])
def test_revogacao_pela_api_vale_na_requisicao_seguinte(
    owner_engine: Engine,
    auth_engine: Engine,
    tenant: uuid.UUID,
    sessao: str,
    acao: str,
) -> None:
    alvo = criar_usuario(owner_engine, tenant, "alvo@exemplo.test")
    token = criar_sessao(owner_engine, tenant, alvo)
    with _logado(token) as cliente, _logado(sessao) as gestor:
        assert cliente.get("/auth/me").status_code == 200
        if acao == "logout":
            r = cliente.post("/auth/logout")
            cliente.cookies.set(nome_cookie(), token)
        elif acao == "desativar":
            r = gestor.patch(f"/usuarios/{alvo}", json={"ativo": False})
        else:
            r = gestor.post(f"/usuarios/{alvo}/redefinir-acesso")
        assert r.is_success, r.text
        assert cliente.get("/auth/me").status_code == 401


def test_troca_de_papel_vale_na_requisicao_seguinte(owner_engine: Engine, sessao: str) -> None:
    with _logado(sessao) as cliente:
        assert cliente.get("/usuarios").status_code == 200
        antes = _usada_ha(owner_engine, sessao, "5 seconds")
        # direto no banco: a API poderia revogar a sessão e esconder um papel em cache
        _sql(
            owner_engine,
            "UPDATE usuarios SET papel = 'comercial'"
            " WHERE id = (SELECT usuario_id FROM sessoes WHERE token_hash = :h)",
            sessao,
        )
        assert cliente.get("/usuarios").status_code == 403
        assert cliente.get("/auth/me").json()["papel"] == "comercial"
        assert _ultimo_uso(owner_engine, sessao) == antes
