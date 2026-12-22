"""/base-corretores pela API (spec 011, telas): leitura para internos, corretor do portal barrado,
fila lida por todo interno sem máscara (spec 011b P2) e decidida só pelo gestor, decisão
reaproveitando revisao.py, lote dos pré-aprovados, isolamento entre tenants. Só dados fictícios."""

import uuid
from collections.abc import Iterator
from io import BytesIO
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import Engine, text

from app.base_corretores import estado
from app.base_corretores.matcher import RegistroFonte
from tests.base_corretores.test_cruzamento_db import POR_NOME_GAMA, rodar
from tests.base_corretores.test_importador_db import carregar, consultar, corretor
from tests.base_corretores.test_revisao_db import item
from tests.conftest import criar_inquilino, criar_usuario, logar, novo_cliente
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA, CPF, GAMA
from tests.test_carteira_db import gerar_cnpj

ALFA_MAPFRE = RegistroFonte("100", "ALFA NA SEGURADORA", ALFA, None, None)
PAPEIS = {"gestor": "gestor", "adm": "administrativo", "ana": "comercial"}
SEM_PEDIDOS = {"pedidos_concluidos": 0, "pedidos_com_robo": 0}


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
    assert linha["vinculos"]["mapfre"] == {
        "estado": "confirmado", "fonte": "csv", "texto_planilha": "cadastrado",
        "situacao": "cadastrado",
    }  # fmt: skip
    assert linha["vinculos"]["youse"]["estado"] == "so_planilha"
    assert linha["vinculos"]["youse"]["situacao"] == "filial"
    assert set(linha) == {"id", "razao_social", "nome_fantasia", "documento", "susep", "cidade",
                          "uf", "susep_alerta", "vinculos"}  # fmt: skip
    assert linha["documento"] == ALFA and linha["susep"] == "123456"
    por_susep = ana.get("/base-corretores", params={"busca": "123456"}).json()["itens"]
    assert ALFA in {i["documento"] for i in por_susep}
    assert ana.get("/base-corretores", params={"busca": "gama corr"}).json()["total"] == 1
    conf = ana.get("/base-corretores", params={"seguradora": "mapfre", "situacao": "cadastrado"})
    assert [i["razao_social"][:4] for i in conf.json()["itens"]] == ["ALFA"]
    vazio = ana.get("/base-corretores", params={"seguradora": "mapfre", "situacao": "vazio"})
    assert "ALFA" not in {i["razao_social"][:4] for i in vazio.json()["itens"]}
    for invalida in ("x", "confirmado", "nao_verificado"):
        assert ana.get("/base-corretores", params={"situacao": invalida}).status_code == 422
    pagina = ana.get("/base-corretores", params={"por_pagina": 1, "pagina": 2}).json()
    assert len(pagina["itens"]) == 1 and pagina["total"] >= 3


def nomes(r: Any) -> set[str]:
    assert r.status_code == 200, r.text
    return {i["razao_social"].split()[0] for i in r.json()["itens"]}


def test_filtro_de_situacao_multiplo_vazio_e_contagem(clientes: dict[str, TestClient]) -> None:
    ana = clientes["ana"]
    # sem seguradora: situação em qualquer seguradora; lista repetível = OU
    assert "ALFA" in nomes(ana.get("/base-corretores", params={"situacao": "em_processo"}))
    duas = nomes(ana.get("/base-corretores", params=[("situacao", "em_processo"),
                                                       ("situacao", "produtor")]))  # fmt: skip
    assert {"ALFA", "Fulano"} <= duas
    assert "GAMA" not in duas
    # com seguradora: só naquela
    params = {"seguradora": "bradesco", "situacao": "cadastrado"}
    so_bradesco = nomes(ana.get("/base-corretores", params=params))
    assert "GAMA" in so_bradesco and "ALFA" not in so_bradesco
    vazio = nomes(ana.get("/base-corretores", params={"seguradora": "bradesco",
                                                       "situacao": "vazio"}))  # fmt: skip
    assert "ALFA" in vazio and "GAMA" not in vazio
    # contagem: busca+seguradora, sem o filtro de situação; bate com o filtro de cada chip
    base = {"seguradora": "mapfre"}
    todos = ana.get("/base-corretores", params=base).json()
    cont = todos["contagem_situacao"]
    assert sum(cont.values()) == todos["total"]  # com seguradora, cada linha conta uma vez
    assert cont["cadastrado"] == 1 and cont["vazio"] >= 1
    filtrado = ana.get("/base-corretores", params={**base, "situacao": "cadastrado"}).json()
    assert filtrado["contagem_situacao"] == cont and filtrado["total"] == 1
    alfa = ana.get("/base-corretores", params={"busca": ALFA[:8]}).json()["contagem_situacao"]
    assert alfa == {"cadastrado": 1, "filial": 1, "em_processo": 1, "vazio": 1}


