"""Integração Zurich com o banco e os papéis reais do CRM (#352). Dados sintéticos."""

import json
import uuid
from datetime import date
from typing import Any

import pytest
from bot_zurich.crm import preparar
from bot_zurich.modelos import Documento, Evidencia
from bot_zurich.runtime_schmid import RuntimeSchmid
from bot_zurich.validacao import EVIDENCIAS, OBRIGATORIOS
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.robos import zurich
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_mapfre import documento, pdf


@pytest.fixture
def par_zurich(portal: TestClient, tenant: uuid.UUID, owner_engine: Engine) -> uuid.UUID:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO seguradora_config (tenant_id,seguradora,requisitos) "
                "VALUES (:t,'zurich',CAST(:r AS jsonb))"
            ),
            {
                "t": tenant,
                "r": json.dumps({"campos": [], "documentos": []}),
            },
        )
    resposta = portal.post("/publico/pedidos", json=pedido(seguradoras=("zurich",)))
    assert resposta.status_code == 201, resposta.text
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE pedido_seguradoras SET status='pronto_para_envio' "
                "WHERE tenant_id=:t AND seguradora='zurich'"
            ),
            {"t": tenant},
        )
        valor = conn.execute(
            text("SELECT id FROM pedido_seguradoras WHERE tenant_id=:t AND seguradora='zurich'"),
            {"t": tenant},
        ).scalar_one()
        return uuid.UUID(str(valor))


def test_fila_do_crm_aceita_apenas_preparo_zurich(
    par_zurich: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
) -> None:
    gestor = interno(equipe["gestor"])
    resposta = gestor.post(f"/cadastros/pares/{par_zurich}/robo")
    assert resposta.status_code == 201, resposta.text
    cartao = next(c for c in gestor.get("/robos").json() if c["robo"] == "zurich")
    assert cartao["envio_real"] is False
    runtime = RuntimeSchmid(owner_engine)
    trabalho = runtime.reivindicar()
    assert trabalho is not None and trabalho.par_id == par_zurich
    with pytest.raises(ValueError):
        runtime.leitor.versao(uuid.uuid4(), par_zurich)


def test_worker_sem_complemento_registra_revisao_sem_chamar_ia(
    par_zurich: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
) -> None:
    assert interno(equipe["gestor"]).post(f"/cadastros/pares/{par_zurich}/robo").status_code == 201

    def proibido(*args: Any) -> Any:
        raise AssertionError("Sem configuração/documentos não pode chamar IA")

    assert zurich.preparar_um(owner_engine, proibido) == "revisao_manual"
    with owner_engine.connect() as conn:
        linha = conn.execute(
            text("SELECT situacao,intencao_clique_em FROM robo_execucoes WHERE par_id=:p"),
            {"p": par_zurich},
        ).one()
    assert linha.situacao == "revisao_manual"
    assert linha.intencao_clique_em is None


def test_banco_recusa_finalizar_zurich_mesmo_pelo_operador(
    par_zurich: uuid.UUID,
    tenant: uuid.UUID,
    owner_engine: Engine,
) -> None:
    with pytest.raises(DBAPIError, match="homologacao_zurich_pendente"):
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO robo_execucoes (tenant_id,par_id,etapa) VALUES (:t,:p,'finalizar')"
                ),
                {"t": tenant, "p": par_zurich},
            )


def test_isolamento_papeis_e_pausa_preservados(
    par_zurich: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
) -> None:
    for papel, status in (("comercial", 403), ("gestor_t2", 404)):
        assert (
            interno(equipe[papel]).post(f"/cadastros/pares/{par_zurich}/robo").status_code == status
        )
    gestor = interno(equipe["gestor"])
    assert (
        gestor.put("/robos/zurich/pausa", json={"motivo": "Aguardando configuração"}).status_code
        == 204
    )
    resposta = gestor.post(f"/cadastros/pares/{par_zurich}/robo")
    assert resposta.status_code == 409 and resposta.json()["detail"] == "robo_pausado"
    assert RuntimeSchmid(owner_engine).reivindicar() is None


