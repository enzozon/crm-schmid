import functools
import os
import secrets
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError

from app.auth.seguranca import gerar_hash_senha, hash_token
from app.db import make_app_engine, make_auth_engine, sqlalchemy_url
from app.main import app
from app.settings import get_settings


def db_url(var: str) -> str:
    url = os.environ.get(var)
    if not url:
        pytest.skip(f"{var} não definida (testes de banco)")
    return url


@pytest.fixture(scope="session")
def migration_url() -> str:
    return db_url("MIGRATION_DATABASE_URL")


@pytest.fixture(scope="session")
def owner_engine(migration_url: str) -> Iterator[Engine]:
    engine = create_engine(sqlalchemy_url(migration_url))
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_engine() -> Iterator[Engine]:
    # pool de 1 conexão: toda transação reusa a mesma conexão física
    engine = make_app_engine(db_url("DATABASE_URL"), pool_size=1, max_overflow=0)
    yield engine
    engine.dispose()


@functools.cache
def _crm_auth_conecta() -> bool:
    engine = make_auth_engine(db_url("AUTH_DATABASE_URL"))
    try:
        with engine.connect():
            return True
    except OperationalError:
        if os.environ.get("CI"):
            raise
        return False
    finally:
        engine.dispose()


def exige_crm_auth() -> None:
    """Spec 009: fora do CI, sem o papel crm_auth no cluster local -> skip (login, migração)."""
    if not _crm_auth_conecta():
        pytest.skip("papel crm_auth indisponível (spec 009)")


@pytest.fixture(scope="session")
def auth_engine() -> Iterator[Engine]:
    exige_crm_auth()
    engine = make_auth_engine(db_url("AUTH_DATABASE_URL"))
    yield engine
    engine.dispose()


# --- autenticação (spec 005): só dados fictícios (@exemplo.test) ---

SENHA = "senha-ficticia-123"
TABELAS_AUTH = (
    "auditoria_revisao, procedencia_campos, solicitacoes_inativacao, fila_revisao,"
    " contatos_corretor, "
    "aliases_seguradora, vinculos_seguradora, "  # seguradoras: catálogo global semeado
    "auditoria_portal, portal_cotas, aceites_termo, "
    "auditoria_producao, vinculos_producao, ramos_internos, premio_aceito_corretor, "
    "premio_aceito_parcelas, producao_corretor, producao_grupo, importacoes_producao, "
    "auditoria_dados_bancarios, interacoes_corretor, corretor_dados_bancarios, corretores, "
    "login_tentativas, auditoria_auth, convites, sessoes, usuarios, inquilinos"
)


@pytest.fixture
def limpa_auth(owner_engine: Engine) -> Iterator[None]:
    def limpar() -> None:
        with owner_engine.begin() as conn:
            conn.execute(text(f"TRUNCATE {TABELAS_AUTH}"))
            # O portal usa uma seguradora fictícia fora do catálogo semeado.
            conn.execute(text("DELETE FROM seguradoras WHERE codigo = 'outra'"))

    limpar()
    yield
    limpar()


def criar_inquilino(owner_engine: Engine, nome: str) -> uuid.UUID:
    with owner_engine.begin() as conn:
        tenant: uuid.UUID = conn.execute(
            text("INSERT INTO inquilinos (nome) VALUES (:n) RETURNING id"), {"n": nome}
        ).scalar_one()
    return tenant


def criar_usuario(
    owner_engine: Engine,
    tenant: uuid.UUID,
    email: str,
    papel: str = "comercial",
    senha: str | None = SENHA,
    ativo: bool = True,
    corretor_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """Grava como crm_owner (política TO crm_owner), como as funções SECURITY DEFINER."""
    with owner_engine.begin() as conn:
        usuario: uuid.UUID = conn.execute(
            text(
                "INSERT INTO usuarios"
                " (tenant_id, email, nome, papel, senha_hash, ativo, corretor_id)"
                " VALUES (:t, :e, :n, CAST(:p AS papel_usuario), :h, :a, :c) RETURNING id"
            ),
            {
                "t": tenant,
                "e": email,
                "n": email.split("@")[0].title(),
                "p": papel,
                "h": gerar_hash_senha(senha) if senha else None,
                "a": ativo,
                "c": corretor_id,
            },
        ).scalar_one()
    return usuario


def criar_sessao(owner_engine: Engine, tenant: uuid.UUID, usuario: uuid.UUID) -> str:
    token = secrets.token_urlsafe(32)
    with owner_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO sessoes (token_hash, tenant_id, usuario_id) VALUES (:h, :t, :u)"),
            {"h": hash_token(token), "t": tenant, "u": usuario},
        )
    return token


@pytest.fixture
def tenant(owner_engine: Engine, limpa_auth: None) -> uuid.UUID:
    return criar_inquilino(owner_engine, "Schmid")


@pytest.fixture
def gestor(owner_engine: Engine, tenant: uuid.UUID) -> uuid.UUID:
    return criar_usuario(owner_engine, tenant, "gestora@exemplo.test", "gestor")


def novo_cliente() -> TestClient:
    exige_crm_auth()  # login e lifespan usam crm_auth
    origem = get_settings().frontend_origin
    if not origem:
        pytest.skip("FRONTEND_ORIGIN não definida")
    return TestClient(app, headers={"Origin": origem, "X-Requested-With": "crm"})


@pytest.fixture
def cliente(limpa_auth: None, auth_engine: Engine) -> Iterator[TestClient]:
    with novo_cliente() as c:
        yield c


def logar(cliente: TestClient, email: str, senha: str = SENHA) -> TestClient:
    resposta = cliente.post("/auth/login", json={"email": email, "senha": senha})
    assert resposta.status_code == 204, resposta.text
    return cliente


@pytest.fixture
def gestor_logado(cliente: TestClient, gestor: uuid.UUID) -> TestClient:
    return logar(cliente, "gestora@exemplo.test")
