"""Spec 057: o crm_robo entra no banco, não alcança tabela e só executa a lista fechada."""

from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.test_crm_auth import FUNCOES_PUBLIC_SQL

# O CASE garante que cada função só veja o tipo de objeto que ela aceita.
ALCANCAVEIS = text(
    "SELECT c.relname FROM pg_class c"
    " WHERE c.relnamespace = 'public'::regnamespace AND CASE"
    " WHEN c.relkind = 'S' THEN has_sequence_privilege('crm_robo', c.oid, 'USAGE,SELECT,UPDATE')"
    " WHEN c.relkind IN ('r', 'p', 'v', 'm', 'f') THEN"
    " has_table_privilege('crm_robo', c.oid,"
    " 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')"
    " OR has_any_column_privilege('crm_robo', c.oid, 'SELECT,INSERT,UPDATE,REFERENCES')"
    " ELSE false END"
)

# Tudo o que o crm_robo executa em public (fora as funções da extensão vector). Função nova sem
# REVOKE de PUBLIC, ou GRANT novo, entra aqui só com revisão.
FUNCOES_CRM_ROBO = {
    "robo_svc_reivindicar(text,text,uuid,integer)",
    "robo_svc_renovar(uuid,uuid)",
    "robo_svc_snapshot(uuid,uuid)",
    "robo_svc_documentos(uuid,uuid)",
    "robo_svc_concluir_preparo(uuid,uuid,text,text,jsonb,bytea,bytea,integer,text[],jsonb,jsonb)",
    "robo_svc_config(text)",
    "robo_svc_canario_estado(uuid,text)",
    "robo_svc_canario_gravar(uuid,text,boolean,boolean,text[],text)",
    "robo_svc_pedido_canario_pegar()",
    "robo_svc_pedido_canario_concluir(uuid,boolean)",
    "robo_svc_bater(text,text,timestamp with time zone,text,text)",
    "robo_svc_ultima_batida(text)",
    "robo_svc_diagnostico_reservar(uuid,uuid,text,boolean)",
    "robo_svc_diagnostico_gravar(uuid,uuid,jsonb)",
    "robo_svc_diagnostico_catalogo(uuid,uuid,jsonb)",
    "robo_svc_intencao(uuid,uuid,bytea)",
    "robo_svc_concluir_envio(uuid,uuid,text)",
    "robo_svc_indeterminado(uuid,uuid,text)",
    "robo_svc_abortar(uuid,uuid,text,text,jsonb)",
    "robo_svc_devolver(uuid,uuid)",
    "robo_svc_previa_aprovada(uuid,uuid)",
    "robo_svc_motivo_finalizar(uuid,uuid)",
    "robo_svc_ia_reservar(uuid,uuid,text,numeric)",
    "robo_svc_ia_acertar(uuid,uuid,uuid,numeric)",
    # histórico das rodadas: insere uma e poda as antigas, só do mesmo robô e inquilino
    "robo_svc_registrar_rodada(uuid,uuid,uuid,uuid,text,timestamp with time zone,text,text,text,"
    "jsonb,text[])",
}


def _alcancaveis(conn: Connection) -> set[str]:
    return set(conn.execute(ALCANCAVEIS).scalars())


def test_conecta_como_crm_robo(robo_engine: Engine) -> None:
    with robo_engine.connect() as conn:
        assert conn.execute(text("SELECT session_user, current_user")).one() == (
            "crm_robo",
            "crm_robo",
        )


def test_atributos_do_papel(robo_engine: Engine) -> None:
    with robo_engine.connect() as conn:
        papel = conn.execute(
            text(
                "SELECT rolcanlogin, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole,"
                " rolinherit, rolreplication FROM pg_roles WHERE rolname = 'crm_robo'"
            )
        ).one()
    assert papel._asdict() == {
        "rolcanlogin": True,
        "rolsuper": False,
        "rolbypassrls": False,
        "rolcreatedb": False,
        "rolcreaterole": False,
        "rolinherit": False,
        "rolreplication": False,
    }


def test_nao_e_membro_de_outro_papel(robo_engine: Engine) -> None:
    with robo_engine.connect() as conn:
        papeis = conn.execute(
            text(
                "SELECT rolname FROM pg_roles"
                " WHERE rolname <> 'crm_robo' AND pg_has_role('crm_robo', oid, 'MEMBER')"
            )
        ).scalars()
        assert list(papeis) == []


def test_nenhum_privilegio_em_tabela_coluna_visao_ou_sequencia(robo_engine: Engine) -> None:
    with robo_engine.connect() as conn:
        assert _alcancaveis(conn) == set()


