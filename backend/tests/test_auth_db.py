"""Spec 005 no banco: privilégios, funções SECURITY DEFINER e concorrência. Desde a spec 009 as
funções que criam sessão/convite ou mudam usuário rodam como crm_auth."""

import os
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from app.auth.seguranca import gerar_hash_senha, hash_token
from app.db import make_auth_engine, sqlalchemy_url
from tests.conftest import SENHA, criar_sessao, criar_usuario


@pytest.fixture
def engine_concorrente(auth_engine: Engine, limpa_auth: None) -> Iterator[Engine]:
    """Spec 009: as funções de convite/gestão rodam como crm_auth nos dois lados da corrida."""
    engine = make_auth_engine(os.environ["AUTH_DATABASE_URL"], pool_size=3, max_overflow=0)
    yield engine
    engine.dispose()


def com_gestor(conn: Connection, tenant: uuid.UUID, token: str) -> None:
    """Como usuario_atual: identidade só por app.sessao (0003); app.usuario não conta."""
    conn.execute(
        text("SELECT set_config('app.tenant', :t, true), set_config('app.sessao', :s, true)"),
        {"t": str(tenant), "s": hash_token(token).hex()},
    )


def corrida(
    engine: Engine,
    primeiro: Callable[[Connection], Any],
    segundo: Callable[[Connection], Any],
) -> tuple[Any, Any]:
    """1º roda e segura os locks; 2º roda em outra conexão e espera; 1º confirma; 2º termina."""
    resultado: dict[str, Any] = {}

    def rodar_segundo() -> None:
        try:
            with engine.begin() as conn2:
                resultado["valor"] = segundo(conn2)
        except DBAPIError as erro:
            resultado["erro"] = erro

    with engine.connect() as conn1, engine.connect() as observador:
        tx = conn1.begin()
        r1 = primeiro(conn1)
        thread = threading.Thread(target=rodar_segundo)
        thread.start()
        prazo = time.monotonic() + 5
        while time.monotonic() < prazo:  # espera o 2º ficar bloqueado num lock
            esperando = observador.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
                    " AND datname = current_database()"
                )
            ).scalar_one()
            observador.rollback()
            if esperando:
                break
            time.sleep(0.02)
        else:
            pytest.fail("a segunda transação não esperou o lock")
        tx.commit()
        thread.join(10)
    return r1, resultado.get("erro", resultado.get("valor"))


# --- privilégios ---


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT senha_hash FROM usuarios",
        "SELECT * FROM usuarios",
        "SELECT * FROM sessoes",
        "SELECT * FROM convites",
        "SELECT * FROM login_tentativas",
        "SELECT * FROM auditoria_auth",
        "INSERT INTO usuarios (tenant_id, email, nome, papel) VALUES "
        "(gen_random_uuid(), 'x@exemplo.test', 'X', 'gestor')",
        "UPDATE usuarios SET senha_hash = 'x'",
        "UPDATE usuarios SET papel = 'gestor'",
        "UPDATE usuarios SET nome = 'X', ativo = false, atualizado_em = now()",
        "SELECT auth_criar_primeiro_gestor('x@exemplo.test', 'X', 'hash')",
        "DELETE FROM usuarios",
        "INSERT INTO inquilinos (nome) VALUES ('X')",
        "DELETE FROM sessoes",
        "SELECT auth_exige_gestor()",
        "SELECT auth_novo_convite(gen_random_uuid(), gen_random_uuid(), '\\x00')",
        "SELECT auth_auditar(gen_random_uuid(), gen_random_uuid(), 'x', null)",
    ],
)
def test_crm_app_sem_permissao(app_engine: Engine, limpa_auth: None, sql: str) -> None:
    with app_engine.begin() as conn, pytest.raises(DBAPIError, match="permission denied"):
        conn.execute(text(sql))


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT auth_limpar()",
        "SELECT * FROM auth_registrar_tentativa('\\x01', '1')",
        "SELECT * FROM auth_limite_convite('\\x01', true)",
        "SELECT * FROM auth_credencial('x@exemplo.test')",
        "SELECT * FROM auth_2fa_iniciar(gen_random_uuid(), 0, '\\x01', null, '\\x01')",
        "SELECT auth_convite_preview('\\x01')",
        "SELECT * FROM auth_2fa_aceitar_convite('\\x01', 'h', '\\x02', null, null)",
        "SELECT auth_convidar('n@exemplo.test', 'N', 'comercial', '\\x01', null)",
        "SELECT auth_reemitir_convite(gen_random_uuid(), '\\x01', null)",
        "SELECT auth_redefinir_acesso(gen_random_uuid(), '\\x01', null)",
        "SELECT auth_alterar_usuario(gen_random_uuid(), 'X', null, null, null)",
    ],
)
def test_crm_app_sem_funcoes_movidas(
    app_engine: Engine, auth_engine: Engine, limpa_auth: None, sql: str
) -> None:
    """Spec 009: criar sessão/convite e mudar usuário só como crm_auth."""
    with app_engine.begin() as conn, pytest.raises(DBAPIError, match="permission denied"):
        conn.execute(text(sql))


