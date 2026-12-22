"""Spec 011 no banco (migração 0008): leitura ampla para internos (Q21), edição por carteira e
decisões só do gestor (Q22), as 13 seguradoras no catálogo global do portal (Q25), anonimização
e reversão exata à 0007. Só dados fictícios."""

import subprocess
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

import tests.test_carteira_db as carteira
import tests.test_portal_db as portal
from app.base_corretores.importador import inserir_revisao
from tests.conftest import criar_inquilino, criar_usuario

BACKEND = Path(__file__).resolve().parents[2]
Pessoa = carteira.Pessoa
contexto = carteira.contexto
SEGURADORAS = [
    "Bradesco", "Suhai", "Ezze", "Excelsior", "Justos", "Mapfre", "Pottencial",
    "Darwin", "Sompo", "Youse", "Zurich", "Axa", "MetLife",
]  # fmt: skip


@pytest.fixture
def equipe(owner_engine: Engine, tenant: uuid.UUID) -> dict[str, Pessoa]:
    return {
        nome: Pessoa(owner_engine, tenant, f"{nome}@exemplo.test", papel)
        for nome, papel in (
            ("comercial", "comercial"),
            ("comercial_b", "comercial"),
            ("administrativo", "administrativo"),
            ("gestor", "gestor"),
        )
    }


@pytest.fixture
def base(
    app_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, equipe: dict[str, Pessoa]
) -> dict[str, Any]:
    """X do comercial, Y do comercial_b; Mapfre do catálogo; um item de revisão, um alias e
    uma solicitação de inativação sobre Y (gravados como crm_owner, como o importador);
    o usuário corretor da equipe fica vinculado a Y."""
    ids: dict[str, Any] = {}
    for nome, quem, doc in (("x", "comercial", "100000001"), ("y", "comercial_b", "200000002")):
        with app_engine.begin() as conn:
            contexto(conn, tenant, equipe[quem].token)
            ids[nome] = carteira.inserir_corretor(conn, tenant, equipe[quem].id, doc)
    # usuário do portal (spec 010) vinculado a Y: nem as linhas de Y ele lê nas tabelas internas
    equipe["corretor"] = Pessoa(
        owner_engine, tenant, "corretor@exemplo.test", "corretor", corretor_id=ids["y"]
    )
    with owner_engine.begin() as conn:
        ids["mapfre"] = "mapfre"
        p = {"t": tenant, "y": ids["y"], "s": ids["mapfre"], "g": equipe["gestor"].id}
        ids["revisao"] = conn.execute(
            text(
                "INSERT INTO fila_revisao (tenant_id, tipo, corretor_id, payload)"
                " VALUES (:t, 'match_nome', :y, '{\"nome\": \"Fictício\"}') RETURNING id"
            ),
            p,
        ).scalar_one()
        ids["alias"] = conn.execute(
            text(
                "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo,"
                " nome_na_seguradora, corretor_id) VALUES (:t, :s, 'C1', 'FICTICIO', :y)"
                " RETURNING id"
            ),
            p,
        ).scalar_one()
        ids["inativacao"] = conn.execute(
            text(
                "INSERT INTO solicitacoes_inativacao (tenant_id, corretor_id, motivo, criado_por)"
                " VALUES (:t, :y, 'Baixada na Receita', :g) RETURNING id"
            ),
            p,
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO procedencia_campos (tenant_id, corretor_id, campo, valor_hash, fonte)"
                " VALUES (:t, :y, 'cidade', 'abc', 'planilha')"
            ),
            p,
        )
    return ids


def executar(app_engine: Engine, pessoa: Pessoa, sql: str, **params: Any) -> Any:
    with app_engine.begin() as conn:
        contexto(conn, pessoa.tenant, pessoa.token)
        return conn.execute(text(sql), params)


def sqlstate_de(app_engine: Engine, pessoa: Pessoa, sql: str, **params: Any) -> str | None:
    with pytest.raises(DBAPIError) as erro:
        executar(app_engine, pessoa, sql, **params)
    return carteira.sqlstate(erro)


