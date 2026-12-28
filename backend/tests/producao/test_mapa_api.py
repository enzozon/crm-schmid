"""Ranking completo e abertura do mapa pela API (spec 049), só com dados fictícios."""

from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.settings import get_settings
from tests.conftest import novo_cliente
from tests.producao.test_regioes_calculo import dados as dados
from tests.test_carteira_db import gerar_cnpj
from tests.test_producao_api import entrar
from tests.test_producao_db import DOC_X, Pessoa
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import equipe as equipe

URL = "/producao/regioes"
CHAVE = "chave-ficticia-do-mapa"
PRODUTOS = ("auto", "residencial", "demais_re", None)


def pedir(c: TestClient, **params: Any) -> dict[str, Any]:
    r = c.get(URL, params={k: v for k, v in params.items() if v is not None})
    assert r.status_code == 200, r.text
    corpo: dict[str, Any] = r.json()
    return corpo


def localizar(engine: Engine, nome: str, precisao: int, lat: float) -> None:
    with engine.begin() as c:
        c.execute(
            text("""INSERT INTO corretor_localizacao
 (corretor_id, tenant_id, latitude, longitude, precisao, endereco_hash)
 SELECT id, tenant_id, :lat, -40.123456, :p, repeat('a', 64) FROM corretores WHERE nome = :n"""),
            {"n": nome, "p": precisao, "lat": lat},
        )


def test_soma_do_ranking_igual_a_visao_geral(dados: dict[str, Pessoa]) -> None:
    with novo_cliente() as c:
        for papel in ("gestor", "administrativo", "comercial", "comercial_b"):
            entrar(c, dados[papel])
            for periodo in ("mes", "ano"):
                for produto in PRODUTOS:
                    filtro = {"periodo": periodo, "produto": produto, "referencia": "2026-11-20"}
                    r = pedir(c, **filtro)
                    visao = c.get(
                        "/producao/visao-geral", params={k: v for k, v in filtro.items() if v}
                    ).json()["kpis"]["realizado"]
                    faixas = r["faixas"]
                    soma = sum(x["realizado"] or 0 for x in r["ranking"])
                    soma += faixas["sem_localizacao"]["nao_vinculado"]
                    soma += faixas["diferenca_nao_discriminada"] or 0
                    assert soma == visao["valor"], (papel, filtro)
                    grupos = {
                        g: sum(x["realizado"] or 0 for x in r["ranking"] if x["grupo"] == g)
                        for g in ("regiao", "fora_es", "sem_localizacao")
                    }
                    assert grupos == {
                        "regiao": sum(x["realizado"] for x in r["regioes"]),
                        "fora_es": faixas["fora_es"]["realizado"],
                        "sem_localizacao": faixas["sem_localizacao"]["sem_municipio"],
                    }


def test_ranking_completo_do_gestor(dados: dict[str, Pessoa], owner_engine: Engine) -> None:
    localizar(owner_engine, "Corretora Ficticia Beta", 4, -20.111111)
    with novo_cliente() as c:
        entrar(c, dados["gestor"])
        r = pedir(c, produto="auto")
        campos = ("grupo", "realizado", "posicao_geral", "posicao_regiao", "precisao")
        assert [(x["nome"], *(x[k] for k in campos)) for x in r["ranking"]] == [
            ("Corretora Ficticia Beta", "regiao", 200, 1, 1, 4),
            ("Corretora Ficticia Alfa", "regiao", 110, 2, 2, 5),
            ("Gama", "regiao", 50, 3, 3, 5),
            ("Omega", "sem_localizacao", 20, 4, None, None),
            ("Delta", "fora_es", 10, 5, 1, None),
            # sem dado na referência: continuam na lista
            ("Antigo", "regiao", None, None, None, 5),
            ("Inativo", "regiao", None, None, None, 5),
            ("Nunca", "regiao", None, None, None, 5),
        ]
        beta, alfa = r["ranking"][:2]
        assert (beta["lat"], beta["lng"]) == (-20.111111, -40.123456)
        assert (alfa["lat"], alfa["lng"]) == (None, None)  # só há o centro do município
        assert beta["regiao"] == "Metropolitana"
        assert pedir(c, divisao="intermediaria")["ranking"][0]["regiao"] == "Vitória"
        # filtrar a carteira não muda a posição; produção negativa fica sem posição
        so_alfa = pedir(c, produto="auto", responsavel_id=str(dados["comercial"].id))["ranking"]
        assert [(x["nome"], x["posicao_geral"]) for x in so_alfa] == [(alfa["nome"], 2)]
        assert {x["posicao_geral"] for x in pedir(c, produto="demais_re")["ranking"]} == {None}