def test_ficha(clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID) -> None:
    alfa = corretor(owner_engine, ALFA).id
    for nome in PAPEIS:
        assert clientes[nome].get(f"/base-corretores/{alfa}").status_code == 200
    f = clientes["ana"].get(f"/base-corretores/{alfa}").json()
    assert f["id"] == str(alfa)
    assert [x["seguradora"] for x in f["situacoes"]][:2] == ["bradesco", "suhai"]
    sit = {x["seguradora"]: x for x in f["situacoes"]}
    assert sit["mapfre"] == {"seguradora": "mapfre", "situacao": "cadastrado", "fonte": "csv"}
    assert sit["suhai"]["situacao"] == "em_processo"
    assert sit["bradesco"]["situacao"] is None
    assert (f["ultima_visita"], f["intervalo_visita_dias"], f["proxima_visita"]) == (
        "2026-05-04",
        30,
        "2026-06-03",
    )
    assert f["contatos"] and set(f["contatos"][0]) == {"id", "nome", "telefone", "email", "cargo",
                                                       "principal"}  # fmt: skip
    # 404: inexistente e de outro tenant (RLS); 403: corretor do portal
    outro = criar_inquilino(owner_engine, "Outra")
    carregar(owner_engine, outro)
    alheio = consultar(owner_engine, "SELECT id FROM corretores WHERE tenant_id = :t LIMIT 1",
                       t=outro)[0].id  # fmt: skip
    for cid in (uuid.uuid4(), alheio):
        r = clientes["ana"].get(f"/base-corretores/{cid}")
        assert r.status_code == 404 and r.json()["detail"] == "corretor_inexistente"
    assert clientes["corretor"].get(f"/base-corretores/{alfa}").status_code == 403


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


def test_fila_le_todo_interno_e_decide_so_gestor(
    clientes: dict[str, TestClient], owner_engine: Engine
) -> None:
    fila_id = fila_aberta(owner_engine, "match_nome")[0].id
    for nome in ("adm", "ana"):
        c = clientes[nome]
        assert c.get("/base-corretores/revisao").status_code == 200  # spec 011b P2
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
    assert r.status_code == 200 and r.json() == {
        "id": it["id"],
        "decisao": "aprovar",
        **SEM_PEDIDOS,
    }
    v = consultar(
        owner_engine,
        "SELECT * FROM vinculos_seguradora WHERE corretor_id = :c AND seguradora = 'mapfre'",
        c=gama.id,
    )[0]
    assert (v.status_verificado, v.fonte, v.codigo_na_seguradora) == ("cadastrado", "manual", "300")
    assert g.post(f"{rota}/decisao", json={"acao": "ignorar"}).json()["detail"] == "ja_resolvido"
    # desfazer: restaura o vínculo e reabre o item; de novo, já não há estado (decisão final)
    assert g.post(f"{rota}/desfazer").status_code == 200
    assert [i.id for i in fila_aberta(owner_engine, "match_nome")] == [it["id"]]
    sql = "SELECT 1 FROM vinculos_seguradora WHERE corretor_id = :c AND seguradora = 'mapfre'"
    assert consultar(owner_engine, sql + " AND fonte = 'manual'", c=gama.id) == []
    r = g.post(f"{rota}/desfazer")
    assert r.status_code == 409 and r.json()["detail"] == "decisao_final"
    # alterado depois da decisão: não desfaz
    assert g.post(f"{rota}/decisao", json={"acao": "aprovar"}).status_code == 200
    r = g.put(f"/base-corretores/{gama.id}/vinculos/mapfre", json={"situacao": "filial"})
    assert r.status_code == 200
    r = g.post(f"{rota}/desfazer")
    assert r.status_code == 409 and r.json()["detail"] == "alterado_depois"
    assert g.post("/base-corretores/revisao/999999/desfazer").status_code == 404
    assert clientes["ana"].post(f"{rota}/desfazer").status_code == 403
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
    assert r.status_code == 200 and r.json()["decisao"] == "trocar"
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
    itens = g.get("/base-corretores/revisao").json()["itens"]
    assert alheio not in {i["id"] for i in itens}
    r = g.post(f"/base-corretores/revisao/{alheio}/decisao", json={"acao": "ignorar"})
    assert r.status_code == 404
    lote = g.post("/base-corretores/revisao/pre-aprovados/aprovar")
    assert lote.status_code == 200, lote.text
    assert lote.json() == {
        "aplicados": 1,
        **SEM_PEDIDOS,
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
    assert r.status_code == 200 and r.json()["decisao"] == "trocar"


def test_busca_por_nome_fantasia_receita(
    clientes: dict[str, TestClient], owner_engine: Engine
) -> None:
    fantasia = "Horizonte Fictício"
    alfa = corretor(owner_engine, ALFA).id
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE corretores SET nome_fantasia = NULL, nome_fantasia_receita = :fantasia"
                " WHERE id = :id"
            ),
            {"fantasia": fantasia, "id": alfa},
        )

    gestor = clientes["gestor"]
    params = {"busca": " horizonte ", "seguradora": "mapfre"}
    lista = gestor.get("/base-corretores", params=params)
    assert lista.status_code == 200
    dados = lista.json()
    assert dados["total"] == 1
    assert dados["contagem_situacao"] == {"cadastrado": 1}
    assert [(linha["id"], linha["nome_fantasia"]) for linha in dados["itens"]] == [
        (str(alfa), fantasia)
    ]

    excel = gestor.get("/base-corretores/exportar.xlsx", params=params)
    assert excel.status_code == 200
    planilha = load_workbook(BytesIO(excel.content))
    aba = planilha.active
    assert aba is not None
    linhas = list(aba.values)
    assert len(linhas) == 2
    assert str(linhas[1][0]).startswith("ALFA CORRETORA")


