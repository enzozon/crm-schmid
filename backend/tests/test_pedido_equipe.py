"""Spec 044: pedido de cadastro criado pela equipe, com aceite da corretora pelo link.

Só dados fictícios: CNPJ gerado, PDF feito aqui, @exemplo.com. Nada sai para a rede.
"""

import io
import json
import logging
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas  # type: ignore[import-untyped]
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.cadastros import leitura_pdf, vistoria
from app.publico.aceite import sha256_aceite
from app.robos import avisos, bradesco_cadastro, metlife_worker
from app.robos.batimento import bater
from tests.test_cadastro_db import _alembic
from tests.test_carteira_db import contexto, gerar_cnpj, inserir_corretor
from tests.test_ia_extracao import VALIDA, Falso, resposta, rodar
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_documentos import raiz as raiz
from tests.test_publico_pedido import COMPLEMENTO, aceite, pedido, socio
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_bradesco_cadastro import DIA_UTIL_10H

CNPJ = gerar_cnpj("998887770001")
OUTRO_CNPJ = gerar_cnpj("776665550001")
FICHA = {
    "tipo": "pj",
    "documento": CNPJ,
    "nome": "Corretora Fictícia Alfa Ltda",
    "susep": "202099887",
    "cep": "29000000",
    "logradouro": "Rua Fictícia",
    "numero": "10",
    "bairro": "Centro",
    "cidade": "Vitória",
    "uf": "ES",
    "email": "alfa@exemplo.com",
    "telefone": "2733330000",
    "whatsapp": "27999990000",
    "municipio_receita": "VITORIA",
    "uf_receita": "ES",
    "razao_social_receita": "CORRETORA FICTICIA ALFA LTDA",
    "situacao_receita": "ATIVA",
}
TODAS = ["excelsior", "bradesco", "mapfre"]


def sql(owner: Engine, consulta: str, **p: Any) -> Any:
    with owner.begin() as conn:
        r = conn.execute(text(consulta), p)
        return r.all() if r.returns_rows else None


@pytest.fixture
def corretor(owner_engine: Engine, tenant: uuid.UUID, equipe: dict[str, Pessoa]) -> str:
    with owner_engine.begin() as conn:
        return str(inserir_corretor(conn, tenant, equipe["comercial"].id, "x", **FICHA))


@pytest.fixture
def adm(equipe: dict[str, Pessoa]) -> TestClient:
    return interno(equipe["administrativo"])


def criar(adm: TestClient, corretor: str, **mudar: Any) -> str:
    r = adm.post("/cadastros/pedidos", json={"corretor_id": corretor, "seguradoras": TODAS} | mudar)
    assert r.status_code == 201, r.text
    assert set(r.json()) == {"id", "protocolo"}
    return str(r.json()["id"])


def link(adm: TestClient, pedido_id: str) -> str:
    r = adm.post(f"/cadastros/pedidos/{pedido_id}/link")
    assert r.status_code == 201, r.text
    return str(r.json()["link"].split("#")[1])


def aceitar(portal: TestClient, token: str, segs: list[str], **mais: Any) -> Any:
    corpo = {"token": token, "seguradoras": segs, "aceite": aceite(segs)} | mais
    return portal.post("/publico/completar", json=corpo)


def pares(adm: TestClient, pedido_id: str) -> dict[str, Any]:
    return {p["seguradora"]: p for p in adm.get(f"/cadastros/pedidos/{pedido_id}").json()["pares"]}


def preparar(adm: TestClient, par: str) -> Any:
    """Caminho normal até a fila: pendente -> em_analise -> pronto_para_envio."""
    rota = f"/cadastros/pares/{par}/status"
    assert adm.post(rota, json={"para": "em_analise"}).status_code == 200
    return adm.post(rota, json={"para": "pronto_para_envio"})


def pdf(*linhas: str, paginas: int = 1) -> bytes:
    saida = io.BytesIO()
    tela = Canvas(saida)
    for _ in range(paginas):
        for i, linha in enumerate(linhas):
            tela.drawString(40, 800 - 16 * i, linha)
        tela.showPage()
    tela.save()
    return saida.getvalue()


def cartao(cnpj: str = CNPJ, cidade: str = "VITORIA", situacao: str = "ATIVA") -> bytes:
    f = f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"
    return pdf(
        "NÚMERO DE INSCRIÇÃO", f, "MATRIZ",
        "COMPROVANTE DE INSCRIÇÃO E DE SITUAÇÃO CADASTRAL",
        "NOME EMPRESARIAL", "CORRETORA FICTICIA ALFA LTDA",
        "CEP", "29.000-000", "MUNICÍPIO", cidade, "UF", "ES",
        "SITUAÇÃO CADASTRAL", situacao, "DATA DA SITUAÇÃO CADASTRAL", "01/01/2020",
    )  # fmt: skip