def test_endereco_bairro_e_o_que_falta(dados: dict[str, Pessoa], owner_engine: Engine) -> None:
    rua = "logradouro = 'Rua Um', numero = '7', cep = '29050100', bairro = 'Praia'"
    receita = (
        "logradouro_receita = 'RUA DOIS', numero_receita = '9', cep_receita = '29050200',"
        " bairro_receita = 'CENTRO', municipio_receita = 'VITORIA', uf_receita = 'ES'"
    )
    casos: dict[str, tuple[str, tuple[str | None, ...]]] = {
        "Corretora Ficticia Alfa": (rua, (None, "Praia", "cpf")),  # CPF: nunca a rua
        "Corretora Ficticia Beta": (f"{rua}, {receita}", ("Rua Um, 7, Praia", "Praia", None)),
        # o número do cadastro não se junta à rua da Receita
        "Gama": (f"{receita}, numero = '7'", ("RUA DOIS, 9, CENTRO", "CENTRO", "rua_nao_achada")),
        "Omega": ("bairro = 'Praia'", (None, "Praia", "cidade")),
        "Delta": (rua, ("Rua Um, 7, Praia", "Praia", None)),  # fora do ES
        "Antigo": ("logradouro = 'Rua Um'", ("Rua Um", None, "numero")),
        "Inativo": ("bairro = ' '", (None, None, "rua")),
        "Nunca": (rua.replace("Rua Um", f"Rua {DOC_X}"), ("Rua [oculto], 7, Praia", "Praia",
                                                          "rua_nao_achada")),
    }  # fmt: skip
    with owner_engine.begin() as c:
        for n, (nome, (campos, _)) in enumerate(casos.items(), 60):
            if nome != "Corretora Ficticia Alfa":
                # o documento novo esvazia o endereço da Receita: primeiro ele, depois o resto
                c.execute(
                    text("UPDATE corretores SET tipo = 'pj', documento = :d WHERE nome = :n"),
                    {"d": gerar_cnpj(f"{n}0000000001"), "n": nome},
                )
            c.execute(text(f"UPDATE corretores SET {campos} WHERE nome = :n"), {"n": nome})
    localizar(owner_engine, "Corretora Ficticia Beta", 1, -20.111111)
    localizar(owner_engine, "Corretora Ficticia Alfa", 4, -20.222222)
    localizar(owner_engine, "Gama", 5, -20.333333)
    localizar(owner_engine, "Nunca", 3, -20.444444)  # só a rua: ainda diz o que falta
    with novo_cliente() as c:
        entrar(c, dados["gestor"])
        r = c.get(URL, params={"produto": "auto"})
        ranking = {x["nome"]: x for x in r.json()["ranking"]}
        campos_api = ("endereco", "bairro", "falta")
        for nome, (_, esperado) in casos.items():
            assert tuple(ranking[nome][k] for k in campos_api) == esperado, nome
        assert ranking["Corretora Ficticia Alfa"]["lat"] == -20.222222
        assert (ranking["Gama"]["precisao"], ranking["Gama"]["lat"]) == (5, None)
        entrar(c, dados["comercial"])  # só a Alfa, que é CPF
        r = c.get(URL, params={"produto": "auto"})
        for proibido in ("Rua Um", "RUA DOIS", "CENTRO", "20.111111", "Beta"):
            assert proibido not in r.text
        assert [x["bairro"] for x in r.json()["ranking"]] == ["Praia"]
        entrar(c, dados["comercial_b"])
        r = c.get(URL, params={"produto": "auto"})
        assert "Rua Um, 7, Praia" in r.text and "Alfa" not in r.text


