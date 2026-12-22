"""Spec 042 por HTTP: nome no Bradesco, busca, quem aparece, selo e prêmio do ano."""

import csv
import uuid
from datetime import date
from io import StringIO
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

import tests.test_carteira_db as carteira
from tests.conftest import novo_cliente
from tests.producao.test_corretoras_db import alias, publicar_pa, publicar_pel
from tests.test_producao_api import BASE, entrar
from tests.test_producao_db import DOC_X, DOC_Y, Pessoa
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import equipe as equipe

REF = "2026-11-20"
ALFA, BETA = "Corretora Ficticia Alfa", "Corretora Ficticia Beta"


@pytest.fixture
def patria(
    owner_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> uuid.UUID:
    """Na carteira do comercial A; no Bradesco chama VIXLOG COR (alias)."""
    gestor = equipe["gestor"]
    with owner_engine.begin() as conn:
        id = carteira.inserir_corretor(
            conn,
            gestor.tenant,
            equipe["comercial"].id,
            "",
            tipo="pj",
            nome="Pátria Corretora Ficticia",
            nome_fantasia="(VIXLOG)",
            razao_social_receita="Razão Social Ficticia",
            nome_fantasia_receita="Fantasia da Receita",
            documento=carteira.gerar_cnpj("880000000001"),
        )
        alias(conn, gestor.tenant, id, "Vixlog Cór", "1")
    return id


def lista(cliente: TestClient, **params: Any) -> list[dict[str, Any]]:
    resposta = cliente.get(f"{BASE}/corretoras", params=params)
    assert resposta.status_code == 200, resposta.text
    dados = resposta.json()
    assert dados["total"] == len(dados["itens"])
    itens: list[dict[str, Any]] = dados["itens"]
    return itens


def test_busca_pelo_nome_no_bradesco_em_todas_as_telas(
    app_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
    patria: uuid.UUID,
) -> None:
    gestor = equipe["gestor"]
    publicar_pel(app_engine, gestor, "2025-12-30", [("VIXLOG COR", 1, 80), (ALFA, 1, 50)])
    publicar_pel(
        app_engine, gestor, REF, [("VIXLOG COR", 5, 100), (ALFA, 1, 60), ("Vixlog Solta", 1, 7)]
    )
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        for termo in ("vixlog cor", "PATRIA", "razao social", "fantasia da rec"):
            (linha,) = lista(cliente, busca=termo)
            assert (linha["corretor_id"], linha["nome"], linha["nome_bradesco"]) == (
                str(patria),
                "Pátria Corretora Ficticia",
                "VIXLOG COR",
            ), termo
        assert {i["nome"] for i in lista(cliente, busca="(VIXLOG)")} == {
            "Pátria Corretora Ficticia",
            "Vixlog Solta",
        }
        nomes = {i["nome"]: i["nome_bradesco"] for i in lista(cliente)}
        assert nomes[ALFA] is None and nomes["Vixlog Solta"] is None  # não repete o nome

        visao = cliente.get(f"{BASE}/visao-geral", params={"busca": "vixlog cor"}).json()
        assert [i["nome_bradesco"] for i in visao["ranking"]] == ["VIXLOG COR"]
        assert visao["kpis"]["realizado"]["valor"] == 5
        assert visao["kpis"]["corretoras_total"] == 1

        comparativo = cliente.get(
            f"{BASE}/comparativo", params={"busca": "vixlog cor", "modo": "ano_cheio"}
        ).json()
        (linha,) = comparativo["linhas"]
        assert linha["nome_bradesco"] == "VIXLOG COR"
        assert (linha["valor_base"], linha["valor_atual"]) == (80, 100)

        soltas = cliente.get(f"{BASE}/nao-vinculados").json()
        assert [i["nome_origem"] for i in soltas] == ["Vixlog Solta"]
        assert soltas[0]["nome_bradesco"] is None
        achadas = cliente.get(f"{BASE}/nao-vinculados", params={"busca": "SÓLTA"}).json()
        assert achadas == soltas
        assert cliente.get(f"{BASE}/nao-vinculados", params={"busca": "outra"}).json() == []

        pagina = cliente.get("/corretores", params={"busca": "vixlog cor"}).json()
        assert [i["id"] for i in pagina["itens"]] == [str(patria)]
        assert pagina["total"] == 1 and sum(pagina["por_etapa"].values()) == 1

        for rota, extra in (("corretoras", {}), ("comparativo", {"modo": "ano_cheio"})):
            arquivo = cliente.get(f"{BASE}/{rota}.csv", params={"busca": "vixlog cor", **extra})
            tabela = list(csv.reader(StringIO(arquivo.content.decode("utf-8-sig")), delimiter=";"))
            coluna = tabela[1].index("Nome no Bradesco")
            assert [r[coluna] for r in tabela[2:]] == ["VIXLOG COR"], rota


def test_nome_do_premio_aceito_sem_bi(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    gestor = equipe["gestor"]
    publicar_pel(app_engine, gestor, REF, [(ALFA, 1, 10)])
    publicar_pa(
        app_engine,
        gestor,
        [
            {"nome_corretor": "Outro Nome Alfa"},
            {"nome_corretor": "Nome Beta no Premio", "documento_corretor": DOC_Y},
        ],
        date(2026, 10, 1),
    )
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        # Alfa está no BI com o nome do cadastro: o do prêmio não entra
        assert {i["nome"]: i["nome_bradesco"] for i in lista(cliente)} == {
            ALFA: None,
            BETA: "Nome Beta no Premio",
        }
        assert [i["nome"] for i in lista(cliente, busca="beta no prêmio")] == [BETA]


def test_comercial_nao_acha_nome_da_corretora_de_outro(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
    patria: uuid.UUID,
) -> None:
    gestor = equipe["gestor"]
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET nome_fantasia = NULL WHERE id = :p"), {"p": patria}
        )
    publicar_pel(app_engine, gestor, "2025-12-31", [("VIXLOG COR", 1, 80), (BETA, 1, 5)])
    publicar_pel(app_engine, gestor, REF, [("VIXLOG COR", 5, 100), (BETA, 1, 6)])
    publicar_pa(app_engine, gestor, [{"nome_corretor": "So no Premio"}], date(2026, 10, 1))
    with novo_cliente() as cliente:
        for quem, achadas in (("comercial", 1), ("comercial_b", 0)):
            entrar(cliente, equipe[quem])
            for termo in ("vixlog", "so no premio"):
                assert len(lista(cliente, busca=termo)) == achadas, (quem, termo)
                pagina = cliente.get("/corretores", params={"busca": termo}).json()
                assert pagina["total"] == achadas, (quem, termo)
            visao = cliente.get(f"{BASE}/visao-geral", params={"busca": "vixlog"}).json()
            assert visao["kpis"]["corretoras_total"] == achadas
            comparativo = cliente.get(
                f"{BASE}/comparativo", params={"busca": "vixlog", "modo": "ano_cheio"}
            )
            assert "VIXLOG" not in comparativo.text or achadas


def test_quem_produziu_no_ano_aparece(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    gestor = equipe["gestor"]
    publicar_pel(
        app_engine,
        gestor,
        REF,
        [
            ("Mes Nulo", None, 50),
            ("Zerada", 0, 0),
            ("Sem Ano", 30, None),
            ("Negativa", 0, -20),
        ],
    )
    for mes, premio, doc in ((1, 70, DOC_X), (4, 30, DOC_X), (12, 9, DOC_X), (2, 8, DOC_Y)):
        publicar_pa(
            app_engine,
            gestor,
            [{"premio": premio, "documento_corretor": doc}],
            date(2026, mes, 1),
        )
    # estorno zera o ano da Beta; competência de 2025 não conta
    publicar_pa(app_engine, gestor, [{"premio": -8, "documento_corretor": DOC_Y}], date(2026, 3, 1))
    publicar_pa(
        app_engine, gestor, [{"premio": 500, "documento_corretor": DOC_Y}], date(2025, 12, 1)
    )
    publicar_pa(app_engine, gestor, [{"documento_corretor": DOC_X, "premio": 1}], date(2026, 11, 1))
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        filtros = {"referencia": REF, "competencia_pa": "2026-11-01"}
        itens = {i["nome"]: i for i in lista(cliente, **filtros)}
        assert set(itens) == {"Mes Nulo", "Negativa", ALFA}
        assert itens[ALFA]["premio_aceito"] == 1
        assert itens[ALFA]["premio_aceito_ano"] == 101
        assert itens[ALFA]["status"] == "fora_pel"
        assert itens["Mes Nulo"]["premio_aceito_ano"] is None
        # em outubro ninguém tem prêmio, mas o do ano mantém a corretora na tela
        outubro = {
            i["nome"]: i for i in lista(cliente, referencia=REF, competencia_pa="2026-10-01")
        }
        assert outubro[ALFA]["premio_aceito"] is None
        assert outubro[ALFA]["premio_aceito_ano"] == 100

        visao = cliente.get(f"{BASE}/visao-geral", params=filtros).json()
        assert visao["kpis"]["corretoras_total"] == 3
        assert visao["kpis"]["realizado"]["valor"] == 30  # total do grupo não muda
        vazia = cliente.get(
            f"{BASE}/visao-geral", params={**filtros, "busca": "inexistente"}
        ).json()
        assert vazia["kpis"]["corretoras_total"] == 0
        # Comparativo e Não vinculados continuam mostrando tudo
        nomes = {i["nome_origem"] for i in cliente.get(f"{BASE}/nao-vinculados").json()}
        assert {"Zerada", "Sem Ano"} <= nomes


def test_selo_do_mes_nulo_e_criterio_com_filtro_de_produto(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    gestor = equipe["gestor"]
    publicar_pel(
        app_engine, gestor, REF, [(ALFA, None, 50), (BETA, 3, 40)], produtos=("total", "auto")
    )
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        assert {i["nome"]: i["status"] for i in lista(cliente)} == {
            ALFA: "sem_mes",
            BETA: "normal",
        }
        assert {i["nome"]: i["status"] for i in lista(cliente, periodo="ano")} == {
            ALFA: "normal",
            BETA: "normal",
        }
        por_produto = lista(cliente, produto="residencial", periodo="ano")
        assert {i["nome"] for i in por_produto} == {ALFA, BETA}
        assert all(i["total"] is None for i in por_produto)


def test_ficha_mantem_o_ranking_de_quem_nao_produziu_no_ano(
    app_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, uuid.UUID]
) -> None:
    gestor = equipe["gestor"]
    publicar_pel(app_engine, gestor, REF, [(ALFA, 5, 0), (BETA, 3, 40)])
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        assert [i["nome"] for i in lista(cliente)] == [BETA]
        ficha = cliente.get(f"{BASE}/corretoras/{corretores['x']}").json()
        assert (ficha["posicao_ranking"], ficha["total_ranking"]) == (1, 2)


def test_comparativo_com_nome_que_mudou_entre_os_anos(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    patria: uuid.UUID,
) -> None:
    gestor = equipe["gestor"]
    with owner_engine.begin() as conn:
        alias(conn, gestor.tenant, patria, "Nome de 2025", "2")
        conn.execute(
            text("UPDATE corretores SET nome_fantasia = NULL WHERE id = :p"), {"p": patria}
        )
    publicar_pel(app_engine, gestor, "2025-12-31", [("Nome de 2025", 1, 80)], "mapa_pdf")
    publicar_pel(app_engine, gestor, REF, [("VIXLOG COR", 5, 100)])
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        for termo in ("nome de 2025", "vixlog", "patria"):
            dados = cliente.get(
                f"{BASE}/comparativo",
                params={"referencia": REF, "busca": termo, "modo": "ano_cheio"},
            ).json()
            assert [(i["valor_base"], i["valor_atual"], i["status"]) for i in dados["linhas"]] == [
                (80, 100, "cresceu")
            ], termo
            assert dados["contagens"]["nova"] == dados["contagens"]["parou"] == 0
