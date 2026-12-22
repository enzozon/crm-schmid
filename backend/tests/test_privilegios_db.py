"""S5 e S9: privilégios do crm_app sem escrita por visão nem por padrão, e RLS em toda tabela."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

VISOES = ("importacoes_producao_ativas", "producao_vigente")
ESCRITA = "INSERT,UPDATE,DELETE,TRUNCATE"
APP = Path(__file__).resolve().parents[1] / "app"

# Tabela sem RLS só entra aqui com motivo; nenhuma delas pode ser escrita pelo crm_app.
SEM_RLS = {
    "alembic_version": "controle de migração, sem dado de cliente",
    "inquilinos": "raiz dos inquilinos: só id e nome, lida antes de haver app.tenant",
    "seguradoras": "catálogo global, sem dado de cliente; crm_app sem acesso",
    "termos_uso": "texto público dos termos, igual para todos",
    "municipios_es": "catálogo público de municípios",
    "feriados_nacionais": "catálogo público de feriados",
    "login_tentativas": "limite de tentativas antes do login (sem tenant); só funções do dono",
    "robo_batimentos": "sinal de vida dos robôs, sem dado de cliente; só funções do dono",
    "_seguradoras_da_0008": "códigos usados pelo downgrade da 0008; só o dono lê",
}
# RLS ligada sem política: ninguém além do dono lê.
SEM_POLITICA = {"seguradora_config_0064": "cópia usada pelo downgrade da 0064; só o dono lê"}


@pytest.mark.parametrize("alvo", [*VISOES, "alembic_version"])
def test_crm_app_so_le(owner_engine: Engine, alvo: str) -> None:
    with owner_engine.connect() as conn:
        pode = text("SELECT has_table_privilege('crm_app', :t, :p)")
        assert conn.scalar(pode, {"t": alvo, "p": "SELECT"})
        assert not conn.scalar(pode, {"t": alvo, "p": ESCRITA})


# producao_vigente tem junção: o Postgres já não a deixa atualizar, qualquer que seja o GRANT
@pytest.mark.parametrize("sql", ["DELETE FROM {}", "UPDATE {} SET tenant_id = tenant_id"])
def test_escrita_pela_visao_e_negada(app_engine: Engine, sql: str) -> None:
    with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
        conn.execute(text(sql.format("importacoes_producao_ativas")))
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_app_nao_escreve_pelas_visoes() -> None:
    escrita = re.compile(
        r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|TRUNCATE(?:\s+TABLE)?|MERGE\s+INTO)\s+"
        rf"(?:ONLY\s+)?(?:public\.)?(?:{'|'.join(VISOES)})\b",
        re.IGNORECASE,
    )
    assert escrita.search("DELETE FROM public.producao_vigente")
    assert [p.name for p in APP.rglob("*.py") if escrita.search(p.read_text())] == []


@pytest.fixture
def tabela_nova(owner_engine: Engine) -> Iterator[str]:
    with owner_engine.begin() as conn:
        conn.execute(text("CREATE TABLE tabela_nova_teste (id integer)"))
    yield "tabela_nova_teste"
    with owner_engine.begin() as conn:
        conn.execute(text("DROP TABLE tabela_nova_teste"))


def test_tabela_nova_nasce_sem_escrita(owner_engine: Engine, tabela_nova: str) -> None:
    with owner_engine.connect() as conn:
        pode = text("SELECT has_table_privilege('crm_app', :t, :p)")
        assert conn.scalar(pode, {"t": tabela_nova, "p": "SELECT"})
        assert not conn.scalar(pode, {"t": tabela_nova, "p": ESCRITA})


def _sem_rls(owner_engine: Engine) -> tuple[set[str], set[str]]:
    with owner_engine.connect() as conn:
        linhas = conn.execute(
            text(
                "SELECT c.relname, c.relrowsecurity,"
                " EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid) AS politica"
                " FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace"
                " AND c.relkind IN ('r', 'p')"
            )
        ).all()
    return (
        {r.relname for r in linhas if not r.relrowsecurity},
        {r.relname for r in linhas if r.relrowsecurity and not r.politica},
    )


def test_toda_tabela_tem_rls_e_politica(owner_engine: Engine) -> None:
    assert _sem_rls(owner_engine) == (set(SEM_RLS), set(SEM_POLITICA))


def test_teste_geral_acusa_tabela_nova_sem_rls(owner_engine: Engine, tabela_nova: str) -> None:
    assert tabela_nova in _sem_rls(owner_engine)[0]


@pytest.mark.parametrize("tabela", [*SEM_RLS, *SEM_POLITICA])
def test_excecoes_sem_escrita_do_crm_app(owner_engine: Engine, tabela: str) -> None:
    with owner_engine.connect() as conn:
        assert not conn.scalar(
            text(
                "SELECT has_table_privilege('crm_app', CAST(:t AS text), :p)"
                " OR has_any_column_privilege('crm_app', CAST(:t AS text), 'INSERT,UPDATE')"
            ),
            {"t": tabela, "p": ESCRITA},
        )
