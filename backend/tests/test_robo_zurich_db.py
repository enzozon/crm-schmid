"""Integração Zurich com o banco e os papéis reais do CRM (#352). Dados sintéticos."""

import json
import uuid
from collections.abc import Callable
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
from app.robos.canario_zurich import verificar_canario
from app.settings import get_settings
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa, entrar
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
SEM_FONTE = {"producao_zurich", "ranking", "produto"}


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


def _enfileirar_para_worker(owner_engine: Engine, pessoa: Pessoa, par: uuid.UUID) -> None:
    """Exercita a revalidação do worker com dados ainda incompletos na fila."""
    with owner_engine.begin() as db:
        entrar(db, pessoa)
        db.execute(text("SELECT cadastro_disparar_robo(:p)"), {"p": par})


def _completar_para_disparar(owner_engine: Engine, par: uuid.UUID) -> None:
    with owner_engine.begin() as db:
        db.execute(
            text("""
            UPDATE pedidos_cadastro SET producao_zurich=100, linha_negocio_zurich='Automóvel',
               ranking_seguradoras=CAST(:ranking AS jsonb)
             WHERE id=(SELECT pedido_id FROM pedido_seguradoras WHERE id=:p)
        """),
            {
                "p": par,
                "ranking": json.dumps(
                    [
                        {
                            "seguradora": "Seguradora Fictícia",
                            "percentual": 100,
                        }
                    ]
                ),
            },
        )
        db.execute(
            text("""
            UPDATE seguradora_config SET valores_fixos=CAST(:v AS jsonb)
             WHERE seguradora='zurich'
        """),
            {"v": json.dumps({"zurich": {"dados": ASSESSORIA}})},
        )
    for tipo in EVIDENCIAS:
        documento(owner_engine, str(par), tipo, pdf())


