"""Spec 007 no banco: snapshot ativo × prévia, RLS por carteira e tenant, segurado só pela
função auditada, publicação atômica/concorrente, vínculo e retenção. Só dados fictícios."""

import json
import subprocess
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

import tests.test_carteira_db as carteira
from app import cli
from app.db import get_engine, make_app_engine
from tests.conftest import criar_inquilino, db_url, exige_crm_auth

BACKEND = Path(__file__).resolve().parent.parent
MARCADOR = "SEGURADO-MARCADOR-TESTE"
REF = date(2026, 11, 20)
COMPETENCIA = date(2026, 10, 1)
CONFERE = {"estrutura_completa": True, "total_confere": {"mes": {"auto": True}}}
Pessoa = carteira.Pessoa


def entrar(conn: Connection, pessoa: Pessoa) -> None:
    carteira.contexto(conn, pessoa.tenant, pessoa.token)


def erro(chamada: Any) -> str | None:
    with pytest.raises(DBAPIError) as info:
        chamada()
    return carteira.sqlstate(info)


def erro_sql(conn: Connection, sql: str, params: dict[str, Any] | None = None) -> str | None:
    """Erro esperado sem perder a transação (savepoint desfeito)."""
    ponto = conn.begin_nested()
    try:
        return erro(lambda: conn.execute(text(sql), params or {}))
    finally:
        ponto.rollback()


@pytest.fixture
def equipe(owner_engine: Engine, tenant: uuid.UUID) -> dict[str, Pessoa]:
    outro = criar_inquilino(owner_engine, "Outra")
    pessoas = {
        nome: Pessoa(owner_engine, tenant, f"{nome}@exemplo.test", papel)
        for nome, papel in (
            ("comercial", "comercial"),
            ("comercial_b", "comercial"),
            ("administrativo", "administrativo"),
            ("gestor", "gestor"),
        )
    }
    pessoas["gestor_t2"] = Pessoa(owner_engine, outro, "gestor2@exemplo.test", "gestor")
    return pessoas


DOC_X = carteira.gerar_cpf("100000001")
DOC_Y = carteira.gerar_cpf("200000002")
DOC_FORA = carteira.gerar_cnpj("330000000001")


@pytest.fixture
def corretores(owner_engine: Engine, equipe: dict[str, Pessoa]) -> dict[str, uuid.UUID]:
    """X na carteira do comercial A, Y na do comercial B."""
    with owner_engine.begin() as conn:
        tenant = equipe["gestor"].tenant
        return {
            "x": carteira.inserir_corretor(
                conn, tenant, equipe["comercial"].id, "100000001", nome="Corretora Ficticia Alfa"
            ),
            "y": carteira.inserir_corretor(
                conn, tenant, equipe["comercial_b"].id, "200000002", nome="Corretora Ficticia Beta"
            ),
        }


def nova_previa(
    conn: Connection,
    fonte: str = "mapa_pdf",
    referencia: date | None = REF,
    substitui: uuid.UUID | None = None,
    resumo: dict[str, Any] | None = None,
) -> uuid.UUID:
    importacao: uuid.UUID = conn.execute(
        text(
            "INSERT INTO importacoes_producao (tenant_id, fonte, referencia, substitui_esperado,"
            " arquivo_nome, arquivo_sha256, arquivo_bytes, resumo)"
            " VALUES (app_current_tenant(), CAST(:f AS fonte_producao), :r, :s, 'mapa.pdf',"
            " repeat('a', 64), 10, CAST(:resumo AS jsonb)) RETURNING id"
        ),
        {"f": fonte, "r": referencia, "s": substitui, "resumo": json.dumps(resumo or CONFERE)},
    ).scalar_one()
    return importacao


def linhas_mapa(conn: Connection, importacao: uuid.UUID, nomes: list[str]) -> None:
    conn.execute(
        text(
            "INSERT INTO producao_grupo (tenant_id, importacao_id, produto, periodo, realizado)"
            " VALUES (app_current_tenant(), :i, 'auto', 'mes', 300)"
        ),
        {"i": importacao},
    )
    for linha, nome in enumerate(nomes):
        conn.execute(
            text(
                "INSERT INTO producao_corretor (tenant_id, importacao_id, linha_origem,"
                " nome_origem, produto, periodo, realizado, pct_real_obj)"
                " VALUES (app_current_tenant(), :i, :l, :n, 'auto', 'mes', 100, 115.4)"
            ),
            {"i": importacao, "l": linha, "n": nome},
        )


def preparar(conn: Connection, importacao: uuid.UUID) -> dict[int | str, str]:
    """Não vinculados: {linha_origem ou documento: motivo}."""
    return {
        (r.documento or r.linha_origem): r.motivo
        for r in conn.execute(text("SELECT * FROM producao_preparar_previa(:i)"), {"i": importacao})
    }


def publicar(
    conn: Connection,
    importacao: uuid.UUID,
    esperado: uuid.UUID | None = None,
    motivo: str | None = None,
    referencia: date | None = None,
    vinculos: list[dict[str, Any]] | None = None,
) -> uuid.UUID | None:
    substituido: uuid.UUID | None = conn.execute(
        text("SELECT producao_publicar(:i, :e, :m, :r, CAST(:v AS jsonb))"),
        {
            "i": importacao,
            "e": esperado,
            "m": motivo,
            "r": referencia,
            "v": json.dumps(vinculos or [], default=str),
        },
    ).scalar_one()
    return substituido


def mapa_publicado(
    app_engine: Engine, gestor: Pessoa, nomes: list[str], esperado: uuid.UUID | None = None
) -> uuid.UUID:
    with app_engine.begin() as conn:
        entrar(conn, gestor)
        importacao = nova_previa(conn, substitui=esperado)
        linhas_mapa(conn, importacao, nomes)
        preparar(conn, importacao)
        publicar(conn, importacao, esperado)
    return importacao