def test_crm_app_le_colunas_permitidas(app_engine: Engine, limpa_auth: None) -> None:
    with app_engine.begin() as conn:
        conn.execute(
            text("SELECT id, tenant_id, email, nome, papel, ativo, pendente FROM usuarios")
        )
        conn.execute(text("SELECT id, nome FROM inquilinos"))


def test_funcoes_endurecidas(owner_engine: Engine, auth_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        funcoes = conn.execute(
            text(
                "SELECT p.proname, p.prosecdef, p.proconfig, p.proacl::text[],"
                " pg_get_userbyid(p.proowner) AS dono,"
                " has_function_privilege('public', p.oid, 'EXECUTE') AS publico,"
                " has_function_privilege('crm_app', p.oid, 'EXECUTE') AS app,"
                " has_function_privilege('crm_auth', p.oid, 'EXECUTE') AS auth"
                " FROM pg_proc p WHERE p.proname LIKE 'auth\\_%'"
            )
        ).all()
    internas = {
        "auth_mascarar_email",
        "auth_auditar",
        "auth_exige_gestor",
        "auth_exige_gestor_restante",
        "auth_novo_convite",
        "auth_criar_primeiro_gestor",  # bootstrap só do operador (crm_owner)
        "auth_corretor_com_acesso",  # spec 010
        "auth_exige_vinculo_valido",
        "auth_auditar_ator",
        "auth_2fa_apagar",
        "auth_2fa_bloqueio",
        "auth_2fa_titular",
        "auth_2fa_emitir",
        "auth_2fa_desafio",
        "auth_2fa_consumir_prova",
        "auth_2fa_reset_operacional",
        "auth_2fa_expurgar",
        "auth_mfa_politica",  # spec 015: operador
        "auth_mfa_dispensado",
    }
    app = {"auth_sessao", "auth_encerrar_sessao", "auth_mfa_estado"}
    assert internas | app <= {f.proname for f in funcoes}
    for f in funcoes:
        assert f.dono == "crm_owner"
        assert "search_path=pg_catalog, public, pg_temp" in f.proconfig
        assert f.publico is False, f.proname  # papel sem grant não executa
        assert f.app is (f.proname in app), f.proname
        assert f.auth is (f.proname not in internas | app), f.proname
        assert f.prosecdef or f.proname == "auth_mascarar_email"


def test_rls_isola_usuarios_por_inquilino(
    app_engine: Engine, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    from tests.conftest import criar_inquilino

    outro = criar_inquilino(owner_engine, "B")
    criar_usuario(owner_engine, tenant, "a@exemplo.test")
    criar_usuario(owner_engine, outro, "b@exemplo.test")
    token = criar_sessao(owner_engine, outro, criar_usuario(owner_engine, outro, "c@exemplo.test"))
    with app_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM usuarios")).scalar_one() == 0
        # spec 010 (regra 7): só o tenant, sem sessão válida, não lê mais nada
        conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant)})
        assert conn.execute(text("SELECT count(*) FROM usuarios")).scalar_one() == 0
        conn.execute(
            text("SELECT set_config('app.tenant', :t, true), set_config('app.sessao', :s, true)"),
            {"t": str(outro), "s": hash_token(token).hex()},
        )
        emails = conn.execute(text("SELECT email FROM usuarios ORDER BY email")).scalars().all()
        assert emails == ["b@exemplo.test", "c@exemplo.test"]


# --- limite de tentativas ---


def tentar(conn: Connection, chave: bytes, ip: str) -> tuple[bool, int]:
    linha = conn.execute(
        text("SELECT bloqueado, retry_after FROM auth_registrar_tentativa(:c, :ip)"),
        {"c": chave, "ip": ip},
    ).one()
    return linha.bloqueado, linha.retry_after


def test_limites_por_email_e_por_ip(auth_engine: Engine, limpa_auth: None) -> None:
    with auth_engine.begin() as conn:
        for i in range(20):  # 4 IPs x 5 = 20 por e-mail
            assert tentar(conn, b"email-1", f"10.0.{i // 5}.1") == (False, 0)
        bloqueado, retry = tentar(conn, b"email-1", "10.9.9.9")
        assert bloqueado and 1 <= retry <= 900
        for i in range(30):
            assert not tentar(conn, f"outro-{i}".encode(), "192.0.2.1")[0]
        assert tentar(conn, b"novo", "192.0.2.1")[0]
        assert not tentar(conn, b"novo", "192.0.2.2")[0]


