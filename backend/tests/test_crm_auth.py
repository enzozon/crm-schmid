"""Spec 009: papel crm_auth. crm_app não cria sessão, convite nem muda usuário; crm_auth só executa
as funções do inventário; PUBLIC não executa nada em public; subida confere os dois papéis."""

import ast
import os
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import main as app_main
from app.auth import seguranca
from app.db import (
    Papel,
    confere_papel_app,
    confere_papel_auth,
    conferir_papeis,
    exige_papel,
    make_app_engine,
    make_auth_engine,
    sessao_db_auth,
)
from app.main import app
from app.settings import Settings
from tests.conftest import SENHA, cadastrar_2fa, criar_sessao, criar_usuario, novo_cliente

BACKEND = Path(__file__).resolve().parents[1]

FUNCOES_CRM_AUTH = {
    "auth_limpar()",
    "auth_2fa_iniciar(uuid,integer,bytea,bytea,bytea)",
    "auth_2fa_aceitar_convite(bytea,text,bytea,text,bytea)",
    "auth_2fa_abrir(bytea,bytea,bytea)",
    "auth_2fa_falha(bytea,bytea,bytea,text)",
    "auth_2fa_pendente(bytea,uuid,text,bytea,bytea)",
    "auth_2fa_confirmar(bytea,bigint,bytea[],bytea,bytea,text,text)",
    "auth_2fa_verificar(bytea,bigint,bytea,bytea,bytea,text,text)",
    "auth_2fa_adiar(bytea,bytea,bytea,text,text)",
    "auth_2fa_dispensar(bytea,bytea,bytea,text,text)",  # spec 015
    "auth_2fa_cancelar(bytea)",
    "auth_2fa_troca_iniciar(bytea,bigint,bytea,bytea,bytea,text)",
    "auth_2fa_resetar(uuid,bigint,bytea,text)",
    "auth_registrar_tentativa(bytea,text)",
    "auth_reautenticacao_ok(bytea)",  # #62
    "auth_trocar_senha(bytea,integer,text,text)",  # spec 056
    "auth_senha_errada(text,text,text)",  # spec 056
    "auth_limite_convite(bytea,boolean)",
    "auth_credencial(text)",
    "auth_convite_preview(bytea)",
    "auth_convidar(text,text,papel_usuario,bytea,text)",
    "auth_reemitir_convite(uuid,bytea,text)",
    "auth_redefinir_acesso(uuid,bytea,text)",
    "auth_alterar_usuario(uuid,text,papel_usuario,boolean,text)",
    "auth_convidar_corretor(text,text,uuid,bytea,text,text)",  # spec 010
}

# Funções de public, sem as do sistema e sem as de extensões (pg_depend deptype 'e'): as do
# pgvector não são revogadas, pois são SECURITY INVOKER e não dão acesso a dados (spec 009,
# Permissões). O inventário e os testes de ACL cobrem só as demais.
FUNCOES_PUBLIC_SQL = (
    "SELECT p.oid, p.oid::regprocedure::text AS nome FROM pg_proc p"
    " JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public'"
    " AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass"
    " AND d.objid = p.oid AND d.deptype = 'e')"
)


def com_sessao(conn: Any, tenant: uuid.UUID, token: str) -> None:
    conn.execute(
        text("SELECT set_config('app.tenant', :t, true), set_config('app.sessao', :s, true)"),
        {"t": str(tenant), "s": seguranca.hash_token(token).hex()},
    )


def sqlstate(erro: BaseException) -> str | None:
    return getattr(getattr(erro, "orig", None), "sqlstate", None)


def contar(owner_engine: Engine, sql: str) -> int:
    with owner_engine.connect() as conn:
        n: int = conn.execute(text(sql)).scalar_one()
    return n


# --- privilégios no banco (precisam de crm_auth e da 0006) ---


