"""Spec 038 (#355): migração 0064 e fila da Youse no banco real.

Só dados fictícios. O robô em si (página simulada) está em test_robo_youse.py.
"""

import json
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import COMPLEMENTO, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites

RELACAO = {
    "relacao_youse": True,
    "relacao_youse_tipo": "Parentesco fictício",
    "relacao_youse_nome": "Pessoa Fictícia",
    "relacao_youse_area": "Área Fictícia",
}
NAO = {
    "relacao_youse": False,
    "relacao_youse_tipo": None,
    "relacao_youse_nome": None,
    "relacao_youse_area": None,
}


def executar(owner_engine: Engine, sql: str, **params: Any) -> Any:
    with owner_engine.begin() as conn:
        return conn.execute(text(sql), params)


def criar_par(
    portal: TestClient, owner_engine: Engine, tenant: uuid.UUID, **mudar: Any
) -> dict[str, str]:
    """Pedido com as seguradoras pedidas (padrão: só Youse) já em pronto_para_envio."""
    seguradoras = mudar.pop("seguradoras", ("youse",))
    for seguradora in seguradoras:
        executar(
            owner_engine,
            "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos)"
            " VALUES (:t, :s, CAST(:r AS jsonb)) ON CONFLICT DO NOTHING",
            t=tenant,
            s=seguradora,
            r=json.dumps({"campos": [], "documentos": []}),
        )
    resposta = portal.post("/publico/pedidos", json=pedido(seguradoras=seguradoras, **mudar))
    assert resposta.status_code == 201, resposta.text
    executar(owner_engine, "UPDATE pedido_seguradoras SET status = 'pronto_para_envio'")
    return {
        r.seguradora: str(r.id)
        for r in executar(owner_engine, "SELECT seguradora, id FROM pedido_seguradoras")
    }


def servico_no_ar(owner_engine: Engine) -> None:
    executar(
        owner_engine,
        "INSERT INTO robo_batimentos (robo, etapa, ultimo_em, resultado)"
        " VALUES ('youse', 'ciclo', now(), 'ok')"
        " ON CONFLICT (robo, etapa) DO UPDATE SET ultimo_em = now()",
    )


def na_fila(pessoa: Pessoa, robo: str = "youse") -> list[dict[str, Any]]:
    resposta = interno(pessoa).get(f"/robos/{robo}/fila")
    assert resposta.status_code == 200, resposta.text
    return list(resposta.json())


def _relacao(owner_engine: Engine) -> tuple[Any, ...]:
    return tuple(executar(owner_engine, f"SELECT {', '.join(NAO)} FROM pedidos_cadastro").one())


# --- falta dado, edição da equipe e isolamento ---


