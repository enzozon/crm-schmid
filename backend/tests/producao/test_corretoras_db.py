"""Spec 042 no banco: casamento por alias e código, nome do prêmio aceito e coleta parcial."""

import subprocess
import uuid
from datetime import date
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text

import tests.test_carteira_db as carteira
import tests.test_producao_db as db
from tests.conftest import exige_crm_auth
from tests.test_producao_db import DOC_X, Pessoa
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import equipe as equipe
from tests.test_producao_db import sem_conexoes_do_app as sem_conexoes_do_app

CNPJ_FILIAL = carteira.gerar_cnpj("440000000002")
PA = {"estrutura_completa": True, "total_confere": "nao_aplicavel"}


def alias(
    conn: Connection,
    tenant: uuid.UUID,
    corretor: uuid.UUID | None,
    nome: str,
    codigo: str,
    status: str = "auto",
    seguradora: str = "bradesco",
) -> None:
    conn.execute(
        text(
            "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora,"
            " corretor_id, status_revisao)"
            " VALUES (:t, :s, :c, :n, :id, CAST(:st AS status_alias))"
        ),
        {"t": tenant, "s": seguradora, "c": codigo, "n": nome, "id": corretor, "st": status},
    )


def vinculo_codigo(
    conn: Connection,
    tenant: uuid.UUID,
    corretor: uuid.UUID,
    codigo: str,
    status: str = "cadastrado",
) -> None:
    conn.execute(
        text(
            "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
            " status_verificado, codigo_na_seguradora, fonte)"
            " VALUES (:t, :id, 'bradesco', CAST(:st AS status_vinculo), :c, 'portal')"
        ),
        {"t": tenant, "id": corretor, "c": codigo, "st": status},
    )


def ligados(conn: Connection, importacao: uuid.UUID) -> dict[int, Any]:
    return {
        r.linha_origem: r.corretor_id
        for r in conn.execute(
            text(
                "SELECT linha_origem, corretor_id FROM producao_corretor"
                " WHERE importacao_id = :i AND corretor_id IS NOT NULL"
            ),
            {"i": importacao},
        )
    }


def previa_pa(
    conn: Connection, linhas: list[dict[str, Any]], competencia: date = db.COMPETENCIA
) -> uuid.UUID:
    importacao = db.nova_previa(conn, "premio_aceito_xls", competencia, resumo=PA)
    db.inserir_parcelas(conn, importacao, [{"competencia": competencia, **i} for i in linhas])
    return importacao


def publicar_pa(
    app_engine: Engine, gestor: Pessoa, linhas: list[dict[str, Any]], competencia: date
) -> uuid.UUID:
    with app_engine.begin() as conn:
        db.entrar(conn, gestor)
        importacao = previa_pa(conn, linhas, competencia)
        db.preparar(conn, importacao)
        db.publicar(conn, importacao)
    return importacao


def publicar_pel(
    app_engine: Engine,
    gestor: Pessoa,
    referencia: str,
    linhas: list[tuple[str, float | None, float | None]],
    fonte: str = "bi_xlsx",
    produtos: tuple[str, ...] = ("total",),
) -> uuid.UUID:
    """Snapshot ativo com (nome, realizado do mês, realizado do ano) por corretora."""
    with app_engine.begin() as conn:
        db.entrar(conn, gestor)
        importacao = db.nova_previa(conn, fonte, date.fromisoformat(referencia))
        for periodo, total in (
            ("mes", sum(mes or 0 for _, mes, _ in linhas)),
            ("ano", sum(ano or 0 for _, _, ano in linhas)),
        ):
            conn.execute(
                text(
                    "INSERT INTO producao_grupo (tenant_id, importacao_id, produto, periodo,"
                    " realizado) VALUES (app_current_tenant(), :i, 'total',"
                    " CAST(:p AS periodo_producao), :r)"
                ),
                {"i": importacao, "p": periodo, "r": total},
            )
        for linha, (nome, mes, ano) in enumerate(linhas):
            for periodo, valor in (("mes", mes), ("ano", ano)):
                for produto in produtos:
                    conn.execute(
                        text(
                            "INSERT INTO producao_corretor (tenant_id, importacao_id,"
                            " linha_origem, nome_origem, produto, periodo, realizado)"
                            " VALUES (app_current_tenant(), :i, :l, :n,"
                            " CAST(:prod AS produto_producao), CAST(:p AS periodo_producao), :r)"
                        ),
                        {
                            "i": importacao,
                            "l": linha,
                            "n": nome,
                            "prod": produto,
                            "p": periodo,
                            "r": valor,
                        },
                    )
        db.preparar(conn, importacao)
        db.publicar(conn, importacao)
    return importacao


