"""Spec 015 (#74): 2FA opcional por inquilino e leituras do painel/auditoria (banco)."""

import secrets
import subprocess
import sys
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from app import cli
from app.auth.seguranca import hash_token
from tests.conftest import criar_inquilino, criar_sessao, criar_usuario, exige_crm_auth
from tests.test_carteira_db import contexto, inserir_corretor

COMUM = "comum@exemplo.test"
COM_FATOR = "fator@exemplo.test"
SEGURANCA = (
    "mfa_falha",
    "mfa_bloqueio",
    "acesso_revogado",
    "papel_alterado",
    "mfa_reset_operacional",
    "mfa_politica_alterada",
    "login_falha",
    "senha_falha",
)


def sqlstate(erro: pytest.ExceptionInfo[DBAPIError]) -> str | None:
    return getattr(erro.value.orig, "sqlstate", None)


def politica(tenant: uuid.UUID, estado: str) -> None:
    assert cli.main(["mfa-exigido", estado, "--tenant", str(tenant)]) == 0


def cadastrar_fator(owner_engine: Engine, tenant: uuid.UUID, usuario: uuid.UUID) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO auth_totp (tenant_id, usuario_id, fator_id, chave_id, cifra, nonce,"
                " ultimo_passo) VALUES (:t, :u, gen_random_uuid(), 'k1', '\\x00', :n, 0)"
            ),
            {"t": tenant, "u": usuario, "n": b"\x00" * 12},
        )
        conn.execute(
            text("UPDATE usuarios SET mfa_carencia_ate = NULL WHERE id = :u"), {"u": usuario}
        )


def iniciar(auth_engine: Engine, owner_engine: Engine, usuario: uuid.UUID) -> tuple[str, bytes]:
    """Senha conferida (como /auth/login): devolve a etapa e o hash do desafio."""
    with owner_engine.connect() as conn:
        versao, email = conn.execute(
            text("SELECT credencial_versao, email FROM usuarios WHERE id = :u"), {"u": usuario}
        ).one()
    desafio = hash_token(secrets.token_urlsafe(32))
    with auth_engine.begin() as conn:
        etapa = conn.execute(
            text("SELECT etapa FROM auth_2fa_iniciar(:u, :v, :h, NULL, :c)"),
            {"u": usuario, "v": versao, "h": desafio, "c": email.encode()},
        ).scalar_one()
    return etapa, desafio


def dispensar(auth_engine: Engine, desafio: bytes) -> tuple[Any, str]:
    token = secrets.token_urlsafe(32)
    with auth_engine.begin() as conn:
        expira = conn.execute(
            text("SELECT auth_2fa_dispensar(:d, :s, NULL, '10.0.0.0/24', 'teste')"),
            {"d": desafio, "s": hash_token(token)},
        ).scalar_one()
    return expira, token


def usuario_da_sessao(app_engine: Engine, tenant: uuid.UUID, token: str) -> Any:
    with app_engine.begin() as conn:
        contexto(conn, tenant, token)
        return conn.execute(text("SELECT app_current_usuario()")).scalar_one()


def auditados(owner_engine: Engine, tenant: uuid.UUID, evento: str) -> int:
    with owner_engine.connect() as conn:
        total: int = conn.execute(
            text("SELECT count(*) FROM auditoria_auth WHERE tenant_id = :t AND evento = :e"),
            {"t": tenant, "e": evento},
        ).scalar_one()
    return total


# --- 2FA opcional ---


@pytest.fixture
def comum(owner_engine: Engine, tenant: uuid.UUID) -> uuid.UUID:
    return criar_usuario(owner_engine, tenant, COMUM, carencia=False)