def test_comercial_so_recebe_a_carteira(dados: dict[str, Pessoa], owner_engine: Engine) -> None:
    localizar(owner_engine, "Corretora Ficticia Beta", 4, -20.111111)
    localizar(owner_engine, "Gama", 5, -20.222222)
    with novo_cliente() as c:
        entrar(c, dados["comercial"])
        for divisao in ("micro", "intermediaria"):
            for periodo in ("mes", "ano"):
                r = c.get(URL, params={"produto": "auto", "divisao": divisao, "periodo": periodo})
                for proibido in ("Beta", "Gama", "Delta", "Omega", "20.111111", "20.222222"):
                    assert proibido not in r.text
                (item,) = r.json()["ranking"]
                assert item["nome"] == "Corretora Ficticia Alfa"
                assert (item["posicao_geral"], item["posicao_regiao"]) == (2, 2)
                assert r.json()["kpis"]["total"]["valor"] == 110
                # nenhum contador revela quantas corretoras existem
                assert sum(x["n_corretores"] for x in r.json()["regioes"]) == 1
        assert pedir(c, responsavel_id=str(dados["comercial_b"].id))["ranking"] == []


def test_outro_inquilino_isolado(dados: dict[str, Pessoa], owner_engine: Engine) -> None:
    localizar(owner_engine, "Corretora Ficticia Beta", 4, -20.111111)
    with novo_cliente() as c:
        entrar(c, dados["gestor_t2"])
        r = c.get(URL, params={"referencia": "2026-11-20", "produto": "auto"})
        assert r.json()["ranking"] == [] and "Ficticia" not in r.text


def test_anonimizada_e_endereco_mudado(dados: dict[str, Pessoa], owner_engine: Engine) -> None:
    localizar(owner_engine, "Corretora Ficticia Beta", 4, -20.111111)
    localizar(owner_engine, "Gama", 4, -20.222222)
    with owner_engine.begin() as c:
        c.execute(text("UPDATE corretores SET bairro = 'Novo' WHERE nome LIKE '%Beta'"))
        c.execute(
            text("UPDATE corretores SET anonimizado_em = now() WHERE nome IN ('Gama','Nunca')")
        )
    with novo_cliente() as c:
        entrar(c, dados["gestor"])
        ranking = pedir(c, produto="auto")["ranking"]
        assert [x["precisao"] for x in ranking[:3]] == [5, 5, 5]
        nomes = [x["nome"] for x in ranking]
        # com produção fica, para a soma bater; sem dado, sai
        assert nomes.count("Corretor anonimizado") == 1 and "Nunca" not in nomes


def test_contrato_antigo_mantido(dados: dict[str, Pessoa]) -> None:
    with novo_cliente() as c:
        entrar(c, dados["gestor"])
        r = pedir(c, produto="auto")
        assert set(r) - {"ranking"} == {
            "referencia",
            "periodo",
            "produto",
            "divisao",
            "escopo",
            "kpis",
            "regioes",
            "corretores",
            "responsaveis",
            "faixas",
        }
        assert set(r["corretores"][0]) == {
            "id",
            "nome",
            "municipio",
            "codigo_ibge",
            "microrregiao",
            "intermediaria",
            "lat",
            "lng",
            "responsavel_id",
            "responsavel_nome",
            "cor",
            "realizado",
            "objetivo",
            "pct_real_obj",
            "cresc",
            "alerta",
        }
        # a lista antiga segue só com linha ou histórico recente
        assert "Nunca" not in {x["nome"] for x in r["corretores"]}


@pytest.fixture
def chave(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "google_maps_browser_key", CHAVE)