def test_pedido_antigo_sem_declaracao_fica_em_falta_dado_ate_a_equipe_confirmar(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    criar_par(portal, owner_engine, tenant, seguradoras=("youse", "suhai"))
    (item,) = na_fila(equipe["gestor"])
    assert (item["etapa"], item["situacao"], item["motivo"]) == (
        "falta_dado",
        "bloqueado",
        "sem_relacionamento",
    )
    assert "relacionamento" in item["faltas"]
    # a pergunta é da Youse: não trava as outras seguradoras do mesmo pedido
    assert na_fila(equipe["gestor"], "suhai")[0]["etapa"] == "pronto"

    cliente = interno(equipe["gestor"])
    lote = cliente.post("/robos/youse/disparar", json={"par_ids": [item["par_id"]]})
    assert lote.status_code == 202, lote.text
    assert lote.json()["disparados"] == 0
    (ignorado,) = lote.json()["ignorados"]
    assert (ignorado["par_id"], ignorado["motivo"]) == (item["par_id"], "falta_dado")
    assert ("sem_relacionamento", "pedido.relacao_youse") in {
        (f["codigo"], f["onde"]) for f in ignorado["faltas"]
    }
    assert executar(owner_engine, "SELECT count(*) FROM robo_execucoes").scalar_one() == 0

    pedido_id = item["pedido_id"]
    assert cliente.get(f"/cadastros/pedidos/{pedido_id}").json()["relacao_youse"] is None
    corpo = {**COMPLEMENTO, **RELACAO}
    resposta = cliente.put(f"/cadastros/pedidos/{pedido_id}/complemento", json=corpo)
    assert resposta.status_code == 200, resposta.text
    assert set(RELACAO) <= set(resposta.json()["campos_alterados"])
    detalhe = cliente.get(f"/cadastros/pedidos/{pedido_id}").json()
    assert {k: detalhe[k] for k in RELACAO} == RELACAO
    assert na_fila(equipe["gestor"])[0]["etapa"] == "pronto"

    # editar outra coisa (chaves ausentes ou nulas) não apaga a resposta
    for extra in ({}, {"relacao_youse": None}):
        resposta = cliente.put(
            f"/cadastros/pedidos/{pedido_id}/complemento", json={**COMPLEMENTO, **extra}
        )
        assert resposta.status_code == 200, resposta.text
    assert _relacao(owner_engine) == tuple(RELACAO.values())


def test_outro_tenant_nao_ve_nem_edita_nem_dispara(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    par = criar_par(portal, owner_engine, tenant, **RELACAO)["youse"]
    servico_no_ar(owner_engine)
    pedido_id = na_fila(equipe["gestor"])[0]["pedido_id"]
    outro = interno(equipe["gestor_t2"])
    assert na_fila(equipe["gestor_t2"]) == []
    assert outro.get(f"/cadastros/pedidos/{pedido_id}").status_code == 404
    corpo = {**COMPLEMENTO, **NAO}
    assert outro.put(f"/cadastros/pedidos/{pedido_id}/complemento", json=corpo).status_code == 404
    assert outro.post(f"/cadastros/pares/{par}/robo").status_code == 404
    assert _relacao(owner_engine) == tuple(RELACAO.values())


def test_servico_parado_recusa_o_preparo(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    from app.robos.youse import DOCUMENTOS
    from tests.test_robo_youse import EXTRA, documento, mudar_pedido

    par = criar_par(portal, owner_engine, tenant, **NAO)["youse"]
    mudar_pedido(owner_engine, **EXTRA)
    executar(owner_engine, "UPDATE pedido_dados_bancarios SET agencia_digito = '9'")
    for tipo in DOCUMENTOS:
        documento(owner_engine, tipo, b"%PDF-1.4 ficticio\n%%EOF")
    cliente = interno(equipe["gestor"])
    recusa = cliente.post(f"/cadastros/pares/{par}/robo")
    assert (recusa.status_code, recusa.json()["detail"]) == (409, "robo_parado")
    servico_no_ar(owner_engine)
    assert cliente.post(f"/cadastros/pares/{par}/robo").status_code == 201


def test_ativacao_bloqueada_na_api_e_no_banco(
    equipe: dict[str, Pessoa],
    app_engine: Engine,
) -> None:
    resposta = interno(equipe["gestor"]).put(
        "/cadastros/config/youse/robo", json={"envio_real_ativo": True}
    )
    assert (resposta.status_code, resposta.json()["detail"]) == (409, "homologacao_youse_pendente")
    with pytest.raises(DBAPIError, match="homologacao_youse_pendente"), app_engine.begin() as conn:
        entrar(conn, equipe["gestor"])
        conn.execute(text("SELECT * FROM robo_alterar_ativacao('youse', true)"))


# --- migração ---


def _config(owner_engine: Engine) -> tuple[int, Any]:
    linha = executar(
        owner_engine,
        "SELECT versao, requisitos FROM seguradora_config WHERE seguradora = 'youse'",
    ).one()
    return linha.versao, linha.requisitos


def test_0064_desce_e_sobe_com_dados_preservando_o_que_havia(
    portal: TestClient,
    tenant: uuid.UUID,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    par = criar_par(portal, owner_engine, tenant, **NAO)["youse"]
    servico_no_ar(owner_engine)
    executar(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id) VALUES (:t, :p)",
        t=tenant,
        p=par,
    )
    try:
        recusa = _alembic("downgrade", "0063")
        assert recusa.returncode != 0
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        desce = _alembic("downgrade", "0063")
        assert desce.returncode == 0, desce.stderr
        antigos = {"campos": ["email"], "documentos": [{"tipo": "comprovante_bancario", "max": 1}]}
        executar(
            owner_engine,
            "UPDATE seguradora_config SET versao = 7, requisitos = CAST(:r AS jsonb)",
            r=json.dumps(antigos),
        )
        assert (
            executar(owner_engine, "SELECT situacao FROM robo_execucoes").scalar_one()
            == "cancelada"
        )
        assert _alembic("upgrade", "head").returncode == 0
        versao, requisitos = _config(owner_engine)
        assert versao == 8 and requisitos["campos"] == ["email"]
        assert [d["tipo"] for d in requisitos["documentos"]] == [
            "cartao_cnpj",
            "comprovante_susep",
            "contrato_social",
        ]
        assert not executar(
            owner_engine, "SELECT bool_or(envio_real_ativo) FROM seguradora_config"
        ).scalar_one()
        assert _alembic("downgrade", "0063").returncode == 0
        assert _config(owner_engine) == (7, antigos)
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr


def test_copia_dos_requisitos_antigos_nao_e_do_app(owner_engine: Engine) -> None:
    for papel in ("crm_app", "crm_publico"):
        assert not executar(
            owner_engine,
            "SELECT has_table_privilege(:p, 'seguradora_config_0064', 'SELECT')",
            p=papel,
        ).scalar_one()
