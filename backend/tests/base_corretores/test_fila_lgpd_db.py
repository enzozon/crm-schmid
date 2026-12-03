"""Spec 011b: item ligado ao corretor decidido, auditoria, anonimização, retenção e leitura da
fila por papel/tenant (P2: papéis internos leem tudo; portal e outro tenant, nada). Só dados
fictícios."""

import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

import tests.test_carteira_db as carteira
from app import cli
from tests.base_corretores.test_importador_db import carregar, consultar, corretor
from tests.base_corretores.test_migracao_db import alembic
from tests.base_corretores.test_revisao_db import (
    Pessoa,
    aplicar,
    decidir,
    desfazer,
    fila,
    item,
    sqlstate_desfazer,
    xlsx,
)
from tests.conftest import criar_inquilino
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA

pytestmark = pytest.mark.usefixtures("carga")


@pytest.fixture
def carga(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)


@pytest.fixture
def gestor_p(owner_engine: Engine, tenant: uuid.UUID) -> Pessoa:
    return Pessoa(owner_engine, tenant, "gestora@exemplo.test", "gestor")


def auditoria(owner_engine: Engine, fila_id: int) -> list[Any]:
    return consultar(
        owner_engine,
        "SELECT acao, decisao, corretor_id, usuario_id FROM auditoria_revisao"
        " WHERE fila_id = :f ORDER BY id",
        f=fila_id,
    )


def match(owner_engine: Engine, tenant: uuid.UUID, codigo: str) -> int:
    alfa, beta = (str(corretor(owner_engine, d).id) for d in (ALFA, BETA))
    with owner_engine.begin() as conn:  # o cruzamento deixa o alias pendente junto do item
        conn.execute(
            text(
                "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo,"
                " nome_na_seguradora, confianca, status_revisao)"
                " VALUES (:t, 'mapfre', :cod, 'NOME FICTICIO NA SEGURADORA', 80, 'pendente')"
            ),
            {"t": tenant, "cod": codigo},
        )
    return item(owner_engine, tenant, "match_nome", None, seguradora="Mapfre", codigo=codigo,
                nome_na_seguradora="NOME FICTICIO NA SEGURADORA", pre_aprovar=False,
                candidatos=[{"corretor_id": alfa, "score": 80},
                            {"corretor_id": beta, "score": 70}])  # fmt: skip


def test_aprovar_n_liga_o_item_audita_e_desfazer_solta(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    m = match(owner_engine, tenant, "400")
    beta = corretor(owner_engine, BETA).id
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path, {m: "aprovar:2"})
    assert c["aplicado"] == 1, erros
    assert fila(owner_engine, m).corretor_id == beta
    assert [tuple(r) for r in auditoria(owner_engine, m)] == [
        ("decidir", "aprovar", beta, gestor_p.id)
    ]
    desfazer(app_engine, gestor_p, m)
    f = fila(owner_engine, m)
    assert (f.corretor_id, f.resolvido_em, f.decisao) == (None, None, None)
    assert [tuple(r) for r in auditoria(owner_engine, m)][1] == (
        "desfazer", "aprovar", beta, gestor_p.id,
    )  # fmt: skip