VINCULAR = (
    "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora, fonte)"
    " VALUES (:t, :c, :s, 'manual')"
)
CONTATO = (
    "INSERT INTO contatos_corretor (tenant_id, corretor_id, nome, telefone)"
    " VALUES (:t, :c, 'Contato Fictício', '27900000000') RETURNING id"
)
NOVAS = (
    "vinculos_seguradora",
    "aliases_seguradora",
    "contatos_corretor",
    "fila_revisao",
    "solicitacoes_inativacao",
    "procedencia_campos",
)


def contagens(conn: Connection) -> dict[str, int]:
    return {t: conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in NOVAS}


def test_comercial_ve_corretor_de_outro(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    base: dict[str, Any],
) -> None:
    executar(app_engine, equipe["comercial_b"], VINCULAR, t=tenant, c=base["y"], s=base["mapfre"])
    executar(app_engine, equipe["comercial_b"], CONTATO, t=tenant, c=base["y"])
    esperado = dict.fromkeys(NOVAS, 1)
    for papel in ("comercial", "administrativo", "gestor"):
        with app_engine.begin() as conn:
            contexto(conn, tenant, equipe[papel].token)
            assert carteira.ids_visiveis(conn) == {base["x"], base["y"]}, papel
            assert contagens(conn) == esperado, papel
            assert conn.execute(text("SELECT count(*) FROM interacoes_corretor")).scalar_one() == 0
    # papel externo, outro inquilino e papel forjado: nada
    outro = criar_inquilino(owner_engine, "Outro")
    gestor_outro = Pessoa(owner_engine, outro, "gestor@outro.test", "gestor")
    for pessoa, tenant_ctx in ((equipe["corretor"], tenant), (gestor_outro, outro)):
        with app_engine.begin() as conn:
            contexto(conn, tenant_ctx, pessoa.token)
            conn.execute(text("SELECT set_config('app.papel', 'gestor', true)"))
            assert carteira.ids_visiveis(conn) == set()
            assert set(contagens(conn).values()) == {0}
    with app_engine.begin() as conn:  # sessão do outro inquilino com app.tenant forjado
        contexto(conn, tenant, gestor_outro.token)
        assert carteira.ids_visiveis(conn) == set()
        assert set(contagens(conn).values()) == {0}


def test_comercial_nao_edita_cadastro_de_outro(
    app_engine: Engine, tenant: uuid.UUID, equipe: dict[str, Pessoa], base: dict[str, Any]
) -> None:
    com = equipe["comercial"]
    editar = "UPDATE corretores SET cidade = 'Serra', intervalo_visita_dias = 30 WHERE id = :id"
    assert sqlstate_de(app_engine, com, editar, id=base["y"]) == "42501"
    assert executar(app_engine, com, editar, id=base["x"]).rowcount == 1
    v = {"t": tenant, "s": base["mapfre"]}
    assert sqlstate_de(app_engine, com, VINCULAR, c=base["y"], **v) == "42501"
    executar(app_engine, com, VINCULAR, c=base["x"], **v)
    executar(app_engine, equipe["administrativo"], VINCULAR, c=base["y"], **v)
    verificar = (
        "UPDATE vinculos_seguradora SET status_verificado = 'cadastrado' WHERE corretor_id = :c"
    )
    assert sqlstate_de(app_engine, com, verificar, c=base["y"]) == "42501"
    assert executar(app_engine, com, verificar, c=base["x"]).rowcount == 1
    # verificado_por só pode ser quem grava
    forjar = "UPDATE vinculos_seguradora SET verificado_por = :u WHERE corretor_id = :c"
    assert sqlstate_de(app_engine, com, forjar, u=equipe["gestor"].id, c=base["x"]) == "42501"
    assert executar(app_engine, equipe["gestor"], editar, id=base["y"]).rowcount == 1
    # origem, *_receita e susep_* só pelo importador
    for coluna in ("origem = 'planilha'", "situacao_receita = 'ATIVA'", "susep_situacao = 'x'"):
        erro = sqlstate_de(app_engine, equipe["gestor"], f"UPDATE corretores SET {coluna}")
        assert erro == "42501", coluna
    assert sqlstate_de(app_engine, com, "DELETE FROM vinculos_seguradora") == "42501"


