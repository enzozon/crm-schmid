"""/base-corretores pela API (spec 011, telas): leitura para internos, corretor do portal barrado,
fila só do gestor, decisão reaproveitando revisao.py, lote dos pré-aprovados, isolamento entre
tenants. Só dados fictícios."""

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.base_corretores.consultas import estado_vinculo, susep_alerta
from app.base_corretores.matcher import RegistroFonte
from tests.base_corretores.test_cruzamento_db import POR_NOME_GAMA, rodar
from tests.base_corretores.test_importador_db import carregar, consultar, corretor
from tests.base_corretores.test_revisao_db import item
from tests.conftest import criar_inquilino, criar_usuario, logar, novo_cliente
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA, GAMA

ALFA_MAPFRE = RegistroFonte("100", "ALFA NA SEGURADORA", ALFA, None, None)
PAPEIS = {"gestor": "gestor", "adm": "administrativo", "ana": "comercial"}


@pytest.fixture
def clientes(owner_engine: Engine, tenant: uuid.UUID) -> Iterator[dict[str, TestClient]]:
    """Base carregada + cruzamento Mapfre (ALFA por CNPJ, GAMA por nome pré-aprovado)."""
    rodar(owner_engine, tenant, [ALFA_MAPFRE, POR_NOME_GAMA], parcial=True)
    alfa = corretor(owner_engine, ALFA).id
    criar_usuario(owner_engine, tenant, "corretor@exemplo.test", "corretor", corretor_id=alfa)
    c: dict[str, TestClient] = {}
    for nome, papel in PAPEIS.items():
        criar_usuario(owner_engine, tenant, f"{nome}@exemplo.test", papel)
        c[nome] = logar(novo_cliente(), f"{nome}@exemplo.test")
    c["corretor"] = logar(novo_cliente(), "corretor@exemplo.test")
    yield c
    for x in c.values():
        x.close()


def fila_aberta(owner_engine: Engine, tipo: str) -> list[Any]:
    return consultar(
        owner_engine,
        "SELECT * FROM fila_revisao WHERE tipo = CAST(:t AS tipo_revisao)"
        " AND resolvido_em IS NULL ORDER BY id",
        t=tipo,
    )


def test_estado_vinculo_mapeamento() -> None:
    casos = {
        ("cadastrado", "cadastrado", "csv"): ("confirmado", "csv", None),
        ("sem_cadastro", "produtor", "portal"): ("confirmado", "portal", None),
        ("cadastrado", "sem_cadastro", "portal"): ("nao_achado_portal", "portal", None),
        ("filial", None, "planilha"): ("so_planilha", None, "filial"),
        ("em_processo", "nao_verificado", "planilha"): ("so_planilha", None, "em_processo"),
        ("outra_assessoria", None, "planilha"): ("outra_assessoria", None, None),
        ("cadastrado", "outra_assessoria", "portal"): ("outra_assessoria", None, None),
        ("nao_verificado", None, "planilha"): ("sem_cadastro", None, None),
        ("sem_cadastro", "sem_cadastro", "portal"): ("sem_cadastro", None, None),
    }
    for args, esperado in casos.items():
        v = estado_vinculo(*args)
        assert (v.estado, v.fonte, v.texto_planilha) == esperado, args
    assert susep_alerta(None, None) is None
    assert susep_alerta(None, "2026-12-01") == "nao_encontrada"
    assert susep_alerta("SUSPENSO", "2026-12-01") == "suspensa"
    assert susep_alerta("ATIVO", "2026-12-01") is None