def contar(conn: Connection, tabela: str) -> int:
    return int(conn.execute(text(f"SELECT count(*) FROM {tabela}")).scalar_one())


def corretores_visiveis(conn: Connection) -> set[uuid.UUID | None]:
    return set(conn.execute(text("SELECT corretor_id FROM producao_corretor")).scalars())


NOMES = ["Corretora Ficticia Alfa", "CORRETORA FICTÍCIA BETA", "Sem Cadastro Ficticia"]


# --- snapshot ativo × prévia e carteira ---


def test_previa_so_para_gestao_e_ativo_por_carteira(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        importacao = nova_previa(conn)
        linhas_mapa(conn, importacao, NOMES)
        assert preparar(conn, importacao) == {2: "sem_candidato"}
    for quem in ("comercial", "comercial_b"):
        with app_engine.begin() as conn:
            entrar(conn, equipe[quem])
            for tabela in ("importacoes_producao", "producao_corretor", "producao_grupo"):
                assert contar(conn, tabela) == 0, (quem, tabela)
    with app_engine.begin() as conn:
        entrar(conn, equipe["administrativo"])
        assert corretores_visiveis(conn) == {corretores["x"], corretores["y"], None}
        assert contar(conn, "producao_grupo") == 1
        assert publicar(conn, importacao) is None  # administrativo também publica

    esperado = {"comercial": {corretores["x"]}, "comercial_b": {corretores["y"]}}
    for quem, ids in esperado.items():
        with app_engine.begin() as conn:
            entrar(conn, equipe[quem])
            assert corretores_visiveis(conn) == ids  # nem o não vinculado
            assert contar(conn, "producao_grupo") == 0  # decisão 1
            assert contar(conn, "importacoes_producao") == 0  # resumo é do grupo
            assert contar(conn, "importacoes_producao_ativas") == 1
            assert conn.execute(
                text("SELECT pct_real_obj FROM producao_corretor")
            ).scalar_one() == Decimal("115.40")
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        assert corretores_visiveis(conn) == {corretores["x"], corretores["y"], None}


def test_comercial_nao_le_resumo_da_importacao(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    mapa_publicado(app_engine, equipe["gestor"], NOMES)
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial"])
        assert conn.execute(text("SELECT resumo FROM importacoes_producao")).all() == []
        assert erro_sql(conn, "SELECT resumo FROM importacoes_producao_ativas") == "42703"
        colunas = set(conn.execute(text("SELECT * FROM importacoes_producao_ativas")).keys())
        assert colunas.isdisjoint({"resumo", "arquivo_nome", "arquivo_sha256", "importado_por"})
    for quem in ("gestor", "administrativo"):
        with app_engine.begin() as conn:
            entrar(conn, equipe[quem])
            resumos = conn.execute(text("SELECT resumo FROM importacoes_producao")).scalars()
            assert [r["estrutura_completa"] for r in resumos] == [True], quem


def test_forjar_guc_nao_muda_nada(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    mapa_publicado(app_engine, equipe["gestor"], NOMES)
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial"])
        conn.execute(
            text(
                "SELECT set_config('app.papel', 'gestor', true),"
                " set_config('app.usuario', :g, true)"
            ),
            {"g": str(equipe["gestor"].id)},
        )
        assert corretores_visiveis(conn) == {corretores["x"]}
        assert contar(conn, "producao_grupo") == 0


def test_transferencia_de_carteira_leva_o_historico(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    antigo = mapa_publicado(app_engine, equipe["gestor"], NOMES)
    mapa_publicado(app_engine, equipe["gestor"], NOMES, esperado=antigo)
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        conn.execute(
            text("UPDATE corretores SET responsavel_id = :b WHERE id = :x"),
            {"b": equipe["comercial_b"].id, "x": corretores["x"]},
        )
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial"])
        assert corretores_visiveis(conn) == set()
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial_b"])
        assert corretores_visiveis(conn) == {corretores["x"], corretores["y"]}
        # só o ativo: o substituído continua fora da leitura operacional
        assert contar(conn, "producao_corretor") == 2


def test_outro_tenant_nao_ve_nem_altera(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    importacao = mapa_publicado(app_engine, equipe["gestor"], NOMES)
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        previa = nova_previa(conn, referencia=date(2026, 11, 21))
    with app_engine.connect() as conn:
        entrar(conn, equipe["gestor_t2"])
        for tabela in (
            "importacoes_producao",
            "producao_corretor",
            "producao_grupo",
            "premio_aceito_corretor",
            "vinculos_producao",
        ):
            assert contar(conn, tabela) == 0, tabela
        chamadas = (
            ("SELECT producao_publicar(:p, NULL, NULL)", {"p": previa}),
            ("SELECT producao_descartar(:p)", {"p": previa}),
            ("SELECT * FROM producao_preparar_previa(:p)", {"p": previa}),
            ("SELECT producao_vincular('X', :c, '{}')", {"c": corretores["x"]}),
            ("SELECT producao_vincular('X', NULL, ARRAY[:p])", {"p": importacao}),
            ("SELECT producao_revincular_documento(:d)", {"d": DOC_X}),
            ("SELECT * FROM producao_parcelas_ler(:c, NULL, NULL, 50, 0)", {"c": corretores["x"]}),
        )
        for sql, params in chamadas:
            assert erro_sql(conn, sql, params) == "CR404", sql
        # INSERT com tenant alheio barrado pela política
        assert (
            erro_sql(
                conn,
                "INSERT INTO producao_corretor (tenant_id, importacao_id, linha_origem,"
                " nome_origem, produto, periodo) VALUES (:t, :p, 9, 'Invasora', 'auto', 'mes')",
                {"t": equipe["gestor"].tenant, "p": previa},
            )
            == "42501"
        )
        conn.rollback()


# --- privilégios ---


def test_comercial_nao_escreve_nem_executa(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        previa = nova_previa(conn)
    with app_engine.connect() as conn:
        entrar(conn, equipe["comercial"])
        chamadas = (
            "SELECT producao_publicar(:p, NULL, NULL)",
            "SELECT producao_descartar(:p)",
            "SELECT * FROM producao_preparar_previa(:p)",
            "SELECT producao_limpar_previas()",
            "SELECT producao_vincular('CORRETORA FICTICIA ALFA', :x, '{}')",
            f"SELECT producao_revincular_documento('{DOC_X}')",
            "INSERT INTO importacoes_producao (tenant_id, fonte, referencia)"
            " VALUES (app_current_tenant(), 'mapa_pdf', '2026-11-21')",
            "INSERT INTO producao_grupo (tenant_id, importacao_id, produto, periodo, realizado)"
            " VALUES (app_current_tenant(), :p, 'total', 'ano', 1)",
            "INSERT INTO ramos_internos (tenant_id, codigo, produto)"
            " VALUES (app_current_tenant(), 1, 'auto')",
        )
        for sql in chamadas:
            assert erro_sql(conn, sql, {"p": previa, "x": corretores["x"]}) == "42501", sql
        conn.rollback()


def test_ramos_internos_so_gestor_escreve(app_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    inserir = text(
        "INSERT INTO ramos_internos (tenant_id, codigo, produto)"
        " VALUES (app_current_tenant(), 120, 'residencial')"
    )
    with app_engine.connect() as conn:
        entrar(conn, equipe["administrativo"])
        assert erro(lambda: conn.execute(inserir)) == "42501"
        conn.rollback()
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        conn.execute(inserir)
    with app_engine.begin() as conn:
        entrar(conn, equipe["administrativo"])
        assert contar(conn, "ramos_internos") == 1
        assert conn.execute(text("UPDATE ramos_internos SET produto = 'auto'")).rowcount == 0


def test_grants_minimos(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        privilegios: dict[Any, Any] = dict(
            conn.execute(
                text(
                    "SELECT t, has_table_privilege('crm_app', t, p)"
                    " FROM (VALUES ('premio_aceito_parcelas', 'SELECT'),"
                    " ('auditoria_producao', 'SELECT'), ('auditoria_producao', 'INSERT'),"
                    " ('producao_corretor', 'UPDATE'), ('producao_corretor', 'DELETE'),"
                    " ('importacoes_producao', 'UPDATE'), ('importacoes_producao', 'DELETE'),"
                    " ('vinculos_producao', 'INSERT'), ('premio_aceito_corretor', 'INSERT'),"
                    " ('ramos_internos', 'DELETE')) v (t, p)"
                )
            ).all()
        )
        assert not any(privilegios.values())
        colunas = conn.execute(
            text(
                "SELECT has_column_privilege('crm_app', 'producao_corretor', 'corretor_id',"
                " 'INSERT'), has_column_privilege('crm_app', 'premio_aceito_parcelas',"
                " 'corretor_id', 'INSERT'), has_column_privilege('crm_app',"
                " 'importacoes_producao', 'situacao', 'INSERT')"
            )
        ).one()
        assert not any(colunas)
        funcoes = {
            f.proname: f
            for f in conn.execute(
                text(
                    "SELECT p.proname, p.prosecdef, p.proconfig,"
                    " pg_get_userbyid(p.proowner) AS dono,"
                    " has_function_privilege('crm_app', p.oid, 'EXECUTE') AS app"
                    " FROM pg_proc p WHERE p.proname LIKE 'producao\\_%'"
                    " OR p.proname = 'premio_aceito_parcelas_antes_inserir'"
                )
            )
        }
    publicas = {
        "producao_preparar_previa",
        "producao_publicar",
        "producao_descartar",
        "producao_limpar_previas",
        "producao_vincular",
        "producao_revincular_documento",
        "producao_parcelas_ler",
        "producao_chave",
        "producao_total_confere",
        "producao_grupo_mes",
        "producao_nomes_premio",
        "producao_parcelas_conferir",
        "producao_posicoes",
    }
    invoker = {
        "producao_chave",
        "producao_total_confere",
        "producao_anonimizar_vencidos",
        "premio_aceito_parcelas_antes_inserir",
        "producao_youse_nao_apaga",
        "producao_youse_excluir_relatorio",
    }
    assert len(funcoes) == 22
    for f in funcoes.values():
        assert f.dono == "crm_owner"
        assert "search_path=pg_catalog, public, pg_temp" in f.proconfig
        assert f.app is (f.proname in publicas), f.proname
        assert f.prosecdef is (f.proname not in invoker), f.proname


def test_acl_producao_grupo_mes_so_crm_app(owner_engine: Engine) -> None:
    """SECURITY DEFINER que lê `producao_grupo`: EXECUTE só para o crm_app, nunca PUBLIC."""
    with owner_engine.connect() as conn:
        acl = conn.execute(
            text(
                "SELECT coalesce(r.rolname, 'PUBLIC'), a.privilege_type FROM pg_proc p"
                " CROSS JOIN LATERAL aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a"
                " LEFT JOIN pg_roles r ON r.oid = a.grantee"
                " WHERE p.proname = 'producao_grupo_mes' AND a.grantee <> p.proowner"
            )
        ).all()
    assert [tuple(r) for r in acl] == [("crm_app", "EXECUTE")]


# --- publicação ---


def test_substitui_e_previa_antiga_recebe_409(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        a, b = nova_previa(conn), nova_previa(conn)
        for p in (a, b):
            linhas_mapa(conn, p, NOMES[:1])
            preparar(conn, p)
        assert publicar(conn, a) is None
    with app_engine.connect() as conn:
        entrar(conn, equipe["gestor"])
        assert erro(lambda: publicar(conn, b)) == "CR409"  # prévia antiga
        conn.rollback()
        entrar(conn, equipe["gestor"])
        assert erro(lambda: publicar(conn, b, esperado=a)) == "CR409"  # viu outro ativo
        conn.rollback()
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        c = nova_previa(conn, substitui=a)
        linhas_mapa(conn, c, NOMES[:1])
        preparar(conn, c)
        assert publicar(conn, c, esperado=a) == a
        situacoes: dict[Any, Any] = dict(
            conn.execute(text("SELECT id, situacao::text FROM importacoes_producao")).all()
        )
        assert situacoes == {a: "substituido", b: "previa", c: "ativo"}
        assert (
            conn.execute(
                text("SELECT substituido_por FROM importacoes_producao WHERE id = :a"), {"a": a}
            ).scalar_one()
            == c
        )
        assert contar(conn, "producao_corretor") == 3  # histórico íntegro
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial"])
        assert conn.execute(text("SELECT DISTINCT importacao_id FROM producao_corretor")).all() == [
            (c,)
        ]


def test_publicacao_concorrente_uma_vence(
    owner_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    engine = make_app_engine(db_url("DATABASE_URL"), pool_size=3, max_overflow=0)
    try:
        with engine.begin() as conn:
            entrar(conn, equipe["gestor"])
            a, b = nova_previa(conn), nova_previa(conn)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with engine.begin() as conn:
                entrar(conn, equipe["gestor"])
                publicar(conn, a)  # segura a trava consultiva até o commit

                def segunda() -> str | None:
                    with engine.connect() as outra:
                        entrar(outra, equipe["administrativo"])
                        outra.execute(text("SET LOCAL lock_timeout = '10s'"))
                        return erro(lambda: publicar(outra, b))

                futuro = pool.submit(segunda)
                # crm_owner não vê o texto da consulta de crm_app: espera pelo próprio app
                assert carteira.esperar_bloqueio(engine, "producao_publicar")
                assert not futuro.done()
            assert futuro.result(timeout=10) == "CR409"
    finally:
        engine.dispose()
    with owner_engine.connect() as conn:
        situacoes: dict[Any, Any] = dict(
            conn.execute(text("SELECT id, situacao::text FROM importacoes_producao")).all()
        )
    assert situacoes == {a: "ativo", b: "previa"}


@pytest.mark.usefixtures("falha_injetada")
def test_falha_no_meio_desfaz_tudo(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    antigo = mapa_publicado(app_engine, equipe["gestor"], NOMES[:1])
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        novo = nova_previa(conn, substitui=antigo)
        linhas_mapa(conn, novo, NOMES[1:2])
    # falha injetada depois de marcar o anterior como substituído
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TRIGGER falha_injetada BEFORE UPDATE ON importacoes_producao"
                " FOR EACH ROW WHEN (NEW.situacao = 'ativo') EXECUTE FUNCTION teste_falhar()"
            )
        )
    with app_engine.connect() as app:
        entrar(app, equipe["gestor"])
        assert erro(lambda: publicar(app, novo, esperado=antigo)) == "P0001"
        app.rollback()
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        situacoes: dict[Any, Any] = dict(
            conn.execute(text("SELECT id, situacao::text FROM importacoes_producao")).all()
        )
        assert situacoes == {antigo: "ativo", novo: "previa"}
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial"])
        assert corretores_visiveis(conn) == {corretores["x"]}


@pytest.fixture
def falha_injetada(owner_engine: Engine) -> Iterator[None]:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "CREATE FUNCTION teste_falhar() RETURNS trigger LANGUAGE plpgsql AS"
                " $$ BEGIN RAISE EXCEPTION 'falha injetada'; END $$"
            )
        )
    yield
    with owner_engine.begin() as conn:
        conn.execute(text("DROP TRIGGER IF EXISTS falha_injetada ON importacoes_producao"))
        conn.execute(text("DROP FUNCTION teste_falhar()"))


def test_total_nao_confere_forcar_e_estrutura(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    diverge = {"estrutura_completa": True, "total_confere": {"mes": {"auto": False}}}
    with app_engine.connect() as conn:
        entrar(conn, equipe["gestor"])
        p = nova_previa(conn, resumo=diverge)
        incompleta = nova_previa(
            conn,
            referencia=date(2026, 11, 21),
            resumo={"estrutura_completa": False, "total_confere": {"mes": {"auto": False}}},
        )
        sem_data = nova_previa(conn, fonte="bi_xlsx", referencia=None)
        conn.commit()
        casos = (
            (lambda: publicar(conn, p), "CR409"),
            (lambda: publicar(conn, p, motivo="curto"), "CR409"),
            (lambda: publicar(conn, incompleta, motivo="motivo bem explicado"), "CR422"),
            (lambda: publicar(conn, sem_data), "CR422"),
            (lambda: publicar(conn, p, referencia=date(2026, 11, 1), motivo="x" * 12), "CR422"),
        )
        for chamada, codigo in casos:
            entrar(conn, equipe["gestor"])
            assert erro(chamada) == codigo
            conn.rollback()
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        publicar(conn, p, motivo="  conferido com o Bradesco  ")
        publicar(conn, sem_data, referencia=date(2026, 11, 30))
    with owner_engine.connect() as conn:
        motivo, acao = conn.execute(
            text(
                "SELECT i.forcar_motivo, a.acao FROM importacoes_producao i"
                " JOIN auditoria_producao a ON a.alvo = i.id WHERE i.id = :p"
            ),
            {"p": p},
        ).one()
        assert (motivo, acao) == ("conferido com o Bradesco", "forcar")
        assert conn.execute(
            text("SELECT referencia FROM importacoes_producao WHERE id = :p"), {"p": sem_data}
        ).scalar_one() == date(2026, 11, 30)


def test_total_confere_por_fonte(owner_engine: Engine) -> None:
    casos = {
        '"nao_aplicavel"': True,
        '{"mes": {"auto": true, "residencial": true}, "ano": {"auto": true}}': True,
        '{"mes": {"auto": true, "residencial": false}}': False,
        '{"mes": {"auto": 1}}': False,
        "{}": False,
        '"sim"': False,
    }
    with owner_engine.connect() as conn:
        for valor, esperado in casos.items():
            assert (
                conn.execute(
                    text("SELECT producao_total_confere(CAST(:v AS jsonb))"), {"v": valor}
                ).scalar_one()
                is esperado
            ), valor


def test_expiracao_e_limpeza(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
    capsys: pytest.CaptureFixture[str],
) -> None:
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        velha, descartar = nova_previa(conn), nova_previa(conn)
        linhas_mapa(conn, velha, NOMES)
        linhas_mapa(conn, descartar, NOMES)
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor_t2"])
        alheia = nova_previa(conn)
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE importacoes_producao SET expira_em = now() - interval '25 hours'"
                " WHERE id IN (:a, :b)"
            ),
            {"a": velha, "b": alheia},
        )
    with app_engine.connect() as conn:
        entrar(conn, equipe["gestor"])
        assert erro(lambda: publicar(conn, velha)) == "CR409"
        conn.rollback()
    with app_engine.begin() as conn:
        entrar(conn, equipe["administrativo"])
        conn.execute(text("SELECT producao_descartar(:d)"), {"d": descartar})
        assert erro_sql(conn, "SELECT producao_descartar(:d)", {"d": descartar}) == "CR409"
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        assert conn.execute(text("SELECT producao_limpar_previas()")).scalar_one() == 1
        assert contar(conn, "producao_corretor") == 0
        assert contar(conn, "producao_grupo") == 0
        situacoes = set(
            conn.execute(text("SELECT situacao::text FROM importacoes_producao")).scalars()
        )
        assert situacoes == {"descartado"}
    with owner_engine.connect() as conn:  # o tenant 2 ficou fora do escopo da sessão
        assert (
            conn.execute(
                text("SELECT situacao::text FROM importacoes_producao WHERE id = :a"), {"a": alheia}
            ).scalar_one()
            == "previa"
        )
    assert cli.main(["limpar-previas-producao"]) == 0
    assert capsys.readouterr().out.strip() == "Prévias limpas: 1"


# --- prêmio aceito, segurado e vínculo ---


def inserir_parcelas(conn: Connection, importacao: uuid.UUID, linhas: list[dict[str, Any]]) -> None:
    for n, linha in enumerate(linhas):
        valores = {
            "competencia": COMPETENCIA,
            "documento_corretor": DOC_X,
            "nome_corretor": "CORRETORA FICTICIA ALFA",
            "ramo": "AUT",
            "ramo_interno": None,
            "apolice": f"0{n:06d}",
            "parcela": "1",
            "premio": 100,
            "segurado_nome": f"{MARCADOR} {n}",
            **linha,
        }
        colunas = ", ".join(valores)
        conn.execute(
            text(
                f"INSERT INTO premio_aceito_parcelas (tenant_id, importacao_id, linha_origem,"
                f" {colunas}) VALUES (app_current_tenant(), :i, :l,"
                f" {', '.join(f':{c}' for c in valores)})"
            ),
            {"i": importacao, "l": n, **valores},
        )


def pa_publicado(
    app_engine: Engine, gestor: Pessoa, linhas: list[dict[str, Any]]
) -> tuple[uuid.UUID, dict[int | str, str]]:
    with app_engine.begin() as conn:
        entrar(conn, gestor)
        importacao = nova_previa(
            conn,
            fonte="premio_aceito_xls",
            referencia=COMPETENCIA,
            resumo={"estrutura_completa": True, "total_confere": "nao_aplicavel"},
        )
        inserir_parcelas(conn, importacao, linhas)
        pendentes = preparar(conn, importacao)
        publicar(conn, importacao)
    return importacao, pendentes


def test_previa_bi_com_50_mil_parcelas_pa(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    nome = "CORRETORA FICTICIA COM NOME MAIS EXTENSO"
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        pa = nova_previa(
            conn,
            fonte="premio_aceito_xls",
            referencia=COMPETENCIA,
            resumo={"estrutura_completa": True, "total_confere": "nao_aplicavel"},
        )
        conn.execute(
            text(
                "INSERT INTO premio_aceito_parcelas (tenant_id, importacao_id, linha_origem,"
                " competencia, documento_corretor, nome_corretor, ramo, apolice, parcela, premio)"
                " SELECT app_current_tenant(), :pa, n, :competencia, :doc, :nome, 'AUT',"
                " n::text, '1', 100 FROM generate_series(1, 50000) AS n"
            ),
            {"pa": pa, "competencia": COMPETENCIA, "doc": DOC_X, "nome": nome},
        )
        assert preparar(conn, pa) == {}
        publicar(conn, pa)

        bi = nova_previa(conn, fonte="bi_xlsx")
        linhas_mapa(conn, bi, [nome[:32], *(f"Sem candidato {n}" for n in range(1, 1300))])
        conn.execute(text("SET LOCAL statement_timeout = '10s'"))
        inicio = perf_counter()
        pendentes = preparar(conn, bi)
        duracao = perf_counter() - inicio
        print(f"Prévia BI: {duracao:.3f} s")
        assert duracao < 10
        assert pendentes == dict.fromkeys(range(1, 1300), "sem_candidato")
        assert (
            conn.execute(
                text(
                    "SELECT corretor_id FROM producao_corretor"
                    " WHERE importacao_id = :bi AND linha_origem = 0"
                ),
                {"bi": bi},
            ).scalar_one()
            == corretores["x"]
        )


def test_pa_e_carteira_colidem_apos_corte_do_nome(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    gestor = equipe["gestor"]
    nome = "CORRETORA FICTICIA     NOME COM SUFIXO EXTENSO"
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET nome = :nome WHERE id = :id"),
            {"nome": nome, "id": corretores["y"]},
        )

    pa_publicado(app_engine, gestor, [{"nome_corretor": nome}])

    with app_engine.begin() as conn:
        entrar(conn, gestor)
        assert contar(conn, "vinculos_producao") == 0
        bi = nova_previa(conn, fonte="bi_xlsx")
        linhas_mapa(conn, bi, [nome[:32]])
        assert preparar(conn, bi) == {0: "ambiguo"}


def test_pa_descarta_chaves_ambiguas_e_preserva_depara_manual(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    gestor = equipe["gestor"]
    with app_engine.begin() as conn:
        entrar(conn, gestor)
        conn.execute(
            text("SELECT producao_vincular('ALIAS MANUAL', :corretor, ARRAY[]::uuid[])"),
            {"corretor": corretores["y"]},
        )
    pa_publicado(
        app_engine,
        gestor,
        [
            {"nome_corretor": "Alias manual"},
            {"nome_corretor": "Alias compartilhado"},
            {"nome_corretor": "Alias compartilhado", "documento_corretor": DOC_Y},
            {"nome_corretor": "Alias de outro mês"},
        ],
    )
    with app_engine.begin() as conn:
        entrar(conn, gestor)
        assert dict(
            conn.execute(text("SELECT chave_origem, corretor_id FROM vinculos_producao"))
            .tuples()
            .all()
        ) == {
            "ALIAS MANUAL": corretores["y"],
            "ALIAS DE OUTRO MES": corretores["x"],
        }
        seguinte = nova_previa(
            conn,
            fonte="premio_aceito_xls",
            referencia=date(2026, 11, 1),
            resumo={"estrutura_completa": True, "total_confere": "nao_aplicavel"},
        )
        inserir_parcelas(
            conn,
            seguinte,
            [
                {"nome_corretor": "Alias de outro mês", "documento_corretor": DOC_Y},
            ],
        )
        assert preparar(conn, seguinte) == {}
        publicar(conn, seguinte)
        assert conn.execute(text("SELECT chave_origem FROM vinculos_producao")).scalars().all() == [
            "ALIAS MANUAL"
        ]

        bi = nova_previa(conn, fonte="bi_xlsx")
        linhas_mapa(conn, bi, ["Alias compartilhado", "Alias compartilhado", "Alias de outro mês"])
        assert preparar(conn, bi) == {0: "ambiguo", 1: "ambiguo", 2: "ambiguo"}


@pytest.mark.parametrize("substituto", [True, False])
def test_pa_reconcilia_vinculo_automatico_apos_anonimizacao(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
    substituto: bool,
) -> None:
    gestor = equipe["gestor"]
    pa_publicado(app_engine, gestor, [{"nome_corretor": "Alias reaproveitado"}])
    with app_engine.begin() as conn:
        entrar(conn, gestor)
        assert (
            conn.execute(
                text("SELECT corretor_id FROM vinculos_producao WHERE automatico_pa")
            ).scalar_one()
            == corretores["x"]
        )
        conn.execute(
            text("SELECT producao_vincular('ALIAS MANUAL', :id, ARRAY[]::uuid[])"),
            {"id": corretores["y"]},
        )
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET anonimizado_em = now() WHERE id = :id"),
            {"id": corretores["x"]},
        )

    with app_engine.begin() as conn:
        entrar(conn, gestor)
        seguinte = nova_previa(
            conn,
            fonte="premio_aceito_xls",
            referencia=date(2026, 11, 1),
            resumo={"estrutura_completa": True, "total_confere": "nao_aplicavel"},
        )
        nome = "Alias reaproveitado" if substituto else "Alias manual"
        inserir_parcelas(conn, seguinte, [{"nome_corretor": nome, "documento_corretor": DOC_Y}])
        assert preparar(conn, seguinte) == {}
        publicar(conn, seguinte)
        vinculos: dict[str, uuid.UUID] = dict(
            conn.execute(text("SELECT chave_origem, corretor_id FROM vinculos_producao"))
            .tuples()
            .all()
        )
        esperado = {"ALIAS MANUAL": corretores["y"]}
        if substituto:
            esperado["ALIAS REAPROVEITADO"] = corretores["y"]
        assert vinculos == esperado
        assert (
            conn.execute(
                text("SELECT automatico_pa FROM vinculos_producao WHERE chave_origem = :chave"),
                {"chave": "ALIAS MANUAL"},
            ).scalar_one()
            is False
        )


def test_premio_aceito_por_documento_resumo_e_reprocessamento(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        conn.execute(
            text(
                "INSERT INTO ramos_internos (tenant_id, codigo, produto)"
                " VALUES (app_current_tenant(), 120, 'residencial')"
            )
        )
    _, pendentes = pa_publicado(
        app_engine,
        equipe["administrativo"],
        [
            {},
            {"ramo": "RE", "ramo_interno": "120", "premio": 50},
            {"ramo": "RE", "ramo_interno": "999", "premio": 7},
            {"documento_corretor": DOC_FORA, "nome_corretor": "SEM CADASTRO"},
        ],
    )
    assert pendentes == {DOC_FORA: "documento_fora_da_carteira"}
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        resumo = set(
            conn.execute(
                text("SELECT corretor_id, produto::text, premio FROM premio_aceito_corretor")
            ).all()
        )
        assert resumo == {
            (corretores["x"], "auto", 100),
            (corretores["x"], "residencial", 50),
            (corretores["x"], "re_sem_classificacao", 7),
            (None, "auto", 100),
        }
    with app_engine.connect() as conn:
        entrar(conn, equipe["gestor"])
        assert erro(lambda: conn.execute(text("SELECT * FROM premio_aceito_parcelas"))) == "42501"
        conn.rollback()
    for quem, total in (("comercial", 3), ("comercial_b", 0)):
        with app_engine.begin() as conn:
            entrar(conn, equipe[quem])
            assert contar(conn, "premio_aceito_corretor") == total
    with owner_engine.begin() as conn:
        z = carteira.inserir_corretor(
            conn,
            equipe["gestor"].tenant,
            equipe["comercial_b"].id,
            "",
            tipo="pj",
            documento=DOC_FORA,
            nome="Corretora Ficticia Sem Cadastro",
        )
    with app_engine.begin() as conn:
        entrar(conn, equipe["administrativo"])
        assert (
            conn.execute(
                text("SELECT producao_revincular_documento(:d)"), {"d": DOC_FORA}
            ).scalar_one()
            == 2
        )
        assert erro_sql(conn, "SELECT producao_revincular_documento('123')") == "CR422"
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial_b"])
        assert set(
            conn.execute(text("SELECT corretor_id FROM premio_aceito_corretor")).scalars()
        ) == {z}


def ler_parcelas(
    conn: Connection, corretor: uuid.UUID, busca: str | None = None, limite: int = 50
) -> list[Any]:
    return list(
        conn.execute(
            text("SELECT * FROM producao_parcelas_ler(:c, :m, :b, :l, 0)"),
            {"c": corretor, "m": COMPETENCIA, "b": busca, "l": limite},
        )
    )


def test_segurado_so_pela_funcao_auditada(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    pa_publicado(app_engine, equipe["gestor"], [{} for _ in range(55)])
    with app_engine.begin() as conn:  # prévia não aparece na leitura
        entrar(conn, equipe["gestor"])
        previa = nova_previa(
            conn,
            fonte="premio_aceito_xls",
            referencia=COMPETENCIA,
            resumo={"estrutura_completa": True, "total_confere": "nao_aplicavel"},
        )
        inserir_parcelas(conn, previa, [{"segurado_nome": "Previa Ficticia"}])
        preparar(conn, previa)
    with app_engine.begin() as conn:
        entrar(conn, equipe["comercial"])
        linhas = ler_parcelas(conn, corretores["x"], limite=500)
        assert len(linhas) == 50 and linhas[0].total == 55
        assert all(MARCADOR in r.segurado_nome for r in linhas)
        achadas = ler_parcelas(conn, corretores["x"], busca=f"{MARCADOR.lower()} 54")
        assert [r.segurado_nome for r in achadas] == [f"{MARCADOR} 54"]
        assert ler_parcelas(conn, corretores["x"], busca="%") == []  # sem curinga
    with app_engine.connect() as conn:
        for quem in ("comercial_b", "gestor_t2"):
            entrar(conn, equipe[quem])
            assert erro(lambda: ler_parcelas(conn, corretores["x"])) == "CR404"
            conn.rollback()
    with owner_engine.connect() as conn:
        detalhes = (
            conn.execute(
                text("SELECT detalhe::text FROM auditoria_producao WHERE acao = 'ler_parcelas'")
            )
            .scalars()
            .all()
        )
    assert len(detalhes) == 3
    assert not any(MARCADOR.lower() in d.lower() for d in detalhes)


def test_retencao_do_segurado(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
    capsys: pytest.CaptureFixture[str],
) -> None:
    hoje = date.today()
    vencida = date(hoje.year - 6, hoje.month, 1)
    recente = date(hoje.year - 4, hoje.month, 1)
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        importacao = nova_previa(
            conn,
            fonte="premio_aceito_xls",
            referencia=vencida,
            resumo={"estrutura_completa": True, "total_confere": "nao_aplicavel"},
        )
        inserir_parcelas(conn, importacao, [{"competencia": vencida}, {"competencia": recente}])
    with owner_engine.begin() as conn:
        nomes: dict[Any, Any] = dict(
            conn.execute(text("SELECT competencia, segurado_nome FROM premio_aceito_parcelas"))
            .tuples()
            .all()
        )
        assert nomes[vencida] is None  # vencida nem entra (reimportação)
        assert nomes[recente] is not None
        conn.execute(
            text("UPDATE premio_aceito_parcelas SET competencia = :v WHERE competencia = :r"),
            {"v": vencida, "r": recente},
        )
    assert cli.main(["anonimizar-producao"]) == 0
    assert capsys.readouterr().out.strip() == "Parcelas anonimizadas: 1"
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM premio_aceito_parcelas WHERE segurado_nome IS NOT NULL")
            ).scalar_one()
            == 0
        )
        assert (
            conn.execute(
                text("SELECT detalhe->>'linhas' FROM auditoria_producao WHERE acao = 'anonimizar'")
            ).scalar_one()
            == "1"
        )


def test_vinculo_ambiguo_repetido_conflito_e_remapeamento(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    prefixo = "Corretora Ficticia Muito Comprida"  # 33 chars: chave = 32 primeiros
    with owner_engine.begin() as conn:
        tenant = equipe["gestor"].tenant
        w1 = carteira.inserir_corretor(
            conn, tenant, equipe["comercial"].id, "300000003", nome=f"{prefixo} Um"
        )
        carteira.inserir_corretor(
            conn, tenant, equipe["comercial_b"].id, "400000004", nome=f"{prefixo} Dois"
        )
    with app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        antiga = nova_previa(conn, referencia=date(2026, 10, 31))
        linhas_mapa(conn, antiga, [prefixo[:32]])
        assert preparar(conn, antiga) == {0: "ambiguo"}
        publicar(conn, antiga)
        p = nova_previa(conn)
        linhas_mapa(conn, p, [prefixo[:32], "Corretora Ficticia Alfa", "Corretora Ficticia Alfa"])
        assert preparar(conn, p) == {0: "ambiguo", 1: "chave_repetida", 2: "chave_repetida"}
        # escolha por ocorrência na publicação; chave repetida não vira de-para
        publicar(
            conn,
            p,
            vinculos=[
                {"linha_origem": 1, "corretor_id": corretores["x"]},
                {"linha_origem": 2, "corretor_id": corretores["y"]},
            ],
        )
        assert contar(conn, "vinculos_producao") == 0
        chave = conn.execute(
            text("SELECT DISTINCT chave_origem FROM producao_corretor WHERE linha_origem = 0")
        ).scalar_one()
        assert chave == "CORRETORA FICTICIA MUITO COMPRID"
        # remapeamento só no escopo pedido
        assert (
            conn.execute(
                text("SELECT producao_vincular(:k, :w, ARRAY[CAST(:p AS uuid)])"),
                {"k": chave, "w": w1, "p": p},
            ).scalar_one()
            == 1
        )
        por_importacao: dict[Any, Any] = dict(
            conn.execute(
                text(
                    "SELECT importacao_id, corretor_id FROM producao_corretor"
                    " WHERE chave_origem = :k"
                ),
                {"k": chave},
            ).all()
        )
        assert por_importacao == {antiga: None, p: w1}
        # de-para resolve a ambiguidade em importações futuras (W1 está na união)
        futura = nova_previa(conn, referencia=date(2026, 11, 22))
        linhas_mapa(conn, futura, [prefixo[:32], "Ficticia Sem Cadastro"])
        assert preparar(conn, futura) == {1: "sem_candidato"}
        conn.execute(
            text("SELECT producao_vincular('FICTICIA SEM CADASTRO', :x, '{}')"),
            {"x": corretores["x"]},
        )
        assert preparar(conn, futura) == {}  # de-para com união vazia vale
    # corretor cadastrado depois com o mesmo nome: o de-para manual continua valendo (spec 042)
    with owner_engine.begin() as conn:
        carteira.inserir_corretor(
            conn, tenant, equipe["comercial"].id, "500000005", nome="Ficticia Sem Cadastro"
        )
    with app_engine.begin() as conn:
        entrar(conn, equipe["administrativo"])
        assert preparar(conn, futura) == {}
        assert (
            erro_sql(
                conn, "SELECT producao_vincular('minúscula', :x, '{}')", {"x": corretores["x"]}
            )
            == "CR422"
        )
    with owner_engine.connect() as conn:
        detalhe = conn.execute(
            text("SELECT detalhe FROM auditoria_producao WHERE alvo = :w"), {"w": w1}
        ).scalar_one()
    assert detalhe["linhas"] == 1 and detalhe["importacoes"] == [str(p)]
    assert detalhe["corretores_anteriores"] == [None] and detalhe["depara_anterior"] is None


# --- migração ---


@pytest.fixture
def sem_conexoes_do_app(app_engine: Engine, limpa_auth: None) -> Iterator[None]:
    app_engine.dispose()
    yield
    # a migração recria views/enums: planos preparados nas conexões do app (get_engine,
    # que serve as rotas dos testes seguintes) falham com "cached plan must not change result type"
    app_engine.dispose()
    get_engine().dispose()


@pytest.mark.usefixtures("sem_conexoes_do_app")
def test_migracao_desce_e_sobe() -> None:
    exige_crm_auth()  # 0005 exige o papel crm_auth
    for alvo in (("downgrade", "0003"), ("upgrade", "head")):
        subprocess.run(["alembic", *alvo], cwd=BACKEND, check=True, capture_output=True)


def test_coletas_rls_entre_tenants(app_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    gestor, outro = equipe["gestor"], equipe["gestor_t2"]
    inserir = """
        INSERT INTO coletas_bradesco (tenant_id, pedido_por)
        VALUES (:t, :u) RETURNING id
    """
    with app_engine.begin() as app:
        entrar(app, gestor)
        id_coleta = app.execute(text(inserir), {"t": gestor.tenant, "u": gestor.id}).scalar_one()
        entrar(app, outro)
        assert app.execute(text("SELECT id FROM coletas_bradesco")).all() == []
        assert erro_sql(app, inserir, {"t": gestor.tenant, "u": outro.id}) == "42501"
        assert erro_sql(app, inserir, {"t": outro.tenant, "u": gestor.id}) == "42501"
        propria = app.execute(text(inserir), {"t": outro.tenant, "u": outro.id}).scalar_one()
        assert app.execute(text("SELECT id FROM coletas_bradesco")).scalars().all() == [propria]
        entrar(app, gestor)
        assert app.execute(text("SELECT id FROM coletas_bradesco")).scalars().all() == [id_coleta]
        entrar(app, equipe["comercial"])
        assert app.execute(text("SELECT id FROM coletas_bradesco")).all() == []
        assert erro_sql(app, inserir, {"t": gestor.tenant, "u": equipe["comercial"].id}) == "42501"
