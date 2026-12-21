"""Spec 039 (#355): perguntas novas do pedido no portal, no link "completar" e no CRM.

Só dados fictícios. O banco é o real de teste (RLS e funções da migração 0063).
"""

import json
import os
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import COMPLEMENTO, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites

RELACAO: dict[str, Any] = {
    "relacao_youse": True,
    "relacao_youse_tipo": "Parentesco fictício",
    "relacao_youse_nome": "Pessoa Fictícia",
    "relacao_youse_area": "Área Fictícia",
}
RANKING = [
    {"seguradora": "Seguradora Fictícia A", "percentual": 66.67},
    {"seguradora": "Seguradora Fictícia B", "percentual": 33.33},
]
ZURICH: dict[str, Any] = {
    "producao_zurich": 0.0,
    "linha_negocio_zurich": "Garantia (Surety)",
    "pep": False,
    "regime_tributario": "Lucro Presumido",
    "ranking_seguradoras": RANKING,
    "patrimonio_liquido": 1234.56,
}
RESPOSTAS = RELACAO | ZURICH
ABERTAS = [
    "relacao_youse",
    "producao_zurich",
    "linha_negocio_zurich",
    "pep",
    "regime_tributario",
    "ranking_seguradoras",
    "patrimonio_liquido",
]
PERGUNTAS_URL = "/publico/completar/perguntas"


def executar(owner_engine: Engine, sql: str, **params: Any) -> Any:
    with owner_engine.begin() as conn:
        return conn.execute(text(sql), params)


def criar(portal: TestClient, **mudar: Any) -> str:
    dados = {"simples": None, "aliquota_iss": None} | mudar
    resposta = portal.post("/publico/pedidos", json=pedido(**dados))
    assert resposta.status_code == 201, resposta.text
    return str(resposta.json()["token"])


def gravado(owner_engine: Engine) -> dict[str, Any]:
    linha = executar(owner_engine, f"SELECT {', '.join(RESPOSTAS)} FROM pedidos_cadastro").one()
    return {
        k: float(v) if k in ("producao_zurich", "patrimonio_liquido") and v is not None else v
        for k, v in linha._mapping.items()
    }


def url_do_pedido(owner_engine: Engine) -> str:
    return "/cadastros/pedidos/" + str(
        executar(owner_engine, "SELECT id FROM pedidos_cadastro").scalar_one()
    )


# --- formulário do portal ---


@pytest.mark.parametrize(
    ("enviado", "esperado"),
    [
        (RESPOSTAS, RESPOSTAS),
        # portal antigo: sem resposta não vira "não"
        ({}, dict.fromkeys(RESPOSTAS)),
        (
            RELACAO | {"relacao_youse": False, "ranking_seguradoras": []},
            dict.fromkeys(RESPOSTAS) | {"relacao_youse": False, "ranking_seguradoras": []},
        ),
    ],
)
def test_portal_grava_as_respostas(
    portal: TestClient,
    tenant: uuid.UUID,
    owner_engine: Engine,
    enviado: dict[str, Any],
    esperado: dict[str, Any],
) -> None:
    criar(portal, **enviado)
    assert gravado(owner_engine) == esperado


def _ranking(*itens: tuple[str, float]) -> dict[str, Any]:
    return {"ranking_seguradoras": [{"seguradora": s, "percentual": p} for s, p in itens]}