def test_lista_para_internos_com_estado_e_filtros(clientes: dict[str, TestClient]) -> None:
    for nome in PAPEIS:
        r = clientes[nome].get("/base-corretores")
        assert r.status_code == 200, r.text
        assert r.json()["total"] >= 3
    ana = clientes["ana"]
    alfa = ana.get("/base-corretores", params={"busca": ALFA[:8]}).json()
    assert alfa["total"] == 1
    linha = alfa["itens"][0]
    assert linha["razao_social"].startswith("ALFA CORRETORA")
    assert linha["vinculos"]["mapfre"] == {"estado": "confirmado", "fonte": "csv",
                                          "texto_planilha": None}  # fmt: skip
    assert linha["vinculos"]["youse"]["estado"] == "so_planilha"
    assert set(linha) == {"id", "razao_social", "nome_fantasia", "cidade", "uf", "susep_alerta",
                          "vinculos"}  # fmt: skip
    assert ana.get("/base-corretores", params={"busca": "gama corr"}).json()["total"] == 1
    conf = ana.get("/base-corretores", params={"seguradora": "mapfre", "situacao": "confirmado"})
    assert [i["razao_social"][:4] for i in conf.json()["itens"]] == ["ALFA"]
    sem = ana.get("/base-corretores", params={"seguradora": "mapfre", "situacao": "sem_cadastro"})
    assert "ALFA" not in {i["razao_social"][:4] for i in sem.json()["itens"]}
    assert ana.get("/base-corretores", params={"situacao": "x"}).status_code == 422
    pagina = ana.get("/base-corretores", params={"por_pagina": 1, "pagina": 2}).json()
    assert len(pagina["itens"]) == 1 and pagina["total"] >= 3


def test_seguradoras_na_ordem_da_planilha(clientes: dict[str, TestClient]) -> None:
    r = clientes["ana"].get("/base-corretores/seguradoras")
    assert r.status_code == 200
    segs = r.json()
    assert segs[0] == {"codigo": "bradesco", "nome": "Bradesco", "ordem": 1}
    assert [s["codigo"] for s in segs[:13]][-1] == "metlife"


def test_corretor_do_portal_nunca_le(clientes: dict[str, TestClient]) -> None:
    for rota in ("", "/seguradoras", "/revisao"):
        assert clientes["corretor"].get(f"/base-corretores{rota}").status_code == 403


def test_sem_sessao_401(cliente: TestClient) -> None:
    assert cliente.get("/base-corretores").status_code == 401


def test_fila_so_gestor(clientes: dict[str, TestClient], owner_engine: Engine) -> None:
    fila_id = fila_aberta(owner_engine, "match_nome")[0].id
    for nome in ("adm", "ana"):
        c = clientes[nome]
        assert c.get("/base-corretores/revisao").status_code == 403
        r = c.post(f"/base-corretores/revisao/{fila_id}/decisao", json={"acao": "ignorar"})
        assert r.status_code == 403
        assert c.post("/base-corretores/revisao/pre-aprovados/aprovar").status_code == 403
    assert fila_aberta(owner_engine, "match_nome")[0].id == fila_id


def test_fila_e_decisao_reaproveitam_revisao(
    clientes: dict[str, TestClient], owner_engine: Engine
) -> None:
    g = clientes["gestor"]
    fila = g.get("/base-corretores/revisao", params={"tipo": "match_nome"}).json()
    assert fila["abas"]["match_nome"] == fila["total"] == 1
    it = fila["itens"][0]
    gama = corretor(owner_engine, GAMA)
    assert it["pre_aprovado"] is True
    assert it["candidato"] == {"corretor_id": str(gama.id), "nome": gama.nome, "score": 100}
    rota = f"/base-corretores/revisao/{it['id']}"
    assert g.post(f"{rota}/decisao", json={"acao": "trocar"}).status_code == 422
    r = g.post(f"{rota}/decisao", json={"acao": "trocar", "valor": "123"})
    assert r.status_code == 422  # match_nome troca por corretor, não por número
    r = g.post(f"{rota}/decisao", json={"acao": "aprovar"})
    assert r.status_code == 200 and r.json() == {"id": it["id"], "decisao": "aprovar"}
    v = consultar(
        owner_engine,
        "SELECT * FROM vinculos_seguradora WHERE corretor_id = :c AND seguradora = 'mapfre'",
        c=gama.id,
    )[0]
    assert (v.status_verificado, v.fonte, v.codigo_na_seguradora) == ("cadastrado", "csv", "300")
    assert g.post(f"{rota}/decisao", json={"acao": "ignorar"}).json()["detail"] == "ja_resolvido"
    assert g.post(f"{rota}/desfazer").status_code == 409
    assert g.post("/base-corretores/revisao/999999/desfazer").status_code == 404
    r = g.post("/base-corretores/revisao/999999/decisao", json={"acao": "ignorar"})
    assert r.status_code == 404