def test_app_nao_forja_procedencia_do_vinculo(
    app_engine: Engine, tenant: uuid.UUID, equipe: dict[str, Pessoa], base: dict[str, Any]
) -> None:
    com = equipe["comercial"]
    v = {"t": tenant, "c": base["x"], "s": base["mapfre"]}
    planilha = VINCULAR.replace("'manual'", "'planilha'")
    assert sqlstate_de(app_engine, com, planilha, **v) == "42501"
    com_status = (
        "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora, fonte,"
        " status_planilha) VALUES (:t, :c, :s, 'manual', 'cadastrado')"
    )
    assert sqlstate_de(app_engine, com, com_status, **v) == "42501"
    executar(app_engine, com, VINCULAR, **v)
    with app_engine.begin() as conn:
        contexto(conn, tenant, com.token)
        status = conn.execute(
            text("SELECT status_planilha::text FROM vinculos_seguradora WHERE corretor_id = :c"), v
        ).scalar_one()
    assert status == "nao_verificado"
    for sql in (
        "UPDATE vinculos_seguradora SET status_planilha = 'cadastrado' WHERE corretor_id = :c",
        "UPDATE vinculos_seguradora SET fonte = 'portal' WHERE corretor_id = :c",
    ):
        with pytest.raises(DBAPIError, match="permission denied|row-level security") as erro:
            executar(app_engine, com, sql, c=base["x"])
        assert carteira.sqlstate(erro) == "42501", sql


def test_comercial_registra_interacao_e_contato_em_outro(
    app_engine: Engine, tenant: uuid.UUID, equipe: dict[str, Pessoa], base: dict[str, Any]
) -> None:
    com = equipe["comercial"]
    interagir = carteira.INTERAGIR.format(c="", v="")
    autor = executar(app_engine, com, interagir, t=tenant, id=base["y"]).scalar_one()
    assert autor == com.id
    contato = executar(app_engine, com, CONTATO, t=tenant, c=base["y"]).scalar_one()
    alterar = "UPDATE contatos_corretor SET principal = true WHERE id = :id"
    assert executar(app_engine, equipe["comercial_b"], alterar, id=contato).rowcount == 1
    assert sqlstate_de(app_engine, equipe["corretor"], CONTATO, t=tenant, c=base["y"]) == "42501"
    mover = "UPDATE contatos_corretor SET corretor_id = :c WHERE id = :id"
    assert sqlstate_de(app_engine, com, mover, c=base["x"], id=contato) == "42501"


def test_comercial_nao_ve_dados_bancarios(
    app_engine: Engine, equipe: dict[str, Pessoa], base: dict[str, Any]
) -> None:
    com = equipe["comercial"]
    for c in (base["x"], base["y"]):
        assert sqlstate_de(app_engine, com, "SELECT * FROM dados_bancarios_ler(:c)", c=c) == "42501"
    for tabela in ("corretor_dados_bancarios", "auditoria_dados_bancarios"):
        assert sqlstate_de(app_engine, com, f"SELECT * FROM {tabela}") == "42501"