@pytest.mark.parametrize("fonte", ["bi_xlsx", "mapa_pdf"])
def test_alias_do_bradesco_liga_e_dois_corretores_ficam_ambiguos(
    fonte: str,
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    tenant = equipe["gestor"].tenant
    x, y = corretores["x"], corretores["y"]
    with owner_engine.begin() as conn:
        apagado = carteira.inserir_corretor(conn, tenant, equipe["comercial"].id, "600000006")
        alias(conn, tenant, x, "Orgasseg Cór", "1")
        alias(conn, tenant, x, "Nome Dividido", "2", "aprovado")
        alias(conn, tenant, y, "NOME DIVIDIDO", "3")
        alias(conn, tenant, y, "Só Pendente", "4", "pendente")
        alias(conn, tenant, y, "Rejeitado", "5", "rejeitado")
        alias(conn, tenant, None, "Sem Dono", "6")
        alias(conn, tenant, y, "De Outra Seguradora", "7", seguradora="mapfre")
        alias(conn, tenant, apagado, "Anonimizada", "8")
        alias(conn, tenant, y, "Corretora Ficticia Alfa", "9")
        alias(conn, tenant, y, "Alias Com Mais De Trinta E Dois Caracteres", "10")
        conn.execute(
            text("UPDATE corretores SET anonimizado_em = now() WHERE id = :i"), {"i": apagado}
        )
    with app_engine.begin() as conn:
        db.entrar(conn, equipe["gestor"])
        previa = db.nova_previa(conn, fonte)
        nomes = [
            "ORGASSEG COR",
            "Nome Dividido",
            "Só Pendente",
            "Rejeitado",
            "Sem Dono",
            "De Outra Seguradora",
            "Anonimizada",
            "Corretora Ficticia Alfa",  # nome do cadastro de X e alias de Y
            "Alias Com Mais De Trinta E Dois "[:32],
        ]
        db.linhas_mapa(conn, previa, nomes)
        assert db.preparar(conn, previa) == {
            1: "ambiguo",
            **dict.fromkeys(range(2, 7), "sem_candidato"),
            7: "ambiguo",
        }
        assert ligados(conn, previa) == {0: x, 8: y}


def test_depara_manual_vence_alias_cadastro_e_automatico(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    gestor, x, y = equipe["gestor"], corretores["x"], corretores["y"]
    with owner_engine.begin() as conn:
        alias(conn, gestor.tenant, x, "Nome Manual", "1")
        alias(conn, gestor.tenant, x, "Repetida Manual", "2")
    with app_engine.begin() as conn:
        db.entrar(conn, gestor)
        for chave in ("NOME MANUAL", "CORRETORA FICTICIA ALFA", "REPETIDA MANUAL"):
            conn.execute(text("SELECT producao_vincular(:k, :y, '{}')"), {"k": chave, "y": y})
        bi = db.nova_previa(conn, "bi_xlsx")
        db.linhas_mapa(
            conn,
            bi,
            ["Nome Manual", "Corretora Ficticia Alfa", "Repetida Manual", "Repetida Manual"],
        )
        assert db.preparar(conn, bi) == {}
        assert ligados(conn, bi) == {0: y, 1: y, 2: y, 3: y}
        # chave repetida no Mapa continua sendo escolhida por ocorrência (spec 007, 9.4)
        mapa = db.nova_previa(conn)
        db.linhas_mapa(conn, mapa, ["Repetida Manual", "Repetida Manual"])
        assert db.preparar(conn, mapa) == {0: "chave_repetida", 1: "chave_repetida"}
        # o prêmio aceito do outro corretor não troca o de-para manual
        pa = previa_pa(conn, [{"nome_corretor": "Nome Manual", "documento_corretor": DOC_X}])
        db.preparar(conn, pa)
        db.publicar(conn, pa)
        assert conn.execute(
            text(
                "SELECT corretor_id, automatico_pa FROM vinculos_producao"
                " WHERE chave_origem = 'NOME MANUAL'"
            )
        ).one() == (y, False)


def test_premio_aceito_por_codigo_so_quando_unico(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    gestor, x, y = equipe["gestor"], corretores["x"], corretores["y"]
    dividido, inativo, anonimo = (carteira.gerar_cnpj(f"55000000000{n}") for n in (1, 2, 3))
    cpf = carteira.gerar_cpf("700000007")
    with owner_engine.begin() as conn:
        w = carteira.inserir_corretor(conn, gestor.tenant, equipe["comercial"].id, "710000007")
        z = carteira.inserir_corretor(conn, gestor.tenant, equipe["comercial"].id, "720000007")
        k = carteira.inserir_corretor(conn, gestor.tenant, equipe["comercial"].id, "730000007")
        p = carteira.inserir_corretor(conn, gestor.tenant, equipe["comercial"].id, "740000007")
        vinculo_codigo(conn, gestor.tenant, x, CNPJ_FILIAL, "filial")
        vinculo_codigo(conn, gestor.tenant, y, dividido)
        vinculo_codigo(conn, gestor.tenant, w, dividido)
        vinculo_codigo(conn, gestor.tenant, z, inativo, "sem_cadastro")
        vinculo_codigo(conn, gestor.tenant, k, anonimo)
        vinculo_codigo(conn, gestor.tenant, p, cpf)
        conn.execute(text("UPDATE corretores SET anonimizado_em = now() WHERE id = :k"), {"k": k})
    with app_engine.begin() as conn:
        db.entrar(conn, gestor)
        pa = previa_pa(
            conn,
            [
                {"nome_corretor": "Filial Ficticia", "documento_corretor": CNPJ_FILIAL},
                {"documento_corretor": dividido},
                {"documento_corretor": inativo},
                {"documento_corretor": anonimo},
                {"documento_corretor": cpf},
            ],
        )
        pendentes = db.preparar(conn, pa)
        assert set(pendentes) == {dividido, inativo, anonimo, cpf}
        db.publicar(conn, pa)
        assert conn.execute(
            text("SELECT corretor_id FROM premio_aceito_corretor WHERE documento_corretor = :d"),
            {"d": CNPJ_FILIAL},
        ).scalars().all() == [x]
        # o nome aprendido no prêmio aceito passa a ligar o BI
        assert conn.execute(
            text("SELECT chave_origem, corretor_id, automatico_pa FROM vinculos_producao")
        ).all() == [("FILIAL FICTICIA", x, True)]
        bi = db.nova_previa(conn, "bi_xlsx")
        db.linhas_mapa(conn, bi, ["Filial Ficticia"])
        assert db.preparar(conn, bi) == {}
        assert ligados(conn, bi) == {0: x}


def test_documento_do_cadastro_vence_o_codigo(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    gestor = equipe["gestor"]
    with owner_engine.begin() as conn:
        dono = carteira.inserir_corretor(
            conn,
            gestor.tenant,
            equipe["comercial"].id,
            "",
            tipo="pj",
            documento=CNPJ_FILIAL,
        )
        vinculo_codigo(conn, gestor.tenant, corretores["x"], CNPJ_FILIAL)
    with app_engine.begin() as conn:
        db.entrar(conn, gestor)
        pa = previa_pa(conn, [{"documento_corretor": CNPJ_FILIAL}])
        assert db.preparar(conn, pa) == {}
        assert conn.execute(
            text("SELECT corretor_id FROM premio_aceito_corretor WHERE importacao_id = :i"),
            {"i": pa},
        ).scalars().all() == [dono]


def test_publicar_com_alias_de_outro_corretor_nao_aprende(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
) -> None:
    gestor = equipe["gestor"]
    with owner_engine.begin() as conn:
        alias(conn, gestor.tenant, corretores["y"], "Nome Disputado", "1")
        alias(conn, gestor.tenant, corretores["x"], "Nome Igual", "2")
    db.pa_publicado(
        app_engine, gestor, [{"nome_corretor": "Nome Disputado"}, {"nome_corretor": "Nome Igual"}]
    )
    with app_engine.begin() as conn:
        db.entrar(conn, gestor)
        assert conn.execute(text("SELECT chave_origem FROM vinculos_producao")).scalars().all() == [
            "NOME IGUAL"
        ]


def test_nome_do_premio_segue_a_carteira(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    gestor, x, y = equipe["gestor"], corretores["x"], corretores["y"]
    with app_engine.begin() as conn:
        db.entrar(conn, gestor)
        for mes, sufixo in ((9, "Antigo"), (10, "Novo")):
            pa = previa_pa(
                conn,
                [
                    {"nome_corretor": f"Alfa {sufixo}"},
                    {"nome_corretor": f"Beta {sufixo}", "documento_corretor": db.DOC_Y},
                ],
                date(2026, mes, 1),
            )
            db.preparar(conn, pa)
            db.publicar(conn, pa)
        # prévia não conta
        db.preparar(conn, previa_pa(conn, [{"nome_corretor": "Previa"}], date(2026, 11, 1)))
    esperado: dict[str, dict[Any, str]] = {
        "gestor": {x: "Alfa Novo", y: "Beta Novo"},
        "administrativo": {x: "Alfa Novo", y: "Beta Novo"},
        "comercial": {x: "Alfa Novo"},
        "comercial_b": {y: "Beta Novo"},
        "gestor_t2": {},
    }
    for quem, nomes in esperado.items():
        with app_engine.begin() as conn:
            db.entrar(conn, equipe[quem])
            linhas = conn.execute(text("SELECT corretor_id, nome FROM producao_nomes_premio()"))
            assert {r.corretor_id: r.nome for r in linhas} == nomes, quem


@pytest.mark.usefixtures("sem_conexoes_do_app")
def test_coleta_parcial_sobe_e_desce(owner_engine: Engine, tenant: uuid.UUID) -> None:
    exige_crm_auth()
    situacao = "SELECT situacao FROM coletas_bradesco"

    def alembic(*args: str) -> None:
        subprocess.run(["alembic", *args], cwd=db.BACKEND, check=True, capture_output=True)

    def funcoes() -> set[Any]:
        with owner_engine.connect() as conn:
            return set(
                conn.execute(
                    text(
                        "SELECT proname, md5(pg_get_functiondef(oid)), proacl::text FROM pg_proc"
                        " WHERE proname LIKE 'producao\\_%'"
                    )
                ).all()
            )

    with owner_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO coletas_bradesco (tenant_id, situacao) VALUES (:t, 'parcial')"),
            {"t": tenant},
        )
    no_topo = funcoes()
    try:
        alembic("downgrade", "0066")
        with owner_engine.connect() as conn:
            assert conn.execute(text(situacao)).scalars().all() == ["erro"]
            nomes = {f[0] for f in funcoes()}
            assert not nomes & {
                "producao_candidatos",
                "producao_documentos",
                "producao_nomes_premio",
            }
        with owner_engine.connect() as conn:
            assert db.erro_sql(conn, "UPDATE coletas_bradesco SET situacao = 'parcial'") == "23514"
    finally:
        alembic("upgrade", "head")
    assert funcoes() == no_topo