def test_abertura_conta_e_respeita_o_limite(
    chave: None, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    def contador() -> object:
        with owner_engine.connect() as db:
            return db.scalar(text("SELECT sum(total) FROM mapa_aberturas"))

    with novo_cliente() as c:
        assert c.post(URL + "/mapa").status_code == 401
        for n, papel in enumerate(("gestor", "administrativo", "comercial"), 1):
            entrar(c, equipe[papel])
            r = c.post(URL + "/mapa")
            assert r.json() == {"pode_abrir": True, "motivo": None, "chave": CHAVE}
            assert r.headers["cache-control"] == "no-store" and contador() == n
        c.get(URL)  # consultar não conta
        assert contador() == 3
        with owner_engine.begin() as db:
            db.execute(text("UPDATE mapa_aberturas SET total = 300"))
        r = c.post(URL + "/mapa")
        assert r.json() == {"pode_abrir": False, "motivo": "limite", "chave": None}
        assert contador() == 300


def test_corretor_nao_abre(
    chave: None, owner_engine: Engine, equipe: dict[str, Pessoa], corretores: dict[str, UUID]
) -> None:
    p = Pessoa(
        owner_engine, equipe["gestor"].tenant, "teste@exemplo.test", "corretor", corretores["x"]
    )
    with novo_cliente() as c:
        entrar(c, p)
        r = c.post(URL + "/mapa")
        assert r.status_code == 403 and CHAVE not in r.text


@pytest.mark.parametrize("valor", [None, "", "  "])
def test_sem_chave_nao_abre_nem_conta(
    monkeypatch: pytest.MonkeyPatch,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    valor: str | None,
) -> None:
    monkeypatch.setattr(get_settings(), "google_maps_browser_key", valor)
    with novo_cliente() as c:
        entrar(c, equipe["gestor"])
        r = c.post(URL + "/mapa")
        assert r.json() == {"pode_abrir": False, "motivo": "sem_chave", "chave": None}
    with owner_engine.connect() as db:
        assert not db.scalar(text("SELECT count(*) FROM mapa_aberturas"))


def test_contador_indisponivel_nao_abre(
    chave: None, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    esperado = {"pode_abrir": False, "motivo": "indisponivel", "chave": None}
    with novo_cliente() as c:
        entrar(c, equipe["gestor"])
        with owner_engine.begin() as db:  # travado: desiste em 2 s
            db.execute(text("LOCK TABLE mapa_aberturas IN ACCESS EXCLUSIVE MODE"))
            assert c.post(URL + "/mapa").json() == esperado
        with owner_engine.begin() as db:
            db.execute(text("REVOKE EXECUTE ON FUNCTION mapa_abrir() FROM crm_app"))
        try:
            assert c.post(URL + "/mapa").json() == esperado
        finally:
            with owner_engine.begin() as db:
                db.execute(text("GRANT EXECUTE ON FUNCTION mapa_abrir() TO crm_app"))
        assert c.post(URL + "/mapa").json()["pode_abrir"]


def test_marca_do_trecho_no_ranking_so_da_carteira(
    dados: dict[str, Pessoa], owner_engine: Engine
) -> None:
    with owner_engine.begin() as c:
        c.execute(
            text("UPDATE corretores SET tipo = 'pj', documento = :d WHERE nome = :n"),
            {"d": gerar_cnpj("710000000001"), "n": "Corretora Ficticia Beta"},
        )
    localizar(owner_engine, "Corretora Ficticia Alfa", 4, -20.111111)
    localizar(owner_engine, "Corretora Ficticia Beta", 3, -20.222222)
    with owner_engine.begin() as c:
        c.execute(text("UPDATE corretor_localizacao SET trecho = true WHERE precisao = 3"))
    with novo_cliente() as c:
        entrar(c, dados["gestor"])
        ranking = {x["nome"]: x for x in pedir(c, produto="auto")["ranking"]}
        beta = ranking.pop("Corretora Ficticia Beta")
        assert (beta["trecho"], beta["precisao"]) == (True, 3)
        assert not any(x["trecho"] for x in ranking.values())
        entrar(c, dados["comercial"])  # a carteira é só a Alfa: a marca da Beta não chega
        assert [x["trecho"] for x in pedir(c, produto="auto")["ranking"]] == [False]
        entrar(c, dados["comercial_b"])
        assert [x["trecho"] for x in pedir(c, produto="auto")["ranking"] if x["trecho"]] == [True]