def test_politica_off_sem_fator_gera_sessao_e_login_ok(
    owner_engine: Engine,
    auth_engine: Engine,
    app_engine: Engine,
    tenant: uuid.UUID,
    comum: uuid.UUID,
) -> None:
    exige_crm_auth()
    politica(tenant, "off")
    etapa, desafio = iniciar(auth_engine, owner_engine, comum)
    assert etapa == "cadastrar"
    expira, token = dispensar(auth_engine, desafio)
    assert expira is not None
    assert usuario_da_sessao(app_engine, tenant, token) == comum
    with app_engine.begin() as conn:
        assert (
            conn.execute(
                text("SELECT usuario_id FROM auth_sessao(:h)"), {"h": hash_token(token)}
            ).scalar_one()
            == comum
        )
    assert auditados(owner_engine, tenant, "login_ok") == 1
    assert auditados(owner_engine, tenant, "mfa_politica_alterada") == 1


def test_politica_on_padrao_nao_dispensa(
    owner_engine: Engine, auth_engine: Engine, tenant: uuid.UUID, comum: uuid.UUID
) -> None:
    exige_crm_auth()
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT mfa_exigido FROM inquilinos WHERE id = :t"), {"t": tenant}
            ).scalar_one()
            is True
        )
    _, desafio = iniciar(auth_engine, owner_engine, comum)
    assert dispensar(auth_engine, desafio)[0] is None
    assert auditados(owner_engine, tenant, "login_ok") == 0


def test_politica_off_com_fator_continua_exigindo(
    owner_engine: Engine,
    auth_engine: Engine,
    app_engine: Engine,
    tenant: uuid.UUID,
    comum: uuid.UUID,
) -> None:
    exige_crm_auth()
    politica(tenant, "off")
    cadastrar_fator(owner_engine, tenant, comum)
    etapa, desafio = iniciar(auth_engine, owner_engine, comum)
    assert etapa == "verificar"
    with pytest.raises(DBAPIError) as erro:
        dispensar(auth_engine, desafio)
    assert sqlstate(erro) == "CR409"
    # sessão sem segundo fator (forjada) não vale para quem tem fator
    token = criar_sessao(owner_engine, tenant, comum)
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE sessoes SET mfa_verificado_em = NULL WHERE token_hash = :h"),
            {"h": hash_token(token)},
        )
    assert usuario_da_sessao(app_engine, tenant, token) is None


def test_religar_da_carencia_de_7_dias_e_audita(
    owner_engine: Engine,
    auth_engine: Engine,
    app_engine: Engine,
    tenant: uuid.UUID,
    comum: uuid.UUID,
) -> None:
    exige_crm_auth()
    com_fator = criar_usuario(owner_engine, tenant, COM_FATOR, carencia=False)
    cadastrar_fator(owner_engine, tenant, com_fator)
    politica(tenant, "off")
    _, desafio = iniciar(auth_engine, owner_engine, comum)
    _, token = dispensar(auth_engine, desafio)
    politica(tenant, "on")
    with owner_engine.connect() as conn:
        desde = conn.execute(
            text("SELECT mfa_exigido_desde FROM inquilinos WHERE id = :t"), {"t": tenant}
        ).scalar_one()
        carencias: dict[Any, Any] = dict(
            conn.execute(
                text("SELECT id, mfa_carencia_ate FROM usuarios WHERE tenant_id = :t"),
                {"t": tenant},
            ).all()
        )
    assert carencias[comum] == desde + timedelta(days=7)
    assert carencias[com_fator] is None
    # a sessão antiga vale na carência; depois dela, não
    assert usuario_da_sessao(app_engine, tenant, token) == comum
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE usuarios SET mfa_carencia_ate = now() - interval '1 second' WHERE id = :u"
            ),
            {"u": comum},
        )
    assert usuario_da_sessao(app_engine, tenant, token) is None
    assert auditados(owner_engine, tenant, "mfa_politica_alterada") == 2


def test_cli_sem_tenant_exige_inquilino_unico(owner_engine: Engine, tenant: uuid.UUID) -> None:
    assert cli.main(["mfa-exigido", "on"]) == 0  # já ligado: nada muda nem audita
    assert auditados(owner_engine, tenant, "mfa_politica_alterada") == 0
    criar_inquilino(owner_engine, "Outra")
    assert cli.main(["mfa-exigido", "off"]) == 1
    assert cli.main(["mfa-exigido", "off", "--tenant", str(uuid.uuid4())]) == 1