def anexar(
    adm: TestClient, owner: Engine, pedido_id: str, conteudo: bytes, tipo: str = "cartao_cnpj"
) -> str:
    tipos = [{"tipo": "cartao_cnpj", "max": 3}, {"tipo": "contrato_social", "max": 3}]
    sql(
        owner,
        "UPDATE seguradora_config SET requisitos = CAST(:r AS jsonb) WHERE seguradora = 'mapfre'",
        r=json.dumps({"campos": [], "documentos": tipos}),
    )
    extensao = "pdf" if conteudo.startswith(b"%PDF") else "png"
    r = adm.post(
        f"/cadastros/pedidos/{pedido_id}/documentos",
        params={"tipo": tipo, "extensao": extensao},
        content=conteudo,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def ler(adm: TestClient, pedido_id: str, documento: str) -> Any:
    return adm.post(f"/cadastros/pedidos/{pedido_id}/ler-documento/{documento}")


# --- criação ---


def test_novo_pedido_mostra_ficha_situacao_e_aberto(
    adm: TestClient, corretor: str, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    sql(
        owner_engine,
        "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora, status_planilha,"
        " fonte, verificado_em) VALUES (:t, :c, 'mapfre', 'cadastrado', 'manual', now())",
        t=tenant,
        c=corretor,
    )
    r = adm.get(f"/cadastros/corretores/{corretor}/novo-pedido").json()
    assert (r["ficha"]["cnpj"], r["ficha"]["cidade"]) == (CNPJ, "Vitória")
    assert {x["seguradora"]: x["marcada"] for x in r["seguradoras"]} == {
        "excelsior": True,
        "bradesco": True,
        "mapfre": False,
    }
    mapfre = next(x for x in r["seguradoras"] if x["seguradora"] == "mapfre")
    assert mapfre["situacao"] == "cadastrado" and mapfre["situacao_em"]
    assert r["pedido_aberto"] is None

    corpo = {"corretor_id": corretor, "seguradoras": TODAS}
    recusa = adm.post("/cadastros/pedidos", json=corpo)
    assert (recusa.status_code, recusa.json()) == (422, {"detail": {"campo": "confirmar"}})
    pedido_id = criar(adm, corretor, confirmar=["mapfre"])
    aberto = adm.get(f"/cadastros/corretores/{corretor}/novo-pedido").json()["pedido_aberto"]
    assert (aberto["id"], aberto["origem"]) == (pedido_id, "equipe")
    repetido = adm.post("/cadastros/pedidos", json=corpo | {"confirmar": ["mapfre"]})
    assert (repetido.status_code, repetido.json()) == (409, {"detail": "pedido_aberto"})


def test_copia_a_ficha_e_deixa_perguntas_em_aberto(
    adm: TestClient, corretor: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    sql(owner_engine, "UPDATE corretores SET cep = '123', telefone = '27 3333' WHERE tipo = 'pj'")
    p = adm.get(f"/cadastros/pedidos/{criar(adm, corretor)}").json()
    assert (p["origem"], p["corretor_id"]) == ("equipe", corretor)
    assert p["responsavel_id"] == str(equipe["comercial"].id)
    assert (p["cnpj"], p["razao_social"], p["cidade"]) == (CNPJ, FICHA["nome"], "Vitória")
    assert p["cep"] is None  # CEP inválido na ficha não derruba a criação
    assert p["aceite"] is None and p["socios"] == []
    assert [p[c] for c in ("pep", "retem_inss", "outra_corretora", "relacao_youse")] == [None] * 4
    assert {x["trava"] for x in p["pares"]} == {"sem_aceite"}
    assert {x["status"] for x in p["pares"]} == {"pendente"}
    trilha = sql(
        owner_engine, "SELECT acao FROM auditoria_cadastro WHERE pedido_id = :p", p=p["id"]
    )
    assert [a for (a,) in trilha] == ["criar_pedido_equipe"]


@pytest.mark.parametrize(
    ("mudar", "campo"),
    [
        ({"seguradoras": []}, "seguradoras"),
        ({"seguradoras": ["excelsior", "excelsior"]}, "seguradoras"),
        ({"seguradoras": ["youse"]}, "seguradoras"),  # sem configuração no tenant
        (
            {"enviadas": [{"seguradora": "mapfre", "protocolo": "1", "data": "2026-01-02"}]},
            "seguradoras",
        ),
        (
            {
                "seguradoras": ["mapfre"],
                "enviadas": [{"seguradora": "bradesco", "protocolo": "1", "data": "2999-01-01"}],
            },
            "enviadas",
        ),
    ],
)
def test_criacao_invalida(
    adm: TestClient, corretor: str, mudar: dict[str, Any], campo: str, owner_engine: Engine
) -> None:
    r = adm.post("/cadastros/pedidos", json={"corretor_id": corretor, "seguradoras": TODAS} | mudar)
    assert (r.status_code, r.json()) == (422, {"detail": {"campo": campo}})
    assert sql(owner_engine, "SELECT count(*) FROM pedidos_cadastro") == [(0,)]


def test_so_pj_do_proprio_tenant(
    adm: TestClient, corretor: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    with owner_engine.begin() as conn:
        pf = inserir_corretor(conn, equipe["gestor"].tenant, equipe["comercial"].id, "123456780")
    vizinho = interno(equipe["gestor_t2"])
    for cliente, alvo in ((adm, str(pf)), (adm, str(uuid.uuid4())), (vizinho, corretor)):
        assert cliente.get(f"/cadastros/corretores/{alvo}/novo-pedido").status_code == 404
        corpo = {"corretor_id": alvo, "seguradoras": ["excelsior"]}
        assert cliente.post("/cadastros/pedidos", json=corpo).status_code == 404


# --- trava do aceite ---


def test_sem_aceite_nenhum_caminho_prepara(
    adm: TestClient,
    corretor: str,
    owner_engine: Engine,
    app_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    pedido_id = criar(adm, corretor)
    par = pares(adm, pedido_id)["excelsior"]["id"]
    r = preparar(adm, par)
    assert (r.status_code, r.json()) == (409, {"codigo": "sem_aceite"})
    gestor = equipe["gestor"]
    # direto no banco: como crm_app pela função e como dono pela tabela
    for motor, comando in (
        (app_engine, "SELECT cadastro_mudar_status(:p, 'pronto_para_envio', NULL, NULL, NULL)"),
        (owner_engine, "UPDATE pedido_seguradoras SET status = 'pronto_para_envio' WHERE id = :p"),
    ):
        with pytest.raises(DBAPIError, match="sem_aceite"), motor.begin() as conn:
            contexto(conn, gestor.tenant, gestor.token)
            conn.execute(text(comando), {"p": par})
    # mesmo com o status forçado (gatilho desligado), o disparo e o snapshot recusam
    sql(owner_engine, "ALTER TABLE pedido_seguradoras DISABLE TRIGGER USER")
    try:
        sql(
            owner_engine,
            "UPDATE pedido_seguradoras SET status = 'pronto_para_envio' WHERE id = :p",
            p=par,
        )
    finally:
        sql(owner_engine, "ALTER TABLE pedido_seguradoras ENABLE TRIGGER USER")
    r = adm.post(f"/cadastros/pares/{par}/robo")
    assert (r.status_code, r.json()) == (409, {"detail": "sem_aceite"})
    assert sql(owner_engine, "SELECT count(*) FROM robo_execucoes") == [(0,)]


def test_aceite_parcial_libera_so_as_aceitas(
    adm: TestClient, portal: TestClient, corretor: str, owner_engine: Engine
) -> None:
    pedido_id = criar(adm, corretor)
    token = link(adm, pedido_id)
    assert aceitar(portal, token, ["excelsior", "mapfre"]).status_code == 204
    p = pares(adm, pedido_id)
    assert {k: v["trava"] for k, v in p.items()} == {
        "excelsior": None,
        "mapfre": None,
        "bradesco": "sem_aceite",
    }
    assert preparar(adm, p["excelsior"]["id"]).status_code == 200
    assert preparar(adm, p["bradesco"]["id"]).json() == {"codigo": "sem_aceite"}
    # a já aceita não é pedida de novo; aceitar o resto não desfaz a ciência anterior
    assert aceitar(portal, token, ["excelsior"]).json() == {"detail": {"campo": "seguradoras"}}
    assert aceitar(portal, token, ["bradesco"]).status_code == 204
    ciencias = sql(
        owner_engine,
        "SELECT robo_snapshot(tenant_id, id) -> 'aceite' ->> 'ciencia' FROM pedido_seguradoras",
    )
    assert ciencias == [("true",)] * 3


def test_link_nao_adiciona_seguradora_nem_vale_vencido(
    adm: TestClient, portal: TestClient, corretor: str, owner_engine: Engine
) -> None:
    pedido_id = criar(adm, corretor, seguradoras=["excelsior"])
    token = link(adm, pedido_id)
    for segs in (["bradesco"], ["excelsior", "bradesco"]):
        r = aceitar(portal, token, segs)
        assert (r.status_code, r.json()) == (422, {"detail": {"campo": "seguradoras"}})
    assert list(pares(adm, pedido_id)) == ["excelsior"]
    assert sql(owner_engine, "SELECT count(*) FROM pedido_aceites") == [(0,)]
    sql(owner_engine, "UPDATE pedidos_cadastro SET token_expira_em = now() - interval '1 s'")
    errado = "A" * 43
    vencido, falso = (
        portal.post("/publico/completar/ler", json={"token": t}) for t in (token, errado)
    )
    assert vencido.status_code == falso.status_code == 422
    assert vencido.json() == falso.json() == {"detail": {"campo": "token"}}
    assert aceitar(portal, token, ["excelsior"]).json() == {"detail": {"campo": "token"}}


def test_link_le_mascarado_e_so_no_pedido_da_equipe(
    adm: TestClient, portal: TestClient, corretor: str, owner_engine: Engine
) -> None:
    enviadas = [{"seguradora": "bradesco", "protocolo": "PROT-9", "data": "2026-01-02"}]
    pedido_id = criar(adm, corretor, seguradoras=["excelsior", "mapfre"], enviadas=enviadas)
    anexar(adm, owner_engine, pedido_id, cartao())
    token = link(adm, pedido_id)
    r = portal.post("/publico/completar/ler", json={"token": token})
    corpo = r.json()
    assert corpo["equipe"]["seguradoras"] == ["excelsior", "mapfre"]
    assert corpo["equipe"]["dados"]["cnpj"] == "•••" + CNPJ[-2:]
    assert corpo["equipe"]["dados"]["razao_social"] == "C••• F••• A••• L•••"
    for claro in (
        CNPJ,
        "Alfa",
        "alfa@",
        "Vitória",
        "Fictícia",
        "202099887",
        "PROT-9",
        "2733330000",
    ):
        assert claro not in r.text
    # o cartão que a equipe anexou não é pedido inteiro de novo, nem aparece ou sai pelo link
    assert {d["tipo"]: d["max"] for d in corpo["documentos"]}["cartao_cnpj"] == 2
    cabecalho = {"X-Completar-Token": token}
    assert portal.get("/publico/documentos", headers=cabecalho).json() == []
    [(doc,)] = sql(owner_engine, "SELECT id FROM pedido_documentos")
    assert portal.delete(f"/publico/documentos/{doc}", headers=cabecalho).status_code == 422
    assert sql(owner_engine, "SELECT count(*) FROM pedido_documentos") == [(1,)]
    outro = portal.post("/publico/pedidos", json=pedido()).json()["token"]
    assert portal.post("/publico/completar/ler", json={"token": outro}).json()["equipe"] is None


def test_corretora_aponta_erro_em_texto_livre(
    adm: TestClient, portal: TestClient, corretor: str
) -> None:
    pedido_id = criar(adm, corretor)
    token = link(adm, pedido_id)
    so_texto = {"token": token, "erro_apontado": "  o bairro mudou  "}
    assert portal.post("/publico/completar", json=so_texto).status_code == 204
    par = pares(adm, pedido_id)["mapfre"]
    assert par["historico"][-1]["observacao"] == "erro apontado pela corretora: o bairro mudou"
    assert par["trava"] == "sem_aceite"
    for p in pares(adm, pedido_id).values():
        r = adm.post(f"/cadastros/pares/{p['id']}/status", json={"para": "cancelado"})
        assert r.status_code == 200
    r = portal.post("/publico/completar", json=so_texto)
    assert (r.status_code, r.json()) == (422, {"detail": {"campo": "erro_apontado"}})
    vazio = portal.post("/publico/completar", json={"token": token})
    assert vazio.json() == {"detail": {"campo": "seguradoras"}}
    do_portal = portal.post("/publico/pedidos", json=pedido()).json()["token"]
    r = portal.post("/publico/completar", json={"token": do_portal, "erro_apontado": "x"})
    assert (r.status_code, r.json()) == (422, {"detail": {"campo": "erro_apontado"}})


def test_perguntas_em_aberto_vao_para_o_link(
    adm: TestClient, portal: TestClient, corretor: str
) -> None:
    pedido_id = criar(adm, corretor)
    token = link(adm, pedido_id)
    rota = f"/cadastros/pedidos/{pedido_id}/complemento"
    assert adm.put(rota, json={"socios": [socio(1), socio(2)]}).status_code == 200
    faltam = portal.post("/publico/completar/ler", json={"token": token}).json()["perguntas"]
    assert {"retem_inss", "outra_corretora", "pep"} <= set(faltam)
    respostas = {
        "relacao_youse": False,
        "producao_zurich": 0,
        "linha_negocio_zurich": "Vida",
        "pep": False,
        "regime_tributario": "Lucro Real",
        "ranking_seguradoras": [],
        "patrimonio_liquido": 1,
        "retem_inss": False,
        "outra_corretora": True,
    }
    r = portal.post("/publico/completar/perguntas", json={"token": token} | respostas)
    assert r.json() == {"detail": {"campo": "outras_corretoras_cnpj"}}
    respostas["outras_corretoras_cnpj"] = [OUTRO_CNPJ]
    r = portal.post("/publico/completar/perguntas", json={"token": token} | respostas)
    assert r.status_code == 204, r.text
    p = adm.get(f"/cadastros/pedidos/{pedido_id}").json()
    assert (p["retem_inss"], p["outras_corretoras_cnpj"]) == (False, [OUTRO_CNPJ])


def test_link_nao_troca_resposta_da_equipe(
    adm: TestClient, portal: TestClient, corretor: str
) -> None:
    pedido_id = criar(adm, corretor)
    rota = f"/cadastros/pedidos/{pedido_id}/complemento"
    assert adm.put(rota, json={"retem_inss": False}).status_code == 200
    dados = COMPLEMENTO | {
        "token": link(adm, pedido_id),
        "retem_inss": True,
        "retem_inss_seguradora": "Outra",
        "retem_inss_cnpj": OUTRO_CNPJ,
    }
    r = portal.post("/publico/completar/dados", json=dados)
    assert r.status_code == 204, r.text
    p = adm.get(f"/cadastros/pedidos/{pedido_id}").json()
    assert (p["retem_inss"], p["retem_inss_cnpj"], len(p["socios"])) == (False, None, 2)


def test_edicao_depois_do_aceite_fica_no_historico(
    adm: TestClient, portal: TestClient, corretor: str
) -> None:
    pedido_id = criar(adm, corretor)
    aceitar(portal, link(adm, pedido_id), ["excelsior"])
    r = adm.patch(f"/cadastros/pedidos/{pedido_id}", json={"bairro": "Outro Bairro"})
    assert r.status_code == 200, r.text
    p = pares(adm, pedido_id)
    ultimo = p["excelsior"]["historico"][-1]
    assert (ultimo["observacao"], ultimo["origem"]) == (
        "editado depois do aceite: bairro",
        "interno",
    )
    assert p["excelsior"]["trava"] is None
    assert len(p["bradesco"]["historico"]) == 1


# --- enviado por fora ---


def test_enviado_por_fora_fica_em_analise_e_fora_da_fila(
    adm: TestClient, portal: TestClient, corretor: str, owner_engine: Engine
) -> None:
    enviadas = [{"seguradora": "bradesco", "protocolo": "PROT-9", "data": "2026-01-02"}]
    pedido_id = criar(adm, corretor, seguradoras=["excelsior"], enviadas=enviadas)
    par = pares(adm, pedido_id)["bradesco"]
    assert (par["status"], par["protocolo_seguradora"]) == ("em_analise", "PROT-9")
    assert (par["enviado_por_fora_em"], par["trava"]) == ("2026-01-02", "enviado_por_fora")
    assert "02/01/2026" in par["historico"][0]["observacao"]
    rota = f"/cadastros/pares/{par['id']}/status"
    r = adm.post(rota, json={"para": "pronto_para_envio"})
    assert (r.status_code, r.json()) == (409, {"codigo": "enviado_por_fora"})
    r = aceitar(portal, link(adm, pedido_id), ["bradesco"])
    assert r.json() == {"detail": {"campo": "seguradoras"}}
    assert adm.post(rota, json={"para": "concluido"}).status_code == 200
    # quem não foi enviado por fora continua sem o atalho
    excelsior = f"/cadastros/pares/{pares(adm, pedido_id)['excelsior']['id']}/status"
    assert adm.post(excelsior, json={"para": "em_analise"}).status_code == 200
    assert adm.post(excelsior, json={"para": "concluido"}).status_code == 409


# --- permissões e isolamento ---


def test_comercial_403_e_nao_le_pelo_banco(
    adm: TestClient, corretor: str, app_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    pedido_id = criar(adm, corretor)
    comercial = interno(equipe["comercial"])
    base = f"/cadastros/pedidos/{pedido_id}"
    for metodo, rota, corpo in (
        ("GET", f"/cadastros/corretores/{corretor}/novo-pedido", None),
        ("POST", "/cadastros/pedidos", {"corretor_id": corretor, "seguradoras": ["mapfre"]}),
        ("POST", f"{base}/ler-documento/{uuid.uuid4()}", None),
        ("GET", f"{base}/divergencias", None),
        ("POST", f"{base}/divergencias/cidade/conferir", None),
    ):
        assert comercial.request(metodo, rota, json=corpo).status_code == 403, rota
    assert comercial.get(base).status_code == 404
    vizinho = interno(equipe["gestor_t2"])
    assert vizinho.get(f"{base}/divergencias").status_code == 404
    assert vizinho.post(f"{base}/divergencias/cidade/conferir").status_code == 404
    esperado = {"gestor": (1, 3, 3), "comercial": (0, 0, 0), "gestor_t2": (0, 0, 0)}
    for nome, total in esperado.items():
        with app_engine.begin() as conn:
            contexto(conn, equipe[nome].tenant, equipe[nome].token)
            assert (
                tuple(
                    conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one()
                    for t in ("pedidos_cadastro", "pedido_seguradoras", "pedido_historico")
                )
                == total
            )
    with pytest.raises(DBAPIError, match="sem permissão"), app_engine.begin() as conn:
        contexto(conn, equipe["comercial"].tenant, equipe["comercial"].token)
        conn.execute(text("SELECT * FROM cadastro_criar_pedido_equipe('{}')"))


def test_comercial_continua_vendo_pedido_do_portal(
    portal: TestClient, equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    assert portal.post("/publico/pedidos", json=pedido()).status_code == 201
    with app_engine.begin() as conn:
        contexto(conn, equipe["comercial"].tenant, equipe["comercial"].token)
        for tabela, n in (("pedidos_cadastro", 1), ("pedido_seguradoras", 2)):
            assert conn.execute(text(f"SELECT count(*) FROM {tabela}")).scalar_one() == n
        assert conn.execute(text("SELECT count(*) FROM pedido_historico")).scalar_one() >= 2


# --- leitura de documento e divergências ---


def test_cartao_com_cidade_diferente_mostra_as_duas_fontes(
    adm: TestClient,
    corretor: str,
    owner_engine: Engine,
    app_engine: Engine,
    equipe: dict[str, Pessoa],
    caplog: pytest.LogCaptureFixture,
) -> None:
    pedido_id = criar(adm, corretor)
    documento = anexar(adm, owner_engine, pedido_id, cartao(cidade="SERRA"))
    caplog.set_level(logging.DEBUG)
    r = ler(adm, pedido_id, documento)
    assert r.status_code == 200, r.text
    campos = {c["campo"]: c for c in r.json()["campos"]}
    assert {k: v["valor"] for k, v in campos.items()} == {
        "cnpj": CNPJ,
        "razao_social": "CORRETORA FICTICIA ALFA LTDA",
        "cep": "29000000",
        "cidade": "SERRA",
        "uf": "ES",
        "situacao": "ATIVA",
    }
    assert (campos["cidade"]["trecho"], campos["cidade"]["pagina"]) == ("MUNICÍPIO SERRA", 1)
    assert "SERRA" not in caplog.text and CNPJ not in caplog.text
    # nada foi gravado no pedido
    assert adm.get(f"/cadastros/pedidos/{pedido_id}").json()["cidade"] == "Vitória"

    rota = f"/cadastros/pedidos/{pedido_id}/divergencias"
    [d] = adm.get(rota).json()
    assert (d["campo"], d["bloqueia"], d["conferida_em"]) == ("cidade", False, None)
    assert {(v["fonte"], v["valor"]) for v in d["valores"]} == {
        ("documento", "SERRA"),
        ("ficha", "Vitória"),
        ("pedido", "Vitória"),
        ("receita", "VITORIA"),
    }
    assert adm.post(f"{rota}/cidade/conferir").status_code == 204
    [d] = adm.get(rota).json()
    assert d["conferida_por"] and d["conferida_em"]
    for nome, total in (("gestor", 1), ("comercial", 0), ("gestor_t2", 0)):
        with app_engine.begin() as conn:
            contexto(conn, equipe[nome].tenant, equipe[nome].token)
            consulta = text("SELECT count(*) FROM pedido_divergencias_conferidas")
            assert conn.execute(consulta).scalar_one() == total
    # valor novo reabre
    adm.patch(f"/cadastros/pedidos/{pedido_id}", json={"cidade": "Vila Velha"})
    assert adm.get(rota).json()[0]["conferida_em"] is None
    assert adm.post(f"{rota}/uf/conferir").json() == {"detail": "sem_divergencia"}
    assert adm.post(f"{rota}/inexistente/conferir").status_code == 404


@pytest.mark.parametrize(
    ("conteudo", "campo"),
    [(cartao(cnpj=OUTRO_CNPJ), "cnpj"), (cartao(situacao="BAIXADA"), "situacao")],
)
def test_cnpj_ou_situacao_divergente_bloqueia_o_preparo(
    adm: TestClient,
    portal: TestClient,
    corretor: str,
    owner_engine: Engine,
    conteudo: bytes,
    campo: str,
) -> None:
    pedido_id = criar(adm, corretor)
    anexar(adm, owner_engine, pedido_id, conteudo)
    aceitar(portal, link(adm, pedido_id), TODAS)
    # ninguém abriu o documento: a liberação lê o que falta antes de decidir
    r = preparar(adm, pares(adm, pedido_id)["excelsior"]["id"])
    assert (r.status_code, r.json()) == (409, {"codigo": "divergencia_bloqueia"})
    rota = f"/cadastros/pedidos/{pedido_id}/divergencias"
    assert {d["campo"]: d["bloqueia"] for d in adm.get(rota).json()} == {campo: True}
    r = adm.post(f"{rota}/{campo}/conferir")
    assert (r.status_code, r.json()) == (409, {"detail": "divergencia_bloqueia"})
    assert pares(adm, pedido_id)["mapfre"]["trava"] == "divergencia_bloqueia"


def test_receita_inativa_bloqueia(
    adm: TestClient, portal: TestClient, corretor: str, owner_engine: Engine
) -> None:
    sql(owner_engine, "UPDATE corretores SET situacao_receita = 'INAPTA' WHERE tipo = 'pj'")
    pedido_id = criar(adm, corretor)
    aceitar(portal, link(adm, pedido_id), TODAS)
    assert pares(adm, pedido_id)["mapfre"]["trava"] == "divergencia_bloqueia"


def _cifrado() -> bytes:
    escritor = PdfWriter(clone_from=PdfReader(io.BytesIO(cartao())))
    escritor.encrypt("senha-ficticia", algorithm="RC4-128")
    saida = io.BytesIO()
    escritor.write(saida)
    return saida.getvalue()


@pytest.mark.parametrize(
    ("conteudo", "detalhe"),
    [
        pytest.param(_cifrado(), "documento_ilegivel", id="cifrado"),
        pytest.param(b"%PDF-1.7\nlixo" * 50, "documento_ilegivel", id="corrompido"),
        pytest.param(cartao()[:400], "documento_ilegivel", id="truncado"),
        pytest.param(pdf("x" * 30, paginas=41), "documento_ilegivel", id="paginas"),
        pytest.param(pdf(*["x" * 4000] * 40, paginas=2), "documento_ilegivel", id="texto_demais"),
        pytest.param(pdf(), "sem_texto", id="sem_texto"),
        pytest.param(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "sem_texto", id="foto"),
    ],
)
def test_documento_ruim_vira_422(
    adm: TestClient, corretor: str, owner_engine: Engine, conteudo: bytes, detalhe: str
) -> None:
    pedido_id = criar(adm, corretor)
    documento = anexar(adm, owner_engine, pedido_id, conteudo)
    r = ler(adm, pedido_id, documento)
    assert (r.status_code, r.json()) == (422, {"detail": detalhe})
    # e não derruba o pedido
    assert adm.get(f"/cadastros/pedidos/{pedido_id}/divergencias").json() == []


def test_leitura_lenta_e_interrompida(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lento = tmp_path / "lento.py"
    lento.write_text("import time; time.sleep(30)")
    monkeypatch.setattr(leitura_pdf, "_FILHO", lento)
    monkeypatch.setattr(leitura_pdf, "PRAZO", 0.5)
    arquivo = tmp_path / "a.pdf"
    arquivo.write_bytes(cartao())
    with pytest.raises(leitura_pdf.Ilegivel):
        leitura_pdf.ler(arquivo, "cartao_cnpj")
    # a vaga volta mesmo com a falha; sem vaga no prazo, desiste em vez de prender o servidor
    monkeypatch.setattr(leitura_pdf, "PRAZO_VAGA", 0.05)
    with leitura_pdf._vagas, leitura_pdf._vagas, pytest.raises(leitura_pdf.Ocupado):
        leitura_pdf.ler(arquivo, "cartao_cnpj")


def _logado(owner: Engine) -> list[tuple[str | None, list[str] | None]]:
    return [tuple(x) for x in sql(owner, "SELECT leitura, bloqueios FROM pedido_documentos")]


def test_pdf_e_lido_sem_transacao_e_o_desfecho_fica_gravado(
    adm: TestClient, corretor: str, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    pedido_id = criar(adm, corretor)
    documento = anexar(adm, owner_engine, pedido_id, pdf())
    paginas, leituras = leitura_pdf._paginas, []

    def espia(caminho: Path) -> list[str]:
        abertas = sql(
            owner_engine,
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
            " AND usename = 'crm_app' AND state LIKE 'idle in transaction%'",
        )
        leituras.append(abertas[0][0])
        return paginas(caminho)

    monkeypatch.setattr(leitura_pdf, "_paginas", espia)
    rota = f"/cadastros/pedidos/{pedido_id}/divergencias"
    assert adm.get(rota).json() == [] == adm.get(rota).json()
    assert leituras == [0]  # sem texto: não relê a cada chamada
    assert _logado(owner_engine) == [("sem_texto", None)]
    # a pessoa pode insistir; a falha não apaga o que uma leitura boa já gravou
    assert ler(adm, pedido_id, documento).status_code == 422
    assert leituras == [0, 0]
    sql(owner_engine, "UPDATE pedido_documentos SET leitura = 'lido', bloqueios = '{cnpj}'")
    assert ler(adm, pedido_id, documento).status_code == 422
    assert _logado(owner_engine) == [("lido", ["cnpj"])]


def test_sem_vaga_vira_503_e_nao_libera(
    adm: TestClient,
    portal: TestClient,
    corretor: str,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pedido_id = criar(adm, corretor)
    documento = anexar(adm, owner_engine, pedido_id, cartao(cnpj=OUTRO_CNPJ))
    aceitar(portal, link(adm, pedido_id), TODAS)
    monkeypatch.setattr(leitura_pdf, "PRAZO_VAGA", 0.05)
    par = pares(adm, pedido_id)["excelsior"]["id"]
    with leitura_pdf._vagas, leitura_pdf._vagas:
        for r in (preparar(adm, par), ler(adm, pedido_id, documento)):
            assert (r.status_code, r.json()) == (503, {"detail": "ocupado"})
    assert _logado(owner_engine) == [(None, None)]
    assert pares(adm, pedido_id)["excelsior"]["status"] == "em_analise"


def test_documento_removido_durante_a_leitura_nao_grava(
    adm: TestClient, corretor: str, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    pedido_id = criar(adm, corretor)
    documento = anexar(adm, owner_engine, pedido_id, cartao())

    def some(caminho: Path) -> list[str]:
        r = adm.delete(f"/cadastros/pedidos/{pedido_id}/documentos/{documento}")
        assert r.status_code == 204
        return ["CNPJ: " + CNPJ]

    monkeypatch.setattr(leitura_pdf, "_paginas", some)
    assert ler(adm, pedido_id, documento).status_code == 404


def test_equipe_remove_documento_errado(
    adm: TestClient,
    portal: TestClient,
    corretor: str,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    raiz: Path,
) -> None:
    pedido_id = criar(adm, corretor, seguradoras=["excelsior", "mapfre"])
    errado = anexar(adm, owner_engine, pedido_id, cartao(cnpj=OUTRO_CNPJ))
    aceitar(portal, link(adm, pedido_id), ["excelsior", "mapfre"])
    p = pares(adm, pedido_id)
    assert preparar(adm, p["excelsior"]["id"]).json() == {"codigo": "divergencia_bloqueia"}
    # a recusa não desfaz o bloqueio lido nem a auditoria da leitura
    assert _logado(owner_engine) == [("lido", ["cnpj"])]
    conta = "SELECT count(*) FROM auditoria_cadastro WHERE acao = :a"
    assert sql(owner_engine, conta, a="ler_documento") == [(1,)]

    rota = f"/cadastros/pedidos/{pedido_id}/documentos"
    assert interno(equipe["comercial"]).delete(f"{rota}/{errado}").status_code == 403
    assert interno(equipe["gestor_t2"]).delete(f"{rota}/{errado}").status_code == 404
    assert adm.delete(f"{rota}/{uuid.uuid4()}").status_code == 404
    assert [f for f in raiz.rglob("*") if f.is_file()] != []
    assert adm.delete(f"{rota}/{errado}").status_code == 204
    assert [f for f in raiz.rglob("*") if f.is_file()] == []
    trilha = "SELECT campos FROM auditoria_cadastro WHERE acao = 'remover_documento'"
    assert sql(owner_engine, trilha) == [(["cartao_cnpj"],)]
    p = pares(adm, pedido_id)
    assert p["mapfre"]["trava"] is None
    assert p["mapfre"]["historico"][-1]["observacao"] == "documento removido: cartao_cnpj"

    # liberado: o que valeu para a liberação fica; o anexado depois ainda pode sair
    certo = anexar(adm, owner_engine, pedido_id, cartao())
    excelsior = f"/cadastros/pares/{p['excelsior']['id']}/status"
    assert adm.post(excelsior, json={"para": "pronto_para_envio"}).status_code == 200
    r = adm.delete(f"{rota}/{certo}")
    assert (r.status_code, r.json()) == (409, {"detail": "par_liberado"})
    outro = anexar(adm, owner_engine, pedido_id, cartao(cnpj=OUTRO_CNPJ))
    assert adm.delete(f"{rota}/{outro}").status_code == 204


def test_remocao_so_no_pedido_da_equipe(
    adm: TestClient, corretor: str, owner_engine: Engine
) -> None:
    pedido_id = criar(adm, corretor)
    documento = anexar(adm, owner_engine, pedido_id, cartao())
    sql(owner_engine, "UPDATE pedidos_cadastro SET origem = 'portal'")
    r = adm.delete(f"/cadastros/pedidos/{pedido_id}/documentos/{documento}")
    assert r.status_code == 404


def test_robos_seguem_a_trava(
    adm: TestClient,
    portal: TestClient,
    corretor: str,
    owner_engine: Engine,
    app_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    enviadas = [{"seguradora": "bradesco", "protocolo": "PROT-9", "data": "2026-01-02"}]
    pedido_id = criar(adm, corretor, seguradoras=["excelsior", "mapfre"], enviadas=enviadas)

    def fila() -> dict[str, Any]:
        with app_engine.begin() as conn:
            contexto(conn, equipe["gestor"].tenant, equipe["gestor"].token)
            return {
                x.seguradora: x for x in conn.execute(text("SELECT * FROM robos_pedidos(NULL)"))
            }

    assert set(fila()) == {"excelsior", "mapfre"}  # o enviado por fora não é do robô
    token = link(adm, pedido_id)
    aceitar(portal, token, ["excelsior"])
    aceitar(portal, token, ["mapfre"])  # o último aceite não cobre a excelsior
    assert not any("aceite" in x.faltas for x in fila().values())
    assert preparar(adm, pares(adm, pedido_id)["excelsior"]["id"]).status_code == 200
    assert (fila()["excelsior"].etapa, fila()["excelsior"].situacao) == ("pronto", "esperando")
    # bloqueio que aparece depois da liberação tira o par da fila
    ler(adm, pedido_id, anexar(adm, owner_engine, pedido_id, cartao(cnpj=OUTRO_CNPJ)))
    x = fila()["excelsior"]
    assert (x.etapa, x.situacao, x.motivo) == ("falta_dado", "bloqueado", "divergencia_bloqueia")
    assert "divergencia" in x.faltas
    par = str(x.par_id)
    lote = adm.post("/robos/excelsior/disparar", json={"par_ids": [par]})
    assert lote.status_code == 202, lote.text
    assert lote.json()["disparados"] == 0
    (ignorado,) = lote.json()["ignorados"]
    assert (ignorado["par_id"], ignorado["motivo"]) == (par, "falta_dado")
    assert ("divergencia_bloqueia", "pedido") in {
        (f["codigo"], f["onde"]) for f in ignorado["faltas"]
    }
    assert sql(owner_engine, "SELECT count(*) FROM robo_execucoes") == [(0,)]


def test_documento_de_outro_pedido_ou_tipo(
    adm: TestClient, corretor: str, owner_engine: Engine
) -> None:
    pedido_id = criar(adm, corretor)
    documento = anexar(adm, owner_engine, pedido_id, cartao())
    assert ler(adm, str(uuid.uuid4()), documento).status_code == 404
    sql(owner_engine, "UPDATE pedido_documentos SET tipo = 'comprovante_bancario'")
    assert ler(adm, pedido_id, documento).json() == {"detail": "tipo_nao_lido"}


def test_extrai_certidao_susep_em_linha() -> None:
    texto = (
        "Certidão de Regularidade\nRazão Social: Corretora Fictícia Alfa Ltda CNPJ: " + CNPJ + "\n"
        "Código SUSEP: 20.2099887-1\nMunicípio: São Mateus UF: ES CEP: 29.930-000\nSituação: Ativo"
    )
    lidos = {x.campo: x.valor for x in leitura_pdf.extrair("comprovante_susep", [texto])}
    assert lidos == {
        "razao_social": "Corretora Fictícia Alfa Ltda",
        "cnpj": CNPJ,
        "susep": "20.2099887-1",
        "cidade": "São Mateus",
        "uf": "ES",
        "cep": "29930000",
        "situacao": "ATIVO",
    }


def test_contrato_social_nao_propoe_valor_ambiguo() -> None:
    texto = (
        "A sociedade girará sob a denominação social de Corretora Fictícia Alfa Ltda, com sede na\n"
        f"cidade de Vitória/ES, CEP 29000-000, CNPJ {CNPJ}."
    )
    lidos = {x.campo: x.valor for x in leitura_pdf.extrair("contrato_social", ["", texto])}
    assert lidos["razao_social"] == "Corretora Fictícia Alfa Ltda"
    assert (lidos["cnpj"], lidos["cidade"], lidos["uf"]) == (CNPJ, "Vitória", "ES")
    socia = f"Sócia pessoa jurídica inscrita no CNPJ {OUTRO_CNPJ}, CEP 01001-000"
    campos = {x.campo for x in leitura_pdf.extrair("contrato_social", [texto, socia])}
    assert not campos & {"cnpj", "cep"}


ORGAO = gerar_cnpj("112223330001")


@pytest.mark.parametrize(
    ("tipo", "texto", "esperado"),
    [
        ("contrato_social", f"Sócia pessoa jurídica inscrita no CNPJ {OUTRO_CNPJ}.", []),
        ("comprovante_susep", f"CNPJ: {ORGAO}\nCorretora\nCNPJ: {CNPJ}\nSituação: Ativo", []),
        ("comprovante_susep", "Produto Vida Situação: Cancelado\nSituação: Ativo", []),
        ("comprovante_susep", "Produto Vida\nSituação: Cancelado\nSituação: Ativo", []),
        ("comprovante_susep", "Produto Vida Situação: Cancelado", []),
        ("comprovante_susep", "Corretora\nSituação: Cancelado", ["situacao"]),
        ("cartao_cnpj", f"CNPJ: {OUTRO_CNPJ}", []),
        (
            "cartao_cnpj",
            f"NÚMERO DE INSCRIÇÃO\n{OUTRO_CNPJ}\nSITUAÇÃO CADASTRAL\nBAIXADA",
            ["cnpj", "situacao"],
        ),
    ],
)
def test_so_rotulo_da_propria_empresa_bloqueia(tipo: str, texto: str, esperado: list[str]) -> None:
    lidos = leitura_pdf.extrair(tipo, [texto])
    assert leitura_pdf.bloqueios(lidos, CNPJ) == esperado
    if "Vida Situação: Cancelado\nSituação: Ativo" in texto:  # a proposta é a da empresa
        assert {x.valor for x in lidos if x.campo == "situacao"} == {"ATIVO"}


def test_divergencia_duvidosa_aparece_sem_bloquear(
    adm: TestClient, portal: TestClient, corretor: str, owner_engine: Engine
) -> None:
    pedido_id = criar(adm, corretor)
    contrato = pdf(f"Socia pessoa juridica inscrita no CNPJ {OUTRO_CNPJ}, com sede propria.")
    anexar(adm, owner_engine, pedido_id, contrato, "contrato_social")
    aceitar(portal, link(adm, pedido_id), TODAS)
    itens = adm.get(f"/cadastros/pedidos/{pedido_id}/divergencias").json()
    assert {d["campo"]: d["bloqueia"] for d in itens} == {"cnpj": False}
    assert preparar(adm, pares(adm, pedido_id)["excelsior"]["id"]).status_code == 200


# --- IA, vistoria e aviso ---


def test_ia_so_le_depois_do_aceite(
    adm: TestClient, portal: TestClient, corretor: str, owner_engine: Engine
) -> None:
    pedido_id = criar(adm, corretor)
    documento = anexar(adm, owner_engine, pedido_id, cartao())
    falso = Falso(resposta(VALIDA))
    assert rodar(owner_engine, falso) is None
    assert falso.chamadas == []
    with pytest.raises(DBAPIError, match="sem_aceite"):
        sql(
            owner_engine,
            "INSERT INTO extracoes_documento (tenant_id, pedido_id, documento_id, modelo)"
            " SELECT tenant_id, pedido_id, id, 'x' FROM pedido_documentos WHERE id = :d",
            d=documento,
        )
    aceitar(portal, link(adm, pedido_id), ["mapfre"])
    assert rodar(owner_engine, falso) is not None


def test_vistoria_da_youse_pula_par_sem_aceite(
    adm: TestClient, corretor: str, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    sql(
        owner_engine,
        "INSERT INTO seguradora_config (tenant_id, seguradora) VALUES (:t, 'youse')",
        t=tenant,
    )
    criar(adm, corretor, seguradoras=["youse"])

    class Portal:
        def nossas(self) -> list[Any]:
            return []

        def consultar(self, cnpj: str) -> str:
            raise AssertionError("consultou sem aceite")

    saida = vistoria.vistoriar(owner_engine, Portal(), tenant, dry_run=True, pausa=0)  # type: ignore[arg-type]
    assert saida["consultados"] == 0


def test_sondagem_do_bradesco_pula_par_sem_aceite_ou_enviado_por_fora(
    adm: TestClient, portal: TestClient, corretor: str, owner_engine: Engine
) -> None:
    pedido_id = criar(adm, corretor, seguradoras=["bradesco"])
    par = pares(adm, pedido_id)["bradesco"]["id"]
    rota = f"/cadastros/pares/{par}/status"
    assert adm.post(rota, json={"para": "em_analise"}).status_code == 200
    vistos: list[str] = []

    def sondar(cnpj: str) -> str:
        vistos.append(cnpj)
        return "em_andamento"

    assert bradesco_cadastro.sondar_um(owner_engine, sondar, DIA_UTIL_10H) is None
    por_fora = "UPDATE pedido_seguradoras SET protocolo_seguradora = 'X', enviado_por_fora_em = :d"
    aceitar(portal, link(adm, pedido_id), ["bradesco"])
    sql(owner_engine, por_fora, d="2026-01-02")
    assert bradesco_cadastro.sondar_um(owner_engine, sondar, DIA_UTIL_10H) is None
    assert vistos == []
    sql(owner_engine, por_fora, d=None)
    assert bradesco_cadastro.sondar_um(owner_engine, sondar, DIA_UTIL_10H) == "em_andamento"
    assert vistos == [CNPJ]


def test_aviso_de_30_dias_sai_uma_vez_por_pedido(
    adm: TestClient,
    portal: TestClient,
    corretor: str,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-ficticio")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    textos: list[str] = []

    def telegram(req: httpx.Request) -> httpx.Response:
        textos.append(req.content.decode())
        return httpx.Response(200, json={"ok": True})

    cliente = httpx.Client(transport=httpx.MockTransport(telegram))
    pedido_id = criar(adm, corretor)
    assert avisos.verificar(owner_engine, cliente) == 0
    sql(owner_engine, "UPDATE pedidos_cadastro SET criado_em = now() - interval '31 days'")
    assert avisos.verificar(owner_engine, cliente) == 1
    assert CNPJ not in textos[0] and "Alfa" not in textos[0] and "aceite" in textos[0]
    sql(owner_engine, "UPDATE robo_avisos SET enviado_em = now() - interval '2 hours'")
    assert avisos.verificar(owner_engine, cliente) == 0
    sql(owner_engine, "DELETE FROM robo_avisos")
    aceitar(portal, link(adm, pedido_id), TODAS)
    assert avisos.verificar(owner_engine, cliente) == 0


def _config_metlife(owner_engine: Engine, tenant: uuid.UUID) -> None:
    sql(
        owner_engine,
        "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos)"
        " VALUES (:t, 'metlife', CAST(:r AS jsonb))",
        t=tenant,
        r=json.dumps(
            {
                "campos": [],
                "documentos": [{"tipo": "cartao_cnpj", "max": 3}],
            }
        ),
    )


def test_leitura_documento_passa_com_acao_metlife_viva(
    adm: TestClient,
    portal: TestClient,
    corretor: str,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
) -> None:
    _config_metlife(owner_engine, tenant)
    pedido_id = criar(adm, corretor, seguradoras=["metlife"])
    doc = anexar(adm, owner_engine, pedido_id, cartao(cnpj=OUTRO_CNPJ))
    aceitar(
        portal,
        link(adm, pedido_id),
        ["metlife"],
        aceite=aceite(["metlife"], texto_sha256=sha256_aceite(["MetLife"])),
    )
    par = pares(adm, pedido_id)["metlife"]["id"]
    fonte = sql(
        owner_engine,
        "SELECT encode(robo_dados_sha256(:t, :p), 'hex')",
        t=tenant,
        p=par,
    )[0][0]
    sql(
        owner_engine,
        "INSERT INTO metlife_acoes (tenant_id, par_id, usuario_id, acao, fonte, parametros)"
        " VALUES (:t, :p, :u, 'validar_documentos', :f, '{}')",
        t=tenant,
        p=par,
        u=equipe["gestor"].id,
        f=fonte,
    )
    r = ler(adm, pedido_id, doc)
    assert r.status_code == 200, r.text
    assert _logado(owner_engine) == [("lido", ["cnpj"])]
    # O congelamento continua valendo para outras alterações enquanto a ação MetLife estiver viva.
    with pytest.raises(DBAPIError, match="robo_em_execucao"):
        sql(
            owner_engine,
            "UPDATE pedido_documentos SET tipo = 'contrato_social' WHERE id = :d",
            d=doc,
        )


def test_worker_metlife_respeita_trava_equipe(
    adm: TestClient,
    portal: TestClient,
    corretor: str,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
) -> None:
    _config_metlife(owner_engine, tenant)
    bater(owner_engine, "metlife", "ok")

    def forcar_fila(par_id: str) -> None:
        sql(
            owner_engine,
            "INSERT INTO robo_execucoes (tenant_id, par_id, etapa, situacao)"
            " VALUES (:t, :p, 'preparar', 'pendente')",
            t=tenant,
            p=par_id,
        )

    def pedir_acao(par_id: str) -> uuid.UUID:
        fonte = sql(
            owner_engine,
            "SELECT encode(robo_dados_sha256(:t, :p), 'hex')",
            t=tenant,
            p=par_id,
        )[0][0]
        return uuid.UUID(
            str(
                sql(
                    owner_engine,
                    "INSERT INTO metlife_acoes"
                    " (tenant_id, par_id, usuario_id, acao, fonte, parametros)"
                    " VALUES (:t, :p, :u, 'validar_documentos', :f, '{}') RETURNING id",
                    t=tenant,
                    p=par_id,
                    u=equipe["gestor"].id,
                    f=fonte,
                )[0][0]
            )
        )

    # 1. sem_aceite (em_analise não tem ciência ainda; trava bloqueia antes de rodar)
    pedido_id = criar(adm, corretor, seguradoras=["metlife", "excelsior"])
    par_ml = pares(adm, pedido_id)["metlife"]["id"]
    r_analise = adm.post(f"/cadastros/pares/{par_ml}/status", json={"para": "em_analise"})
    assert r_analise.status_code == 200
    forcar_fila(par_ml)
    assert metlife_worker.preparar_um(owner_engine) == "bloqueado"
    assert sql(owner_engine, "SELECT motivo FROM robo_execucoes WHERE par_id = :p", p=par_ml) == [
        ("sem_aceite",)
    ]
    acao_sem = pedir_acao(par_ml)
    assert metlife_worker.processar_acao(owner_engine) == "bloqueada"
    assert sql(owner_engine, "SELECT motivo FROM metlife_acoes WHERE id = :a", a=acao_sem) == [
        ("sem_aceite",)
    ]

    # 2. aceite parcial em dois passos (metlife no 1o, excelsior no 2o) libera e nao perde a ciencia
    tok = link(adm, pedido_id)
    assert (
        aceitar(
            portal,
            tok,
            ["metlife"],
            aceite=aceite(["metlife"], texto_sha256=sha256_aceite(["MetLife"])),
        ).status_code
        == 204
    )
    assert aceitar(portal, tok, ["excelsior"]).status_code == 204
    conf = adm.get(f"/cadastros/pedidos/{pedido_id}/metlife/conferencia")
    assert conf.status_code == 200 and "sem_aceite" not in conf.json()["bloqueios"]

    # 3. divergencia_bloqueia (cartao com outro CNPJ lido depois de liberar)
    r_pronto = adm.post(f"/cadastros/pares/{par_ml}/status", json={"para": "pronto_para_envio"})
    assert r_pronto.status_code == 200
    doc_errado = anexar(adm, owner_engine, pedido_id, cartao(cnpj=OUTRO_CNPJ))
    assert ler(adm, pedido_id, doc_errado).status_code == 200
    forcar_fila(par_ml)
    assert metlife_worker.preparar_um(owner_engine) == "bloqueado"
    assert sql(
        owner_engine,
        "SELECT motivo FROM robo_execucoes WHERE par_id = :p ORDER BY criado_em DESC LIMIT 1",
        p=par_ml,
    ) == [("divergencia_bloqueia",)]
    acao_div = pedir_acao(par_ml)
    assert metlife_worker.processar_acao(owner_engine) == "bloqueada"
    assert sql(owner_engine, "SELECT motivo FROM metlife_acoes WHERE id = :a", a=acao_div) == [
        ("divergencia_bloqueia",)
    ]

    # 4. enviado_por_fora
    for seg_id in pares(adm, pedido_id).values():
        sql(
            owner_engine,
            "UPDATE pedido_seguradoras SET status = 'cancelado' WHERE id = :p",
            p=seg_id["id"],
        )
    pedido_fora = criar(
        adm,
        corretor,
        seguradoras=[],
        enviadas=[{"seguradora": "metlife", "protocolo": "PROT-ML-1", "data": "2026-01-02"}],
    )
    par_fora = pares(adm, pedido_fora)["metlife"]["id"]
    forcar_fila(par_fora)
    assert metlife_worker.preparar_um(owner_engine) == "bloqueado"
    assert sql(owner_engine, "SELECT motivo FROM robo_execucoes WHERE par_id = :p", p=par_fora) == [
        ("enviado_por_fora",)
    ]
    acao_fora = pedir_acao(par_fora)
    assert metlife_worker.processar_acao(owner_engine) == "bloqueada"
    assert sql(owner_engine, "SELECT motivo FROM metlife_acoes WHERE id = :a", a=acao_fora) == [
        ("enviado_por_fora",)
    ]


# --- migração ---


def test_downgrade_da_cadeia(
    adm: TestClient, corretor: str, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def corpo() -> Any:
        return sql(
            owner_engine,
            "SELECT p.proname, md5(pg_get_functiondef(p.oid)), p.proacl::text FROM pg_proc p"
            " WHERE p.pronamespace = 'public'::regnamespace AND p.prokind = 'f' ORDER BY 1, 2",
        ) + sql(
            owner_engine,
            "SELECT conrelid::regclass::text, pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE connamespace = 'public'::regnamespace ORDER BY 1, 2",
        )

    def recusa(motivo: str) -> None:
        r = _alembic("downgrade", "0073")
        assert r.returncode != 0 and motivo in r.stdout + r.stderr

    head = corpo()
    pedido_id = criar(adm, corretor)
    # dado da equipe nunca cai, nem com a confirmação; conferência conta em qualquer origem
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    recusa("pedido criado pela equipe")
    sql(owner_engine, "UPDATE pedidos_cadastro SET origem = 'portal', cidade = 'Serra'")
    rota = f"/cadastros/pedidos/{pedido_id}/divergencias/cidade/conferir"
    assert adm.post(rota).status_code == 204
    recusa("divergência conferida")
    sql(owner_engine, "DELETE FROM pedido_divergencias_conferidas")
    # a trilha só sai com a confirmação
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS")
    recusa("0074 recusado")
    trilha = "SELECT acao FROM auditoria_cadastro ORDER BY acao"
    assert sql(owner_engine, trilha) == [("conferir_divergencia",), ("criar_pedido_equipe",)]
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    try:
        desce = _alembic("downgrade", "0073")
        assert desce.returncode == 0, desce.stderr
        assert sql(owner_engine, trilha) == []
        assert sql(owner_engine, "SELECT to_regclass('pedido_divergencias_conferidas')") == [
            (None,)
        ]
    finally:
        assert _alembic("upgrade", "head").returncode == 0
    assert corpo() == head
