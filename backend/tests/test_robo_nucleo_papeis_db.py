"""Spec 057, parte 6: o núcleo dos robôs roda igual como crm_owner e como crm_robo.

Cada teste conecta de fato como o papel do parâmetro; conferir o que ficou gravado é sempre pelo
dono. Só dados fictícios, sem portal.
"""

import json
import logging
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.robos import batimento, canario, diagnostico, finalizar
from app.robos import excelsior as robo
from app.robos.batimento import codigo_sql
from app.robos.previa import pasta_prints
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import PNG_MAGICO, _owner, execucao, falso
from tests.test_robo_excelsior import disparado as disparado
from tests.test_robo_excelsior import par as par
from tests.test_robo_excelsior import pronta as pronta
from tests.test_robo_finalizar import (
    PROTOCOLO,
    Site,
    _pausa,
    exec_final,
    status_par,
    vencer_lease,
)
from tests.test_robo_finalizar import confirmada as confirmada
from tests.test_robo_svc_finalizar_db import _copia_na_fila
from tests.test_robo_svc_preparo_db import DIAG, linha, nova_execucao
from tests.test_robos_ia_avisos import FALHA, IA_OK, _execucao, _resposta, _texto

PAPEIS = ("crm_owner", "crm_robo")
CNPJ = "11.222.333/0001-81"  # fictício
DIAG_RECUSADO = json.dumps({**DIAG, "explicacao_pt": f"CNPJ {CNPJ}"})
VOLATEIS = {
    "id", "trava_ate", "criado_em", "iniciado_em", "concluido_em", "expira_em", "atualizado_em",
    "iniciada_em", "terminada_em", "intencao_clique_em", "tempos",
}  # fmt: skip


@pytest.fixture(params=PAPEIS)
def banco(request: pytest.FixtureRequest) -> Engine:
    """A conexão do robô, no papel do parâmetro."""
    nome = {"crm_owner": "owner_engine", "crm_robo": "robo_engine"}[request.param]
    engine: Engine = request.getfixturevalue(nome)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT current_user")).scalar_one() == request.param
    return engine


@pytest.fixture(autouse=True)
def do_zero(owner_engine: Engine) -> None:
    _owner(owner_engine, "DELETE FROM robo_batimentos")


def historico_do_par(owner_engine: Engine, par_id: str) -> list[Any]:
    sql = (
        "SELECT de, para, origem, observacao FROM pedido_historico"
        " WHERE par_id = :p AND origem = 'robo' ORDER BY criado_em DESC, id DESC LIMIT 1"
    )
    return [tuple(r) for r in _owner(owner_engine, sql, p=par_id)]


def gravado(owner_engine: Engine, tabela: str) -> dict[str, Any]:
    """A última linha, sem o que muda a cada execução."""
    ordem = "terminada_em" if tabela == "robo_rodadas" else "criado_em"
    sql = f"SELECT * FROM {tabela} ORDER BY {ordem} DESC LIMIT 1"
    achada = dict(_owner(owner_engine, sql).mappings().one())
    return {k: v for k, v in achada.items() if k not in VOLATEIS}


# --- situação, prévia, hash e histórico iguais ---


def _para(situacao: str, motivo: str, *campos: str) -> Callable[[dict[str, Any]], Any]:
    def preencher(_snap: dict[str, Any]) -> list[dict[str, Any]]:
        raise robo.Parada(situacao, motivo, list(campos))

    return preencher


def _quebra(_snap: dict[str, Any]) -> list[dict[str, Any]]:
    raise RuntimeError("detalhe que não vai ao log")


def _com_prints(snap: dict[str, Any]) -> list[dict[str, Any]]:
    robo.guardar_print("documento", PNG_MAGICO)
    return falso(snap)


PREPAROS: dict[str, tuple[Callable[[dict[str, Any]], Any], str]] = {
    "pronta": (falso, "previa_pronta"),
    "com_prints": (_com_prints, "previa_pronta"),
    "ja_cadastrado": (_para("ja_cadastrado", "ja_cadastrado"), "ja_cadastrado"),
    "campos": (_para("revisao_manual", "telefone_ausente", "telefone"), "revisao_manual"),
    "bloqueado": (_para("bloqueado", "status_invalido"), "bloqueado"),
    "quebra": (_quebra, "revisao_manual"),
}