def test_comercial_nao_decide_revisao(
    app_engine: Engine, tenant: uuid.UUID, equipe: dict[str, Pessoa], base: dict[str, Any]
) -> None:
    decidir = (
        "UPDATE fila_revisao SET decisao = 'aprovar', resolvido_por = :u, resolvido_em = now()"
        " WHERE id = :id"
    )
    aprovar = "UPDATE aliases_seguradora SET status_revisao = 'aprovado' WHERE id = :id"
    inativar = (
        "UPDATE solicitacoes_inativacao SET status = 'aprovada', decidido_por = :u,"
        " decidido_em = now() WHERE id = :id"
    )
    for papel in ("comercial", "comercial_b", "administrativo"):
        p = equipe[papel]
        assert sqlstate_de(app_engine, p, decidir, u=p.id, id=base["revisao"]) == "42501", papel
        assert sqlstate_de(app_engine, p, aprovar, id=base["alias"]) == "42501", papel
        assert sqlstate_de(app_engine, p, inativar, u=p.id, id=base["inativacao"]) == ("42501"), (
            papel
        )
    g = equipe["gestor"]
    # gestor não decide em nome de outro
    assert sqlstate_de(app_engine, g, decidir, u=equipe["comercial"].id, id=base["revisao"]) == (
        "42501"
    )
    assert executar(app_engine, g, decidir, u=g.id, id=base["revisao"]).rowcount == 1
    # decisão é final: segunda decisão no item resolvido não pega linha
    redecidir = "UPDATE fila_revisao SET decisao = 'ignorar' WHERE id = :id"
    assert executar(app_engine, g, redecidir, id=base["revisao"]).rowcount == 0
    assert executar(app_engine, g, aprovar, id=base["alias"]).rowcount == 1
    outro = equipe["comercial"].id
    assert sqlstate_de(app_engine, g, inativar, u=outro, id=base["inativacao"]) == "42501"
    assert executar(app_engine, g, inativar, u=g.id, id=base["inativacao"]).rowcount == 1
    reabrir = "UPDATE solicitacoes_inativacao SET status = 'pendente' WHERE id = :id"
    assert executar(app_engine, g, reabrir, id=base["inativacao"]).rowcount == 0
    # inserir na fila, alias, seguradora e procedência é só do importador (crm_owner)
    for sql in (
        "INSERT INTO fila_revisao (tenant_id, tipo) VALUES (:t, 'sem_cnpj')",
        "INSERT INTO seguradoras (codigo, nome) VALUES ('nova', 'Nova')",
        "UPDATE seguradoras SET ordem = NULL",
        "INSERT INTO procedencia_campos (tenant_id, corretor_id, campo, valor_hash, fonte)"
        " VALUES (:t, gen_random_uuid(), 'nome', 'h', 'planilha')",
        "UPDATE procedencia_campos SET valor_hash = 'x'",
        "SELECT last_value FROM fila_revisao_id_seq",
    ):
        assert sqlstate_de(app_engine, g, sql, t=tenant) == "42501", sql


def test_13_seguradoras_no_catalogo_global(owner_engine: Engine) -> None:
    """Q25: a 0008 só acrescenta ao catálogo da 0007 (codigo = nome em minúsculas)."""
    with owner_engine.connect() as conn:
        linhas = conn.execute(
            text("SELECT codigo, nome FROM seguradoras WHERE ordem IS NOT NULL ORDER BY ordem")
        ).all()
        assert [tuple(r) for r in linhas] == [(n.lower(), n) for n in SEGURADORAS]


def test_anonimizacao_cobre_tabelas_novas(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    base: dict[str, Any],
) -> None:
    executar(app_engine, equipe["comercial"], CONTATO, t=tenant, c=base["y"])
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE corretores SET etapa = 'perdido', grupo_economico = 'Grupo Fictício',"
                " razao_social_receita = 'Razão Fictícia' WHERE id = :y"
            ),
            base,
        )
        conn.execute(
            text("UPDATE corretores SET fim_parceria_em = current_date - 800 WHERE id = :y"), base
        )
        assert conn.execute(text("SELECT corretores_anonimizar_vencidos()")).scalar_one() == 1
        # Y é PF: CPF é dado pessoal, não fica hash recuperável (PJ: ver test_importador_db)
        assert conn.execute(
            text("SELECT tipo::text, documento, documento_hash FROM corretores WHERE id = :y"),
            base,
        ).one() == ("pf", None, None)
        linha = conn.execute(
            text(
                "SELECT c.grupo_economico, c.razao_social_receita,"
                " (SELECT count(*) FROM contatos_corretor k WHERE k.corretor_id = c.id),"
                " (SELECT count(*) FROM procedencia_campos p WHERE p.corretor_id = c.id),"
                " (SELECT a.nome_na_seguradora FROM aliases_seguradora a"
                "  WHERE a.corretor_id = c.id),"
                " (SELECT f.payload FROM fila_revisao f WHERE f.corretor_id = c.id)"
                " FROM corretores c WHERE c.id = :y"
            ),
            base,
        ).one()
    # payload vira marca sem dado pessoal (o id mantém os itens distintos no índice único)
    assert tuple(linha) == (None, None, 0, 0, None, {"anonimizado": base["revisao"]})
    erro = sqlstate_de(app_engine, equipe["gestor"], CONTATO, t=tenant, c=base["y"])
    assert erro in {"CR409", "42501"}  # trigger (CR409) antes da RLS