@pytest.mark.parametrize(("busca", "visivel"), [(CPF[:7], False), (CPF, False), (CPF[3:9], True)])
def test_busca_documental_pf(clientes: dict[str, TestClient], busca: str, visivel: bool) -> None:
    gestor = clientes["gestor"]
    params = {"busca": busca, "seguradora": "mapfre"}
    lista = gestor.get("/base-corretores", params=params)
    assert lista.status_code == 200
    dados = lista.json()
    assert any(i["razao_social"].startswith("Fulano") for i in dados["itens"]) == visivel
    if not visivel:
        assert dados["total"] == len(dados["itens"]) == 0
        assert dados["contagem_situacao"] == {}
    excel = gestor.get("/base-corretores/exportar.xlsx", params=params)
    assert excel.status_code == 200
    planilha = load_workbook(BytesIO(excel.content))
    aba = planilha.active
    assert aba is not None
    assert any(str(linha[0]).startswith("Fulano") for linha in aba.values) == visivel


def test_fila_sem_mascara_para_internos(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    telefone = "+55 (27) 90000-1234"
    email = "ficticio@exemplo.test"
    fila_id = item(
        owner_engine,
        tenant,
        "contato_sem_corretor",
        None,
        corretora="Corretora Fictícia",
        telefone=telefone,
        email=email,
        contato=f"Pessoa Fictícia ({CPF})",
        documento=CPF,
        observacoes="Campo livre fictício",
        candidatos=[
            {
                "corretor_id": str(corretor(owner_engine, BETA).id),
                "score": 99,
                "email": email,
            }
        ],
    )
    # spec 011b P2 (decisão do controlador): todo papel interno vê os dados sem máscara
    for nome in PAPEIS:
        r = clientes[nome].get("/base-corretores/revisao", params={"tipo": "contato_sem_corretor"})
        assert r.status_code == 200
        dados = next(i for i in r.json()["itens"] if i["id"] == fila_id)
        assert dados["candidato"]["score"] == 99
        assert "Corretora Fictícia" in dados["resumo"]
        assert f"telefone: {telefone}" in dados["resumo"]
        assert f"email: {email}" in dados["resumo"]
        assert CPF in dados["resumo"]
        assert "***" not in dados["resumo"]
    assert clientes["corretor"].get("/base-corretores/revisao").status_code == 403


def test_desfazer_corretor_anonimizado_409(
    clientes: dict[str, TestClient], owner_engine: Engine
) -> None:
    g = clientes["gestor"]
    it = fila_aberta(owner_engine, "match_nome")[0]
    rota = f"/base-corretores/revisao/{it.id}"
    assert g.post(f"{rota}/decisao", json={"acao": "aprovar"}).status_code == 200
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE corretores SET anonimizado_em = now(), documento = NULL"
                " WHERE id = (SELECT corretor_id FROM fila_revisao WHERE id = :f)"
            ),
            {"f": it.id},
        )
    r = g.post(f"{rota}/desfazer")
    assert r.status_code == 409 and r.json()["detail"] == "corretor_anonimizado"