@pytest.mark.parametrize(("preencher", "situacao"), PREPAROS.values(), ids=PREPAROS)
def test_preparo_igual_nos_dois_papeis(
    preencher: Callable[[dict[str, Any]], Any],
    situacao: str,
    disparado: str,
    owner_engine: Engine,
    robo_engine: Engine,
) -> None:
    vistos = []
    dono = uuid.uuid4()
    for engine in (owner_engine, robo_engine):
        assert robo.processar_um(engine, preencher, dono) == situacao
        exe = execucao(owner_engine)
        assert exe["concluido_em"] is not None
        assert pasta_prints(exe["id"]).joinpath("1.png").exists() == bool(exe["prints"])
        rodada = gravado(owner_engine, "robo_rodadas")
        assert rodada["detalhe"]["pedido_id"]
        vistos.append((gravado(owner_engine, "robo_execucoes"), rodada))
        _owner(owner_engine, "DELETE FROM robo_rodadas")
        nova_execucao(owner_engine, disparado)
    assert vistos[0] == vistos[1]
    pronta = situacao == "previa_pronta"
    assert (vistos[1][0]["previa"] is not None) is pronta
    assert (vistos[1][0]["previa_sha256"] is not None) is pronta


def _sem_protocolo() -> str:
    raise finalizar.Indeterminado("sem_protocolo")


def _cai() -> str:
    raise RuntimeError("caiu depois do clique")


def _parada() -> None:
    raise robo.Parada("revisao_manual", "telefone_ausente", ["telefone"])


ENVIOS: dict[str, tuple[dict[str, Any], str, int]] = {
    "enviado": ({}, "enviado", 1),
    "sem_protocolo": ({"depois": _sem_protocolo}, "envio_indeterminado", 1),
    "cai_depois": ({"depois": _cai}, "envio_indeterminado", 1),
    "para_antes": ({"antes_da_barreira": _parada}, "revisao_manual", 0),
    "hash_da_pagina": ({"previa": [{"etapa": 1, "campo": "x", "valor": "y"}]}, "abortada", 0),
}


@pytest.mark.parametrize(("troca", "situacao", "cliques"), ENVIOS.values(), ids=ENVIOS)
def test_envio_igual_nos_dois_papeis(
    troca: dict[str, Any],
    situacao: str,
    cliques: int,
    confirmada: str,
    owner_engine: Engine,
    robo_engine: Engine,
) -> None:
    vistos = []
    for engine in (owner_engine, robo_engine):
        _owner(owner_engine, "DELETE FROM robo_rodadas")
        site = Site(owner_engine)
        for nome, valor in troca.items():
            setattr(site, nome, valor)
        assert finalizar.processar_um(engine, site) == situacao
        assert site.cliques == cliques
        assert finalizar.processar_um(engine, site) is None and site.cliques == cliques
        exe = exec_final(owner_engine)
        assert (exe["intencao_clique_em"] is not None) is bool(cliques)
        assert gravado(owner_engine, "robo_rodadas")["detalhe"]["pedido_id"]
        vistos.append(
            (
                {k: v for k, v in exe.items() if k not in VOLATEIS},
                gravado(owner_engine, "robo_rodadas"),
                status_par(owner_engine, confirmada),
                historico_do_par(owner_engine, confirmada),
            )
        )
        if engine is owner_engine:
            _copia_na_fila(owner_engine, exe["id"], confirmada)
    assert vistos[0] == vistos[1]