def test_erro_no_efeito_desfaz_a_decisao(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    fila_id = item(owner_engine, tenant, "atribuir_responsavel", BETA)
    r = clientes["gestor"].post(
        f"/base-corretores/revisao/{fila_id}/decisao", json={"acao": "aprovar"}
    )
    assert r.status_code == 422 and r.json()["detail"] == "fora_do_escopo"
    assert fila_aberta(owner_engine, "atribuir_responsavel")[0].id == fila_id


def test_trocar_por_candidato_listado(
    clientes: dict[str, TestClient], owner_engine: Engine
) -> None:
    fila_id = fila_aberta(owner_engine, "match_nome")[0].id
    beta = corretor(owner_engine, BETA)
    r = clientes["gestor"].post(
        f"/base-corretores/revisao/{fila_id}/decisao",
        json={"acao": "trocar", "corretor_id": str(beta.id)},
    )
    assert r.status_code == 200 and r.json()["decisao"] == "aprovar:2"  # BETA é o 2º candidato
    assert consultar(
        owner_engine,
        "SELECT 1 FROM vinculos_seguradora WHERE corretor_id = :c AND seguradora = 'mapfre'",
        c=beta.id,
    )


def test_lote_dos_pre_aprovados_e_isolamento(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    outro = criar_inquilino(owner_engine, "Outra")
    carregar(owner_engine, outro)
    alheio = item(owner_engine, outro, "sumiu_da_planilha", None, pre_aprovar=True)
    # pré-aprovado com payload quebrado: erro só nele
    quebrado = item(owner_engine, tenant, "match_nome", None, pre_aprovar=True, seguradora="X",
                    codigo="9")  # fmt: skip
    g = clientes["gestor"]
    assert str(alheio) not in json.dumps(g.get("/base-corretores/revisao").json()["itens"])
    r = g.post(f"/base-corretores/revisao/{alheio}/decisao", json={"acao": "ignorar"})
    assert r.status_code == 404
    lote = g.post("/base-corretores/revisao/pre-aprovados/aprovar")
    assert lote.status_code == 200, lote.text
    assert lote.json() == {
        "aplicados": 1,
        "erros": [{"id": quebrado, "codigo": "seguradora_desconhecida"}],
    }
    assert fila_aberta(owner_engine, "match_nome")[0].id == quebrado
    # o item do outro tenant segue aberto e a base dele não aparece aqui
    assert consultar(owner_engine, "SELECT resolvido_em FROM fila_revisao WHERE id = :i",
                     i=alheio)[0].resolvido_em is None  # fmt: skip
    total = g.get("/base-corretores").json()["total"]
    meus = consultar(
        owner_engine,
        "SELECT count(*) AS n FROM corretores WHERE tenant_id = :t AND anonimizado_em IS NULL",
        t=tenant,
    )[0].n
    assert total == meus


def test_trocar_por_corretor_fora_dos_candidatos(
    clientes: dict[str, TestClient], owner_engine: Engine
) -> None:
    it = fila_aberta(owner_engine, "match_nome")[0]
    cands = [c["corretor_id"] for c in it.payload["candidatos"]]
    outro = consultar(
        owner_engine,
        "SELECT id, documento FROM corretores WHERE tipo = 'pj' AND NOT (id::text = ANY(:c))"
        " AND documento IS NOT NULL ORDER BY nome LIMIT 1",
        c=cands,
    )[0]
    r = clientes["gestor"].post(
        f"/base-corretores/revisao/{it.id}/decisao",
        json={"acao": "trocar", "corretor_id": str(outro.id)},
    )
    assert r.status_code == 200 and r.json()["decisao"] == f"trocar:{outro.documento}"
