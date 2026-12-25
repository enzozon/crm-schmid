"""#542: a equipe cancela a execução do robô que ficou pendente. Só dados fictícios."""

import threading
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, text

from app.robos import avisos, finalizar
from app.robos import excelsior as robo
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa, entrar, erro_sql
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import _auditoria, _owner, execucao, falso
from tests.test_robo_excelsior import disparado as disparado
from tests.test_robo_excelsior import par as par
from tests.test_robo_excelsior import pronta as pronta
from tests.test_robo_finalizar import (
    Site,
    _pausa,
    confirmar,
    exec_final,
    previa_de,
    status_par,
)
from tests.test_robo_finalizar import confirmada as confirmada
from tests.test_robo_youse_db import RELACAO, criar_par, servico_no_ar

MOTIVO = "cancelada_pela_equipe"
CANCELAR = "SELECT * FROM cadastro_cancelar_robo(:p)"


def cancelar(pessoa: Pessoa, par_id: str) -> Any:
    return interno(pessoa).post(f"/cadastros/pares/{par_id}/robo/cancelar")


def resposta(r: Any) -> tuple[int, Any]:
    return r.status_code, r.json()


def falha_se_abrir(*_: Any) -> Any:
    raise AssertionError("o robô abriu o portal")


@pytest.mark.parametrize("papel", ["gestor", "administrativo"])
def test_cancela_preparo_solta_o_par_e_registra_quem(
    papel: str, disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    pessoa = equipe[papel]
    cliente = interno(pessoa)
    pedido_id = _owner(owner_engine, "SELECT id FROM pedidos_cadastro").scalar_one()
    editar = f"/cadastros/pedidos/{pedido_id}"
    _pausa(equipe["gestor"], "teste")  # o caso da issue: pausado depois de enfileirar
    r = cliente.patch(editar, json={"bairro": "Bairro Fictício"})
    assert resposta(r) == (409, {"detail": "robo_em_execucao"})

    antes = execucao(owner_engine)
    r = cancelar(pessoa, disparado)
    assert resposta(r) == (200, {"id": str(antes["id"]), "situacao": "cancelada"})
    linha = execucao(owner_engine)
    assert (linha["situacao"], linha["motivo"], linha["tentativas"]) == ("cancelada", MOTIVO, 0)
    assert linha["concluido_em"] is not None
    assert status_par(owner_engine, disparado) == ("pronto_para_envio", None)
    historico = _owner(
        owner_engine,
        "SELECT de::text, para::text, usuario_id, origem, observacao FROM pedido_historico"
        " ORDER BY id DESC LIMIT 1",
    ).one()
    assert tuple(historico) == (
        "pronto_para_envio",
        "pronto_para_envio",
        pessoa.id,
        "interno",
        "preparo do robô cancelado antes de começar",
    )
    auditoria = _owner(
        owner_engine,
        "SELECT usuario_id, par_id::text, pedido_id, seguradora FROM auditoria_cadastro"
        " WHERE acao = 'cancelar_robo'",
    ).one()
    assert tuple(auditoria) == (pessoa.id, disparado, pedido_id, "excelsior")

    assert cliente.patch(editar, json={"bairro": "Bairro Fictício"}).status_code == 200
    _pausa(equipe["gestor"], None)
    assert robo.processar_um(owner_engine, falha_se_abrir) is None
    assert previa_de(equipe["gestor"], disparado)["situacao"] == "cancelada"

    # preparar de novo: execução nova, a cancelada continua no histórico
    assert cliente.post(f"/cadastros/pares/{disparado}/robo").status_code == 201
    assert robo.processar_um(owner_engine, falso) == "previa_pronta"
    situacoes = _owner(owner_engine, "SELECT situacao FROM robo_execucoes ORDER BY criado_em")
    assert list(situacoes.scalars()) == ["cancelada", "previa_pronta"]


def test_cancela_envio_e_so_volta_com_nova_confirmacao(
    confirmada: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = equipe["gestor"]
    site = Site(owner_engine)
    assert resposta(cancelar(equipe["administrativo"], confirmada))[0] == 200
    linha = exec_final(owner_engine)
    assert (linha["situacao"], linha["motivo"]) == ("cancelada", MOTIVO)
    assert linha["intencao_clique_em"] is None and linha["protocolo_seguradora"] is None
    assert status_par(owner_engine, confirmada) == ("pronto_para_envio", None)
    (item,) = interno(gestor).get("/robos/excelsior/fila").json()
    assert (item["situacao"], item["motivo"]) == ("previa_pronta", None)
    envios = interno(gestor).get("/cadastros/robo/envios").json()
    assert not any(envios["contadores"].values())
    assert envios["itens"][0]["situacao"] == "cancelada"

    assert finalizar.processar_um(owner_engine, site) is None and site.cliques == 0
    assert _owner(owner_engine, "SELECT count(*) FROM robo_execucoes").scalar_one() == 2
    r = confirmar(gestor, confirmada, previa_de(gestor, confirmada))
    assert r.status_code == 202, r.text
    assert finalizar.processar_um(owner_engine, site) == "enviado" and site.cliques == 1


def test_rodando_e_sem_pendente_recusam_sem_alterar(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = equipe["gestor"]
    assert robo.reivindicar(owner_engine, uuid.uuid4()) is not None
    # nem com a lease vencida: quem recupera é o worker
    _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() - interval '1 minute'")
    antes = execucao(owner_engine)
    assert resposta(cancelar(gestor, disparado)) == (409, {"detail": "robo_em_execucao"})
    assert execucao(owner_engine) == antes

    assert robo.processar_um(owner_engine, falso) == "previa_pronta"
    antes = execucao(owner_engine)
    assert resposta(cancelar(gestor, disparado)) == (409, {"detail": "sem_execucao_pendente"})
    assert execucao(owner_engine) == antes
    assert _auditoria(owner_engine, "cancelar_robo") == 0


def test_isolamento_e_papeis_na_api_e_no_banco(
    disparado: str, app_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    antes = execucao(owner_engine)
    # o comercial dono da carteira também não cancela
    _owner(
        owner_engine, "UPDATE pedidos_cadastro SET responsavel_id = :u", u=equipe["comercial"].id
    )
    for papel, estado, status in (
        ("gestor_t2", "P0002", 404),
        ("comercial", "42501", 403),
        ("comercial_b", "42501", 403),
    ):
        with app_engine.begin() as db:
            entrar(db, equipe[papel])
            assert erro_sql(db, CANCELAR, {"p": disparado}) == estado
        assert cancelar(equipe[papel], disparado).status_code == status
    with app_engine.begin() as db:  # sem sessão
        assert erro_sql(db, CANCELAR, {"p": disparado}) == "42501"
    assert cancelar(equipe["gestor"], str(uuid.uuid4())).status_code == 404
    assert execucao(owner_engine) == antes
    assert _owner(
        owner_engine,
        "SELECT has_function_privilege('crm_app', 'cadastro_cancelar_robo(uuid)', 'EXECUTE')"
        " AND NOT has_function_privilege('crm_auth', 'cadastro_cancelar_robo(uuid)', 'EXECUTE')"
        " AND NOT has_table_privilege('crm_app', 'robo_execucoes', 'UPDATE')",
    ).scalar_one()


# --- corridas: as duas formas de reivindicar robo_execucoes (preparo e envio) ---

FORMAS = [
    pytest.param("disparado", robo.reivindicar, robo._REIVINDICAR, id="preparar"),
    pytest.param("confirmada", finalizar.reivindicar, finalizar._REIVINDICAR, id="finalizar"),
]


@pytest.mark.parametrize(("preparo", "reivindicar", "_sql"), FORMAS)
def test_corrida_cancelamento_ganha(
    preparo: str,
    reivindicar: Callable[..., Any],
    _sql: str,
    request: pytest.FixtureRequest,
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    par_id = request.getfixturevalue(preparo)
    with app_engine.begin() as db:
        entrar(db, equipe["gestor"])
        db.execute(text(CANCELAR), {"p": par_id})
        assert reivindicar(owner_engine, uuid.uuid4()) is None  # cancelamento ainda aberto
    assert reivindicar(owner_engine, uuid.uuid4()) is None
    assert execucao(owner_engine)["situacao"] == "cancelada"


def _esperar_trava(conn: Connection, worker: int) -> None:
    for _ in range(100):
        if conn.scalar(
            text(
                "SELECT count(*) FROM pg_locks"
                " WHERE NOT granted AND :pid = ANY(pg_blocking_pids(pid))"
            ),
            {"pid": worker},
        ):
            return
        threading.Event().wait(0.05)
    raise AssertionError("o cancelamento não esperou a trava do worker")


@pytest.mark.parametrize(("preparo", "_reivindicar", "sql"), FORMAS)
def test_corrida_robo_ganha(
    preparo: str,
    _reivindicar: Callable[..., Any],
    sql: str,
    request: pytest.FixtureRequest,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    par_id = request.getfixturevalue(preparo)
    dono = uuid.uuid4()
    respostas: list[Any] = []
    fio = threading.Thread(target=lambda: respostas.append(cancelar(equipe["gestor"], par_id)))
    with owner_engine.connect() as vigia, owner_engine.begin() as worker:
        assert worker.execute(
            text(sql), {"dono": dono, "lease": 60, "seguradora": "excelsior"}
        ).one()
        pid = worker.scalar(text("SELECT pg_backend_pid()"))
        fio.start()
        _esperar_trava(vigia, pid)
    fio.join(10)
    assert resposta(respostas[0]) == (409, {"detail": "robo_em_execucao"})
    linha = execucao(owner_engine)
    assert (linha["situacao"], linha["trava_dono"], linha["motivo"]) == ("rodando", dono, None)
    assert _auditoria(owner_engine, "cancelar_robo") == 0


# --- quem lê a situação ---


def test_cancelamento_nao_conta_como_falha_nem_esconde_erro(
    disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = interno(equipe["gestor"])

    def cartao() -> dict[str, Any]:
        cartoes = {c["robo"]: c for c in gestor.get("/robos").json()}
        return dict(cartoes["excelsior"])

    _owner(
        owner_engine,
        "INSERT INTO robo_batimentos (robo, etapa, ultimo_em, resultado)"
        " VALUES ('excelsior', 'ciclo', now(), 'ok')"
        " ON CONFLICT (robo, etapa) DO UPDATE SET ultimo_em = now(), resultado = 'ok'",
    )
    _owner(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, situacao, motivo, criado_em, concluido_em)"
        " SELECT tenant_id, id, 'erro', 'timeout', now() - interval '1 hour',"
        " now() - interval '1 hour' FROM pedido_seguradoras WHERE id = :p",
        p=disparado,
    )
    antes = cartao()
    assert antes["estado"] == "com_erro" and antes["sete_dias"]["falhas"] == 1
    assert cancelar(equipe["gestor"], disparado).status_code == 200
    assert cartao() == antes | {"etapas": cartao()["etapas"]}
    with owner_engine.connect() as conn:
        chaves = [r.codigo for r in conn.execute(avisos.RECENTES)]
    assert MOTIVO not in chaves
    (item,) = gestor.get("/robos/excelsior/fila").json()
    assert (item["etapa"], item["situacao"]) == ("pronto", "esperando")
    assert (item["preparo_situacao"], item["preparo_motivo"]) == ("cancelada", MOTIVO)
    (resumo,) = gestor.get(f"/cadastros/pedidos/{item['pedido_id']}/robos").json()["pares"]
    ultima = _owner(
        owner_engine, "SELECT id FROM robo_execucoes WHERE situacao = 'cancelada'"
    ).scalar_one()
    assert resumo["previa"]["situacao"] == "cancelada"
    assert resumo["previa"]["execucao_id"] == str(ultima)
    assert gestor.get("/robos/catalogo").json()[MOTIVO]["tipo"] == "bloqueio"


FALHA = "SELECT situacao, motivo, concluido_em FROM robo_execucoes WHERE etapa = 'finalizar'"


@pytest.fixture
def sem_documento(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> str:
    """O cadastro existe na Youse e o envio parou há 30 minutos sem subir o documento."""
    par_id = criar_par(portal, owner_engine, tenant, **RELACAO)["youse"]
    servico_no_ar(owner_engine)
    _owner(
        owner_engine,
        "WITH p AS (INSERT INTO robo_execucoes (tenant_id, par_id, situacao, previa, dados_sha256,"
        " previa_sha256, config_versao, expira_em, concluido_em, criado_em)"
        " SELECT tenant_id, id, 'previa_pronta', '[]', sha256('d'), sha256('p'), 1, now(),"
        " now() - interval '1 hour', now() - interval '1 hour'"
        " FROM pedido_seguradoras WHERE id = :p RETURNING *)"
        " INSERT INTO robo_execucoes (tenant_id, par_id, etapa, situacao, motivo, concluido_em,"
        " previa_execucao_id, aprovada_por, aprovada_em, aprovada_hash, intencao_clique_em,"
        " provedor_rascunho_id) SELECT tenant_id, par_id, 'finalizar', 'faltam_documentos',"
        " 'upload_falhou', now() - interval '30 minutes', id, :u, now(), previa_sha256, now(),"
        " 'ficticio' FROM p",
        p=par_id,
        u=equipe["gestor"].id,
    )
    return par_id


def _disparar_youse(pessoa: Pessoa, par_id: str) -> None:
    lote = interno(pessoa).post("/robos/youse/disparar", json={"par_ids": [par_id]})
    assert lote.json()["disparados"] == 1, lote.text


def _cartao_youse(pessoa: Pessoa) -> dict[str, Any]:
    (cartao,) = (c for c in interno(pessoa).get("/robos").json() if c["robo"] == "youse")
    return dict(cartao)


def _avisos_recentes(owner_engine: Engine) -> list[str]:
    with owner_engine.connect() as conn:
        return [r.codigo for r in conn.execute(avisos.RECENTES)]


def test_youse_cancelar_devolve_a_falha_original(
    sem_documento: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    """O cadastro já existe na Youse: cancelar não libera outro nem apaga a falha (#542)."""
    gestor = equipe["gestor"]
    cartao, falha = _cartao_youse(gestor), _owner(owner_engine, FALHA).one()
    assert (cartao["estado"], cartao["ultimo_erro"]["codigo"]) == ("com_erro", "upload_falhou")
    assert cartao["sete_dias"]["falhas"] == 1
    assert _avisos_recentes(owner_engine) == ["upload_falhou"]
    execucao_id = exec_final(owner_engine)["id"]

    for _ in range(2):  # disparar, cancelar e disparar de novo: sempre a mesma execução
        _disparar_youse(gestor, sem_documento)
        assert tuple(_owner(owner_engine, FALHA).one()) == ("pendente", None, None)
        r = cancelar(equipe["administrativo"], sem_documento)
        assert resposta(r) == (200, {"id": str(execucao_id), "situacao": "faltam_documentos"})
        assert _owner(owner_engine, FALHA).one() == falha
        assert _cartao_youse(gestor) == cartao
        assert _avisos_recentes(owner_engine) == ["upload_falhou"]
    assert exec_final(owner_engine)["provedor_rascunho_id"] == "ficticio"
    assert status_par(owner_engine, sem_documento) == ("pronto_para_envio", None)
    assert _owner(owner_engine, "SELECT count(*) FROM robo_execucoes").scalar_one() == 2
    # quem cancelou continua registrado
    for sql in (
        "SELECT usuario_id FROM auditoria_cadastro WHERE acao = 'cancelar_robo'",
        "SELECT usuario_id FROM pedido_historico WHERE observacao LIKE 'anexação do robô canc%'",
    ):
        assert list(_owner(owner_engine, sql).scalars()) == [equipe["administrativo"].id] * 2


def test_youse_cancelar_devolve_a_falha_mais_recente(
    sem_documento: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = equipe["gestor"]
    _disparar_youse(gestor, sem_documento)
    item = finalizar.reivindicar(owner_engine, uuid.uuid4(), seguradora="youse")
    assert item is not None
    finalizar.indeterminado(owner_engine, item, "timeout")
    falha = _owner(owner_engine, FALHA).one()
    assert falha[:2] == ("faltam_documentos", "timeout")
    _disparar_youse(gestor, sem_documento)
    assert cancelar(gestor, sem_documento).status_code == 200
    assert _owner(owner_engine, FALHA).one() == falha


@pytest.mark.parametrize("com_falha", [True, False])
def test_youse_pausa_seguida_de_cancelamento(
    com_falha: bool, sem_documento: str, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = equipe["gestor"]
    cartao, falha = _cartao_youse(gestor), _owner(owner_engine, FALHA).one()
    if com_falha:
        _disparar_youse(gestor, sem_documento)
    else:  # primeira tentativa, pausada logo depois de criar o cadastro: não houve falha
        _owner(
            owner_engine,
            "UPDATE robo_execucoes SET situacao = 'pendente', motivo = NULL, concluido_em = NULL"
            " WHERE etapa = 'finalizar'",
        )
    dono = uuid.uuid4()
    item = finalizar.reivindicar(owner_engine, dono, seguradora="youse")
    assert item is not None
    assert finalizar.devolver_a_fila(owner_engine, item, dono)
    assert tuple(_owner(owner_engine, FALHA).one()) == ("pendente", None, None)

    r = cancelar(gestor, sem_documento)
    assert resposta(r) == (200, {"id": str(item.id), "situacao": "faltam_documentos"})
    depois = _owner(owner_engine, FALHA).one()
    if com_falha:
        assert depois == falha and _cartao_youse(gestor) == cartao
    else:
        assert depois.motivo == MOTIVO and depois.concluido_em > falha.concluido_em
        assert _avisos_recentes(owner_engine) == []


# --- migração ---

ESTADO = """
    SELECT to_regprocedure('cadastro_cancelar_robo(uuid)') IS NOT NULL,
           pg_get_functiondef('robos_erros(integer)'::regprocedure),
           pg_get_functiondef('robos_sete_dias()'::regprocedure),
           pg_get_functiondef('cadastro_disparar_robo(uuid)'::regprocedure),
           (SELECT pg_get_constraintdef(oid) FROM pg_constraint
             WHERE conname = 'auditoria_cadastro_acao_check')
"""


def test_0108_sobe_desce_e_sobe(
    disparado: str,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    head = tuple(_owner(owner_engine, ESTADO).one())
    assert head[0] and all(MOTIVO in f for f in head[1:3]) and "cancelar_robo" in head[4]
    assert cancelar(equipe["gestor"], disparado).status_code == 200
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    try:
        recusa = _alembic("downgrade", "0094")
        assert recusa.returncode != 0 and "0108 recusado" in recusa.stdout + recusa.stderr
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        desce = _alembic("downgrade", "0094")
        assert desce.returncode == 0, desce.stderr
        desceu = tuple(_owner(owner_engine, ESTADO).one())
        assert not desceu[0] and not any(MOTIVO in f for f in desceu[1:3])
        assert "cancelar_robo" not in desceu[4]
        assert execucao(owner_engine)["situacao"] == "cancelada"
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert tuple(_owner(owner_engine, ESTADO).one()) == head