def test_preparo_com_documentos_sinteticos_persiste_previa_e_impede_envio(
    par_zurich: uuid.UUID,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
) -> None:
    runtime = RuntimeSchmid(owner_engine)
    snap, hash_ = runtime.leitor.ler(tenant, par_zurich)
    extra: dict[str, Any] = {
        "dados": {},
        "aceite": True,
        "ranking": [{"seguradora": "Seguradora Fictícia", "percentual": "100"}],
    }
    cadastro, _ = preparar(tenant, par_zurich, snap, hash_, extra, runtime.baixar, {})
    responsavel = next(s for s in snap["socios"] if s["responsavel"])
    assert cadastro.dados["responsavel_cpf"] == responsavel["cpf"]
    assert cadastro.dados["responsavel_rg"] == responsavel["rg"]
    dados = {k: "Fictício" for k in OBRIGATORIOS if not cadastro.dados.get(k)}
    dados.update(
        {k: "1000.00" for k in ("patrimonio_liquido", "producao_mercado", "producao_zurich")}
    )
    dados.update({"utiliza_multicalculo": "Não", "dispensa_judicial": "Não"})
    extra["dados"] = dados
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE seguradora_config SET valores_fixos=CAST(:v AS jsonb), "
                "envio_real_ativo=true "
                "WHERE tenant_id=:t AND seguradora='zurich'"
            ),
            {"v": json.dumps({"zurich": extra}), "t": tenant},
        )
    for tipo in EVIDENCIAS:
        documento(owner_engine, str(par_zurich), tipo, pdf())
    snap, hash_ = runtime.leitor.ler(tenant, par_zurich)
    cadastro, _ = preparar(tenant, par_zurich, snap, hash_, extra, runtime.baixar, {})

    def extrair(t: uuid.UUID, doc: Documento) -> dict[str, Evidencia]:
        assert t == tenant
        return {
            k: Evidencia(
                valor=(
                    date.today().isoformat()
                    if k == "im_emitida_em"
                    else cadastro.cnpj
                    if k == "cnpj"
                    else cadastro.dados[k]
                ),
                trecho="Trecho sintético",
                confianca=1,
            )
            for k in EVIDENCIAS[doc.tipo]
        }

    gestor = interno(equipe["gestor"])
    assert gestor.post(f"/cadastros/pares/{par_zurich}/robo").status_code == 201
    assert zurich.preparar_um(owner_engine, extrair) == "previa_pronta"
    assert zurich.preparar_um(owner_engine, extrair) is None
    resposta = gestor.get(f"/cadastros/pares/{par_zurich}/previa")
    assert resposta.status_code == 200, resposta.text
    previa = resposta.json()
    campos = {c["campo"]: c["valor"] for c in previa["previa"]}
    assert campos["portal_homologado"] is False
    assert campos["conta"] == cadastro.dados["conta"]
    admin = interno(equipe["administrativo"])
    mascara = admin.get(f"/cadastros/pares/{par_zurich}/previa").json()
    campos_admin = {c["campo"]: c["valor"] for c in mascara["previa"]}
    assert "whatsapp" not in campos_admin
    for campo in ("celular", "solicitante_telefone", "socio_cpf", "socio_rg", "conta"):
        assert campos_admin[campo] != campos[campo]
    assert (
        next(c for c in gestor.get("/robos").json() if c["robo"] == "zurich")["envio_real"] is False
    )
    envio = gestor.post(
        f"/cadastros/pares/{par_zurich}/robo/confirmar",
        json={
            "execucao_previa_id": previa["id"],
            "previa_hash": previa["previa_sha256"],
        },
    )
    assert envio.status_code == 409
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM robo_execucoes WHERE par_id=:p AND etapa='finalizar'"),
                {"p": par_zurich},
            ).scalar_one()
            == 0
        )


def test_downgrade_recusa_dados_zurich_sem_apagar_execucao(
    par_zurich: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
) -> None:
    assert interno(equipe["gestor"]).post(f"/cadastros/pares/{par_zurich}/robo").status_code == 201
    resultado = _alembic("downgrade", "0061")
    assert resultado.returncode != 0 and "preserve-os" in resultado.stderr
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM robo_execucoes WHERE par_id=:p"), {"p": par_zurich}
            ).scalar_one()
            == 1
        )
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0062"