def test_limpar_remove_expirados(auth_engine: Engine, owner_engine: Engine) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text("TRUNCATE login_tentativas"))
        conn.execute(
            text(
                "INSERT INTO login_tentativas (chave_email, ip, em) VALUES "
                "('\\x01', '1', now() - interval '2 days'), ('\\x02', '1', now())"
            )
        )
    with auth_engine.begin() as conn:
        conn.execute(text("SELECT auth_limpar()"))
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM login_tentativas")).scalar_one() == 1
    with owner_engine.begin() as conn:
        conn.execute(text("TRUNCATE login_tentativas"))


def test_expurgo_retem_auditoria_por_5_anos(
    auth_engine: Engine, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO auditoria_auth (tenant_id, evento, em) VALUES"
                " (:t, 'fica', now() - interval '5 years' + interval '1 day'),"
                " (:t, 'sai', now() - interval '5 years' - interval '1 day')"
            ),
            {"t": tenant},
        )
    with auth_engine.begin() as conn:  # spec 012: auth_limpar não expurga mais auditoria
        conn.execute(text("SELECT auth_limpar()"))
    with owner_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM auditoria_auth")).scalar_one() == 2
        conn.execute(text("SELECT auditoria_expurgar()"))  # só o operador (crm_owner)
        eventos = conn.execute(text("SELECT evento FROM auditoria_auth")).scalars().all()
    assert eventos == ["fica"]


# --- concorrência ---


def test_dois_aceites_simultaneos_so_um_cria_desafio(
    engine_concorrente: Engine, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    usuario = criar_usuario(owner_engine, tenant, "par@exemplo.test", senha=None)
    with owner_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO convites (token_hash, tenant_id, usuario_id) VALUES (:h, :t, :u)"),
            {"h": hash_token("tok"), "t": tenant, "u": usuario},
        )
    senha_hash = gerar_hash_senha(SENHA)

    def aceitar(conn: Connection) -> Any:
        return conn.execute(
            text("SELECT etapa FROM auth_2fa_aceitar_convite(:t, :s, :h, null, null)"),
            {"t": hash_token("tok"), "s": senha_hash, "h": hash_token(str(uuid.uuid4()))},
        ).first()

    primeiro, segundo = corrida(engine_concorrente, aceitar, aceitar)
    assert primeiro is not None and primeiro.etapa == "cadastrar"
    assert segundo is None
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM sessoes")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM auth_desafios_2fa")).scalar_one() == 1


def test_aceite_concorrente_com_reemissao(
    engine_concorrente: Engine, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    usuario = criar_usuario(owner_engine, tenant, "corre@exemplo.test", senha=None)
    with owner_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO convites (token_hash, tenant_id, usuario_id) VALUES (:h, :t, :u)"),
            {"h": hash_token("velho"), "t": tenant, "u": usuario},
        )

    token = criar_sessao(owner_engine, tenant, gestor)

    def reemitir(conn: Connection) -> Any:
        com_gestor(conn, tenant, token)
        return conn.execute(
            text("SELECT auth_reemitir_convite(:u, :h, null)"),
            {"u": usuario, "h": hash_token("novo")},
        ).scalar_one()

    def aceitar(conn: Connection) -> Any:
        return conn.execute(
            text("SELECT etapa FROM auth_2fa_aceitar_convite(:t, 'h', :h, null, null)"),
            {"t": hash_token("velho"), "h": hash_token("sessao")},
        ).first()

    _, aceite = corrida(engine_concorrente, reemitir, aceitar)
    assert aceite is None