INVALIDAS: list[tuple[dict[str, Any], str]] = [
    (RELACAO | {"relacao_youse_tipo": " "}, "relacao_youse_tipo"),
    (RELACAO | {"relacao_youse_nome": None}, "relacao_youse_nome"),
    (RELACAO | {"relacao_youse_area": ""}, "relacao_youse_area"),
    ({"producao_zurich": -1}, "producao_zurich"),
    ({"patrimonio_liquido": -0.01}, "patrimonio_liquido"),
    ({"linha_negocio_zurich": "Seguro Inventado"}, "linha_negocio_zurich"),
    ({"pep": "talvez"}, "pep"),
    ({"regime_tributario": "MEI"}, "regime_tributario"),
    (_ranking(("A", 60), ("B", 39.99)), "ranking_seguradoras"),
    (_ranking(("Ágil  Fictícia", 50), ("agil ficticia ", 50)), "ranking_seguradoras.1.seguradora"),
    (_ranking(("A", 100), ("B", 0)), "ranking_seguradoras.1.percentual"),
    (_ranking((" ", 100)), "ranking_seguradoras.0.seguradora"),
    (_ranking(*[(f"S{i}", 1) for i in range(11)]), "ranking_seguradoras"),
]


@pytest.mark.parametrize(("errado", "campo"), INVALIDAS)
def test_erro_diz_o_campo_e_nunca_o_valor(
    portal: TestClient, tenant: uuid.UUID, errado: dict[str, Any], campo: str
) -> None:
    resposta = portal.post("/publico/pedidos", json=pedido(**errado))
    assert (resposta.status_code, resposta.json()) == (422, {"detail": {"campo": campo}})


@pytest.mark.parametrize(("errado", "campo"), INVALIDAS)
def test_banco_confere_de_novo(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, errado: dict[str, Any], campo: str
) -> None:
    criar(portal)
    with pytest.raises(DBAPIError) as erro:
        executar(
            owner_engine,
            "SELECT cadastro_gravar_complemento(tenant_id, id, CAST(:d AS jsonb), 'interno')"
            " FROM pedidos_cadastro",
            d=json.dumps(errado),
        )
    diag = erro.value.orig.diag  # type: ignore[union-attr]
    assert (diag.message_primary, diag.message_detail) == ("pedido_invalido", campo)


# --- link "completar" ---


def perguntas_abertas(portal: TestClient, token: str) -> list[str]:
    resposta = portal.post("/publico/completar/ler", json={"token": token})
    assert resposta.status_code == 200, resposta.text
    return list(resposta.json()["perguntas"])