def test_crm_auth_executa_so_o_inventario(owner_engine: Engine, auth_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        funcoes = set(
            conn.execute(
                text(
                    f"SELECT nome FROM ({FUNCOES_PUBLIC_SQL}) f"
                    " WHERE has_function_privilege('crm_auth', f.oid, 'EXECUTE')"
                )
            ).scalars()
        )
        relacoes = conn.execute(
            text(
                "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')"
                " AND (has_table_privilege('crm_auth', c.oid,"
                "  'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')"
                "  OR has_any_column_privilege('crm_auth', c.oid, 'SELECT, INSERT, UPDATE'))"
            )
        ).all()
    assert funcoes == FUNCOES_CRM_AUTH
    assert relacoes == []


# Sequências de public: (sequência, privilégio) que o papel tem. crm_app herda da 0001 o default
# USAGE, SELECT (nextval só pelas tabelas com INSERT); UPDATE (setval) ninguém tem.
SEQUENCIAS_SQL = (
    "SELECT c.relname, p.priv FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
    " CROSS JOIN unnest(ARRAY['USAGE', 'SELECT', 'UPDATE']) AS p(priv)"
    " WHERE n.nspname = 'public' AND c.relkind = 'S'"
    " AND has_sequence_privilege(CAST(:papel AS text), c.oid, p.priv)"
)
SEQUENCIAS_CRM_APP = {
    (seq, priv)
    for seq in ("rls_probe_id_seq",)  # auditoria_auth_id_seq: revogada na 0009 (spec 012)
    for priv in ("USAGE", "SELECT")
}


def sequencias(conn: Any, papel: str) -> set[tuple[str, str]]:
    return {(a, b) for a, b in conn.execute(text(SEQUENCIAS_SQL), {"papel": papel})}


def confere_sequencias_e_grant_indevido(
    owner_engine: Engine, papel: str, esperado: set[tuple[str, str]]
) -> None:
    with owner_engine.connect() as conn:
        assert sequencias(conn, papel) == esperado
        conn.rollback()
        tx = conn.begin()
        conn.execute(text(f"GRANT UPDATE ON SEQUENCE auditoria_auth_id_seq TO {papel}"))
        indevido = sequencias(conn, papel)
        tx.rollback()
        assert sequencias(conn, papel) == esperado
    # o grant temporário (desfeito) é detectado pela mesma consulta
    assert indevido == esperado | {("auditoria_auth_id_seq", "UPDATE")}


def test_crm_app_sequencias_so_o_esperado(owner_engine: Engine) -> None:
    confere_sequencias_e_grant_indevido(owner_engine, "crm_app", SEQUENCIAS_CRM_APP)


def test_crm_auth_sem_privilegio_em_sequencia(owner_engine: Engine, auth_engine: Engine) -> None:
    confere_sequencias_e_grant_indevido(owner_engine, "crm_auth", set())


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM usuarios",
        "SELECT * FROM sessoes",
        "SELECT * FROM corretores",
        "INSERT INTO login_tentativas (chave_email, ip) VALUES ('\\x01', '1')",
        "SELECT * FROM auth_sessao('\\x01')",
        "SELECT auth_encerrar_sessao('\\x01')",
        "SELECT auth_exige_gestor()",
        "SELECT app_current_tenant()",
    ],
)
def test_crm_auth_sem_tabela_nem_funcao_fora_do_inventario(
    auth_engine: Engine, limpa_auth: None, sql: str
) -> None:
    with auth_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        conn.execute(text(sql))
    assert sqlstate(erro.value) == "42501"