def test_dois_ultimos_gestores_se_desativam_ao_mesmo_tempo(
    engine_concorrente: Engine, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    outro = criar_usuario(owner_engine, tenant, "gestor2@exemplo.test", "gestor")
    tokens = {u: criar_sessao(owner_engine, tenant, u) for u in (gestor, outro)}

    def desativar_a_si(usuario: uuid.UUID) -> Callable[[Connection], Any]:
        def rodar(conn: Connection) -> Any:
            com_gestor(conn, tenant, tokens[usuario])
            return conn.execute(
                text("SELECT auth_alterar_usuario(:u, null, null, false, null)"), {"u": usuario}
            ).scalar()

        return rodar

    _, segundo = corrida(engine_concorrente, desativar_a_si(gestor), desativar_a_si(outro))
    assert isinstance(segundo, DBAPIError)
    assert getattr(segundo.orig, "sqlstate", None) == "CR409"
    with owner_engine.connect() as conn:
        ativos = conn.execute(
            text("SELECT count(*) FROM usuarios WHERE papel = 'gestor' AND ativo")
        ).scalar_one()
    assert ativos == 1


def test_criar_gestor_em_paralelo_so_um(
    migration_url: str, owner_engine: Engine, limpa_auth: None
) -> None:
    def criar(email: str) -> Callable[[Connection], Any]:
        def rodar(conn: Connection) -> Any:
            return conn.execute(
                text("SELECT auth_criar_primeiro_gestor(:e, 'G', 'hash')"), {"e": email}
            ).scalar_one()

        return rodar

    dono = create_engine(sqlalchemy_url(migration_url), pool_size=3, max_overflow=0)
    try:
        _, segundo = corrida(dono, criar("g1@exemplo.test"), criar("g2@exemplo.test"))
    finally:
        dono.dispose()
    assert getattr(getattr(segundo, "orig", None), "sqlstate", None) == "CR409"
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM inquilinos")).scalar_one() == 1


def test_funcoes_de_gestor_recusam_quem_nao_e_gestor(
    auth_engine: Engine, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    comercial = criar_usuario(owner_engine, tenant, "com@exemplo.test")
    with auth_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        com_gestor(conn, tenant, criar_sessao(owner_engine, tenant, comercial))
        conn.execute(
            text("SELECT auth_convidar('n@exemplo.test', 'N', 'comercial', '\\x01', null)")
        )
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"
    with auth_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        conn.execute(text("SELECT auth_redefinir_acesso(:u, '\\x01', null)"), {"u": comercial})
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_gestor_forjado_em_app_usuario_e_recusado(
    auth_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    comercial = criar_usuario(owner_engine, tenant, "com@exemplo.test")
    with auth_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        com_gestor(conn, tenant, criar_sessao(owner_engine, tenant, comercial))
        conn.execute(
            text(
                "SELECT set_config('app.usuario', :g, true),"
                " set_config('app.papel', 'gestor', true)"
            ),
            {"g": str(gestor)},
        )
        conn.execute(
            text("SELECT auth_convidar('n@exemplo.test', 'N', 'comercial', '\\x01', null)")
        )
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"
    assert contar_usuarios(owner_engine) == 2


def contar_usuarios(owner_engine: Engine) -> int:
    with owner_engine.connect() as conn:
        n: int = conn.execute(text("SELECT count(*) FROM usuarios")).scalar_one()
    return n


def test_convidar_corretor_no_banco_da_cr422(
    auth_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    with auth_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        com_gestor(conn, tenant, criar_sessao(owner_engine, tenant, gestor))
        conn.execute(text("SELECT auth_convidar('n@exemplo.test', 'N', 'corretor', '\\x01', null)"))
    assert getattr(erro.value.orig, "sqlstate", None) == "CR422"


def test_limite_convite_apaga_falhas_vencidas(owner_engine: Engine, limpa_auth: None) -> None:
    with owner_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO login_tentativas (chave_email, ip, em) "
                "VALUES ('\\x02', 'convite', now() - interval '1 hour')"
            )
        )
        c.execute(text("SELECT * FROM auth_limite_convite('\\x03', true)"))
        restantes = (
            c.execute(text("SELECT chave_email FROM login_tentativas WHERE ip = 'convite'"))
            .scalars()
            .all()
        )
    assert restantes == [b"\x03"]


def test_gestao_recusa_usuario_de_sistema(
    auth_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    """Spec 011: "A distribuir" e "Importação planilha" nunca viram login."""
    with owner_engine.begin() as conn:
        distribuir, importacao = (
            conn.execute(
                text(
                    "INSERT INTO usuarios (tenant_id, email, nome, papel, senha_hash, ativo,"
                    " sistema) VALUES (:t, :e, :n, CAST(:p AS papel_usuario), :h, :a, true)"
                    " RETURNING id"
                ),
                {"t": tenant, "e": e, "n": n, "p": p, "h": h, "a": a},
            ).scalar_one()
            for e, n, p, h, a in (
                ("a-distribuir+x@sistema.invalid", "A distribuir", "comercial", "!sem-login", True),
                ("importacao+x@sistema.invalid", "Importação", "administrativo", None, False),
            )
        )
    token = criar_sessao(owner_engine, tenant, gestor)
    for sql, usuario in (
        ("SELECT auth_redefinir_acesso(:u, '\x01', null)", distribuir),
        ("SELECT auth_reemitir_convite(:u, '\x02', null)", distribuir),
        ("SELECT auth_alterar_usuario(:u, null, null, false, null)", distribuir),
        ("SELECT auth_alterar_usuario(:u, null, null, true, null)", importacao),
        ("SELECT auth_alterar_usuario(:u, null, 'gestor', null, null)", importacao),
    ):
        with auth_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
            com_gestor(conn, tenant, token)
            conn.execute(text(sql), {"u": usuario})
        assert getattr(erro.value.orig, "sqlstate", None) == "CR409", sql