@pytest.mark.parametrize(
    ("concessao", "objeto"),
    [
        ("SELECT ON producao_vigente", "producao_vigente"),
        ("UPDATE (id) ON usuarios", "usuarios"),
        ("USAGE ON SEQUENCE robo_teste_seq", "robo_teste_seq"),
    ],
)
def test_conferencia_acusa_concessao(
    robo_engine: Engine, owner_engine: Engine, concessao: str, objeto: str
) -> None:
    """Sem isto, uma consulta que nunca acha nada passaria por prova."""
    with owner_engine.connect() as conn:  # sem commit: a concessão some no rollback
        conn.execute(text("CREATE SEQUENCE robo_teste_seq"))
        conn.execute(text(f"GRANT {concessao} TO crm_robo"))
        assert _alcancaveis(conn) == {objeto}


def test_select_em_usuarios_e_negado(robo_engine: Engine) -> None:
    with pytest.raises(DBAPIError) as erro, robo_engine.connect() as conn:
        conn.execute(text("SELECT id FROM usuarios"))
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def _funcoes(conn: Connection) -> set[str]:
    return set(
        conn.execute(
            text(
                f"SELECT nome FROM ({FUNCOES_PUBLIC_SQL}) f"
                " WHERE has_function_privilege('crm_robo', f.oid, 'EXECUTE')"
            )
        ).scalars()
    )


def test_lista_fechada_do_robo(robo_engine: Engine, owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        assert _funcoes(conn) == FUNCOES_CRM_ROBO
        # a mesma consulta acusa uma concessão indevida (desfeita no rollback)
        conn.execute(text("GRANT EXECUTE ON FUNCTION robo_em_pausa(uuid, text) TO crm_robo"))
        assert _funcoes(conn) == FUNCOES_CRM_ROBO | {"robo_em_pausa(uuid,text)"}


@pytest.mark.parametrize(
    "chamada",
    [
        "robo_snapshot(gen_random_uuid(), gen_random_uuid())",
        "robo_dados_sha256(gen_random_uuid(), gen_random_uuid())",
        "robo_em_pausa(gen_random_uuid(), 'excelsior')",
        "robo_canario_ok(gen_random_uuid(), 'excelsior')",
        "robo_marcar_indeterminado(gen_random_uuid(), 'tela')",
        "robo_motivo_finalizar(gen_random_uuid(), gen_random_uuid(), sha256('x'))",
        "robo_registrar_intencao_clique(gen_random_uuid(), gen_random_uuid(), sha256('x'))",
        "robo_concluir_finalizacao(gen_random_uuid(), gen_random_uuid(), 'x')",
        "robo_registrar_canario(gen_random_uuid(), 'excelsior', 'ok', true, true, NULL, NULL)",
        "robo_bater('excelsior', 'ok', NULL)",
        "robo_diagnostico_conferido('{}')",
        "robo_registrar_rodada(gen_random_uuid(), NULL, 'backup', now(), 'ok', 'x', NULL,"
        " '{}', '{}')",
    ],
)
def test_robo_nao_chama_funcoes_internas(robo_engine: Engine, chamada: str) -> None:
    with pytest.raises(DBAPIError) as erro, robo_engine.connect() as conn:
        conn.execute(text(f"SELECT {chamada}"))
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_robo_registra_rodada_sem_alcancar_o_historico(
    robo_engine: Engine, owner_engine: Engine
) -> None:
    rodada = uuid4()
    try:
        with robo_engine.begin() as conn:
            conn.execute(
                text(
                    "SELECT robo, id FROM robo_svc_registrar_rodada("
                    ":id, NULL, NULL, NULL, 'canario', now(), 'ok', 'x', NULL, '{}', '{}')"
                ),
                {"id": rodada},
            )
        with owner_engine.connect() as conn:
            gravadas = text("SELECT count(*) FROM robo_rodadas WHERE id = :id")
            assert conn.execute(gravadas, {"id": rodada}).scalar_one() == 1
        for tabela in ("robo_rodadas", "robo_rodadas_resumo"):
            with pytest.raises(DBAPIError) as erro, robo_engine.connect() as conn:
                conn.execute(text(f"SELECT robo FROM {tabela}"))
            assert getattr(erro.value.orig, "sqlstate", None) == "42501"
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DELETE FROM robo_rodadas WHERE id = :id"), {"id": rodada})
            conn.execute(text("DELETE FROM robo_rodadas_resumo WHERE robo = 'canario'"))
