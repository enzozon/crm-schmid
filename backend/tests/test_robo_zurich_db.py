"""Integração Zurich com o banco e os papéis reais do CRM (#352). Dados sintéticos."""

import json
import uuid
from datetime import date
from typing import Any

import pytest
from bot_zurich.crm import preparar
from bot_zurich.modelos import Cadastro, Documento, Evidencia
from bot_zurich.preparar_schmid import main
from bot_zurich.runtime_schmid import RuntimeSchmid
from bot_zurich.validacao import EVIDENCIAS, OBRIGATORIOS
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.robos import zurich
from app.robos.batimento import bater
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import CNPJ, CNPJ_B, CONTA, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_mapfre import documento, pdf

# Tudo o que o formulário do portal pergunta e a Zurich usa (fictício).
FORMULARIO: dict[str, Any] = {
    "logradouro": "Rua Fictícia",
    "numero": "10",
    "bairro": "Centro",
    "inscricao_municipal": "IM-FICT",
    "multicalculo": ["Quiver", "Segfy"],
    "producao_ano": 111111.5,
    "bancario": {**CONTA, "agencia_digito": "1"},
}
# O que o pedido ainda não pergunta: sempre vira pendência.
SEM_FONTE = {"producao_zurich", "dispensa_judicial", "ranking"}


def _criar_par(
    portal: TestClient, owner_engine: Engine, tenant: uuid.UUID, cnpj: str, **mudar: Any
) -> uuid.UUID:
    resposta = portal.post(
        "/publico/pedidos", json=pedido(cnpj, ("zurich",), **{**FORMULARIO, **mudar})
    )
    assert resposta.status_code == 201, resposta.text
    with owner_engine.begin() as conn:
        valor = conn.execute(
            text(
                "UPDATE pedido_seguradoras SET status='pronto_para_envio' "
                "WHERE tenant_id=:t AND seguradora='zurich' AND cnpj=:c RETURNING id"
            ),
            {"t": tenant, "c": cnpj},
        ).scalar_one()
    return uuid.UUID(str(valor))


def _configurar(owner_engine: Engine, tenant: uuid.UUID, zurich_fixos: dict[str, Any]) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE seguradora_config SET valores_fixos=CAST(:v AS jsonb), "
                "envio_real_ativo=true WHERE tenant_id=:t AND seguradora='zurich'"
            ),
            {"v": json.dumps({"zurich": zurich_fixos}), "t": tenant},
        )


ASSESSORIA = {
    "solicitante_nome": "Assessoria Fictícia",
    "solicitante_telefone": "2733330000",
    "produto": "Produto Fictício",
}


@pytest.fixture
def par_zurich(portal: TestClient, tenant: uuid.UUID, owner_engine: Engine) -> uuid.UUID:
    """Par pronto para envio, com o serviço batendo (sem batimento o disparo é recusado)."""
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO seguradora_config (tenant_id,seguradora,requisitos) "
                "VALUES (:t,'zurich',CAST(:r AS jsonb))"
            ),
            {"t": tenant, "r": json.dumps({"campos": [], "documentos": []})},
        )
    bater(owner_engine, "zurich", "ok")
    return _criar_par(portal, owner_engine, tenant, CNPJ)