def test_public_sem_execute_em_funcao_de_public(owner_engine: Engine, auth_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        tx = conn.begin()
        conn.execute(
            text("CREATE FUNCTION public.zz_nova() RETURNS int LANGUAGE sql AS 'SELECT 1'")
        )
        publicas = conn.execute(
            text(
                f"SELECT nome FROM ({FUNCOES_PUBLIC_SQL}) f"
                " WHERE has_function_privilege('public', f.oid, 'EXECUTE')"
            )
        ).all()
        tx.rollback()
        temp = conn.execute(
            text("SELECT has_database_privilege('public', current_database(), 'TEMP')")
        ).scalar_one()
    assert publicas == []
    assert temp is False


def test_crm_app_de_gestor_nao_cria_sessao_nem_convite(
    app_engine: Engine,
    auth_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    gestor: uuid.UUID,
) -> None:
    token = criar_sessao(owner_engine, tenant, gestor)
    for sql in (
        "SELECT * FROM auth_credencial('gestora@exemplo.test')",
        "SELECT * FROM auth_2fa_iniciar(:g, 0, '\\x01', null, '\\x01')",
        "SELECT * FROM auth_convidar('n@exemplo.test', 'N', 'gestor', '\\x01', null)",
        "SELECT * FROM auth_2fa_aceitar_convite('\\x01', 'h', '\\x02', null, null)",
        "SELECT auth_alterar_usuario(:g, null, 'gestor', true, null)",
    ):
        with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
            com_sessao(conn, tenant, token)
            conn.execute(text(sql), {"g": gestor})
        assert sqlstate(erro.value) == "42501", sql
    assert contar(owner_engine, "SELECT count(*) FROM usuarios") == 1
    assert contar(owner_engine, "SELECT count(*) FROM sessoes") == 1
    assert contar(owner_engine, "SELECT count(*) FROM convites") == 0


def test_auth_sessao_recusa_usuario_inativo_ou_sem_credencial(
    app_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, auth_engine: Engine
) -> None:
    for coluna in ("ativo = false", "senha_hash = NULL"):
        usuario = criar_usuario(owner_engine, tenant, f"u{uuid.uuid4().hex[:6]}@exemplo.test")
        token = criar_sessao(owner_engine, tenant, usuario)
        with owner_engine.begin() as conn:
            conn.execute(text(f"UPDATE usuarios SET {coluna} WHERE id = :u"), {"u": usuario})
        with app_engine.begin() as conn:
            linha = conn.execute(
                text("SELECT * FROM auth_sessao(:h)"), {"h": seguranca.hash_token(token)}
            ).first()
        assert linha is None, coluna


def test_encerrar_sessao_so_a_da_propria_requisicao(
    app_engine: Engine,
    auth_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    gestor: uuid.UUID,
) -> None:
    minha = criar_sessao(owner_engine, tenant, gestor)
    alheia = criar_sessao(owner_engine, tenant, gestor)
    with app_engine.begin() as conn:
        conn.execute(text("SELECT auth_encerrar_sessao(:h)"), {"h": seguranca.hash_token(alheia)})
        com_sessao(conn, tenant, minha)
        conn.execute(text("SELECT auth_encerrar_sessao(:h)"), {"h": seguranca.hash_token(alheia)})
    assert contar(owner_engine, "SELECT count(*) FROM sessoes") == 2
    with app_engine.begin() as conn:
        com_sessao(conn, tenant, minha)
        conn.execute(text("SELECT auth_encerrar_sessao(:h)"), {"h": seguranca.hash_token(minha)})
    assert contar(owner_engine, "SELECT count(*) FROM sessoes") == 1


# --- fluxo HTTP ---


def _em_transacao_de_auth(owner_engine: Engine) -> int:
    return contar(
        owner_engine,
        "SELECT count(*) FROM pg_stat_activity WHERE usename = 'crm_auth'"
        " AND state LIKE 'idle in transaction%' AND datname = current_database()",
    )


def test_argon2_do_login_sem_conexao_presa(
    cliente: TestClient,
    owner_engine: Engine,
    gestor: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = seguranca.verificar_senha
    presas: list[int] = []

    def verificar(senha_hash: str | None, senha: str) -> bool:
        presas.append(_em_transacao_de_auth(owner_engine))
        return real(senha_hash, senha)

    monkeypatch.setattr(seguranca, "verificar_senha", verificar)
    r = cliente.post("/auth/login", json={"email": "gestora@exemplo.test", "senha": SENHA})
    assert r.status_code == 202
    assert presas == [0]
    assert cliente.post("/auth/2fa/adiar").status_code == 204
    assert cliente.get("/auth/me").status_code == 200  # commit antes do cookie


def _convite(gestor_logado: TestClient) -> str:
    r = gestor_logado.post(
        "/usuarios/convites",
        json={"email": "novo@exemplo.test", "nome": "Novo", "papel": "comercial"},
    )
    assert r.status_code == 201, r.text
    link: str = r.json()["link"]
    return link.split("#t=", 1)[1]


def test_aceite_argon2_sem_conexao_presa(
    gestor_logado: TestClient, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = _convite(gestor_logado)
    real = seguranca.gerar_hash_senha
    presas: list[int] = []

    def gerar(senha: str) -> str:
        presas.append(_em_transacao_de_auth(owner_engine))
        return real(senha)

    monkeypatch.setattr(seguranca, "gerar_hash_senha", gerar)
    with novo_cliente() as outro:
        r = outro.post("/auth/convites/aceitar", json={"token": token, "senha": SENHA})
        assert r.status_code == 202
        cadastrar_2fa(outro)
        assert outro.get("/auth/me").status_code == 200
    assert presas == [0]


def test_convite_invalido_sem_argon2_e_429_apos_10_falhas(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def proibido(_senha: str) -> str:
        raise AssertionError("Argon2 com token inválido")

    monkeypatch.setattr(seguranca, "gerar_hash_senha", proibido)
    for i in range(10):
        rota = "aceitar" if i % 2 else "preview"
        r = cliente.post(f"/auth/convites/{rota}", json={"token": f"x{i}", "senha": SENHA})
        assert r.status_code == 404, (i, r.text)
    r = cliente.post("/auth/convites/preview", json={"token": "y"})
    assert r.status_code == 429
    assert 1 <= int(r.headers["Retry-After"]) <= 900


# --- subida, engine e inventário (sem banco ou só com crm_app) ---


def _papel(**mudar: Any) -> Papel:
    base = Papel("crm_auth", False, False, False, False, False, False, False, False, False)
    return base._replace(**mudar)


@pytest.mark.parametrize(
    "mudar",
    [
        {"rolname": "crm_app"},
        {"rolname": "crm_owner"},
        {"inherit": True},
        {"superuser": True},
        {"bypassrls": True},
        {"dono_public": True},
        {"membro_app": True},
        {"membro_owner": True},
        {"createdb": True},
        {"createrole": True},
    ],
)
def test_papel_de_auth_recusado(mudar: dict[str, Any]) -> None:
    with pytest.raises(RuntimeError, match="crm_auth"):
        confere_papel_auth(_papel(**mudar))


def test_papel_de_auth_aceito() -> None:
    confere_papel_auth(_papel())


@pytest.mark.parametrize(
    "mudar", [{"rolname": "crm_auth"}, {"membro_auth": True}, {"membro_owner": True}]
)
def test_guard_inverso_do_app(mudar: dict[str, Any]) -> None:
    with pytest.raises(RuntimeError, match="crm_app"):
        confere_papel_app(_papel(rolname="crm_app")._replace(**mudar))


def test_subida_recusa_papeis_errados(migration_url: str) -> None:
    app_url = os.environ.get("DATABASE_URL")
    if not app_url:
        pytest.skip("DATABASE_URL não definida")
    auth_url = os.environ.get("AUTH_DATABASE_URL", "")
    casos = [
        (app_url, None),
        (app_url, ""),
        (app_url, app_url),  # auth como crm_app
        (app_url, migration_url),  # auth como crm_owner
    ]
    if auth_url:
        casos.append((auth_url, app_url))  # DATABASE_URL como crm_auth
    for db, auth in casos:
        with pytest.raises(RuntimeError) as erro:
            conferir_papeis(db, auth)
        for url in (app_url, migration_url, auth_url):
            assert not url or url not in str(erro.value)


def test_lifespan_nao_sobe_sem_auth_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(database_url="postgresql://x@localhost/x", auth_database_url=None),
    )
    with pytest.raises(RuntimeError, match="AUTH_DATABASE_URL"), TestClient(app):
        pass


def test_engine_de_auth_esconde_parametros_e_sem_overflow() -> None:
    engine = make_auth_engine("postgresql://ninguem@localhost/nada")
    pool: Any = engine.pool
    assert engine.hide_parameters is True
    assert pool.size() == 3 and pool._max_overflow == 0 and pool._timeout == 5


def test_pool_de_auth_esgotado_da_503(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = make_app_engine(
        os.environ.get("DATABASE_URL") or pytest.skip("DATABASE_URL não definida"),
        pool_size=1,
        max_overflow=0,
        pool_timeout=0.1,
    )

    def sessao() -> Iterator[Session]:
        with Session(engine) as s:
            yield s

    app.dependency_overrides[sessao_db_auth] = sessao
    try:
        with engine.connect():  # segura a única conexão
            r = novo_cliente().post("/auth/login", json={"email": "a@exemplo.test", "senha": SENHA})
    finally:
        app.dependency_overrides.pop(sessao_db_auth, None)
        engine.dispose()
    assert r.status_code == 503
    assert r.headers["Retry-After"] == "5"


def _usa_auth(dependant: Any) -> bool:
    return any(d.call is sessao_db_auth or _usa_auth(d) for d in dependant.dependencies)


def test_so_rotas_do_inventario_usam_crm_auth() -> None:
    # FastAPI 0.165 embrulha os routers incluídos; os APIRouter de app.main têm as rotas.
    routers = [r for r in vars(app_main).values() if isinstance(r, APIRouter)]
    todas = [*app.routes, *(rota for r in routers for rota in r.routes)]
    rotas = {
        (metodo, rota.path)
        for rota in todas
        if isinstance(rota, APIRoute) and _usa_auth(rota.dependant)
        for metodo in rota.methods or ()
    }
    assert rotas == {
        ("POST", "/auth/login"),
        ("POST", "/auth/senha"),
        ("POST", "/auth/2fa/cadastro/iniciar"),
        ("POST", "/auth/2fa/cadastro/confirmar"),
        ("POST", "/auth/2fa/verificar"),
        ("POST", "/auth/2fa/adiar"),
        ("POST", "/auth/2fa/cancelar"),
        ("POST", "/auth/2fa/troca/iniciar"),
        ("POST", "/usuarios/{usuario_id}/2fa/resetar"),
        ("POST", "/auth/convites/preview"),
        ("POST", "/auth/convites/aceitar"),
        ("POST", "/usuarios/convites"),
        ("POST", "/usuarios/convites-corretor"),
        ("POST", "/usuarios/{usuario_id}/convite"),
        ("POST", "/usuarios/{usuario_id}/redefinir-acesso"),
        ("PATCH", "/usuarios/{usuario_id}"),
    }


def test_sql_de_auth_e_usuarios_sem_interpolacao() -> None:
    arquivos = [*(BACKEND / "app/auth").glob("*.py"), *(BACKEND / "app/usuarios").glob("*.py")]
    achados = []
    for arquivo in arquivos:
        for no in ast.walk(ast.parse(arquivo.read_text())):
            if (
                isinstance(no, ast.Call)
                and isinstance(no.func, ast.Name)
                and no.func.id == "text"
                and not (isinstance(no.args[0], ast.Constant) and isinstance(no.args[0].value, str))
            ):
                achados.append(f"{arquivo.name}:{no.lineno}")
    assert achados == []


# --- migrações ---


def test_exige_papel_inexistente_falha_claro(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn, pytest.raises(RuntimeError, match="não existe"):
        exige_papel(conn, "papel_ficticio_inexistente")


ACL_SQL = """
SELECT f.nome, a.privilege_type,
       CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE a.grantee::regrole::text END
  FROM (SELECT p.oid::regprocedure::text AS nome, p.proacl, p.proowner FROM pg_proc p
          JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public') f,
       aclexplode(coalesce(f.proacl, acldefault('f', f.proowner))) a
UNION ALL
SELECT 'default:' || d.defaclobjtype::text || ':' || d.defaclnamespace::text,
       a.privilege_type,
       CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE a.grantee::regrole::text END
  FROM pg_default_acl d, aclexplode(d.defaclacl) a
"""


def _acl(owner_engine: Engine) -> set[tuple[str, str, str]]:
    with owner_engine.connect() as conn:
        return {(r[0], r[1], r[2]) for r in conn.execute(text(ACL_SQL))}


@pytest.fixture
def sem_conexoes(app_engine: Engine, auth_engine: Engine, limpa_auth: None) -> Iterator[None]:
    app_engine.dispose()
    auth_engine.dispose()
    yield
    app_engine.dispose()
    auth_engine.dispose()


@pytest.mark.usefixtures("sem_conexoes")
def test_0005_0006_descem_e_voltam_a_acl_da_0004(owner_engine: Engine) -> None:
    def alembic(*alvo: str) -> None:
        subprocess.run(["alembic", *alvo], cwd=BACKEND, check=True, capture_output=True)

    alembic("downgrade", "0003")
    alembic("upgrade", "0004")
    original = _acl(owner_engine)
    alembic("upgrade", "head")
    cabeca = _acl(owner_engine)
    alembic("downgrade", "0004")
    descida = _acl(owner_engine)
    alembic("upgrade", "head")
    assert descida == original
    assert _acl(owner_engine) == cabeca
    assert cabeca != original


@pytest.mark.parametrize("variavel", ["DATABASE_URL", "AUTH_DATABASE_URL"])
def test_dsn_invalida_nao_vaza_na_mensagem_nem_na_causa(variavel: str) -> None:
    ruim = "postgresql://usuario_ficticio:senha_ficticia@host-ficticio:porta_x/banco_ficticio"
    app_url = "postgresql://app_ficticio:outra_ficticia@host-ficticio:porta_y/outro_ficticio"
    if variavel == "AUTH_DATABASE_URL":
        app_url = os.environ.get("DATABASE_URL", "")
        if not app_url:
            pytest.skip("DATABASE_URL não definida")
    with pytest.raises(RuntimeError) as erro:
        conferir_papeis(ruim, app_url) if variavel == "DATABASE_URL" else conferir_papeis(
            app_url, ruim
        )
    assert str(erro.value) == f"{variavel}: falha ao conectar"
    assert erro.value.__cause__ is None and erro.value.__context__ is None
    for pedaco in (ruim, "usuario_ficticio", "senha_ficticia", "host-ficticio", "porta_x"):
        assert pedaco not in repr(erro.value)