def test_link_responde_so_o_que_esta_em_aberto(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    token = criar(portal, producao_zurich=500)
    assert perguntas_abertas(portal, token) == [a for a in ABERTAS if a != "producao_zurich"]
    socios = executar(owner_engine, "SELECT array_agg(id ORDER BY ordem) FROM pedido_socios")
    antes = socios.scalar_one()

    parcial = portal.post(PERGUNTAS_URL, json={"token": token} | RELACAO)
    assert parcial.json() == {"detail": {"campo": "linha_negocio_zurich"}}
    assert gravado(owner_engine)["relacao_youse"] is None  # tudo ou nada

    # a produção já respondida (500) não é trocada pelo link
    assert portal.post(PERGUNTAS_URL, json={"token": token} | RESPOSTAS).status_code == 204
    assert gravado(owner_engine) == RESPOSTAS | {"producao_zurich": 500}
    socios = executar(owner_engine, "SELECT array_agg(id ORDER BY ordem) FROM pedido_socios")
    assert socios.scalar_one() == antes
    assert perguntas_abertas(portal, token) == []
    de_novo = portal.post(PERGUNTAS_URL, json={"token": token} | RESPOSTAS)
    assert (de_novo.status_code, de_novo.json()) == (422, {"detail": {"campo": "ja_preenchido"}})


def test_link_de_pedido_sem_socios_aceita_tudo_junto(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    token = criar(portal, socios=None, retem_inss=None, outra_corretora=None)
    corpo = {"token": token} | COMPLEMENTO | RESPOSTAS
    assert portal.post("/publico/completar/dados", json=corpo).status_code == 204
    assert gravado(owner_engine) == RESPOSTAS


def test_link_de_pedido_sem_socios_nao_troca_resposta_dada(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    token = criar(portal, socios=None, retem_inss=None, outra_corretora=None)
    # a equipe já gravou: 0, false e [] contam como resposta
    executar(
        owner_engine,
        "UPDATE pedidos_cadastro SET producao_zurich = 500,"
        " ranking_seguradoras = '[]', relacao_youse = false",
    )
    corpo = {"token": token} | COMPLEMENTO | RESPOSTAS
    assert portal.post("/publico/completar/dados", json=corpo).status_code == 204
    assert gravado(owner_engine) == dict.fromkeys(RESPOSTAS) | {
        "producao_zurich": 500,
        "ranking_seguradoras": [],
        "relacao_youse": False,
        # a ainda em aberto o link responde
        "patrimonio_liquido": ZURICH["patrimonio_liquido"],
        "linha_negocio_zurich": ZURICH["linha_negocio_zurich"],
        "pep": ZURICH["pep"],
        "regime_tributario": ZURICH["regime_tributario"],
    }


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE pedidos_cadastro SET token_revogado_em = now()",
        "UPDATE pedidos_cadastro SET token_expira_em = now() - interval '1 day'",
    ],
)
def test_link_vencido_ou_revogado_nao_responde(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, sql: str
) -> None:
    token = criar(portal)
    executar(owner_engine, sql)
    resposta = portal.post(PERGUNTAS_URL, json={"token": token} | RESPOSTAS)
    assert (resposta.status_code, resposta.json()) == (422, {"detail": {"campo": "token"}})
    assert gravado(owner_engine) == dict.fromkeys(RESPOSTAS)


def test_pedido_encerrado_nao_pede_respostas(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    token = criar(portal)
    executar(owner_engine, "UPDATE pedido_seguradoras SET status = 'concluido'")
    assert perguntas_abertas(portal, token) == []


# --- CRM ---


def test_equipe_responde_sem_ler_os_socios_e_a_auditoria_so_tem_nomes(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    criar(portal)
    url = url_do_pedido(owner_engine)
    cliente = interno(equipe["administrativo"])
    detalhe = cliente.get(url).json()
    assert {k: detalhe[k] for k in RESPOSTAS} == dict.fromkeys(RESPOSTAS)

    resposta = cliente.put(f"{url}/complemento", json=RESPOSTAS)
    assert resposta.status_code == 200, resposta.text
    assert set(resposta.json()["campos_alterados"]) == set(RESPOSTAS)
    detalhe = cliente.get(url).json()
    assert detalhe["ranking_seguradoras"] == RANKING
    assert (detalhe["producao_zurich"], detalhe["patrimonio_liquido"]) == ("0.00", "1234.56")

    auditoria = executar(
        owner_engine,
        "SELECT to_jsonb(a)::text FROM auditoria_cadastro a WHERE acao = 'editar_complemento'",
    ).scalar_one()
    assert "patrimonio_liquido" in auditoria
    assert "Pessoa Fict" not in auditoria and "1234.56" not in auditoria

    # salvar os sócios (sem as chaves, ou com elas nulas) não apaga as respostas
    for extra in ({}, dict.fromkeys(RESPOSTAS)):
        resposta = cliente.put(f"{url}/complemento", json=COMPLEMENTO | extra)
        assert resposta.status_code == 200, resposta.text
    assert gravado(owner_engine) == RESPOSTAS
    # veio uma parte dos sócios: o resto continua obrigatório
    resposta = cliente.put(f"{url}/complemento", json={"retem_inss": False})
    assert resposta.json() == {"detail": {"campo": "socios"}}


def test_outro_tenant_e_comercial_nao_respondem(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    criar(portal, **RESPOSTAS)
    url = url_do_pedido(owner_engine)
    outro = interno(equipe["gestor_t2"])
    assert outro.get(url).status_code == 404
    novo = {"producao_zurich": 9}
    assert outro.put(f"{url}/complemento", json=novo).status_code == 404
    assert interno(equipe["comercial"]).put(f"{url}/complemento", json=novo).status_code == 403
    assert gravado(owner_engine) == RESPOSTAS


def test_portal_nao_le_as_colunas_nem_chama_a_funcao_interna(owner_engine: Engine) -> None:
    for coluna in RESPOSTAS:
        assert not executar(
            owner_engine,
            "SELECT has_column_privilege('crm_publico', 'pedidos_cadastro', :c, 'SELECT')"
            " OR has_column_privilege('crm_app', 'pedidos_cadastro', :c, 'UPDATE')",
            c=coluna,
        ).scalar_one()
    for funcao in (
        "publico_completar_perguntas(bytea, jsonb)",
        "publico_completar_perguntas_faltando(bytea)",
    ):
        assert executar(
            owner_engine,
            "SELECT has_function_privilege('crm_publico', :f, 'EXECUTE')"
            " AND NOT has_function_privilege('crm_app', :f, 'EXECUTE')",
            f=funcao,
        ).scalar_one()


# --- robôs, expurgo e migração ---


def test_cada_resposta_so_entra_no_snapshot_de_quem_usa(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    """As prévias prontas das outras seguradoras não caem por causa das colunas novas."""
    for seguradora in ("youse", "zurich", "suhai"):
        executar(
            owner_engine,
            "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos)"
            """ VALUES (:t, :s, '{"campos": [], "documentos": []}') ON CONFLICT DO NOTHING""",
            t=tenant,
            s=seguradora,
        )
    criar(portal, seguradoras=("youse", "zurich", "suhai"), **RESPOSTAS)
    linhas = executar(
        owner_engine,
        "SELECT seguradora, robo_snapshot(tenant_id, id) -> 'pedido' FROM pedido_seguradoras",
    )
    chaves = {seguradora: set(dados) & set(RESPOSTAS) for seguradora, dados in linhas}
    assert chaves == {"youse": set(RELACAO), "zurich": set(ZURICH), "suhai": set()}


@pytest.mark.parametrize("com_socios", [True, False])
def test_expurgo_apaga_o_nome_do_funcionario(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, com_socios: bool
) -> None:
    sem = {"socios": None, "retem_inss": None, "outra_corretora": None}
    criar(portal, **RELACAO, **({} if com_socios else sem))
    executar(
        owner_engine,
        "UPDATE pedido_seguradoras SET status = 'cancelado',"
        " atualizado_em = now() - interval '2 years'",
    )
    executar(owner_engine, "SELECT * FROM cadastro_expurgar_socios(6, 12)")
    linha = gravado(owner_engine)
    assert (linha["relacao_youse"], linha["relacao_youse_nome"]) == (True, None)


def test_0063_so_desce_com_dados_quando_autorizado(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    criar(portal, **RESPOSTAS)
    try:
        assert _alembic("downgrade", "0062").returncode != 0
        assert gravado(owner_engine) == RESPOSTAS
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        desce = _alembic("downgrade", "0062")
        assert desce.returncode == 0, desce.stderr
        assert executar(owner_engine, "SELECT count(*) FROM pedido_socios").scalar_one() == 2
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert gravado(owner_engine) == dict.fromkeys(RESPOSTAS)


def test_perguntas_token_turnstile_e_limite(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    from app.main import app
    from tests.conftest import criar_inquilino
    from tests.test_cadastro_db import portal_para

    token = criar(portal)
    corpo = {"token": token} | RESPOSTAS
    # o portal agora é de outro tenant: o token do pedido não vale lá
    portal_para(owner_engine, criar_inquilino(owner_engine, "Outra"))
    assert portal.post(PERGUNTAS_URL, json=corpo).json() == {"detail": {"campo": "token"}}
    portal_para(owner_engine, tenant)
    # sem Turnstile
    sem = TestClient(app, headers={"Origin": os.environ["PORTAL_ORIGIN"]})
    assert sem.post(PERGUNTAS_URL, json=corpo).status_code == 403
    assert gravado(owner_engine) == dict.fromkeys(RESPOSTAS)
    # limite de taxa por IP (5 por minuto)
    status = [
        portal.post(PERGUNTAS_URL, json=corpo | {"token": "x" * 43}).status_code for _ in range(8)
    ]
    assert 429 in status
    assert gravado(owner_engine) == dict.fromkeys(RESPOSTAS)


def test_regime_tributario_e_simples_andam_juntos(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    """#368: Simples Nacional liga `simples`, os outros desligam; simples sozinho vale Simples."""
    criar(portal, regime_tributario="Lucro Real")
    sql = "SELECT simples, regime_tributario FROM pedidos_cadastro"
    assert [tuple(r) for r in executar(owner_engine, sql)] == [(False, "Lucro Real")]
    executar(owner_engine, "UPDATE pedidos_cadastro SET regime_tributario = 'Simples Nacional'")
    assert [tuple(r) for r in executar(owner_engine, sql)] == [(True, "Simples Nacional")]
    executar(owner_engine, "UPDATE pedidos_cadastro SET simples = false")
    assert [tuple(r) for r in executar(owner_engine, sql)] == [(False, None)]
    executar(owner_engine, "UPDATE pedidos_cadastro SET simples = true")
    assert [tuple(r) for r in executar(owner_engine, sql)] == [(True, "Simples Nacional")]


@pytest.mark.parametrize(("simples", "regime"), [(True, "Lucro Real"), (False, "Simples Nacional")])
def test_criacao_recusa_regime_incompativel(
    portal: TestClient, tenant: uuid.UUID, simples: bool, regime: str
) -> None:
    resposta = portal.post(
        "/publico/pedidos",
        json=pedido(simples=simples, regime_tributario=regime, aliquota_iss=None),
    )
    assert (resposta.status_code, resposta.json()) == (
        422,
        {"detail": {"campo": "regime_tributario"}},
    )


@pytest.mark.parametrize("rota", [PERGUNTAS_URL, "/publico/completar/dados"])
def test_complemento_recusa_regime_incompativel(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, rota: str
) -> None:
    token = criar(portal, socios=None, retem_inss=None, outra_corretora=None)
    corpo = {"token": token, "simples": True} | RESPOSTAS
    if rota.endswith("/dados"):
        corpo |= COMPLEMENTO
    resposta = portal.post(rota, json=corpo)
    assert (resposta.status_code, resposta.json()) == (
        422,
        {"detail": {"campo": "regime_tributario"}},
    )
    assert gravado(owner_engine)["regime_tributario"] is None


def test_criacao_com_simples_infere_regime_e_troca_para_lucro_limpa_iss(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    criar(portal, simples=True, aliquota_iss=2)
    sql = "SELECT simples, regime_tributario, aliquota_iss FROM pedidos_cadastro"
    assert executar(owner_engine, sql).one() == (True, "Simples Nacional", 2)
    executar(owner_engine, "UPDATE pedidos_cadastro SET regime_tributario = 'Lucro Presumido'")
    assert executar(owner_engine, sql).one() == (False, "Lucro Presumido", None)


def test_revogar_token_preserva_iss_legado(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    criar(portal)
    # Simula o estado legado anterior ao gatilho.
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE pedidos_cadastro DISABLE TRIGGER pedidos_cadastro_regime"))
        conn.execute(text("UPDATE pedidos_cadastro SET aliquota_iss = 2"))
        conn.execute(text("ALTER TABLE pedidos_cadastro ENABLE TRIGGER pedidos_cadastro_regime"))
    executar(owner_engine, "UPDATE pedidos_cadastro SET token_revogado_em = now()")
    linha = executar(owner_engine, "SELECT simples, aliquota_iss FROM pedidos_cadastro")
    assert linha.one() == (None, 2)
