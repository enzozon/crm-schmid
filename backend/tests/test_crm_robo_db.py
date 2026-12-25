"""Spec 057, parte 1: o crm_robo existe, entra no banco e não alcança nada diretamente."""

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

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