class Documentos:
    """IA falsa: confirma nos documentos os dados do cadastro que está sendo preparado."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, completar: dict[str, str]) -> None:
        self.cadastros: list[Cadastro] = []

        def espiar(*args: Any) -> tuple[Cadastro, list[Documento]]:
            cadastro, docs = preparar(*args)
            if completar:  # como se o pedido já perguntasse os campos de SEM_FONTE
                cadastro.dados.update(completar)
                cadastro.ranking = [{"seguradora": "Seguradora Fictícia", "percentual": "100"}]
            self.cadastros.append(cadastro)
            return cadastro, docs

        monkeypatch.setattr("bot_zurich.preparo_crm.preparar", espiar)

    def __call__(self, _tenant: uuid.UUID, doc: Documento) -> dict[str, Evidencia]:
        atual = self.cadastros[-1]
        lidos = {
            "im_emitida_em": date.today().isoformat(),
            "cnpj": atual.cnpj,
            "banco": "Banco Fictício",
            "domicilio_fiscal": "Cidade Ficticia",
            "patrimonio_liquido": f"{atual.cnpj}.00",
        }
        return {
            k: Evidencia(
                valor=lidos.get(k) or atual.dados[k], trecho="Trecho sintético", confianca=1
            )
            for k in EVIDENCIAS[doc.tipo]
        }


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


def _rodar_worker(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> list[str]:
    """`main --uma-vez` de verdade contra o banco, com o cliente da Anthropic falso."""

    class ClienteFalso:
        def __init__(self, **_kw: Any) -> None: ...

        def __enter__(self) -> "ClienteFalso":
            return self

        def __exit__(self, *_erro: object) -> None: ...

        @property
        def messages(self) -> Any:
            raise AssertionError("sem os três anexos não pode chamar IA")

    monkeypatch.setattr("anthropic.Anthropic", ClienteFalso)
    monkeypatch.setattr("sys.argv", ["zurich", "--uma-vez", "--habilitar-ia"])
    codigo = main()
    saida = capsys.readouterr().out
    assert codigo == 0, saida
    return [json.loads(linha)["situacao"] for linha in saida.splitlines()]


def test_main_uma_vez_bate_o_ponto_e_prepara_a_fila(
    par_zurich: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gestor = interno(equipe["gestor"])
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM robo_batimentos WHERE robo='zurich'"))
    assert _rodar_worker(monkeypatch, capsys) == []
    with owner_engine.connect() as conn:
        etapas = conn.execute(
            text("SELECT etapa FROM robo_batimentos WHERE robo='zurich'")
        ).scalars()
        assert list(etapas) == ["ciclo"]
    assert gestor.post(f"/cadastros/pares/{par_zurich}/robo").status_code == 201
    assert _rodar_worker(monkeypatch, capsys) == ["revisao_manual"]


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


def test_servico_parado_recusa_disparo_so_da_zurich(
    par_zurich: uuid.UUID,
    tenant: uuid.UUID,
    portal: TestClient,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
) -> None:
    gestor = interno(equipe["gestor"])
    outro = portal.post("/publico/pedidos", json=pedido(CNPJ_B, ("excelsior",)))
    assert outro.status_code == 201, outro.text
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE robo_batimentos SET ultimo_em=now()-interval '6 minutes'"),
        )
        excelsior = conn.execute(
            text(
                "UPDATE pedido_seguradoras SET status='pronto_para_envio' "
                "WHERE seguradora='excelsior' RETURNING id"
            )
        ).scalar_one()
    for resposta in (
        gestor.post(f"/cadastros/pares/{par_zurich}/robo"),
        gestor.post("/robos/zurich/disparar", json={"par_ids": [str(par_zurich)]}),
    ):
        assert (resposta.status_code, resposta.json()) == (409, {"detail": "robo_parado"})
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM robo_execucoes")).scalar_one() == 0
    cartoes = {c["robo"]: c for c in gestor.get("/robos").json()}
    assert cartoes["zurich"]["bloqueio"] == "Serviço da Zurich desligado"
    assert cartoes["excelsior"]["bloqueio"] is None
    # os outros robôs seguem aceitando a fila sem batimento
    assert gestor.post(f"/cadastros/pares/{excelsior}/robo").status_code == 201
    bater(owner_engine, "zurich", "ok")
    assert gestor.post(f"/cadastros/pares/{par_zurich}/robo").status_code == 201
    zurich_no_ar = next(c for c in gestor.get("/robos").json() if c["robo"] == "zurich")
    assert zurich_no_ar["bloqueio"] is None


def test_config_recusa_ligar_envio_real_zurich(
    par_zurich: uuid.UUID, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    gestor = interno(equipe["gestor"])
    rota = "/cadastros/config/zurich/robo"
    ligar = gestor.put(rota, json={"envio_real_ativo": True})
    assert (ligar.status_code, ligar.json()) == (409, {"detail": "homologacao_zurich_pendente"})
    with owner_engine.connect() as conn:
        ativo = conn.execute(
            text("SELECT envio_real_ativo FROM seguradora_config WHERE seguradora='zurich'")
        ).scalar_one()
    assert ativo is False
    assert gestor.put(rota, json={"envio_real_ativo": False}).status_code == 200
    administrativo = interno(equipe["administrativo"])
    assert administrativo.put(rota, json={"envio_real_ativo": True}).status_code == 403


def test_dado_de_uma_corretora_nunca_chega_na_previa_da_outra(
    par_zurich: uuid.UUID,
    tenant: uuid.UUID,
    portal: TestClient,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    par_b = _criar_par(
        portal, owner_engine, tenant, CNPJ_B, producao_ano=222222.5, multicalculo=["Não"]
    )
    # Configuração do tenant preenchida com dados da corretora A, como a versão anterior pedia.
    _configurar(
        owner_engine,
        tenant,
        {
            "dados": {
                **ASSESSORIA,
                "producao_mercado": "111111.5",
                "producao_zurich": "98765",
                "patrimonio_liquido": "98765",
                "dispensa_judicial": "Sim",
                "tributacao": "Regime da corretora A",
                "multicalculo": "Quiver",
            },
            "ranking": [{"seguradora": "Seguradora da corretora A", "percentual": "100"}],
            "aceite": True,
        },
    )
    for par in (par_zurich, par_b):
        for tipo in EVIDENCIAS:
            documento(owner_engine, str(par), tipo, pdf())
    gestor = interno(equipe["gestor"])

    def preparar_par(par: uuid.UUID, completar: dict[str, str]) -> dict[str, Any]:
        assert gestor.post(f"/cadastros/pares/{par}/robo").status_code == 201
        with monkeypatch.context() as troca:
            zurich.preparar_um(owner_engine, Documentos(troca, completar))
        corpo: dict[str, Any] = gestor.get(f"/cadastros/pares/{par}/previa").json()
        return corpo

    # Hoje: o que o pedido não pergunta vira pendência com o nome do campo, sem herdar nada.
    for par in (par_zurich, par_b):
        assert preparar_par(par, {})["situacao"] == "revisao_manual"
        with owner_engine.connect() as conn:
            pendencias = conn.execute(
                text("SELECT diagnostico->'pendencias' FROM robo_execucoes WHERE par_id=:p"),
                {"p": par},
            ).scalar_one()
        assert {(p["codigo"], p["campo"]) for p in pendencias} == {
            ("campo_ausente", campo) for campo in SEM_FONTE
        }

    # Com as respostas que faltam, cada prévia sai só com os dados do próprio pedido.
    previas = {}
    for par, producao in ((par_zurich, "11"), (par_b, "22")):
        corpo = preparar_par(par, {"producao_zurich": producao, "dispensa_judicial": "Não"})
        assert corpo["situacao"] == "previa_pronta", corpo
        previas[par] = {c["campo"]: c["valor"] for c in corpo["previa"]}
    a, b = previas[par_zurich], previas[par_b]
    assert (a["producao_mercado"], b["producao_mercado"]) == ("111111.5", "222222.5")
    assert (a["producao_zurich"], b["producao_zurich"]) == ("11", "22")
    assert (a["patrimonio_liquido"], b["patrimonio_liquido"]) == (f"{CNPJ}.00", f"{CNPJ_B}.00")
    assert (a["multicalculo"], a["utiliza_multicalculo"]) == ("Quiver, Segfy", "Sim")
    assert "multicalculo" not in b and b["utiliza_multicalculo"] == "Não"
    assert a["tributacao"] == b["tributacao"] == "Simples Nacional"
    assert a["solicitante_nome"] == b["solicitante_nome"] == "Assessoria Fictícia"


def test_preparo_com_documentos_sinteticos_persiste_previa_e_impede_envio(
    par_zurich: uuid.UUID,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # envio_real_ativo ligado direto no banco: a API recusa, e a trava tem de valer mesmo assim
    _configurar(owner_engine, tenant, {"dados": ASSESSORIA})
    for tipo in EVIDENCIAS:
        documento(owner_engine, str(par_zurich), tipo, pdf())
    extrair = Documentos(monkeypatch, {"producao_zurich": "1000.00", "dispensa_judicial": "Não"})
    gestor = interno(equipe["gestor"])
    assert gestor.post(f"/cadastros/pares/{par_zurich}/robo").status_code == 201
    assert zurich.preparar_um(owner_engine, extrair) == "previa_pronta"
    assert zurich.preparar_um(owner_engine, extrair) is None
    cadastro = extrair.cadastros[-1]
    assert OBRIGATORIOS <= cadastro.dados.keys()
    snap, _ = RuntimeSchmid(owner_engine).leitor.ler(tenant, par_zurich)
    responsavel = next(s for s in snap["socios"] if s["responsavel"])
    assert cadastro.dados["responsavel_cpf"] == responsavel["cpf"]
    assert cadastro.dados["responsavel_rg"] == responsavel["rg"]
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
    # com canário verde, a recusa só pode vir da trava da homologação
    with owner_engine.begin() as conn:
        conn.execute(
            text("SELECT robo_registrar_canario(:t,'zurich','ok',true,true,NULL,NULL)"),
            {"t": tenant},
        )
        assert conn.execute(text("SELECT robo_canario_ok(:t,'zurich')"), {"t": tenant}).scalar_one()
    envio = gestor.post(
        f"/cadastros/pares/{par_zurich}/robo/confirmar",
        json={
            "execucao_previa_id": previa["id"],
            "previa_hash": previa["previa_sha256"],
        },
    )
    assert (envio.status_code, envio.json()) == (409, {"detail": "homologacao_zurich_pendente"})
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
