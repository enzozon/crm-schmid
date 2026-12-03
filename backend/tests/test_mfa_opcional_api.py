"""Spec 015 (#74), regra 2: 2FA dispensado pela política do inquilino (API)."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app import cli
from app.auth.deps import nome_cookie, nome_cookie_desafio
from tests.conftest import SENHA, cadastrar_2fa, criar_usuario, novo_cliente
from tests.test_auth_api import GESTORA, convidar

FULANA = "fulana@exemplo.test"


def politica(tenant: uuid.UUID, estado: str) -> None:
    assert cli.main(["mfa-exigido", estado, "--tenant", str(tenant)]) == 0


def login(cliente: TestClient, email: str = FULANA, **extra: object) -> dict[str, object]:
    r = cliente.post("/auth/login", json={"email": email, "senha": SENHA, **extra})
    assert r.status_code == 202, r.text
    return dict(r.json())


def eventos(owner_engine: Engine, evento: str) -> int:
    with owner_engine.connect() as conn:
        n: int = conn.execute(
            text("SELECT count(*) FROM auditoria_auth WHERE evento = :e"), {"e": evento}
        ).scalar_one()
    return n


def test_politica_off_sem_fator_entra_direto(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    criar_usuario(owner_engine, tenant, FULANA, carencia=False)
    politica(tenant, "off")
    assert login(cliente)["etapa"] == "concluido"
    assert cliente.cookies.get(nome_cookie())
    assert not cliente.cookies.get(nome_cookie_desafio())
    me = cliente.get("/auth/me")
    assert me.status_code == 200, me.text
    assert me.json()["mfa_dispensado"] is True
    assert me.json()["mfa_pendente"] is False
    assert me.json()["mfa_ativo"] is False
    assert eventos(owner_engine, "login_ok") == 1


def test_politica_off_cadastro_voluntario(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    criar_usuario(owner_engine, tenant, FULANA, carencia=False)
    politica(tenant, "off")
    assert login(cliente, configurar_2fa=True)["etapa"] == "cadastrar"
    cadastrar_2fa(cliente)
    me = cliente.get("/auth/me").json()
    assert me["mfa_ativo"] is True and me["mfa_dispensado"] is False


def test_politica_off_com_fator_continua_pedindo(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    criar_usuario(owner_engine, tenant, FULANA, carencia=False)
    assert login(cliente)["etapa"] == "cadastrar"  # política ligada (padrão)
    cadastrar_2fa(cliente)
    politica(tenant, "off")
    with novo_cliente() as outro:
        assert login(outro)["etapa"] == "verificar"
        assert outro.get("/auth/me").status_code == 401


def test_politica_on_sem_carencia_exige_cadastro(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    criar_usuario(owner_engine, tenant, FULANA, carencia=False)
    etapa = login(cliente)
    assert etapa["etapa"] == "cadastrar" and etapa["carencia_ate"] is None
    assert cliente.get("/auth/me").status_code == 401
    assert eventos(owner_engine, "login_ok") == 0


def test_religar_da_carencia_de_7_dias(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    criar_usuario(owner_engine, tenant, FULANA, carencia=False)
    politica(tenant, "off")
    assert login(cliente)["etapa"] == "concluido"
    antes = datetime.now(UTC)
    politica(tenant, "on")
    me = cliente.get("/auth/me")  # a sessão dispensada vale na carência
    assert me.status_code == 200, me.text
    assert me.json()["mfa_pendente"] is True and me.json()["mfa_dispensado"] is False
    carencia = datetime.fromisoformat(me.json()["mfa_carencia_ate"])
    assert antes + timedelta(days=7) <= carencia <= datetime.now(UTC) + timedelta(days=7)
    with novo_cliente() as outro:
        etapa = login(outro)
        assert etapa["etapa"] == "cadastrar" and etapa["carencia_ate"] is not None
    assert eventos(owner_engine, "mfa_politica_alterada") == 2


def test_convite_aceito_com_politica_off_entra_direto(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    assert login(cliente, GESTORA)["etapa"] == "cadastrar"
    cadastrar_2fa(cliente)
    politica(tenant, "off")
    _, token = convidar(cliente, FULANA)
    with novo_cliente() as convidada:
        r = convidada.post("/auth/convites/aceitar", json={"token": token, "senha": SENHA})
        assert r.status_code == 202 and r.json()["etapa"] == "concluido", r.text
        assert convidada.get("/auth/me").json()["mfa_dispensado"] is True