class Documentos:
    """IA falsa: confirma nos documentos os dados do cadastro que está sendo preparado."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, completar: dict[str, str]) -> None:
        self.cadastros: list[Cadastro] = []

        def espiar(*args: Any) -> tuple[Cadastro, list[Documento]]:
            cadastro, docs = preparar(*args)
            if completar:  # como se o pedido já perguntasse os campos de SEM_FONTE
                cadastro.dados.update({"produto": "Automóvel", **completar})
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
    _completar_para_disparar(owner_engine, par_zurich)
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


def _sem_site_real() -> None:
    raise AssertionError("fora de produção não pode abrir o site da Zurich")


def _rodar_worker(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    dia_util: bool = False,
    pagina: Callable[[], None] = _sem_site_real,
) -> list[str]:
    """`main --uma-vez` de verdade contra o banco, com o cliente da Anthropic falso."""

    class ClienteFalso:
        def __init__(self, **opcoes: Any) -> None:
            assert opcoes == {"max_retries": 0, "timeout": 120.0}

        def __enter__(self) -> "ClienteFalso":
            return self

        def __exit__(self, *_erro: object) -> None: ...

        @property
        def messages(self) -> Any:
            raise AssertionError("sem os três anexos não pode chamar IA")

    monkeypatch.setattr("anthropic.Anthropic", ClienteFalso)
    monkeypatch.setattr("app.robos.canario_zurich.conferir_pagina", pagina)
    monkeypatch.setattr("app.robos.canario.dia_util", lambda _dia: dia_util)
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
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM robo_batimentos WHERE robo='zurich'"))
    assert _rodar_worker(monkeypatch, capsys) == []
    with owner_engine.connect() as conn:
        etapas = conn.execute(
            text("SELECT etapa FROM robo_batimentos WHERE robo='zurich'")
        ).scalars()
        assert list(etapas) == ["ciclo"]
    _enfileirar_para_worker(owner_engine, equipe["gestor"], par_zurich)
    assert _rodar_worker(monkeypatch, capsys) == ["revisao_manual"]


def _canarios(owner_engine: Engine) -> list[Any]:
    with owner_engine.connect() as conn:
        return list(
            conn.execute(
                text(
                    "SELECT seguradora,situacao,etapa1_ok,fixtures_ok,seletores_falhos,erro_resumo "
                    "FROM robo_canario_execucoes ORDER BY id"
                )
            )
        )


def test_canario_diario_roda_no_servico_em_dia_util_e_aparece_na_tela(
    par_zurich: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gestor = interno(equipe["gestor"])
    rota = "/cadastros/robo/canario?seguradora=zurich"
    assert _rodar_worker(monkeypatch, capsys) == []  # fim de semana ou feriado
    assert _canarios(owner_engine) == []
    assert _rodar_worker(monkeypatch, capsys, dia_util=True) == []
    aviso = "página não conferida fora de produção"
    assert [tuple(c) for c in _canarios(owner_engine)] == [("zurich", "ok", True, True, [], aviso)]
    assert gestor.get(rota).json()["saudavel"] is True

    # página simulada: o teste nunca abre o site real
    def mudou() -> None:
        raise AssertionError("campo sumiu: texto que não pode ir para o banco")

    def preparo() -> Any:
        with owner_engine.connect() as conn:
            return conn.execute(
                text("SELECT situacao, motivo FROM robo_execucoes WHERE par_id=:p"),
                {"p": par_zurich},
            ).one()

    assert verificar_canario(owner_engine, lambda: None) is True
    _enfileirar_para_worker(owner_engine, equipe["gestor"], par_zurich)
    assert verificar_canario(owner_engine, mudou) is False
    assert preparo() == ("pendente", None)  # o site fora do ar só avisa
    falha = _canarios(owner_engine)[-1]
    assert (falha.situacao, falha.etapa1_ok, falha.fixtures_ok) == ("falha", False, True)
    assert falha.erro_resumo == "entrada da Zurich não confere (AssertionError)"
    assert gestor.get(rota).json()["saudavel"] is False

    monkeypatch.setattr("bot_zurich.validacao.coincide", lambda *_: True)  # regra quebrada
    assert verificar_canario(owner_engine, lambda: None) is False
    assert _canarios(owner_engine)[-1].seletores_falhos == ["cadastro_divergente"]
    assert preparo() == ("cancelada", "canario_falhou")


@pytest.mark.parametrize("ambiente", ["development", "staging", "production"])
def test_pagina_publica_so_e_aberta_em_producao(
    ambiente: str,
    par_zurich: uuid.UUID,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configuracao = get_settings().model_copy(update={"app_env": ambiente})
    monkeypatch.setattr("app.settings.get_settings", lambda: configuracao)
    aberturas: list[str] = []
    _rodar_worker(monkeypatch, capsys, dia_util=True, pagina=lambda: aberturas.append(ambiente))
    em_producao = ambiente == "production"
    assert aberturas == (["production"] if em_producao else [])
    (verificacao,) = _canarios(owner_engine)
    assert verificacao.situacao == "ok"
    assert (verificacao.erro_resumo is None) is em_producao


def test_falha_de_regra_no_canario_bloqueia_o_preparo_e_o_teste_verde_libera(
    par_zurich: uuid.UUID,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gestor = interno(equipe["gestor"])

    def registrar(etapa1: bool, regras: bool) -> None:
        situacao = "ok" if etapa1 and regras else "falha"
        with owner_engine.begin() as conn:
            conn.execute(
                text("SELECT robo_registrar_canario(:t,'zurich',:s,:e,:r,NULL,NULL)"),
                {"t": tenant, "s": situacao, "e": etapa1, "r": regras},
            )

    def disparar() -> None:
        _enfileirar_para_worker(owner_engine, equipe["gestor"], par_zurich)

    registrar(True, False)
    disparar()
    assert _rodar_worker(monkeypatch, capsys) == ["bloqueado"]
    assert gestor.get(f"/cadastros/pares/{par_zurich}/previa").json()["motivo"] == "canario_falhou"
    guia = gestor.get("/robos/erros?robo=zurich").json()["itens"][0]
    assert guia["titulo"] == "Teste diário das regras falhou"

    disparar()  # o teste do dia roda antes da fila e passa
    assert _rodar_worker(monkeypatch, capsys, dia_util=True) == ["revisao_manual"]

    registrar(False, True)  # só o site caiu: o preparo não usa o site
    disparar()
    assert _rodar_worker(monkeypatch, capsys) == ["revisao_manual"]


def test_preparo_longo_bate_o_ponto_a_cada_documento(
    par_zurich: uuid.UUID,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _configurar(owner_engine, tenant, {"dados": ASSESSORIA})
    for tipo in EVIDENCIAS:
        documento(owner_engine, str(par_zurich), tipo, pdf())
    ia = Documentos(monkeypatch, {"producao_zurich": "1000.00"})
    _enfileirar_para_worker(owner_engine, equipe["gestor"], par_zurich)
    idades: list[float] = []

    def extrair(_self: Any, doc: Documento) -> tuple[dict[str, Evidencia], dict[str, int]]:
        with owner_engine.begin() as conn:
            idades.append(
                conn.execute(
                    text(
                        "SELECT extract(epoch FROM now()-ultimo_em)::float FROM robo_batimentos "
                        "WHERE robo='zurich'"
                    )
                ).scalar_one()
            )
            # a leitura demorou: sem bater de novo, o próximo documento veria 10 minutos
            conn.execute(
                text(
                    "UPDATE robo_batimentos SET ultimo_em=now()-interval '10 minutes' "
                    "WHERE robo='zurich'"
                )
            )
        return ia(tenant, doc), {"entrada": 1, "saida": 1}

    monkeypatch.setattr("bot_zurich.extracao.ExtratorAnthropic.extrair", extrair)
    assert _rodar_worker(monkeypatch, capsys) == ["previa_pronta"]
    assert len(idades) == 3 and max(idades) < 60


def test_filtro_de_erros_usa_o_tipo_que_a_tela_mostra(
    par_zurich: uuid.UUID,
    portal: TestClient,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    tenant: uuid.UUID,
) -> None:
    outros = portal.post("/publico/pedidos", json=pedido(CNPJ_B, ("excelsior", "mapfre")))
    assert outros.status_code == 201, outros.text
    with owner_engine.begin() as conn:
        # o mesmo código é bloqueio na Excelsior e técnico na MAPFRE
        conn.execute(
            text(
                "INSERT INTO robo_execucoes (tenant_id,par_id,situacao,motivo,concluido_em) "
                "SELECT tenant_id,id,'revisao_manual','status_mudou',now() FROM pedido_seguradoras "
                "WHERE tenant_id=:t AND seguradora IN ('excelsior','mapfre')"
            ),
            {"t": tenant},
        )
        for motivo in ("validacao_documental", "extracao_indisponivel"):
            conn.execute(
                text(
                    "INSERT INTO robo_execucoes (tenant_id,par_id,situacao,motivo,concluido_em) "
                    "VALUES (:t,:p,'revisao_manual',:m,now())"
                ),
                {"t": tenant, "p": par_zurich, "m": motivo},
            )
    gestor = interno(equipe["gestor"])

    def codigos(filtro: str, robo: str = "zurich") -> set[str]:
        itens = gestor.get(f"/robos/erros?robo={robo}{filtro}").json()["itens"]
        return {i["codigo"] for i in itens}

    assert codigos("&tipo=dado") == {"validacao_documental"}
    assert codigos("&tipo=tecnico") == {"extracao_indisponivel"}
    assert codigos("&tipo=bloqueio") == set()
    assert codigos("") == {"extracao_indisponivel"}
    assert codigos("&todos=true") == {"validacao_documental", "extracao_indisponivel"}
    for robo, tem, nao_tem in (
        ("excelsior", "bloqueio", "tecnico"),
        ("mapfre", "tecnico", "bloqueio"),
    ):
        assert codigos(f"&tipo={tem}", robo) == {"status_mudou"}
        assert codigos(f"&tipo={nao_tem}", robo) == set()


def test_worker_sem_complemento_registra_revisao_sem_chamar_ia(
    par_zurich: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.robos.mapfre.fotografar_html", lambda _: b"print local")
    _enfileirar_para_worker(owner_engine, equipe["gestor"], par_zurich)

    def proibido(*args: Any) -> Any:
        raise AssertionError("Sem configuração/documentos não pode chamar IA")

    assert zurich.preparar_um(owner_engine, proibido) == "revisao_manual"
    with owner_engine.connect() as conn:
        linha = conn.execute(
            text(
                "SELECT situacao,intencao_clique_em,diagnostico FROM robo_execucoes WHERE par_id=:p"
            ),
            {"p": par_zurich},
        ).one()
    assert linha.situacao == "revisao_manual"
    assert linha.intencao_clique_em is None
    campos = linha.diagnostico["campos"]
    assert any(c["campo"] == "produto" and c["rotulo"] == "Produto" for c in campos)
    gestor = interno(equipe["gestor"])
    rodada = gestor.get("/robos/zurich/rodadas").json()[0]
    assert rodada["prints"] == 1 and rodada["campos"] == campos


def test_anexo_sumido_ou_grande_demais_aparece_no_diagnostico(
    par_zurich: uuid.UUID,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
) -> None:
    caminhos = {t: documento(owner_engine, str(par_zurich), t, pdf()) for t in EVIDENCIAS}
    caminhos["contrato_social"].unlink()
    grande = pdf() + b"\n" * 5000
    caminhos["comprovante_bancario"].write_bytes(grande)  # trocado depois do envio
    _enfileirar_para_worker(owner_engine, equipe["gestor"], par_zurich)

    def proibido(*args: Any) -> Any:
        raise AssertionError("anexo sem integridade não pode chamar IA")

    assert zurich.preparar_um(owner_engine, proibido) == "revisao_manual"
    with owner_engine.connect() as conn:
        pendencias = conn.execute(
            text("SELECT diagnostico->'pendencias' FROM robo_execucoes WHERE par_id=:p"),
            {"p": par_zurich},
        ).scalar_one()
    assert {p["campo"] for p in pendencias if p["codigo"] == "integridade"} == {
        "contrato_social",
        "comprovante_bancario",
    }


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
    _completar_para_disparar(owner_engine, par_zurich)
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
    _completar_para_disparar(owner_engine, par_zurich)
    gestor = interno(equipe["gestor"])
    from tests.test_robo_excelsior import FIXOS

    outro = portal.post("/publico/pedidos", json=pedido(CNPJ_B, ("excelsior",)))
    assert outro.status_code == 201, outro.text
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            UPDATE seguradora_config SET valores_fixos=CAST(:v AS jsonb)
             WHERE seguradora='excelsior'
        """),
            {"v": json.dumps(FIXOS)},
        )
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
        _enfileirar_para_worker(owner_engine, equipe["gestor"], par)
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
        corpo = preparar_par(par, {"producao_zurich": producao})
        assert corpo["situacao"] == "previa_pronta", corpo
        previas[par] = {c["campo"]: c["valor"] for c in corpo["previa"]}
    a, b = previas[par_zurich], previas[par_b]
    assert (a["producao_mercado"], b["producao_mercado"]) == ("111111.5", "222222.5")
    assert (a["producao_zurich"], b["producao_zurich"]) == ("11", "22")
    assert a["dispensa_judicial"] == b["dispensa_judicial"] == "Não"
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
    extrair = Documentos(monkeypatch, {"producao_zurich": "1000.00"})
    gestor = interno(equipe["gestor"])
    _enfileirar_para_worker(owner_engine, equipe["gestor"], par_zurich)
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
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enfileirar_para_worker(owner_engine, equipe["gestor"], par_zurich)
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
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