@pytest.mark.parametrize("falha", ["origem", "cabecalho", "ambos"])
def test_csrf_mutacoes_da_base(
    clientes: dict[str, TestClient],
    owner_engine: Engine,
    tenant: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
    falha: str,
) -> None:
    from app.base_corretores import receita

    g = clientes["gestor"]
    alfa = corretor(owner_engine, ALFA)
    contato = g.post(f"/base-corretores/{alfa.id}/contatos", json={"nome": "Contato Fictício"})
    assert contato.status_code == 201
    contato_id = contato.json()["id"]
    pendente = fila_aberta(owner_engine, "match_nome")[0]
    resolvida = pendente.id
    aprovada = g.post(f"/base-corretores/revisao/{resolvida}/decisao", json={"acao": "aprovar"})
    assert aprovada.status_code == 200, aprovada.text
    aberta = item(
        owner_engine,
        tenant,
        "match_nome",
        None,
        **{**pendente.payload, "motivo": "fixture_csrf"},
    )

    def snapshot() -> list[list[Any]]:
        return [
            consultar(
                owner_engine,
                f"SELECT to_jsonb(t) FROM {tabela} t WHERE tenant_id = :tenant"
                " ORDER BY to_jsonb(t)",
                tenant=tenant,
            )
            for tabela in (
                "corretores",
                "contatos_corretor",
                "vinculos_seguradora",
                "fila_revisao",
                "aliases_seguradora",
            )  # fmt: skip
        ]

    def consulta_inesperada() -> None:
        pytest.fail("CSRF deixou a consulta da Receita chegar ao cliente HTTP")

    monkeypatch.setattr(receita, "cliente_http", consulta_inesperada)
    antes = snapshot()
    if falha in {"origem", "ambos"}:
        g.headers["Origin"] = "https://origem-recusada.exemplo.test"
    if falha in {"cabecalho", "ambos"}:
        del g.headers["X-Requested-With"]
    base = f"/base-corretores/{alfa.id}"
    casos = [
        (
            "POST",
            "/corretores",
            {"tipo": "pj", "nome": "Corretora Fictícia", "documento": gerar_cnpj("876543210001")},
        ),
        ("PATCH", f"/corretores/{alfa.id}", {"nome": "Nome Alterado"}),
        ("POST", f"{base}/contatos", {"nome": "Outro Contato Fictício"}),
        ("PATCH", f"{base}/contatos/{contato_id}", {"nome": "Nome Alterado"}),
        ("PUT", f"{base}/vinculos/mapfre", {"situacao": "filial"}),
        ("POST", f"/base-corretores/revisao/{aberta}/decisao", {"acao": "ignorar"}),
        ("POST", f"/base-corretores/revisao/{resolvida}/desfazer", None),
        ("POST", "/base-corretores/revisao/pre-aprovados/aprovar", None),
        ("POST", "/base-corretores/receita", {"cnpj": ALFA}),
    ]
    for metodo, rota, dados in casos:
        r = g.request(metodo, rota, json=dados)
        assert r.status_code == 403 and r.json() == {"detail": "Requisição recusada"}, rota
        assert snapshot() == antes, rota