def test_app_nao_le_colunas_da_0008_do_catalogo(
    app_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa], base: dict[str, Any]
) -> None:
    """crm_app (todos os papéis, inclusive corretor) lê codigo/nome e a ordem (0008a, lista da
    base); as outras 3 colunas da 0008 são lidas só pelo crm_owner (relatórios)."""
    for pessoa in equipe.values():
        assert executar(app_engine, pessoa, "SELECT codigo, nome, ordem FROM seguradoras").all()
        for col in ("tem_exportacao", "tem_api", "url_portal"):
            assert sqlstate_de(app_engine, pessoa, f"SELECT {col} FROM seguradoras") == "42501"
    assert "corretor" in equipe
    with owner_engine.connect() as conn:
        ordem = conn.execute(text("SELECT ordem FROM seguradoras WHERE codigo = 'mapfre'"))
        assert ordem.scalar_one() == 6


@pytest.fixture
def sem_conexoes_do_app(app_engine: Engine, limpa_auth: None) -> Iterator[None]:
    app_engine.dispose()  # a conexão ociosa do pool não segura lock no DROP
    yield
    app_engine.dispose()


def politica(owner_engine: Engine, nome: str) -> str:
    with owner_engine.connect() as conn:
        qual: str = conn.execute(
            text("SELECT qual FROM pg_policies WHERE policyname = :n"), {"n": nome}
        ).scalar_one()
    return qual


# Além do _snapshot do portal (políticas, grants, visões, funções por md5, índices): gatilhos,
# colunas, restrições, enums e as linhas do catálogo de seguradoras.
ESTADO_EXTRA_SQL = (
    "SELECT 'trg', format('%s|%s', tgrelid::regclass, pg_get_triggerdef(oid)) FROM pg_trigger"
    " WHERE NOT tgisinternal"
    " UNION ALL SELECT 'coluna', format('%s|%s|%s|%s|%s', table_name, column_name, data_type,"
    " is_nullable, column_default) FROM information_schema.columns WHERE table_schema = 'public'"
    " UNION ALL SELECT 'con', format('%s|%s|%s', conrelid::regclass, conname,"
    " pg_get_constraintdef(oid)) FROM pg_constraint WHERE connamespace = 'public'::regnamespace"
    " UNION ALL SELECT 'enum', format('%s|%s', t.typname, string_agg(e.enumlabel, ','"
    " ORDER BY e.enumsortorder)) FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid"
    " GROUP BY t.typname"
    " UNION ALL SELECT 'seg', format('%s|%s', codigo, nome) FROM seguradoras"
)


def estado(owner_engine: Engine) -> set[tuple[str, str]]:
    with owner_engine.connect() as conn:
        extra = {(a, b) for a, b in conn.execute(text(ESTADO_EXTRA_SQL))}
    return portal._snapshot(owner_engine) | extra


def alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["alembic", *args], cwd=BACKEND, capture_output=True, text=True)


@pytest.mark.usefixtures("sem_conexoes_do_app")
def test_downgrade_restaura_a_0007_exatamente(owner_engine: Engine, tenant: uuid.UUID) -> None:
    """Estado da 0007 recém-aplicada == estado após subir a 0008 e descer de novo."""
    assert alembic("downgrade", "0006").returncode == 0
    assert alembic("upgrade", "0009").returncode == 0
    so_portal = estado(owner_engine)
    assert alembic("upgrade", "head").returncode == 0
    assert "responsavel_id" not in politica(owner_engine, "corretores_ver")
    assert "responsavel_id" in politica(owner_engine, "producao_corretor_ver")

    # produção importada de seguradora trazida pela 0008: recusa sem efeito, antes de mudar nada
    gestor = criar_usuario(owner_engine, tenant, "g@exemplo.test", "gestor")
    with owner_engine.begin() as conn:
        portal.lote(conn, tenant, gestor, "mapa_pdf", portal.REF, seguradora="mapfre")
    # cada migração na sua transação: a 0008a desce antes da recusa da 0008
    assert alembic("downgrade", "0008").returncode == 0
    antes_da_recusa = estado(owner_engine)
    recusa = alembic("downgrade", "0009")
    assert recusa.returncode != 0 and "recusado" in recusa.stderr
    assert alembic("current").stdout.startswith("0008")
    assert estado(owner_engine) == antes_da_recusa
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM importacoes_producao WHERE seguradora = 'mapfre'"))

    assert alembic("downgrade", "0009").returncode == 0
    assert estado(owner_engine) == so_portal
    assert alembic("upgrade", "head").returncode == 0