def test_anonimizacao_preserva_posicoes_da_planilha(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    decidido = match(owner_engine, tenant, "410")
    aberto = match(owner_engine, tenant, "411")
    outro_aberto = match(owner_engine, tenant, "412")
    c, erros = decidir(owner_engine, app_engine, gestor_p, tmp_path, {decidido: "aprovar:1"})
    assert c["aplicado"] == 1, erros
    planilha = xlsx(
        owner_engine, tenant, tmp_path, {aberto: "aprovar:2", outro_aberto: "aprovar:1"}
    )
    alfa, beta = (corretor(owner_engine, d).id for d in (ALFA, BETA))
    anonimizar(owner_engine, alfa)
    f = fila(owner_engine, decidido)
    assert f.payload == {"anonimizado": decidido} and f.antes is None and f.depois is None
    a = fila(owner_engine, aberto)
    assert a.resolvido_em is None and a.payload["pre_aprovar"] is False
    assert a.payload["candidatos"] == [
        {"corretor_id": None, "score": None},
        {"corretor_id": str(beta), "score": 70},
    ]
    erros = []
    assert aplicar(app_engine, gestor_p, planilha, erros)["aplicado"] == 1
    assert fila(owner_engine, aberto).corretor_id == beta
    assert [codigo for _, codigo in erros] == ["corretor_indisponivel"]
    assert fila(owner_engine, outro_aberto).resolvido_em is None


def test_anonimizacao_preserva_chaves_de_contatos_distintos(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    ids = [corretor(owner_engine, doc).id for doc in (ALFA, BETA)]
    contatos = [
        item(
            owner_engine,
            tenant,
            "contato_sem_corretor",
            None,
            contato="Contato Fictício",
            telefone="(11) 90000-0000",
            candidatos=[str(cid)],
        )  # fmt: skip
        for cid in ids
    ]
    for cid in ids:
        anonimizar(owner_engine, cid)
    for contato in contatos:
        assert fila(owner_engine, contato).payload["candidatos"] == [None]


def anonimizar(owner_engine: Engine, corretor_id: uuid.UUID) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET etapa = 'perdido' WHERE id = :c"), {"c": corretor_id}
        )
        conn.execute(
            text("UPDATE corretores SET fim_parceria_em = current_date - 800 WHERE id = :c"),
            {"c": corretor_id},
        )
        assert conn.execute(text("SELECT corretores_anonimizar_vencidos()")).scalar_one() == 1


@pytest.mark.parametrize(
    ("decisao", "codigo"),
    [
        ("trocar:123.456.789-09", None),
        ("trocar:12345678901234", "trocar"),
        ("aprovar:12345678909", "aprovar"),
        ("contato@exemplo.test (11) 90000-0000", None),
    ],
)
def test_auditoria_grava_somente_codigo(
    owner_engine: Engine, tenant: uuid.UUID, gestor_p: Pessoa, decisao: str, codigo: str | None
) -> None:
    m = match(owner_engine, tenant, "413")
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE fila_revisao SET decisao = :d, resolvido_por = :u, resolvido_em = now()"
                " WHERE id = :f"
            ),
            {"d": decisao, "u": gestor_p.id, "f": m},  # fmt: skip
        )
        conn.execute(
            text(
                "UPDATE fila_revisao SET decisao = NULL, resolvido_por = NULL,"
                " resolvido_em = NULL WHERE id = :f"
            ),
            {"f": m},  # fmt: skip
        )
    assert [(r.acao, r.decisao) for r in auditoria(owner_engine, m)] == [
        ("lote", codigo),
        ("desfazer", codigo),
    ]


def migrar(*args: str) -> None:
    resultado = alembic(*args)
    assert resultado.returncode == 0, resultado.stderr


def test_0010_upgrade_downgrade_com_fila_e_alias_reatribuido(
    owner_engine: Engine, tenant: uuid.UUID, gestor_p: Pessoa
) -> None:
    aberto = match(owner_engine, tenant, "414")
    historico = match(owner_engine, tenant, "415")
    ambiguo = match(owner_engine, tenant, "416")
    expirado = item(owner_engine, tenant, "sem_cnpj", None, nome="Fictício")
    alfa, beta = (corretor(owner_engine, d).id for d in (ALFA, BETA))
    migrar("downgrade", "0008a")
    try:
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE aliases_seguradora SET corretor_id = :c, status_revisao = 'aprovado'"
                    " WHERE tenant_id = :t AND codigo IN ('415', '416')"
                ),
                {"c": beta, "t": tenant},
            )
            conn.execute(
                text(
                    "UPDATE fila_revisao SET decisao = 'aprovar:1', resolvido_por = :u,"
                    " resolvido_em = now() WHERE id IN (:h, :a)"
                ),
                {"u": gestor_p.id, "h": historico, "a": ambiguo},
            )
            conn.execute(
                text(
                    "UPDATE fila_revisao SET depois = jsonb_build_object('alias',"
                    " jsonb_build_object('corretor_id', CAST(:c AS uuid),"
                    " 'status_revisao', 'aprovado')) WHERE id = :f"
                ),
                {"c": alfa, "f": historico},
            )
        migrar("upgrade", "0010")
        assert fila(owner_engine, historico).corretor_id == alfa
        assert fila(owner_engine, ambiguo).corretor_id is None
        anonimizar(owner_engine, beta)
        assert fila(owner_engine, historico).payload["codigo"] == "415"
        assert fila(owner_engine, ambiguo).payload == {"anonimizado": ambiguo}

        with pytest.raises(DBAPIError) as erro, owner_engine.begin() as conn:
            conn.execute(text("UPDATE fila_revisao SET resolvido_por = :u WHERE id = :f"),
                         {"u": gestor_p.id, "f": aberto})  # fmt: skip
        assert carteira.sqlstate(erro) == "23514"
        with owner_engine.begin() as conn:
            conn.execute(text("UPDATE fila_revisao SET criado_em = now() - interval '2 years'"
                              " WHERE id = :f"), {"f": expirado})  # fmt: skip
            conn.execute(text("SELECT fila_revisao_expurgar()"))
        assert fila(owner_engine, expirado).decisao == "expirado"

        migrar("downgrade", "0008a")
        assert fila(owner_engine, aberto).resolvido_por is None
        assert fila(owner_engine, historico).resolvido_por == gestor_p.id
        assert not consultar(owner_engine, "SELECT id FROM fila_revisao WHERE id = :f", f=expirado)
    finally:
        migrar("upgrade", "0010")