# --- painel e auditoria ---

RESUMO = "SELECT * FROM painel_gestor_resumo(:d)"
POR_DIA = "SELECT * FROM painel_gestor_acessos_por_dia(:d)"
ULTIMO = "SELECT * FROM painel_gestor_ultimo_acesso()"
LISTAR = "SELECT * FROM auditoria_auth_listar(:de, :ate, :ev, :u, :lim, :off)"
LISTAR_PADRAO = {"de": None, "ate": None, "ev": None, "u": None, "lim": 50, "off": 0}


def consultar(
    app_engine: Engine, tenant: uuid.UUID, token: str | None, sql: str, **params: Any
) -> list[Any]:
    with app_engine.begin() as conn:
        contexto(conn, tenant, token)
        return list(conn.execute(text(sql), params).mappings())


def auditar(
    conn: Connection, tenant: uuid.UUID, usuario: uuid.UUID | None, evento: str, dias: float
) -> None:
    conn.execute(
        text(
            "INSERT INTO auditoria_auth (tenant_id, usuario_id, evento, email_mascarado, em)"
            " VALUES (:t, :u, :e, 'f***@exemplo.test', now() - make_interval(secs => :s))"
        ),
        {"t": tenant, "u": usuario, "e": evento, "s": dias * 86400},
    )


@pytest.fixture
def cenario(owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID) -> dict[str, Any]:
    comercial = criar_usuario(owner_engine, tenant, COMUM)
    outro = criar_inquilino(owner_engine, "Outra")
    gestor_b = criar_usuario(owner_engine, outro, "gestor.b@exemplo.test", "gestor")
    with owner_engine.begin() as conn:
        for usuario, evento, dias in (
            (gestor, "login_ok", 1),
            (gestor, "login_ok", 2),
            (comercial, "login_ok", 3),
            (comercial, "login_ok", 10),
            (comercial, "login_ok", 40),
            (comercial, "mfa_falha", 5),
            (comercial, "papel_alterado", 20),
            (None, "mfa_politica_alterada", 6),
            (comercial, "convite_criado", 8),
            (comercial, "logout", 1),
        ):
            auditar(conn, tenant, usuario, evento, dias)
        auditar(conn, outro, gestor_b, "login_ok", 1)
        auditar(conn, outro, gestor_b, "mfa_falha", 1)
        conn.execute(
            text(
                "INSERT INTO convites (token_hash, tenant_id, usuario_id, expira_em)"
                " VALUES ('\\x01', :t, :u, now() + interval '1 day'),"
                " ('\\x02', :t, :u, now() - interval '1 day')"
            ),
            {"t": tenant, "u": comercial},
        )
    return {
        "gestor": criar_sessao(owner_engine, tenant, gestor),
        "comercial": criar_sessao(owner_engine, tenant, comercial),
        "comercial_id": comercial,
        "outro": outro,
        "gestor_b": criar_sessao(owner_engine, outro, gestor_b),
    }


@pytest.mark.parametrize("dias", [7, 30])
def test_resumo_bate_com_auditoria_auth(
    owner_engine: Engine,
    app_engine: Engine,
    tenant: uuid.UUID,
    cenario: dict[str, Any],
    dias: int,
) -> None:
    [resumo] = consultar(app_engine, tenant, cenario["gestor"], RESUMO, d=dias)
    with owner_engine.connect() as conn:
        direto = conn.execute(
            text(
                "SELECT count(*) FILTER (WHERE evento = 'login_ok'),"
                " count(DISTINCT usuario_id) FILTER (WHERE evento = 'login_ok'),"
                " count(*) FILTER (WHERE evento = 'convite_criado'),"
                " count(*) FILTER (WHERE evento = ANY(:seg))"
                " FROM auditoria_auth WHERE tenant_id = :t"
                " AND em > now() - make_interval(days => :d)"
            ),
            {"t": tenant, "d": dias, "seg": list(SEGURANCA)},
        ).one()
    assert (
        resumo["acessos"],
        resumo["usuarios_ativos"],
        resumo["convites_criados"],
        resumo["eventos_seguranca"],
    ) == tuple(direto)
    assert resumo["convites_pendentes"] == 1
    esperado = {7: (3, 2, 0, 2), 30: (4, 2, 1, 3)}[dias]
    assert tuple(direto) == esperado