@pytest.mark.usefixtures("sem_conexoes_do_app")
def test_downgrade_upgrade(owner_engine: Engine) -> None:
    assert alembic("downgrade", "0009").returncode == 0
    assert "responsavel_id" in politica(owner_engine, "corretores_ver")
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT to_regclass('vinculos_seguradora')")).scalar_one() is None
        colunas = conn.execute(
            text(
                "SELECT count(*) FROM information_schema.columns WHERE"
                " (table_name, column_name) IN (('corretores', 'documento_hash'),"
                " ('usuarios', 'sistema'), ('seguradoras', 'ordem'), ('seguradoras', 'tem_api'))"
            )
        ).scalar_one()
        assert colunas == 0
        # o catálogo do portal fica; só as linhas que a 0008 trouxe saem
        codigos = set(conn.execute(text("SELECT codigo FROM seguradoras")).scalars())
        assert "bradesco" in codigos
        assert not codigos & {n.lower() for n in SEGURADORAS[1:]}
    assert alembic("upgrade", "head").returncode == 0
    assert "responsavel_id" not in politica(owner_engine, "corretores_ver")
    assert "responsavel_id" in politica(owner_engine, "producao_corretor_ver")


def test_usuario_de_sistema_nao_vira_login(owner_engine: Engine, tenant: uuid.UUID) -> None:
    """Nem o dono troca senha, ativo, papel ou e-mail de usuário de sistema (CR409)."""
    with owner_engine.begin() as conn:
        sistema = conn.execute(
            text(
                "INSERT INTO usuarios (tenant_id, email, nome, papel, senha_hash, sistema)"
                " VALUES (:t, 'a-distribuir+x@sistema.invalid', 'A distribuir', 'comercial',"
                " '!sem-login', true) RETURNING id"
            ),
            {"t": tenant},
        ).scalar_one()
    for mudanca in (
        "senha_hash = NULL",
        "ativo = false",
        "papel = 'gestor'",
        "email = 'outro@exemplo.test'",
        "sistema = false",
    ):
        with pytest.raises(DBAPIError) as erro, owner_engine.begin() as conn:
            conn.execute(text(f"UPDATE usuarios SET {mudanca} WHERE id = :u"), {"u": sistema})
        assert carteira.sqlstate(erro) == "CR409", mudanca
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE usuarios SET nome = 'A distribuir (ES)' WHERE id = :u"), {"u": sistema}
        )


@pytest.mark.usefixtures("sem_conexoes_do_app")
def test_0008a_desce_e_sobe_exatamente(owner_engine: Engine) -> None:
    """0008a desce à 0008 exata (a função de 7 argumentos volta) e sobe de novo."""
    assert alembic("downgrade", "0008").returncode == 0
    na_0008 = estado(owner_engine)
    assert any("revisao_gravar_vinculo(bigint,uuid,text," in b for _, b in na_0008)
    assert alembic("upgrade", "head").returncode == 0
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT to_regprocedure('revisao_desfazer(bigint)')")).scalar()
    assert alembic("downgrade", "0008").returncode == 0
    assert estado(owner_engine) == na_0008
    assert alembic("upgrade", "head").returncode == 0