def test_fila_mostra_diferencas_do_cadastro_com_mascara(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    campos = {
        "email": ("teste@exemplo.test", "outro@exemplo.test", "t***@e***.test", "o***@e***.test"),
        "telefone": ("11900001234", "11900004321", "(**) *****-1234", "(**) *****-4321"),
        "whatsapp": ("21900005555", "21900006666", "(**) *****-5555", "(**) *****-6666"),
        "cep": ("01001000", "01002000", "[omitido]", "[omitido]"),
        "logradouro": ("Rua Fictícia", "Rua Exemplo", "[omitido]", "[omitido]"),
        "numero": ("234", "567", "[omitido]", "[omitido]"),
        "complemento": ("Sala A", "Sala B", "[omitido]", "[omitido]"),
        "uf": ("SP", "ES", "SP", "ES"),
        "multicalculo": ("Agger", "Quiver", "Agger", "Quiver"),
    }
    ids = {
        campo: item(
            owner_engine,
            tenant,
            "divergencia_planilha",
            ALFA,
            campo=campo,
            planilha=novo,
            sistema=atual,
            origem="cadastro",
            protocolo="A123456789",
        )
        for campo, (novo, atual, _, _) in campos.items()
    }
    resposta = clientes["ana"].get(
        "/base-corretores/revisao", params={"tipo": "divergencia_planilha"}
    )
    assert resposta.status_code == 200
    resumos = {i["id"]: i["resumo"] for i in resposta.json()["itens"]}
    for campo, (novo, atual, exibido_novo, exibido_atual) in campos.items():
        resumo = resumos[ids[campo]]
        assert f"planilha: {exibido_novo}; sistema: {exibido_atual}" in resumo
        assert "origem: cadastro" in resumo and "protocolo: A123456789" in resumo
        if novo != exibido_novo:
            assert f"planilha: {novo}" not in resumo and f"sistema: {atual}" not in resumo


def test_aprovar_cadastro_concluido_so_fecha_a_divergencia(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    fila_id = item(
        owner_engine,
        tenant,
        "divergencia_status",
        ALFA,
        seguradora="Mapfre",
        motivo="cadastro_concluido",
        status_anterior="outra_assessoria",
        status_verificado="cadastrado",
        origem="cadastro",
        protocolo="A123456789",
    )
    sql = "SELECT * FROM vinculos_seguradora WHERE corretor_id = :c AND seguradora = 'mapfre'"
    corretor_id = corretor(owner_engine, ALFA).id
    [antes] = consultar(owner_engine, sql, c=corretor_id)
    assert antes.fonte == "csv"
    gestor = clientes["gestor"]
    lista = gestor.get("/base-corretores/revisao", params={"tipo": "divergencia_status"})
    resumo = next(i["resumo"] for i in lista.json()["itens"] if i["id"] == fila_id)
    assert "status_anterior: outra_assessoria" in resumo and "protocolo: A123456789" in resumo
    resposta = gestor.post(f"/base-corretores/revisao/{fila_id}/decisao", json={"acao": "aprovar"})
    assert resposta.status_code == 200, resposta.text
    assert consultar(owner_engine, sql, c=corretor_id) == [antes]
    [decisao] = consultar(owner_engine, "SELECT decisao FROM fila_revisao WHERE id = :i", i=fila_id)
    assert decisao.decisao == "aprovar"


def esperado_em_python(
    conn: Any, tenant: uuid.UUID, seguradora: str | None, pedidas: set[str]
) -> tuple[list[str], dict[str, int]]:
    """A regra anterior (auditoria P7), em Python sobre a base inteira: ids e contagem."""
    contagem: dict[str, int] = {}
    ids = []
    for linha in estado.listar_base(conn, tenant):
        tags = {
            cod: None if v["tag"] == "nao_verificado" else v["tag"]
            for cod, v in linha["vinculos"].items()
        }
        if seguradora:
            presentes = {tags.get(seguradora) or "vazio"}
        else:
            presentes = {t or "vazio" for t in tags.values()}
        for p in presentes:
            contagem[p] = contagem.get(p, 0) + 1
        if not pedidas or pedidas & presentes:
            ids.append(linha["id"])
    return ids, contagem


def test_pagina_e_contagem_em_sql_iguais_a_regra_em_python(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    # "verificado" nao_verificado esconde a planilha: vira "vazio", não a situação da planilha
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE vinculos_seguradora SET status_verificado = 'nao_verificado'"
                " WHERE seguradora = 'youse'"
            )
        )
    for seguradora in (None, "mapfre", "youse", "bradesco", "nao_existe"):
        for pedidas in (set(), {"vazio"}, {"cadastrado", "produtor"}, {"filial"}):
            with owner_engine.connect() as conn:
                ids, contagem = esperado_em_python(conn, tenant, seguradora, pedidas)
            params: dict[str, Any] = {"situacao": sorted(pedidas), "por_pagina": 2}
            if seguradora:
                params["seguradora"] = seguradora
            for pagina in (1, 2, 99):
                r = clientes["ana"].get("/base-corretores", params={**params, "pagina": pagina})
                corpo = r.json()
                assert r.status_code == 200, r.text
                assert [i["id"] for i in corpo["itens"]] == ids[(pagina - 1) * 2 : pagina * 2]
                assert corpo["total"] == len(ids)
                assert corpo["contagem_situacao"] == contagem