def test_robo_pausado_devolve_a_confirmacao(
    confirmada: str, banco: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    site = Site(owner_engine)
    site.antes_da_barreira = lambda: _pausa(equipe["gestor"], "teste")
    assert finalizar.processar_um(banco, site) == "pendente"
    assert (exec_final(owner_engine)["situacao"], site.cliques) == ("pendente", 0)
    site.antes_da_barreira = lambda: None
    _pausa(equipe["gestor"], None)
    assert finalizar.processar_um(banco, site) == "enviado" and site.cliques == 1


# --- diagnóstico recusado ---


def test_preparo_grava_sem_o_diagnostico_recusado(
    disparado: str, banco: Engine, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    dono = uuid.uuid4()
    item = robo.reivindicar(banco, dono)
    assert item is not None
    assert robo.concluir(banco, item, dono, "revisao_manual", "tela", diagnostico=DIAG_RECUSADO)
    exe = execucao(owner_engine)
    assert (exe["situacao"], exe["motivo"], exe["diagnostico"]) == ("revisao_manual", "tela", None)
    assert "diagnóstico recusado" in caplog.text and CNPJ not in caplog.text


def test_aborto_grava_sem_o_diagnostico_recusado(
    confirmada: str, banco: Engine, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    dono = uuid.uuid4()
    item = finalizar.reivindicar(banco, dono)
    assert item is not None
    assert finalizar.abortar(banco, item, dono, "abortada", "tela", diagnostico=DIAG_RECUSADO)
    exe = exec_final(owner_engine)
    assert (exe["situacao"], exe["motivo"], exe["diagnostico"]) == ("abortada", "tela", None)
    assert "diagnóstico recusado" in caplog.text and CNPJ not in caplog.text


def test_outro_parametro_invalido_nao_e_repetido(disparado: str, banco: Engine) -> None:
    """Sem diagnóstico não há o que tirar: o erro aparece, e nada fica como concluído."""
    dono = uuid.uuid4()
    item = robo.reivindicar(banco, dono)
    assert item is not None
    with pytest.raises(DBAPIError) as erro:
        robo.concluir(banco, item, dono, "erro", "tela")
    assert codigo_sql(erro.value) == "situacao_invalida"
    assert robo.reivindicar(banco, uuid.uuid4()) is None  # continua com o mesmo dono


# --- erro visível, nunca fila vazia ---


def test_papel_errado_e_erro_e_nao_fila_vazia(
    confirmada: str, app_engine: Engine, owner_engine: Engine
) -> None:
    """O crm_app não tem as funções: vale para o papel errado e para o EXECUTE esquecido."""
    antes = exec_final(owner_engine)
    for chamada in (
        lambda: robo.processar_um(app_engine, falso),
        lambda: finalizar.processar_um(app_engine, Site(owner_engine)),
        lambda: canario.consumir_pedido(app_engine, lambda: []),
        lambda: canario.tenants_habilitados(app_engine),
    ):
        with pytest.raises(DBAPIError) as erro:
            chamada()
        assert codigo_sql(erro.value) == "42501"
    assert exec_final(owner_engine) == antes


@contextmanager
def sem_execute(owner_engine: Engine, funcao: str) -> Iterator[None]:
    """O EXECUTE esquecido: o crm_robo perde a função dentro do bloco."""
    _owner(owner_engine, f"REVOKE EXECUTE ON FUNCTION {funcao} FROM crm_robo")
    try:
        yield
    finally:
        _owner(owner_engine, f"GRANT EXECUTE ON FUNCTION {funcao} TO crm_robo")


SNAPSHOT = "robo_svc_snapshot(uuid, uuid)"
INTENCAO = "robo_svc_intencao(uuid, uuid, bytea)"


@pytest.fixture
def sem_snapshot(owner_engine: Engine) -> Iterator[None]:
    with sem_execute(owner_engine, SNAPSHOT):
        yield


def test_permissao_negada_no_meio_nao_vira_revisao_manual(
    disparado: str, sem_snapshot: None, robo_engine: Engine, owner_engine: Engine
) -> None:
    with pytest.raises(DBAPIError) as erro:
        robo.processar_um(robo_engine, falso)
    assert codigo_sql(erro.value) == "42501"
    exe = execucao(owner_engine)
    assert (exe["situacao"], exe["motivo"]) == ("rodando", None)


class Fim(Exception):
    pass


def _rodar_laco(
    monkeypatch: pytest.MonkeyPatch,
    engine: Engine,
    voltas: int,
    *,
    preencher: Callable[[dict[str, Any]], Any] = falso,
    site: Any = None,
    ao_dormir: Callable[[int], None] = lambda _volta: None,
) -> None:
    """O main do worker, com a página trocada, até a quantidade pedida de esperas."""
    feitas = 0

    def dormir(_s: float) -> None:
        nonlocal feitas
        feitas += 1
        ao_dormir(feitas)
        if feitas == voltas:
            raise Fim

    monkeypatch.setattr(robo, "abrir_engine", lambda _url: engine)
    monkeypatch.setattr("app.robos.excelsior.time.sleep", dormir)
    monkeypatch.setattr(robo, "preencher_no_navegador", lambda *_a: preencher)
    monkeypatch.setattr(finalizar, "finalizar_no_navegador", lambda *_a: site)
    monkeypatch.setenv("EXCELSIOR_URL", "http://127.0.0.1:9/")
    with pytest.raises(Fim):
        robo.main([])


def painel(owner_engine: Engine) -> str:
    sql = "SELECT resultado FROM robo_batimentos WHERE robo = 'excelsior' AND etapa = 'ciclo'"
    return str(_owner(owner_engine, sql).scalar_one())


def test_painel_so_volta_a_ok_depois_de_uma_execucao_sem_erro(
    disparado: str,
    robo_engine: Engine,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A permissão falta depois de reivindicar: a fila fica vazia, mas o defeito continua."""
    lidos = []

    def anotar(volta: int) -> None:
        lidos.append(painel(owner_engine))
        if volta == 4:  # permissão corrigida; a execução presa ainda não venceu
            _owner(owner_engine, f"GRANT EXECUTE ON FUNCTION {SNAPSHOT} TO crm_robo")
        if volta == 5:
            vencer_lease(owner_engine)

    with sem_execute(owner_engine, SNAPSHOT):
        _rodar_laco(monkeypatch, robo_engine, voltas=7, ao_dormir=anotar)
    # a 1ª batida vem antes da falha; o sucesso é batido antes da espera seguinte
    assert lidos == ["ok", "erro", "erro", "erro", "erro", "ok", "ok"]
    assert execucao(owner_engine)["situacao"] == "previa_pronta"


def test_preparo_sem_erro_nao_esconde_a_falta_no_envio(
    confirmada: str, robo_engine: Engine, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    preparos = iter([None, "previa_pronta"])
    monkeypatch.setattr(robo, "processar_um", lambda *_a: next(preparos, None))
    lidos: list[str] = []
    with sem_execute(owner_engine, INTENCAO):
        _rodar_laco(
            monkeypatch,
            robo_engine,
            voltas=3,
            site=Site(owner_engine),
            ao_dormir=lambda _v: lidos.append(painel(owner_engine)),
        )
    assert lidos == ["ok", "erro", "erro"]


@pytest.mark.parametrize(
    ("etapa", "inconclusivas", "conclusiva"),
    [
        ("preparo", ["lease_perdida"], "revisao_manual"),
        ("envio", ["abortada", "pendente", "lease_perdida", "envio_indeterminado"], "enviado"),
    ],
)
def test_painel_segue_em_erro_ate_a_etapa_provar_a_permissao(
    etapa: str,
    inconclusivas: list[str],
    conclusiva: str,
    robo_engine: Engine,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """O envio que aborta antes da intenção não mostra que a função voltou a ser permitida."""
    situacoes = iter([*inconclusivas, None, conclusiva])
    negada = False

    def processar(*_a: Any) -> str | None:
        nonlocal negada
        if not negada:
            negada = True
            with robo_engine.begin() as conn:
                conn.execute(text("SELECT * FROM robo_execucoes"))  # 42501 de verdade
        return next(situacoes, None)

    monkeypatch.setattr(robo if etapa == "preparo" else finalizar, "processar_um", processar)
    lidos: list[str] = []
    _rodar_laco(
        monkeypatch,
        robo_engine,
        voltas=4,
        ao_dormir=lambda _v: lidos.append(painel(owner_engine)),
    )
    # dorme na falha, na fila vazia depois das inconclusivas e depois da conclusiva
    assert lidos == ["ok", "erro", "ok", "ok"]


def test_fila_vazia_sem_erro_e_reinicio_ficam_em_ok(
    disparado: str, robo_engine: Engine, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _owner(owner_engine, "DELETE FROM robo_execucoes")
    _rodar_laco(monkeypatch, robo_engine, voltas=2)
    assert painel(owner_engine) == "ok"
    batimento.bater(robo_engine, "excelsior", "erro")  # o robô caiu com o painel em erro
    _rodar_laco(monkeypatch, robo_engine, voltas=1)
    assert painel(owner_engine) == "ok"


@pytest.mark.parametrize("estado", ["42501", "42883"])
def test_intencao_sem_permissao_aborta_sem_clicar_e_sobe(
    estado: str,
    confirmada: str,
    robo_engine: Engine,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    site = Site(owner_engine)
    lidos: list[str] = []

    def anotar(volta: int) -> None:
        lidos.append(painel(owner_engine))
        if volta == 2:
            assert exec_final(owner_engine)["intencao_clique_em"] is None
            vencer_lease(owner_engine)

    def rodar() -> None:
        _rodar_laco(monkeypatch, robo_engine, voltas=4, site=site, ao_dormir=anotar)

    if estado == "42501":
        with sem_execute(owner_engine, INTENCAO):
            rodar()
    else:
        nome = INTENCAO.split("(")[0]
        _owner(owner_engine, f"ALTER FUNCTION {INTENCAO} RENAME TO {nome}_x")
        try:
            rodar()
        finally:
            troca = INTENCAO.replace(nome, f"{nome}_x")
            _owner(owner_engine, f"ALTER FUNCTION {troca} RENAME TO {nome}")
    assert estado in caplog.text
    assert lidos == ["ok", "erro", "erro", "erro"]
    exe = exec_final(owner_engine)
    assert (exe["situacao"], exe["motivo"]) == ("abortada", "lease_vencida")
    assert exe["intencao_clique_em"] is None
    # com a permissão de volta nada é reenviado sozinho: o gestor confirma de novo
    assert finalizar.processar_um(robo_engine, site) is None and site.cliques == 0
    assert status_par(owner_engine, confirmada) == ("pronto_para_envio", None)


def test_painel_mostra_o_robo_sem_permissao_e_a_volta_ao_normal(
    disparado: str,
    app_engine: Engine,
    banco: Engine,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    real = robo.processar_um
    monkeypatch.setattr(robo, "processar_um", lambda _e, p: real(app_engine, p))
    _rodar_laco(monkeypatch, banco, voltas=2)
    assert painel(owner_engine) == "erro" and "42501" in caplog.text
    monkeypatch.setattr(robo, "processar_um", lambda *_a: None)
    _rodar_laco(monkeypatch, banco, voltas=1)
    assert painel(owner_engine) == "ok"


# --- trava perdida ---


def test_trava_perdida_no_preparo_descarta_o_resultado(
    disparado: str, banco: Engine, owner_engine: Engine
) -> None:
    def demora(snap: dict[str, Any]) -> list[dict[str, Any]]:
        vencer_lease(owner_engine)
        return falso(snap)

    assert robo.processar_um(banco, demora) == "lease_perdida"
    exe = execucao(owner_engine)
    assert (exe["situacao"], exe["previa"]) == ("rodando", None)
    assert gravado(owner_engine, "robo_rodadas")["motivo"] == "lease_perdida"


def test_trava_perdida_nao_le_o_pedido(disparado: str, banco: Engine, owner_engine: Engine) -> None:
    item = robo.reivindicar(banco, uuid.uuid4())
    assert item is not None
    vencer_lease(owner_engine)
    with pytest.raises(DBAPIError) as erro:
        robo.snapshot(banco, item)
    assert codigo_sql(erro.value) == "lease_perdida"


def test_trava_perdida_antes_do_clique_nao_clica(
    confirmada: str, banco: Engine, owner_engine: Engine
) -> None:
    site = Site(owner_engine)
    site.antes_da_barreira = lambda: vencer_lease(owner_engine)
    assert finalizar.processar_um(banco, site) == "lease_perdida"
    assert finalizar.processar_um(banco, site) is None and site.cliques == 0
    exe = exec_final(owner_engine)
    assert (exe["situacao"], exe["motivo"]) == ("abortada", "lease_vencida")
    assert status_par(owner_engine, confirmada)[0] == "pronto_para_envio"


def test_trava_perdida_depois_do_clique_fica_para_conferir_e_nao_repete(
    confirmada: str, banco: Engine, owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    def demora() -> str:
        vencer_lease(owner_engine)
        raise finalizar.Indeterminado("sem_protocolo")

    site = Site(owner_engine, demora)
    assert finalizar.processar_um(banco, site) == "lease_perdida"
    assert "lease perdida depois da intenção" in caplog.text
    assert finalizar.processar_um(banco, site) is None and site.cliques == 1
    exe = exec_final(owner_engine)
    assert (exe["situacao"], exe["motivo"]) == ("envio_indeterminado", "lease_vencida")
    assert status_par(owner_engine, confirmada)[0] == "envio_indeterminado"


def test_protocolo_em_maos_e_gravado_mesmo_com_a_trava_vencida(
    confirmada: str, banco: Engine, owner_engine: Engine
) -> None:
    def demora() -> str:
        vencer_lease(owner_engine)
        return PROTOCOLO

    assert finalizar.processar_um(banco, Site(owner_engine, demora)) == "enviado"
    assert status_par(owner_engine, confirmada) == ("enviado", PROTOCOLO)


def test_intencao_gravada_nao_aborta_nem_volta_a_fila(
    confirmada: str, banco: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    item = finalizar.reivindicar(banco, dono)
    assert item is not None
    finalizar.registrar_intencao(banco, item, dono, item.aprovada_hash)
    antes = linha(owner_engine, item.id)
    assert not finalizar.abortar(banco, item, dono, "abortada", "tela")
    assert linha(owner_engine, item.id) == antes
    with pytest.raises(robo.Parada) as parada:
        finalizar.registrar_intencao(banco, item, dono, item.aprovada_hash)
    assert parada.value.motivo and linha(owner_engine, item.id) == antes


def test_devolver_com_intencao_e_so_da_youse_e_so_do_dono(
    confirmada: str, banco: Engine, owner_engine: Engine
) -> None:
    """O crm_robo recebe erro, não "fila vazia": a parte 11 resolve o caso da Youse."""
    dono = uuid.uuid4()
    item = finalizar.reivindicar(banco, dono)
    assert item is not None
    finalizar.registrar_intencao(banco, item, dono, item.aprovada_hash)
    antes = linha(owner_engine, item.id)
    if banco is owner_engine:
        assert not finalizar.devolver_a_fila(banco, item, dono)
    else:
        with pytest.raises(DBAPIError) as erro:
            finalizar.devolver_a_fila(banco, item, dono)
        assert codigo_sql(erro.value) == "42501"
    assert linha(owner_engine, item.id) == antes


def test_dois_workers_uma_execucao(disparado: str, banco: Engine) -> None:
    pegos: list[Any] = []
    fios = [
        threading.Thread(target=lambda: pegos.append(robo.reivindicar(banco, uuid.uuid4())))
        for _ in range(4)
    ]
    for fio in fios:
        fio.start()
    for fio in fios:
        fio.join()
    assert len(pegos) == 4 and len([p for p in pegos if p is not None]) == 1


# --- canário e batimento ---


@pytest.mark.parametrize("faltando", [[], ["#btnFinalizar"]], ids=["bom", "falha"])
def test_canario_pedido_e_batida(
    faltando: list[str],
    disparado: str,
    banco: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    tenant_id = equipe["gestor"].tenant
    proxima = datetime(2030, 1, 2, 11, tzinfo=UTC)
    assert not robo.canario_falhou(banco, tenant_id)  # nunca rodou não bloqueia
    assert not canario.consumir_pedido(banco, lambda: faltando)  # fila vazia
    batimento.bater(banco, "canario", "ok", proxima)
    assert interno(equipe["gestor"]).post("/robos/canario/disparar").status_code == 202
    assert canario.consumir_pedido(banco, lambda: faltando)
    assert robo.canario_falhou(banco, tenant_id) is bool(faltando)
    assert robo.canario_falhou(banco, tenant_id, so_fixtures=True) is bool(faltando)
    pedido = _owner(owner_engine, "SELECT situacao, resultado FROM robo_pedidos").one()
    assert tuple(pedido) == (("erro", "erro") if faltando else ("concluido", "ok"))
    batida = _owner(owner_engine, "SELECT resultado, proxima_em FROM robo_batimentos").one()
    assert tuple(batida) == ("erro" if faltando else "ok", proxima)
    assert execucao(owner_engine)["situacao"] == ("cancelada" if faltando else "pendente")
    assert tenant_id in canario.tenants_habilitados(banco)


def test_presenca_nao_muda_o_resultado(banco: Engine, owner_engine: Engine) -> None:
    batimento.bater(banco, "excelsior", "erro")

    @batimento.durante("excelsior")
    def executar(_engine: Engine) -> None:
        batimento.passo()

    antes = _owner(owner_engine, "SELECT ultimo_em, resultado FROM robo_batimentos").one()
    executar(banco)
    depois = _owner(owner_engine, "SELECT ultimo_em, resultado FROM robo_batimentos").one()
    assert depois.ultimo_em > antes.ultimo_em and depois.resultado == "erro"


def test_batida_dos_outros_servicos_segue_so_do_dono(banco: Engine, owner_engine: Engine) -> None:
    if banco is owner_engine:
        batimento.bater(banco, "backup", "ok")
        return
    with pytest.raises(DBAPIError) as erro:
        batimento.bater(banco, "backup", "ok")
    assert codigo_sql(erro.value) == "42501"


# --- diagnóstico por IA ---


def _reservas(owner_engine: Engine) -> list[Any]:
    sql = "SELECT * FROM robo_ia_reservas ORDER BY 1"
    return [
        {k: v for k, v in r.items() if k not in ("id", "criado_em", "criada_em", "acertada_em")}
        for r in _owner(owner_engine, sql).mappings()
    ]


@pytest.mark.parametrize("api", ["ok", "erro", "recusado"])
def test_diagnostico_por_ia(
    api: str,
    par: str,
    banco: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-ficticia")
    id = _execucao(owner_engine, equipe["gestor"].tenant, par)
    cliente = _resposta(_texto(IA_OK)) if api != "erro" else _resposta({}, 503)
    if api == "recusado":
        lido, real = diagnostico.chamar(FALHA, cliente)
        assert lido is not None
        fora = lido.model_copy(update={"explicacao_pt": f"CNPJ {CNPJ}"})
        monkeypatch.setattr(diagnostico, "chamar", lambda *_a: (fora, real))
    assert diagnostico.diagnosticar_execucao(banco, id, FALHA, cliente) is (api == "ok")
    exe = linha(owner_engine, id)
    assert exe["passo"] == "empresa" and exe["diagnostico"]["em"]
    assert exe["diagnostico"]["estado"] == ("ok" if api == "ok" else "erro")
    assert ("recusado pelo banco" in caplog.text) is (api == "recusado")
    assert CNPJ not in caplog.text
    # uma chamada por execução: a segunda não reserva nem gasta de novo
    antes = _reservas(owner_engine)
    assert diagnostico.diagnosticar_execucao(banco, id, FALHA, cliente) is False
    assert linha(owner_engine, id) == exe and _reservas(owner_engine) == antes


def _gasto(owner_engine: Engine) -> Any:
    return _owner(owner_engine, "SELECT reservado FROM orcamento_ia WHERE uso = 'diagnostico'")


def test_gasto_da_ia_igual_nos_dois_papeis(
    par: str,
    owner_engine: Engine,
    robo_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-ficticia")
    corpo = _texto(IA_OK) | {"usage": {"input_tokens": 1000, "output_tokens": 200}}
    vistos = []
    for engine in (owner_engine, robo_engine):
        _owner(owner_engine, "DELETE FROM robo_ia_reservas")
        _owner(owner_engine, "DELETE FROM orcamento_ia")
        id = _execucao(owner_engine, equipe["gestor"].tenant, par)
        assert diagnostico.diagnosticar_execucao(engine, id, FALHA, _resposta(corpo))
        vistos.append(_gasto(owner_engine).scalar_one())
    assert vistos[0] == vistos[1] > 0


def test_sem_saldo_grava_so_o_passo(
    par: str,
    banco: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-ficticia")
    tenant_id = equipe["gestor"].tenant
    _owner(
        owner_engine,
        "INSERT INTO orcamento_ia (tenant_id, uso, mes, teto) VALUES (:t, 'diagnostico',"
        " date_trunc('month', now())::date, 0)"
        " ON CONFLICT (tenant_id, uso, mes) DO UPDATE SET teto = 0",
        t=tenant_id,
    )
    id = _execucao(owner_engine, tenant_id, par)
    cliente = _resposta(_texto(IA_OK))
    assert diagnostico.diagnosticar_execucao(banco, id, FALHA, cliente) is False
    exe = linha(owner_engine, id)
    assert (exe["passo"], exe["diagnostico"]) == ("empresa", None)
    assert cliente.pedidos == []  # type: ignore[attr-defined]


def test_codigo_nao_leva_a_mensagem_ao_log(
    owner_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.raises(DBAPIError) as erro, owner_engine.begin() as conn:
        conn.execute(text("DO $$ BEGIN RAISE EXCEPTION 'pedido de Fulano Fictício'; END $$"))
    assert codigo_sql(erro.value) == "P0001"
    assert codigo_sql(RuntimeError("detalhe")) == "RuntimeError"