@pytest.mark.usefixtures("sem_conexoes_do_app")
def test_downgrade_da_0008_preserva_seguradora_que_ja_existia(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    """Suhai cadastrada para o portal antes da 0008 (com produção): a 0008 só lhe dá ordem e o
    downgrade não a apaga nem se recusa por ela."""
    assert alembic("downgrade", "0009").returncode == 0
    gestor = criar_usuario(owner_engine, tenant, "g@exemplo.test", "gestor")
    with owner_engine.begin() as conn:
        conn.execute(text("INSERT INTO seguradoras (codigo, nome) VALUES ('suhai', 'Suhai')"))
        portal.lote(conn, tenant, gestor, "mapa_pdf", portal.REF, seguradora="suhai")
    try:
        assert alembic("upgrade", "head").returncode == 0
        with owner_engine.connect() as conn:
            registradas = set(
                conn.execute(text("SELECT codigo FROM _seguradoras_da_0008")).scalars()
            )
        assert "suhai" not in registradas and "mapfre" in registradas
        assert alembic("downgrade", "0009").returncode == 0
        with owner_engine.connect() as conn:
            codigos = set(conn.execute(text("SELECT codigo FROM seguradoras")).scalars())
        assert codigos == {"bradesco", "suhai"}
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DELETE FROM importacoes_producao WHERE seguradora = 'suhai'"))
            if alembic("current").stdout.startswith("0009"):
                conn.execute(text("DELETE FROM seguradoras WHERE codigo = 'suhai'"))
        assert alembic("upgrade", "head").returncode == 0


@pytest.mark.usefixtures("sem_conexoes_do_app")
def test_0008a_recusa_fila_repetida_sem_apagar(owner_engine: Engine, tenant: uuid.UUID) -> None:
    assert alembic("downgrade", "0008").returncode == 0
    repetir = (
        "INSERT INTO fila_revisao (tenant_id, tipo, payload)"
        " VALUES (:t, 'sem_cnpj', CAST(:p AS jsonb))"
    )
    with owner_engine.begin() as conn:
        for linha in (2, 3):  # mesma chave: só a linha difere
            conn.execute(text(repetir), {"t": tenant, "p": f'{{"nome": "X", "linha": {linha}}}'})
    recusa = alembic("upgrade", "head")
    assert recusa.returncode != 0 and "sem_cnpj: 1" in recusa.stderr
    assert alembic("current").stdout.split()[0] == "0008"
    with owner_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM fila_revisao")).scalar_one() == 2
        conn.execute(text("DELETE FROM fila_revisao WHERE payload->>'linha' = '3'"))
    assert alembic("upgrade", "head").returncode == 0


def test_fila_unica_entre_conexoes_concorrentes(owner_engine: Engine, tenant: uuid.UUID) -> None:
    """Duas cargas ao mesmo tempo: a segunda espera a primeira e não duplica o item."""
    payload = {"nome": "Fictício", "linha": 1}
    resultados: list[bool] = []
    with owner_engine.connect() as primeira:
        primeira.begin()
        assert inserir_revisao(primeira, tenant, "sem_cnpj", None, payload)

        def segunda() -> None:
            with owner_engine.begin() as conn:
                resultados.append(
                    inserir_revisao(conn, tenant, "sem_cnpj", None, {**payload, "linha": 9})
                )

        t = threading.Thread(target=segunda)
        t.start()
        t.join(1)
        assert t.is_alive()  # bloqueada no índice único até a primeira terminar
        primeira.commit()
    t.join(10)
    assert resultados == [False]
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM fila_revisao")).scalar_one() == 1


def test_ativo_sem_numero_susep_so_com_situacao_ativa(
    owner_engine: Engine, base: dict[str, Any]
) -> None:
    """Q31: etapa ativo aceita SUSEP sem número se o cadastro oficial diz Ativo."""
    mudar = "UPDATE corretores SET etapa = 'ativo', susep = NULL, susep_situacao = :s WHERE id = :x"
    for situacao in ("ATIVO", "Ativo\n", " ativa "):  # espaço/quebra como na consulta crua
        with owner_engine.begin() as conn:
            conn.execute(text(mudar), {"s": situacao, "x": base["x"]})
    with pytest.raises(DBAPIError) as erro, owner_engine.begin() as conn:
        conn.execute(text(mudar), {"s": "SUSPENSO", "x": base["x"]})
    assert carteira.sqlstate(erro) == "23514"


GRAVAR_MANUAL = "SELECT vinculo_gravar_manual(:c, :s, CAST(:st AS status_vinculo))"


def test_vinculo_gravar_manual_por_papel(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    base: dict[str, Any],
) -> None:
    """Q22 na função da tela de cadastro: gestão em qualquer corretor, comercial só nos seus."""
    v = {"s": "mapfre", "st": "cadastrado"}
    com = equipe["comercial"]
    assert sqlstate_de(app_engine, com, GRAVAR_MANUAL, c=base["y"], **v) == "42501"
    assert sqlstate_de(app_engine, equipe["corretor"], GRAVAR_MANUAL, c=base["y"], **v) == "42501"
    executar(app_engine, com, GRAVAR_MANUAL, c=base["x"], **v)
    executar(app_engine, equipe["administrativo"], GRAVAR_MANUAL, c=base["y"], **v)
    executar(app_engine, equipe["gestor"], GRAVAR_MANUAL, c=base["y"], s="mapfre",
             st="em_processo")  # fmt: skip
    with owner_engine.connect() as conn:
        linhas = conn.execute(
            text(
                "SELECT corretor_id, status_planilha::text, status_verificado::text,"
                " fonte::text, verificado_por FROM vinculos_seguradora ORDER BY corretor_id"
            )
        ).all()
    esperado = {
        (base["x"], "nao_verificado", "cadastrado", "manual", com.id),
        (base["y"], "nao_verificado", "em_processo", "manual", equipe["gestor"].id),
    }
    assert {tuple(r) for r in linhas} == esperado
    g = equipe["gestor"]
    assert sqlstate_de(app_engine, g, GRAVAR_MANUAL, c=base["y"], s="inexistente",
                       st="cadastrado") == "CR422"  # fmt: skip
    # corretor de outro inquilino: mesmo erro do "não é meu" (sem oráculo de existência)
    outro = criar_inquilino(owner_engine, "Outro")
    gestor_outro = Pessoa(owner_engine, outro, "gestor@outro.test", "gestor")
    assert sqlstate_de(app_engine, gestor_outro, GRAVAR_MANUAL, c=base["y"], **v) == "42501"
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET anonimizado_em = now(), documento = NULL WHERE id = :y"),
            base,
        )
    assert sqlstate_de(app_engine, g, GRAVAR_MANUAL, c=base["y"], **v) == "CR409"