def test_desfazer_recusa_corretor_anonimizado(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa,
) -> None:  # fmt: skip
    m = match(owner_engine, tenant, "420")
    decidir(owner_engine, app_engine, gestor_p, tmp_path, {m: "aprovar:2"})
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET anonimizado_em = now(), documento = NULL WHERE id = :c"),
            {"c": corretor(owner_engine, BETA).id},
        )
    with pytest.raises(DBAPIError) as erro:
        desfazer(app_engine, gestor_p, m)
    assert carteira.sqlstate(erro) == "CR409"
    assert "corretor anonimizado" in str(erro.value.orig)


def test_retencao_90_dias_1_ano_e_2_anos(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, tmp_path: Path,
    gestor_p: Pessoa, capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    m = match(owner_engine, tenant, "430")
    decidir(owner_engine, app_engine, gestor_p, tmp_path, {m: "aprovar:2"})
    velho = item(owner_engine, tenant, "contato_sem_corretor", None,
                 telefone="(11) 90000-0000", contato="Contato Ficticio")  # fmt: skip
    novo = item(owner_engine, tenant, "contato_sem_corretor", None,
                telefone="(11) 90000-0001", contato="Outro Ficticio")  # fmt: skip
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE fila_revisao SET resolvido_em = now() - interval '91 days'"
                          " WHERE id = :f"), {"f": m})  # fmt: skip
        conn.execute(text("UPDATE fila_revisao SET criado_em = now() - interval '366 days'"
                          " WHERE id = :f"), {"f": velho})  # fmt: skip
    # mesmo sem o expurgo rodar, o prazo de 90 dias já vale
    assert sqlstate_desfazer(app_engine, gestor_p, m) == "CR409"
    assert cli.main(["expurgar-fila-revisao"]) == 0
    saida = capsys.readouterr().out
    assert saida.startswith("Itens da fila de revisão expurgados: ") and "9000" not in saida
    f = fila(owner_engine, m)
    assert f.antes is None and f.depois is None and f.payload["codigo"] == "430"
    v = fila(owner_engine, velho)
    assert (v.decisao, v.resolvido_por, v.payload) == ("expirado", None, {"expurgado": velho})
    assert [r.acao for r in auditoria(owner_engine, velho)] == ["expirar"]
    assert fila(owner_engine, novo).resolvido_em is None

    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE fila_revisao SET resolvido_em = now() - interval '3 years'"
                          " WHERE id = :f"), {"f": m})  # fmt: skip
    assert cli.main(["expurgar-fila-revisao"]) == 0
    f = fila(owner_engine, m)
    assert f.payload == {"expurgado": m}
    assert f.decisao == "aprovar:2" and f.resolvido_por == gestor_p.id


def contar(app_engine: Engine, pessoa: Pessoa | None, tenant: uuid.UUID, sql: str) -> int:
    with app_engine.begin() as conn:
        carteira.contexto(conn, tenant, pessoa.token if pessoa else None)
        n: int = conn.execute(text(sql)).scalar_one()
    return n


def test_leitura_da_fila_por_papel_e_tenant(
    owner_engine: Engine, app_engine: Engine, tenant: uuid.UUID, gestor_p: Pessoa
) -> None:
    item(owner_engine, tenant, "sem_cnpj", None, cnpj_bruto="12345678909", nome="Ficticio")
    sql = "SELECT count(*) FROM fila_revisao WHERE payload->>'cnpj_bruto' = '12345678909'"
    # P2: todos os papéis internos leem
    for papel in ("comercial", "administrativo"):
        assert contar(app_engine, Pessoa(owner_engine, tenant, f"{papel}@x.test", papel),
                      tenant, sql) == 1  # fmt: skip
    assert contar(app_engine, gestor_p, tenant, sql) == 1
    portal = Pessoa(owner_engine, tenant, "corretor@x.test", "corretor",
                    corretor_id=corretor(owner_engine, ALFA).id)  # fmt: skip
    assert contar(app_engine, portal, tenant, sql) == 0
    assert contar(app_engine, None, tenant, sql) == 0
    outro = criar_inquilino(owner_engine, "Outro")
    gestor_outro = Pessoa(owner_engine, outro, "gestor@outro.test", "gestor")
    assert contar(app_engine, gestor_outro, outro, sql) == 0
    fila_id = consultar(owner_engine, "SELECT id FROM fila_revisao ORDER BY id")[0].id
    assert sqlstate_desfazer(app_engine, gestor_outro, fila_id) == "CR404"


def test_crm_app_nao_toca_auditoria_revisao(app_engine: Engine, gestor_p: Pessoa) -> None:
    for sql in (
        "SELECT count(*) FROM auditoria_revisao",
        "DELETE FROM auditoria_revisao",
        "SELECT fila_revisao_expurgar()",
    ):
        with pytest.raises(DBAPIError) as erro:
            contar(app_engine, gestor_p, gestor_p.tenant, sql)
        assert carteira.sqlstate(erro) == "42501"