def test_acessos_por_dia_e_ultimo_acesso(
    app_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID, cenario: dict[str, Any]
) -> None:
    dias = consultar(app_engine, tenant, cenario["gestor"], POR_DIA, d=30)
    assert len(dias) == 30
    assert dias == sorted(dias, key=lambda r: r["dia"])
    assert 3 <= sum(r["acessos"] for r in dias) <= 4  # o de 10 dias atrás entra; o de 40, não
    ultimos = {r["usuario_id"]: r for r in consultar(app_engine, tenant, cenario["gestor"], ULTIMO)}
    assert set(ultimos) == {gestor, cenario["comercial_id"]}
    assert ultimos[gestor]["papel"] == "gestor"
    assert ultimos[gestor]["ultimo_acesso_em"] is not None


def test_sem_eventos_zera_sem_erro(
    app_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    token = criar_sessao(owner_engine, tenant, gestor)
    [resumo] = consultar(app_engine, tenant, token, RESUMO, d=7)
    assert set(resumo.values()) == {0}
    assert {r["acessos"] for r in consultar(app_engine, tenant, token, POR_DIA, d=7)} == {0}
    assert consultar(app_engine, tenant, token, LISTAR, **LISTAR_PADRAO) == []


def test_auditoria_isola_inquilinos(
    app_engine: Engine, tenant: uuid.UUID, cenario: dict[str, Any]
) -> None:
    a = consultar(app_engine, tenant, cenario["gestor"], LISTAR, **LISTAR_PADRAO)
    b = consultar(app_engine, cenario["outro"], cenario["gestor_b"], LISTAR, **LISTAR_PADRAO)
    assert len(a) == 9 and len(b) == 2  # o de 40 dias fica fora do padrão de 30
    assert [r["em"] for r in a] == sorted((r["em"] for r in a), reverse=True)
    [resumo_b] = consultar(app_engine, cenario["outro"], cenario["gestor_b"], RESUMO, d=30)
    assert resumo_b["acessos"] == 1 and resumo_b["convites_pendentes"] == 0
    # sessão de A com o tenant de B na GUC: não é gestor de B
    with pytest.raises(DBAPIError) as erro:
        consultar(app_engine, cenario["outro"], cenario["gestor"], LISTAR, **LISTAR_PADRAO)
    assert sqlstate(erro) == "CR403"


def test_auditoria_filtros_e_paginacao(
    app_engine: Engine, tenant: uuid.UUID, cenario: dict[str, Any]
) -> None:
    def listar(**filtro: Any) -> list[Any]:
        return consultar(
            app_engine, tenant, cenario["gestor"], LISTAR, **{**LISTAR_PADRAO, **filtro}
        )

    assert {r["evento"] for r in listar(ev="login_ok")} == {"login_ok"}
    assert len(listar(u=cenario["comercial_id"])) == 6
    assert len(listar(lim=4)) == 4 and len(listar(lim=4, off=8)) == 1
    assert len(listar(de=None, ate=None, lim=200)) == 9


@pytest.mark.parametrize(
    ("sql", "params"),
    [
        (RESUMO, {"d": 15}),
        (POR_DIA, {"d": 0}),
        (LISTAR, {**LISTAR_PADRAO, "de": "2025-01-01T00:00Z", "ate": "2026-02-05T00:00Z"}),
        (LISTAR, {**LISTAR_PADRAO, "de": "2026-02-05T00:00Z", "ate": "2026-01-01T00:00Z"}),
        (LISTAR, {**LISTAR_PADRAO, "ev": "inventado"}),
        (LISTAR, {**LISTAR_PADRAO, "lim": 0}),
        (LISTAR, {**LISTAR_PADRAO, "off": -1}),
    ],
)
def test_filtro_invalido_422(
    app_engine: Engine,
    tenant: uuid.UUID,
    cenario: dict[str, Any],
    sql: str,
    params: dict[str, Any],
) -> None:
    with pytest.raises(DBAPIError) as erro:
        consultar(app_engine, tenant, cenario["gestor"], sql, **params)
    assert sqlstate(erro) == "CR422"


@pytest.mark.parametrize("papel", ["comercial", "administrativo", "corretor", None])
@pytest.mark.parametrize(
    ("sql", "params"),
    [(RESUMO, {"d": 7}), (POR_DIA, {"d": 30}), (ULTIMO, {}), (LISTAR, LISTAR_PADRAO)],
)
def test_outro_papel_ou_sem_sessao_403(
    owner_engine: Engine,
    app_engine: Engine,
    tenant: uuid.UUID,
    gestor: uuid.UUID,
    papel: str | None,
    sql: str,
    params: dict[str, Any],
) -> None:
    token = None
    if papel == "corretor":
        resp = criar_usuario(owner_engine, tenant, "resp.corretor@exemplo.test", "comercial")
        with owner_engine.begin() as conn:
            corretor_id = inserir_corretor(
                conn, tenant, resp, "100000001", etapa="ativo", susep="SUSEP-TST"
            )
        usuario = criar_usuario(
            owner_engine, tenant, "corretor@exemplo.test", "corretor", corretor_id=corretor_id
        )
        token = criar_sessao(owner_engine, tenant, usuario)
    elif papel:
        usuario = criar_usuario(owner_engine, tenant, f"{papel}@exemplo.test", papel)
        token = criar_sessao(owner_engine, tenant, usuario)
    with pytest.raises(DBAPIError) as erro:
        consultar(app_engine, tenant, token, sql, **params)
    assert sqlstate(erro) == "CR403"


def test_painel_exclui_desativado_e_corretor_do_portal(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    comercial = criar_usuario(owner_engine, tenant, "ativo@exemplo.test", "comercial")
    pendente = criar_usuario(owner_engine, tenant, "pendente@exemplo.test", "comercial", senha=None)
    desativado = criar_usuario(
        owner_engine, tenant, "desativado@exemplo.test", "comercial", ativo=False
    )
    with owner_engine.begin() as conn:
        corretor_id = inserir_corretor(
            conn, tenant, comercial, "200000002", etapa="ativo", susep="SUSEP-COR"
        )
    corretor = criar_usuario(
        owner_engine, tenant, "corretor.portal@exemplo.test", "corretor", corretor_id=corretor_id
    )
    with owner_engine.begin() as conn:
        auditar(conn, tenant, gestor, "login_ok", 1)
        auditar(conn, tenant, desativado, "login_ok", 1)
        auditar(conn, tenant, corretor, "login_ok", 1)
        auditar(conn, tenant, comercial, "login_ok", 12)
    token = criar_sessao(owner_engine, tenant, gestor)
    ultimos = {r["usuario_id"]: r for r in consultar(app_engine, tenant, token, ULTIMO)}
    assert set(ultimos) == {gestor, comercial, pendente}
    for dias, esperado_ativos in ((7, 1), (30, 2)):
        [resumo] = consultar(app_engine, tenant, token, RESUMO, d=dias)
        assert resumo["usuarios_ativos"] == esperado_ativos
        assert resumo["usuarios_ativos"] <= len(ultimos)


def test_migracao_0126_desce_e_sobe(
    limpa_auth: None,
    owner_engine: Engine,
    app_engine: Engine,
    tenant: uuid.UUID,
    gestor: uuid.UUID,
    volta_ao_head: None,
) -> None:
    def estado_funcoes() -> dict[str, tuple[str, str, str]]:
        with owner_engine.connect() as conn:
            return {
                nome: (corpo, acl, dono)
                for nome, corpo, acl, dono in conn.execute(
                    text(
                        "SELECT p.oid::regprocedure::text, pg_get_functiondef(p.oid),"
                        " p.proacl::text, p.proowner::regrole::text"
                        " FROM pg_proc p WHERE p.proname IN"
                        " ('painel_gestor_resumo', 'painel_gestor_ultimo_acesso')"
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

    antes = estado_funcoes()
    assert len(antes) == 2
    assert all(dono == "crm_owner" for _, _, dono in antes.values())
    desativado = criar_usuario(
        owner_engine, tenant, "inativo.mig@exemplo.test", "comercial", ativo=False
    )
    with owner_engine.begin() as conn:
        auditar(conn, tenant, gestor, "login_ok", 1)
        auditar(conn, tenant, desativado, "login_ok", 1)
    token = criar_sessao(owner_engine, tenant, gestor)

    alembic("downgrade", "0125")
    embaixo_ultimos = {r["usuario_id"] for r in consultar(app_engine, tenant, token, ULTIMO)}
    assert desativado in embaixo_ultimos
    [embaixo_resumo] = consultar(app_engine, tenant, token, RESUMO, d=7)
    assert embaixo_resumo["usuarios_ativos"] == 2

    alembic("upgrade", "head")
    assert estado_funcoes() == antes
    depois_ultimos = {r["usuario_id"] for r in consultar(app_engine, tenant, token, ULTIMO)}
    assert depois_ultimos == {gestor}
    [depois_resumo] = consultar(app_engine, tenant, token, RESUMO, d=7)
    assert depois_resumo["usuarios_ativos"] == 1


def test_gestor_desativado_403(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    token = criar_sessao(owner_engine, tenant, gestor)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE usuarios SET ativo = false WHERE id = :u"), {"u": gestor})
    with pytest.raises(DBAPIError) as erro:
        consultar(app_engine, tenant, token, RESUMO, d=7)
    assert sqlstate(erro) == "CR403"


def test_crm_app_sem_select_em_auditoria_auth(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, cenario: dict[str, Any]
) -> None:
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT has_table_privilege('crm_app', 'auditoria_auth', 'SELECT')")
            ).scalar_one()
            is False
        )
    with pytest.raises(DBAPIError) as erro:
        consultar(app_engine, tenant, cenario["gestor"], "SELECT * FROM auditoria_auth")
    assert sqlstate(erro) == "42501"


@pytest.mark.parametrize(
    ("funcao", "papeis"),
    [
        ("painel_gestor_resumo(integer)", {"crm_app"}),
        ("painel_gestor_acessos_por_dia(integer)", {"crm_app"}),
        ("painel_gestor_ultimo_acesso()", {"crm_app"}),
        (
            "auditoria_auth_listar(timestamptz, timestamptz, text, uuid, integer, integer)",
            {"crm_app"},
        ),
        ("auth_2fa_dispensar(bytea, bytea, bytea, text, text)", {"crm_auth"}),
        ("auth_mfa_politica(boolean, uuid)", set()),
        ("auth_mfa_dispensado(uuid, uuid)", set()),
        ("painel_exige_gestor()", set()),
    ],
)
def test_grants_das_funcoes(owner_engine: Engine, funcao: str, papeis: set[str]) -> None:
    with owner_engine.connect() as conn:
        existentes = set(conn.execute(text("SELECT rolname FROM pg_roles")).scalars())
        for papel in {"crm_app", "crm_auth", "public"} & (existentes | {"public"}):
            pode = conn.execute(
                text("SELECT has_function_privilege(:p, :f, 'EXECUTE')"),
                {"p": papel, "f": f"public.{funcao}"},
            ).scalar_one()
            assert pode is (papel in papeis), (papel, funcao)