@pytest.mark.usefixtures("sem_conexoes_do_app")
def test_0008a_downgrade_recusa_ativo_sem_susep(owner_engine: Engine, tenant: uuid.UUID) -> None:
    gestor = criar_usuario(owner_engine, tenant, "c@exemplo.test", "comercial")
    with owner_engine.begin() as conn:
        corretor = carteira.inserir_corretor(
            conn, tenant, gestor, "123456789", etapa="ativo", susep_situacao="ATIVO"
        )
    try:
        recusa = alembic("downgrade", "0008")
        assert recusa.returncode != 0 and "0008a recusado" in recusa.stderr
        assert alembic("current").stdout.split()[0] == "0008a"
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DELETE FROM corretores WHERE id = :c"), {"c": corretor})
        # a 0010 desce na sua transação antes da recusa da 0008a
        assert alembic("upgrade", "head").returncode == 0


@pytest.mark.usefixtures("sem_conexoes_do_app")
def test_downgrade_da_0008_recusa_com_dados(
    owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert alembic("downgrade", "0008").returncode == 0
    with owner_engine.begin() as conn:
        inserir_revisao(conn, tenant, "sem_cnpj", None, {"nome": "X"})
    try:
        recusa = alembic("downgrade", "0009")
        assert recusa.returncode != 0 and "fila_revisao" in recusa.stderr
        assert alembic("current").stdout.split()[0] == "0008"
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        assert alembic("downgrade", "0009").returncode == 0
    finally:
        monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS")
        if alembic("current").stdout.split()[0] == "0008":
            with owner_engine.begin() as conn:
                conn.execute(text("DELETE FROM fila_revisao"))
        assert alembic("upgrade", "head").returncode == 0
