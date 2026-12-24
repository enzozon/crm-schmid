"""Spec 017j (F4b): confirmar envio, finalizar, envio_indeterminado, reconciliação e canário.

Só a página FALSA local, servida em 127.0.0.1 (ver test_robo_excelsior). Nunca o site real e
nunca dados reais. Sem navegador, o "finalizar" é uma função falsa que conta os cliques.
"""

import socket
import threading
import time
import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.robos import batimento, canario, finalizar
from app.robos import excelsior as robo
from app.robos.previa import UrlRecusada
from tests.conftest import criar_inquilino
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import (
    ERROS_DE_PAGINA,
    Falsa,
    _auditoria,
    _owner,
    rodar_navegador,
    url_da,
)
from tests.test_robo_excelsior import chromium as chromium
from tests.test_robo_excelsior import disparado as disparado
from tests.test_robo_excelsior import falsa as falsa
from tests.test_robo_excelsior import par as par
from tests.test_robo_excelsior import pronta as pronta

PROTOCOLO = "EXC-FICT-000123"


# --- preparo ---


def ligar(owner_engine: Engine, canario_ok: bool = True) -> None:
    """Envio real e canário verdes sem mexer na versão da config (não invalida a prévia)."""
    _owner(owner_engine, "UPDATE seguradora_config SET envio_real_ativo = true")
    _owner(
        owner_engine,
        "SELECT robo_registrar_canario(tenant_id, 'excelsior', :s, :ok, true, '{}', NULL)"
        " FROM seguradora_config WHERE seguradora = 'excelsior'",
        s="ok" if canario_ok else "falha",
        ok=canario_ok,
    )


def previa_de(gestor: Pessoa, par_id: str) -> dict[str, Any]:
    resposta = interno(gestor).get(f"/cadastros/pares/{par_id}/previa")
    assert resposta.status_code == 200, resposta.text
    return dict(resposta.json())


def confirmar(pessoa: Pessoa, par_id: str, previa: dict[str, Any]) -> Any:
    return interno(pessoa).post(
        f"/cadastros/pares/{par_id}/robo/confirmar",
        json={"execucao_previa_id": previa["id"], "previa_hash": previa["previa_sha256"]},
    )


@pytest.fixture
def confirmada(pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]) -> str:
    ligar(owner_engine)
    resposta = confirmar(equipe["gestor"], pronta, previa_de(equipe["gestor"], pronta))
    assert resposta.status_code == 202, resposta.text
    return pronta


def previa_gravada(owner_engine: Engine) -> list[dict[str, Any]]:
    return list(
        _owner(
            owner_engine,
            "SELECT previa FROM robo_execucoes WHERE etapa = 'preparar'"
            " ORDER BY criado_em DESC LIMIT 1",
        ).scalar_one()
    )


class Site:
    """Finalizar falso: refaz a prévia, passa pela barreira e 'clica'."""

    def __init__(self, owner_engine: Engine, depois: Callable[[], str] | None = None) -> None:
        self.cliques = 0
        self.previa = previa_gravada(owner_engine)
        self.antes_da_barreira: Callable[[], None] = lambda: None
        self.depois = depois or (lambda: PROTOCOLO)

    def __call__(self, snap: dict[str, Any], barreira: finalizar.Barreira) -> str:
        self.antes_da_barreira()
        barreira(self.previa)
        self.cliques += 1
        return self.depois()


def exec_final(owner_engine: Engine) -> Any:
    with owner_engine.connect() as conn:
        return (
            conn.execute(
                text(
                    "SELECT * FROM robo_execucoes WHERE etapa = 'finalizar'"
                    " ORDER BY criado_em DESC LIMIT 1"
                )
            )
            .mappings()
            .one()
        )


def status_par(owner_engine: Engine, par_id: str) -> tuple[str, str | None]:
    linha = _owner(
        owner_engine,
        "SELECT status::text, protocolo_seguradora FROM pedido_seguradoras WHERE id = :p",
        p=par_id,
    ).one()
    return linha[0], linha[1]


def vencer_lease(owner_engine: Engine) -> None:
    _owner(
        owner_engine,
        "UPDATE robo_execucoes SET trava_ate = now() - interval '1 second'"
        " WHERE situacao = 'rodando'",
    )


# --- contra a página falsa ---


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_fluxo_feliz_finaliza_com_protocolo(
    disparado: str,
    falsa: Falsa,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    batidas: list[str],
) -> None:
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    ligar(owner_engine)
    resposta = confirmar(equipe["gestor"], disparado, previa_de(equipe["gestor"], disparado))
    assert resposta.status_code == 202, resposta.text
    site = finalizar.finalizar_no_navegador(url_da(falsa), "test")
    batidas.clear()
    assert finalizar.processar_um(owner_engine, site) == "enviado"
    assert set(batidas) == {"excelsior"} and len(batidas) > 3  # R16: também no envio
    assert falsa.chamadas.count("submit") == 1
    assert status_par(owner_engine, disparado) == ("enviado", PROTOCOLO)
    linha = exec_final(owner_engine)
    assert linha["intencao_clique_em"] is not None and linha["protocolo_seguradora"] == PROTOCOLO
    origem = _owner(
        owner_engine,
        "SELECT origem FROM pedido_historico WHERE para = 'enviado' AND par_id = :p",
        p=disparado,
    ).scalar_one()
    assert origem == "robo"
    assert finalizar.processar_um(owner_engine, site) is None
    with owner_engine.connect() as conn:
        (rodada,) = conn.execute(
            text(
                "SELECT tenant_id, resumo FROM robo_rodadas"
                " WHERE robo = 'excelsior' AND resumo LIKE 'envio:%'"
            )
        ).all()
    assert rodada.tenant_id == equipe["gestor"].tenant


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
@pytest.mark.parametrize("falha", ["consulta_abortada", "etapa1_travada"])
def test_finalizar_recupera_etapa1_e_clica_uma_vez(
    disparado: str,
    falsa: Falsa,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
    falha: str,
) -> None:
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    ligar(owner_engine)
    assert (
        confirmar(equipe["gestor"], disparado, previa_de(equipe["gestor"], disparado)).status_code
        == 202
    )
    falsa.chamadas.clear()
    if falha == "consulta_abortada":
        falsa.consultas_abortadas = 1
    else:
        monkeypatch.setattr(robo, "ESPERA_TRAVADA_MS", 1000)
        falsa.travas = 1

    site = finalizar.finalizar_no_navegador(url_da(falsa), "test")
    assert finalizar.processar_um(owner_engine, site) == "enviado"
    assert finalizar.processar_um(owner_engine, site) is None
    assert falsa.chamadas.count("existe-cnpj") == 2
    assert falsa.chamadas.count("submit") == 1
    assert status_par(owner_engine, disparado) == ("enviado", PROTOCOLO)


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
@pytest.mark.parametrize("cenario", ["timeout", "erro"])
def test_sem_protocolo_vira_indeterminado_e_nao_reenvia(
    disparado: str,
    falsa: Falsa,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
    cenario: str,
) -> None:
    monkeypatch.setattr(finalizar, "PROTOCOLO_MS", 1000)
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    ligar(owner_engine)
    assert (
        confirmar(equipe["gestor"], disparado, previa_de(equipe["gestor"], disparado)).status_code
        == 202
    )
    falsa.cenario = cenario
    site = finalizar.finalizar_no_navegador(url_da(falsa), "test")
    assert finalizar.processar_um(owner_engine, site) == "envio_indeterminado"
    assert status_par(owner_engine, disparado)[0] == "envio_indeterminado"
    assert finalizar.processar_um(owner_engine, site) is None
    assert falsa.chamadas.count("submit") == 1


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_cnpj_cadastrado_entre_preparar_e_finalizar(
    disparado: str, falsa: Falsa, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    ligar(owner_engine)
    confirmar(equipe["gestor"], disparado, previa_de(equipe["gestor"], disparado))
    falsa.cadastrados.add(
        _owner(
            owner_engine, "SELECT cnpj FROM pedido_seguradoras WHERE id = :p", p=disparado
        ).scalar_one()
    )
    site = finalizar.finalizar_no_navegador(url_da(falsa), "test")
    assert finalizar.processar_um(owner_engine, site) == "ja_cadastrado"
    assert "submit" not in falsa.chamadas
    assert status_par(owner_engine, disparado)[0] == "pronto_para_envio"


def _porta_fechada() -> int:
    with socket.socket() as livre:
        livre.bind(("127.0.0.1", 0))
        return int(livre.getsockname()[1])


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
@pytest.mark.parametrize(
    ("cenario", "esperado"),
    [
        ("site_fora", ("abortada", "site_fora")),  # 5xx no goto
        ("rede", ("abortada", "site_fora")),  # net::ERR_CONNECTION_REFUSED
        ("consulta_503", ("revisao_manual", "site_fora")),  # 5xx na consulta do documento
        ("timeout", ("abortada", "timeout")),  # campo existe mas não fica editável
    ],
)
def test_falha_tecnica_antes_do_clique(
    disparado: str,
    falsa: Falsa,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
    cenario: str,
    esperado: tuple[str, str],
) -> None:
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    ligar(owner_engine)
    confirmar(equipe["gestor"], disparado, previa_de(equipe["gestor"], disparado))
    monkeypatch.setattr(robo, "TIMEOUT_MS", 1500)
    url = url_da(falsa)
    if cenario == "rede":
        url = url.replace(str(falsa.server_address[1]), str(_porta_fechada()))
    elif cenario == "timeout":
        url += "?cenario=timeout"
    else:
        falsa.cenario = cenario
    assert (
        finalizar.processar_um(owner_engine, finalizar.finalizar_no_navegador(url, "test"))
        == (esperado[0])
    )
    linha = exec_final(owner_engine)
    assert (linha["situacao"], linha["motivo"]) == esperado
    assert linha["intencao_clique_em"] is None and "submit" not in falsa.chamadas
    assert status_par(owner_engine, disparado)[0] == "pronto_para_envio"


@pytest.mark.parametrize("codigo", list(ERROS_DE_PAGINA))
def test_pre_clique_classifica_erro_de_pagina(
    confirmada: str, owner_engine: Engine, codigo: str
) -> None:
    site = Site(owner_engine)

    def quebra() -> None:
        raise ERROS_DE_PAGINA[codigo]

    site.antes_da_barreira = quebra
    assert finalizar.processar_um(owner_engine, site) == "abortada"
    assert exec_final(owner_engine)["motivo"] == codigo
    assert site.cliques == 0


@pytest.mark.parametrize("codigo", list(ERROS_DE_PAGINA))
def test_pos_clique_e_sempre_indeterminado(
    confirmada: str, owner_engine: Engine, codigo: str
) -> None:
    def quebra() -> str:
        raise ERROS_DE_PAGINA[codigo]

    site = Site(owner_engine, quebra)
    assert finalizar.processar_um(owner_engine, site) == "envio_indeterminado"
    linha = exec_final(owner_engine)
    assert (linha["situacao"], linha["motivo"]) == ("envio_indeterminado", "erro_pos_clique")
    assert status_par(owner_engine, confirmada)[0] == "envio_indeterminado"
    assert finalizar.processar_um(owner_engine, site) is None  # sem nova tentativa
    assert site.cliques == 1


@pytest.mark.navegador
@pytest.mark.usefixtures("chromium")
def test_canario_na_pagina_falsa_nao_envia_nada(
    falsa: Falsa, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    verificar = canario.verificar_no_navegador(url_da(falsa), "test")
    assert canario.rodar(owner_engine, verificar, tenant) == "ok"
    assert falsa.chamadas == []  # nenhum POST: não digita, não clica


# --- finalizar sem navegador ---


@pytest.fixture
def confirmada_na_pagina(
    chromium: None, disparado: str, falsa: Falsa, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> str:
    """Prévia lida da página falsa (o hash bate no envio pelo navegador) e aprovada."""
    assert rodar_navegador(owner_engine, falsa) == "previa_pronta"
    ligar(owner_engine)
    resposta = confirmar(equipe["gestor"], disparado, previa_de(equipe["gestor"], disparado))
    assert resposta.status_code == 202, resposta.text
    return disparado


@pytest.mark.navegador
def test_batida_bloqueada_nao_segura_o_clique(
    confirmada_na_pagina: str,
    falsa: Falsa,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Com a linha do ponto travada desde a intenção, o clique e o protocolo saem na hora."""
    # prazo folgado: uma batida no trecho apareceria como 30 s de espera
    monkeypatch.setattr(batimento, "PRAZO_TRAVA_MS", 30_000, raising=False)
    monkeypatch.setattr(batimento, "PRAZO_SQL_MS", 30_000, raising=False)
    batimento.bater(owner_engine, "excelsior", "ok")
    registrar = finalizar.registrar_intencao
    inicio = 0.0
    with owner_engine.connect() as trava:

        def registrar_e_travar(*args: Any) -> None:
            nonlocal inicio
            registrar(*args)
            trava.execute(text("SELECT 1 FROM robo_batimentos WHERE robo='excelsior' FOR UPDATE"))
            inicio = time.monotonic()

        monkeypatch.setattr(finalizar, "registrar_intencao", registrar_e_travar)
        site = finalizar.finalizar_no_navegador(url_da(falsa), "test")
        assert finalizar.processar_um(owner_engine, site) == "enviado"
        assert inicio and time.monotonic() - inicio < 15
    assert falsa.chamadas.count("submit") == 1


@pytest.mark.navegador
def test_falha_depois_do_clique_guarda_a_etapa(
    confirmada_na_pagina: str,
    falsa: Falsa,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def sem_protocolo(*_: Any) -> str:
        raise finalizar.Indeterminado("sem_protocolo")

    monkeypatch.setattr(finalizar, "ler_protocolo", sem_protocolo)
    site = finalizar.finalizar_no_navegador(url_da(falsa), "test")
    assert finalizar.processar_um(owner_engine, site) == "envio_indeterminado"
    assert exec_final(owner_engine)["passo"] == "protocolo"


def test_falha_entre_clique_e_gravacao(
    confirmada: str,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    equipe: dict[str, Pessoa],
) -> None:
    site = Site(owner_engine)

    def cai(*_: Any) -> None:
        raise RuntimeError("worker morreu")

    monkeypatch.setattr(finalizar, "concluir", cai)
    with pytest.raises(RuntimeError):
        finalizar.processar_um(owner_engine, site)
    assert site.cliques == 1
    assert exec_final(owner_engine)["intencao_clique_em"] is not None
    item = interno(equipe["gestor"]).get("/robos/excelsior/fila").json()[0]
    assert (item["etapa"], item["situacao"]) == ("pronto", "rodando")
    monkeypatch.undo()
    vencer_lease(owner_engine)
    assert finalizar.processar_um(owner_engine, site) is None  # recupera, não reenvia
    assert site.cliques == 1
    linha = exec_final(owner_engine)
    assert (linha["situacao"], linha["motivo"]) == ("envio_indeterminado", "lease_vencida")
    assert status_par(owner_engine, confirmada)[0] == "envio_indeterminado"


def test_falha_antes_da_intencao_fica_pronto(confirmada: str, owner_engine: Engine) -> None:
    assert finalizar.reivindicar(owner_engine, uuid.uuid4()) is not None
    vencer_lease(owner_engine)
    assert finalizar.processar_um(owner_engine, Site(owner_engine)) is None
    linha = exec_final(owner_engine)
    assert (linha["situacao"], linha["motivo"]) == ("abortada", "lease_vencida")
    assert status_par(owner_engine, confirmada)[0] == "pronto_para_envio"


def test_hash_divergente_antes_de_abrir(confirmada: str, owner_engine: Engine) -> None:
    _owner(owner_engine, "UPDATE pedidos_cadastro SET cidade = 'Outra Cidade Ficticia'")
    site = Site(owner_engine)
    assert finalizar.processar_um(owner_engine, site) == "abortada"
    assert exec_final(owner_engine)["motivo"] == "hash_divergente"
    assert site.cliques == 0
    assert status_par(owner_engine, confirmada)[0] == "pronto_para_envio"


def test_hash_divergente_na_pagina(confirmada: str, owner_engine: Engine) -> None:
    site = Site(owner_engine)
    site.previa = [*site.previa, {"etapa": 1, "campo": "extra", "valor": "x"}]
    assert finalizar.processar_um(owner_engine, site) == "abortada"
    linha = exec_final(owner_engine)
    assert linha["motivo"] == "hash_divergente" and linha["intencao_clique_em"] is None
    assert site.cliques == 0


def test_envio_desligado_no_meio(
    confirmada: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    site = Site(owner_engine)
    gestor = interno(equipe["gestor"])

    def desliga() -> None:
        r = gestor.put("/cadastros/config/excelsior/robo", json={"envio_real_ativo": False})
        assert r.status_code == 200, r.text
        assert r.json()["execucoes_canceladas"] == 0  # já estava rodando

    site.antes_da_barreira = desliga
    assert finalizar.processar_um(owner_engine, site) == "abortada"
    assert exec_final(owner_engine)["motivo"] == "envio_real_desligado"
    assert site.cliques == 0
    assert _auditoria(owner_engine, "alterar_envio_real") == 1


def test_desligar_cancela_fila_e_recusa_confirmacao(
    confirmada: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = interno(equipe["gestor"])
    r = gestor.put("/cadastros/config/excelsior/robo", json={"envio_real_ativo": False})
    assert r.status_code == 200, r.text
    assert r.json()["execucoes_canceladas"] == 1 and r.json()["envio_real_ativo"] is False
    linha = exec_final(owner_engine)
    assert (linha["situacao"], linha["motivo"]) == ("cancelada", "envio_desligado")
    assert finalizar.processar_um(owner_engine, Site(owner_engine)) is None
    r = confirmar(equipe["gestor"], confirmada, previa_de(equipe["gestor"], confirmada))
    assert (r.status_code, r.json()) == (409, {"detail": "envio_real_desligado"})
    versoes = _owner(
        owner_engine, "SELECT count(*) FROM seguradora_config_versoes WHERE envio_real_ativo"
    ).scalar_one()
    assert versoes == 1  # o estado anterior (ligado) ficou versionado


def test_desligar_depois_da_intencao_nao_mente(
    confirmada: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = interno(equipe["gestor"])

    def desliga_e_responde() -> str:
        r = gestor.put("/cadastros/config/excelsior/robo", json={"envio_real_ativo": False})
        assert r.json()["execucoes_canceladas"] == 0
        return PROTOCOLO

    assert finalizar.processar_um(owner_engine, Site(owner_engine, desliga_e_responde)) == "enviado"
    assert status_par(owner_engine, confirmada) == ("enviado", PROTOCOLO)


# --- confirmação: concorrência e recusas ---


def test_dois_gestores_confirmam_ao_mesmo_tempo(
    pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    ligar(owner_engine)
    previa = previa_de(equipe["gestor"], pronta)
    respostas: list[Any] = []
    barreira = threading.Barrier(2)

    def vai() -> None:
        barreira.wait()
        respostas.append(confirmar(equipe["gestor"], pronta, previa))

    fios = [threading.Thread(target=vai) for _ in range(2)]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    assert sorted(r.status_code for r in respostas) == [202, 409]
    [recusa] = [r for r in respostas if r.status_code == 409]
    assert recusa.json() == {"detail": "execucao_em_andamento"}
    assert _auditoria(owner_engine, "confirmar_envio") == 1


def test_dois_workers_um_clique(confirmada: str, owner_engine: Engine) -> None:
    site = Site(owner_engine)
    resultados: list[str | None] = []
    barreira = threading.Barrier(3)

    def vai() -> None:
        barreira.wait()
        resultados.append(finalizar.processar_um(owner_engine, site))

    fios = [threading.Thread(target=vai) for _ in range(3)]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    assert sorted(map(str, resultados)) == ["None", "None", "enviado"]
    assert site.cliques == 1


@pytest.mark.parametrize(
    ("preparo", "codigo"),
    [
        ("UPDATE seguradora_config SET envio_real_ativo = false", "envio_real_desligado"),
        ("DELETE FROM robo_canario_execucoes", "canario_falhou"),
        ("UPDATE pedido_aceites SET seguradoras_ciencia = '{}'", "sem_aceite_seguradora"),
        ("UPDATE pedido_dados_bancarios SET conta = '99999'", "hash_divergente"),
        ("UPDATE pedido_seguradoras SET status = 'em_analise'", "transicao_invalida"),
    ],
)
def test_confirmacao_recusada(
    pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa], preparo: str, codigo: str
) -> None:
    ligar(owner_engine)
    previa = previa_de(equipe["gestor"], pronta)
    _owner(owner_engine, preparo)
    r = confirmar(equipe["gestor"], pronta, previa)
    assert (r.status_code, r.json()) == (409, {"detail": codigo})
    assert _auditoria(owner_engine, "confirmar_envio") == 0


def test_previa_expirada_recusada(
    pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    ligar(owner_engine)
    previa = previa_de(equipe["gestor"], pronta)
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE robo_execucoes DISABLE TRIGGER robo_previa_imutavel"))
        conn.execute(text("UPDATE robo_execucoes SET expira_em = now() - interval '1 minute'"))
        conn.execute(text("ALTER TABLE robo_execucoes ENABLE TRIGGER robo_previa_imutavel"))
    r = confirmar(equipe["gestor"], pronta, previa)
    assert (r.status_code, r.json()) == (409, {"detail": "previa_expirada"})


def test_hash_errado_na_confirmacao(
    pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    ligar(owner_engine)
    previa = previa_de(equipe["gestor"], pronta) | {"previa_sha256": "0" * 64}
    r = confirmar(equipe["gestor"], pronta, previa)
    assert (r.status_code, r.json()) == (409, {"detail": "hash_divergente"})
    assert confirmar(equipe["gestor"], pronta, previa | {"previa_sha256": "xyz"}).status_code == 422


# --- reconciliação ---


@pytest.fixture
def indeterminado(confirmada: str, owner_engine: Engine) -> str:
    def sem_resposta() -> str:
        raise finalizar.Indeterminado("sem_protocolo")

    site = Site(owner_engine, sem_resposta)
    assert finalizar.processar_um(owner_engine, site) == "envio_indeterminado"
    assert site.cliques == 1
    return confirmada


def test_reconciliacao(indeterminado: str, owner_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    gestor = interno(equipe["gestor"])
    url = f"/cadastros/pares/{indeterminado}/reconciliar"
    assert gestor.post(url, json={"para": "pronto_para_envio"}).status_code == 422
    assert (
        gestor.post(url, json={"para": "pronto_para_envio", "observacao": "   "}).status_code == 422
    )
    assert gestor.post(url, json={"para": "enviado", "observacao": "x"}).status_code == 422
    # indeterminado bloqueia nova confirmação até a reconciliação
    r = confirmar(equipe["gestor"], indeterminado, previa_de(equipe["gestor"], indeterminado))
    assert r.json() == {"detail": "execucao_em_andamento"}

    r = gestor.post(
        url, json={"para": "pronto_para_envio", "observacao": "Conferi no site: não chegou."}
    )
    assert r.status_code == 200, r.text
    assert r.json()["par"]["status"] == "pronto_para_envio"
    assert "não chegou" in r.json()["historico"]["observacao"]
    linha = exec_final(owner_engine)  # evidência preservada
    assert linha["situacao"] == "envio_indeterminado" and linha["intencao_clique_em"] is not None
    assert linha["reconciliada_em"] is not None
    assert _auditoria(owner_engine, "reconciliar_envio") == 1
    assert gestor.post(url, json={"para": "enviado", "observacao": "de novo"}).status_code == 409

    r = confirmar(equipe["gestor"], indeterminado, previa_de(equipe["gestor"], indeterminado))
    assert r.status_code == 202, r.text  # liberada uma nova confirmação explícita


def test_reconciliar_como_enviado_grava_protocolo(
    indeterminado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    r = interno(equipe["gestor"]).post(
        f"/cadastros/pares/{indeterminado}/reconciliar",
        json={
            "para": "enviado",
            "observacao": "Cadastro aparece na Excelsior.",
            "protocolo_seguradora": "EXC-FICT-9",
        },
    )
    assert r.status_code == 200, r.text
    assert status_par(owner_engine, indeterminado) == ("enviado", "EXC-FICT-9")


def test_reconciliar_depois_de_mudar_status_pela_0017(
    indeterminado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = interno(equipe["gestor"])
    r = gestor.post(
        f"/cadastros/pares/{indeterminado}/status",
        json={"para": "pronto_para_envio", "observacao": "conferido"},
    )
    assert r.status_code == 200, r.text
    r = confirmar(equipe["gestor"], indeterminado, previa_de(equipe["gestor"], indeterminado))
    assert r.json() == {"detail": "execucao_em_andamento"}
    r = gestor.post(
        f"/cadastros/pares/{indeterminado}/reconciliar",
        json={"para": "pronto_para_envio", "observacao": "Conferi: não chegou."},
    )
    assert r.status_code == 200, r.text
    assert exec_final(owner_engine)["reconciliada_em"] is not None


@pytest.mark.parametrize("para", ["enviado", "pronto_para_envio"])
def test_reconciliar_par_cancelado_durante_a_finalizacao(
    confirmada: str, owner_engine: Engine, equipe: dict[str, Pessoa], para: str
) -> None:
    """Revisão #166: cancelado entre a intenção e a conclusão ainda reconcilia."""
    gestor = interno(equipe["gestor"])

    def cancela_e_some() -> str:
        r = gestor.post(
            f"/cadastros/pares/{confirmada}/status",
            json={"para": "cancelado", "observacao": "cliente desistiu"},
        )
        assert r.status_code == 200, r.text
        raise finalizar.Indeterminado("sem_protocolo")

    site = Site(owner_engine, cancela_e_some)
    assert finalizar.processar_um(owner_engine, site) == "envio_indeterminado"
    assert status_par(owner_engine, confirmada) == ("cancelado", None)
    url = f"/cadastros/pares/{confirmada}/reconciliar"
    r = gestor.post(
        url,
        json={"para": para, "observacao": "Conferi na Excelsior.", "protocolo_seguradora": "EXC-9"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["par"]["status"] == "cancelado"
    historico = r.json()["historico"]
    assert (historico["de"], historico["para"]) == ("cancelado", "cancelado")
    desfecho = "envio externo ocorreu" if para == "enviado" else "envio externo não ocorreu"
    assert desfecho in historico["observacao"] and "Conferi" in historico["observacao"]
    linha = exec_final(owner_engine)
    assert linha["situacao"] == "envio_indeterminado" and linha["reconciliada_em"] is not None
    protocolo = "EXC-9" if para == "enviado" else None
    assert linha["protocolo_seguradora"] == protocolo
    assert status_par(owner_engine, confirmada) == ("cancelado", protocolo)
    assert _auditoria(owner_engine, "reconciliar_envio") == 1
    assert gestor.post(url, json={"para": para, "observacao": "de novo"}).status_code == 409


def test_finalizacao_e_imutabilidade(
    indeterminado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    r = interno(equipe["administrativo"]).get(f"/cadastros/pares/{indeterminado}/finalizacao")
    assert r.status_code == 200, r.text
    assert r.json()["situacao"] == "envio_indeterminado"
    assert r.json()["aprovada_por_nome"]
    for sql in (
        "UPDATE robo_execucoes SET intencao_clique_em = now() WHERE etapa = 'finalizar'",
        "UPDATE robo_execucoes SET aprovada_hash = sha256('x') WHERE etapa = 'finalizar'",
    ):
        with pytest.raises(DBAPIError) as erro:
            _owner(owner_engine, sql)
        assert getattr(erro.value.orig, "sqlstate", None) == "55000"


# --- canário ---


def test_canario_falha_cancela_fila_e_bloqueia(
    pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    ligar(owner_engine)
    gestor = interno(equipe["gestor"])
    assert (
        confirmar(equipe["gestor"], pronta, previa_de(equipe["gestor"], pronta)).status_code == 202
    )
    t1 = equipe["gestor"].tenant
    assert canario.rodar(owner_engine, lambda: ["#btnFinalizar"], t1) == "falha"
    linha = exec_final(owner_engine)
    assert (linha["situacao"], linha["motivo"]) == ("cancelada", "canario_falhou")
    historico = _owner(
        owner_engine,
        "SELECT origem, observacao FROM pedido_historico WHERE par_id = :p ORDER BY id DESC"
        " LIMIT 1",
        p=pronta,
    ).one()
    assert historico.origem == "robo" and "envio manual" in historico.observacao
    r = confirmar(equipe["gestor"], pronta, previa_de(equipe["gestor"], pronta))
    assert r.json() == {"detail": "canario_falhou"}
    estado = interno(equipe["comercial"]).get("/cadastros/robo/canario").json()
    assert estado["saudavel"] is False
    assert estado["ultima_execucao"]["seletores_falhos"] == ["#btnFinalizar"]
    assert estado["ultima_execucao"]["etapa1_ok"] and not estado["ultima_execucao"]["fixtures_ok"]
    # o preparar também é recusado pelo worker
    assert gestor.post(f"/cadastros/pares/{pronta}/robo").status_code == 201
    assert robo.processar_um(owner_engine, lambda snap: []) == "bloqueado"
    # canário verde de novo libera, sem mexer no envio real
    assert canario.rodar(owner_engine, lambda: [], t1) == "ok"
    assert interno(equipe["gestor"]).get("/cadastros/robo/canario").json()["saudavel"] is True


def _habilitar_excelsior(owner_engine: Engine, tenant: uuid.UUID) -> None:
    _owner(
        owner_engine,
        "INSERT INTO seguradora_config (tenant_id, seguradora) VALUES (:t, 'excelsior')",
        t=tenant,
    )


def test_canario_falha_de_um_tenant_nao_bloqueia_outro(
    pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    t1, t2 = equipe["gestor"].tenant, equipe["gestor_t2"].tenant
    _habilitar_excelsior(owner_engine, t2)
    ligar(owner_engine)
    assert (
        confirmar(equipe["gestor"], pronta, previa_de(equipe["gestor"], pronta)).status_code == 202
    )
    # B falha: a fila de A segue pendente e A continua saudável
    assert canario.rodar(owner_engine, lambda: ["#btnFinalizar"], t2) == "falha"
    assert exec_final(owner_engine)["situacao"] == "pendente"
    assert not robo.canario_falhou(owner_engine, t1)
    assert robo.canario_falhou(owner_engine, t2)
    assert interno(equipe["gestor"]).get("/cadastros/robo/canario").json()["saudavel"] is True
    estado_b = interno(equipe["gestor_t2"]).get("/cadastros/robo/canario").json()
    assert estado_b["saudavel"] is False
    assert estado_b["ultima_execucao"]["seletores_falhos"] == ["#btnFinalizar"]


def test_agendamento_cria_uma_execucao_por_tenant(
    owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    t1, t2 = equipe["gestor"].tenant, equipe["gestor_t2"].tenant
    sem_robo = criar_inquilino(owner_engine, "Sem robo")
    _habilitar_excelsior(owner_engine, t2)
    chamadas: list[int] = []

    def verificar() -> list[str]:
        chamadas.append(1)
        return []

    assert canario.rodar_todos(owner_engine, verificar) == {t1: "ok", t2: "ok"}
    assert len(chamadas) == 2
    linhas = _owner(
        owner_engine,
        "SELECT tenant_id, count(*) AS n FROM robo_canario_execucoes GROUP BY 1",
    ).all()
    assert {(r.tenant_id, r.n) for r in linhas} == {(t1, 1), (t2, 1)}
    assert sem_robo not in {r.tenant_id for r in linhas}


def test_canario_so_em_dia_util() -> None:
    assert canario.dia_util(date(2026, 12, 8))
    assert not canario.dia_util(date(2026, 12, 12))  # sábado
    assert not canario.dia_util(date(2026, 12, 25))  # Natal


def test_rls_do_canario_isola_tenant(
    owner_engine: Engine, app_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    t1, t2 = equipe["gestor"].tenant, equipe["gestor_t2"].tenant
    for t, situacao in ((t1, "ok"), (t2, "falha")):
        _owner(
            owner_engine,
            "SELECT robo_registrar_canario(:t, 'excelsior', :s, :ok, true, '{}', NULL)",
            t=t,
            s=situacao,
            ok=situacao == "ok",
        )
    casos: list[tuple[uuid.UUID | None, list[str]]] = [(t1, ["ok"]), (t2, ["falha"]), (None, [])]
    for quem, esperado in casos:
        with app_engine.begin() as conn:
            if quem is not None:
                conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(quem)})
            vistos = conn.execute(text("SELECT situacao FROM robo_canario_execucoes")).scalars()
            assert list(vistos) == esperado
    with app_engine.begin() as conn, pytest.raises(ProgrammingError):
        conn.execute(text("DELETE FROM robo_canario_execucoes"))


def test_canario_sem_execucao_nao_e_saudavel(equipe: dict[str, Pessoa]) -> None:
    r = interno(equipe["comercial"]).get("/cadastros/robo/canario?seguradora=excelsior")
    assert r.status_code == 200
    assert r.json() == {"seguradora": "excelsior", "saudavel": False, "ultima_execucao": None}


# --- permissões, RLS, URL real e expurgo ---


def test_papeis_sem_permissao_recebem_403(indeterminado: str, equipe: dict[str, Pessoa]) -> None:
    corpo = {"execucao_previa_id": str(uuid.uuid4()), "previa_hash": "0" * 64}
    reconc = {"para": "pronto_para_envio", "observacao": "Conferi na seguradora."}
    for papel in ("administrativo", "comercial"):
        cliente = interno(equipe[papel])
        assert (
            cliente.post(f"/cadastros/pares/{indeterminado}/robo/confirmar", json=corpo).status_code
            == 403
        )
        assert (
            cliente.post(f"/cadastros/pares/{indeterminado}/reconciliar", json=reconc).status_code
            == 403
        )
        r = cliente.put("/cadastros/config/excelsior/robo", json={"envio_real_ativo": True})
        assert r.status_code == 403
    comercial = interno(equipe["comercial"])
    assert comercial.get(f"/cadastros/pares/{indeterminado}/finalizacao").status_code == 403


def test_rls_e_funcoes_do_worker(
    confirmada: str, equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    outro = interno(equipe["gestor_t2"])
    corpo = {"execucao_previa_id": str(uuid.uuid4()), "previa_hash": "0" * 64}
    assert (
        outro.post(f"/cadastros/pares/{confirmada}/robo/confirmar", json=corpo).status_code == 404
    )
    assert outro.get(f"/cadastros/pares/{confirmada}/finalizacao").status_code == 404
    reconc = {"para": "pronto_para_envio", "observacao": "Conferi na seguradora."}
    assert outro.post(f"/cadastros/pares/{confirmada}/reconciliar", json=reconc).status_code == 404
    zero = "'\\x" + "00" * 32 + "'"
    for sql in (
        f"SELECT robo_registrar_intencao_clique(gen_random_uuid(), gen_random_uuid(), {zero})",
        "SELECT robo_concluir_finalizacao(gen_random_uuid(), gen_random_uuid(), 'x')",
        "SELECT robo_marcar_indeterminado(gen_random_uuid(), 'x')",
        "SELECT robo_registrar_canario(gen_random_uuid(), 'excelsior', 'ok', true, true, '{}',"
        " NULL)",
        "SELECT robo_expurgar_execucoes(12)",
        f"SELECT robo_motivo_finalizar(gen_random_uuid(), gen_random_uuid(), {zero})",
    ):
        with app_engine.connect() as conn, pytest.raises(ProgrammingError):
            conn.execute(text(sql))


@pytest.mark.parametrize("app_env", ["development", "test", "staging"])
def test_url_real_recusada(app_env: str) -> None:
    for url in ("https://cadastro.excelsior.example/", "http://10.0.0.5/"):
        with pytest.raises(UrlRecusada):
            finalizar.finalizar_no_navegador(url, app_env)
        with pytest.raises(UrlRecusada):
            canario.verificar_no_navegador(url, app_env)


def test_canario_main_recusa_url_real(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXCELSIOR_URL", "https://cadastro.excelsior.example/")
    monkeypatch.setenv("APP_ENV", "development")
    from app.settings import get_settings

    get_settings.cache_clear()
    try:
        assert canario.main() == 2
    finally:
        get_settings.cache_clear()


def test_expurgo_das_execucoes(indeterminado: str, owner_engine: Engine) -> None:
    assert _owner(owner_engine, "SELECT robo_expurgar_execucoes(12)").scalar_one() == 0
    _owner(
        owner_engine,
        "UPDATE pedido_seguradoras SET status = 'recusado',"
        " atualizado_em = now() - interval '13 months'",
    )
    assert _owner(owner_engine, "SELECT robo_expurgar_execucoes(12)").scalar_one() == 2
    assert _owner(owner_engine, "SELECT count(*) FROM robo_execucoes").scalar_one() == 0


@pytest.mark.parametrize("para", ["em_analise", "cancelado"])
def test_par_mudou_de_status_depois_da_confirmacao(
    confirmada: str, owner_engine: Engine, equipe: dict[str, Pessoa], para: str
) -> None:
    """Adendo 017j: a barreira trava o par (FOR UPDATE) e recusa fora de pronto_para_envio."""
    site = Site(owner_engine)
    gestor = interno(equipe["gestor"])

    def muda() -> None:
        r = gestor.post(
            f"/cadastros/pares/{confirmada}/status", json={"para": para, "observacao": "teste"}
        )
        assert r.status_code == 200, r.text

    site.antes_da_barreira = muda
    assert finalizar.processar_um(owner_engine, site) == "abortada"
    linha = exec_final(owner_engine)
    assert (linha["motivo"], linha["intencao_clique_em"]) == ("transicao_invalida", None)
    assert site.cliques == 0
    assert status_par(owner_engine, confirmada)[0] == para


def test_pausa_recusa_confirmacao(
    pronta: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    ligar(owner_engine)
    pessoa = equipe["gestor"]
    previa = previa_de(pessoa, pronta)
    assert (
        interno(pessoa).put("/robos/excelsior/pausa", json={"motivo": "teste"}).status_code == 204
    )
    r = confirmar(pessoa, pronta, previa)
    assert (r.status_code, r.json()) == (409, {"detail": "robo_pausado"})
    assert _auditoria(owner_engine, "confirmar_envio") == 0
    assert not _owner(
        owner_engine, "SELECT count(*) FROM robo_execucoes WHERE etapa='finalizar'"
    ).scalar_one()


def test_canario_agendado_retenta_ate_quatro_vezes(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace
    from unittest.mock import Mock

    engine = Mock()
    rodar = Mock(return_value={uuid.uuid4(): "falha"})
    dormir = Mock()
    monkeypatch.setattr(
        canario,
        "get_settings",
        lambda: SimpleNamespace(
            migration_database_url="postgresql://crm_owner@localhost/teste", app_env="test"
        ),
    )
    monkeypatch.setattr(canario, "verificar_no_navegador", Mock())
    monkeypatch.setattr(canario, "dia_util", lambda _: True)
    monkeypatch.setattr(canario, "create_engine", Mock(return_value=engine))
    monkeypatch.setattr(canario, "rodar_todos", rodar)
    monkeypatch.setattr(canario, "registrar", Mock())
    monkeypatch.setattr(canario, "bater", Mock())
    monkeypatch.setattr(canario, "proxima_do_timer", Mock(return_value=None))
    import time

    monkeypatch.setattr(time, "monotonic", lambda: 0.0)
    monkeypatch.setattr(time, "sleep", dormir)

    assert canario.main() == 1
    assert rodar.call_count == 4
    assert [c.args for c in dormir.call_args_list] == [(900,), (900,), (900,)]


def _pausa(pessoa: Pessoa, motivo: str | None) -> None:
    r = interno(pessoa).put("/robos/excelsior/pausa", json={"motivo": motivo})
    assert r.status_code == 204, r.text


def test_pausa_segura_preparo_pendente(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    _pausa(equipe["gestor"], "teste")
    assert robo.reivindicar(owner_engine, uuid.uuid4()) is None
    sql = "SELECT situacao, tentativas FROM robo_execucoes"
    assert tuple(_owner(owner_engine, sql).one()) == ("pendente", 0)
    _pausa(equipe["gestor"], None)
    assert robo.reivindicar(owner_engine, uuid.uuid4()) is not None


def test_pausa_segura_envio_confirmado_e_despausar_envia(
    confirmada: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    site = Site(owner_engine)
    aprovada = exec_final(owner_engine)
    _pausa(equipe["gestor"], "teste")
    assert finalizar.processar_um(owner_engine, site) is None
    assert exec_final(owner_engine) == aprovada and site.cliques == 0
    _pausa(equipe["gestor"], None)
    assert finalizar.processar_um(owner_engine, site) == "enviado"
    assert site.cliques == 1


@pytest.mark.parametrize("momento", ["antes_de_abrir", "na_barreira"])
def test_pausa_no_meio_devolve_a_fila_com_a_confirmacao(
    confirmada: str,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
    momento: str,
) -> None:
    site = Site(owner_engine)
    aprovada = exec_final(owner_engine)
    gestor = equipe["gestor"]
    if momento == "na_barreira":
        site.antes_da_barreira = lambda: _pausa(gestor, "teste")
    else:
        reivindicar = finalizar.reivindicar

        def pausar_depois(*args: Any, **kwargs: Any) -> Any:
            item = reivindicar(*args, **kwargs)
            _pausa(gestor, "teste")
            return item

        monkeypatch.setattr(finalizar, "reivindicar", pausar_depois)
    assert finalizar.processar_um(owner_engine, site) == "pendente"
    assert site.cliques == 0
    assert exec_final(owner_engine) == aprovada  # mesma confirmação, sem motivo nem tentativa
    assert not _owner(
        owner_engine, "SELECT count(*) FROM robo_rodadas WHERE resultado = 'erro'"
    ).scalar_one()
    monkeypatch.undo()
    site.antes_da_barreira = lambda: None
    assert finalizar.processar_um(owner_engine, site) is None
    _pausa(gestor, None)
    assert finalizar.processar_um(owner_engine, site) == "enviado"
    assert site.cliques == 1


def test_confirmacao_vencida_na_pausa_nao_envia(
    confirmada: str,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = Site(owner_engine)
    _pausa(equipe["gestor"], "teste")
    _owner(owner_engine, "ALTER TABLE robo_execucoes DISABLE TRIGGER robo_previa_imutavel")
    try:
        _owner(
            owner_engine,
            "UPDATE robo_execucoes SET expira_em = now() - interval '1 minute'"
            " WHERE etapa = 'preparar'",
        )
    finally:
        _owner(owner_engine, "ALTER TABLE robo_execucoes ENABLE TRIGGER robo_previa_imutavel")
    assert finalizar.processar_um(owner_engine, site) is None
    _pausa(equipe["gestor"], None)
    assert finalizar.processar_um(owner_engine, site) == "abortada"
    assert exec_final(owner_engine)["motivo"] == "previa_expirada" and site.cliques == 0
