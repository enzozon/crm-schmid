"""Spec 057, parte 4: funções do envio (robo_svc_*), chamadas de fato como crm_robo.

Só dados fictícios. A referência é o caminho atual (app.robos.finalizar, como crm_owner).
"""

import json
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from app.robos import excelsior as robo
from app.robos import finalizar
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import _owner
from tests.test_robo_excelsior import disparado as disparado
from tests.test_robo_excelsior import par as par
from tests.test_robo_excelsior import pronta as pronta
from tests.test_robo_finalizar import _pausa, previa_gravada, status_par, vencer_lease
from tests.test_robo_finalizar import confirmada as confirmada
from tests.test_robo_svc_preparo_db import DIAG as DIAG_VALIDO
from tests.test_robo_svc_preparo_db import (
    VOLATEIS,
    _antigas,
    chamar,
    linha,
    recusa,
    reivindicar,
)

INTENCAO = "SELECT robo_svc_intencao(:x, :d, :h)"
CONCLUIR = "SELECT robo_svc_concluir_envio(:x, :d, :p)"
INDETERMINADO = "SELECT robo_svc_indeterminado(:x, :d, :m)"
ABORTAR = "SELECT robo_svc_abortar(:x, :d, :s, :m, CAST(:diag AS jsonb))"
DEVOLVER = "SELECT robo_svc_devolver(:x, :d)"
PREVIA = "SELECT robo_svc_previa_aprovada(:x, :d)"
MOTIVO = "SELECT robo_svc_motivo_finalizar(:x, :d)"
PROTOCOLO = "EXC-FICT-000123"
HASH = b"\x00" * 32
TODAS: dict[str, tuple[str, dict[str, Any]]] = {
    "intencao": (INTENCAO, {"h": HASH}),
    "concluir_envio": (CONCLUIR, {"p": PROTOCOLO}),
    "indeterminado": (INDETERMINADO, {"m": "sem_protocolo"}),
    "abortar": (ABORTAR, {"s": "abortada", "m": "tela", "diag": None}),
    "devolver": (DEVOLVER, {}),
    "previa_aprovada": (PREVIA, {}),
    "motivo_finalizar": (MOTIVO, {}),
}


def pegar(robo_engine: Engine, dono: uuid.UUID) -> finalizar.Finalizacao:
    r = reivindicar(robo_engine, dono, "finalizar")
    return finalizar.Finalizacao(
        r.id, r.tenant_id, r.par_id, r.previa_execucao_id, bytes(r.aprovada_hash), dono
    )


def clicar(robo_engine: Engine, dono: uuid.UUID) -> finalizar.Finalizacao:
    exe = pegar(robo_engine, dono)
    chamar(robo_engine, INTENCAO, x=exe.id, d=dono, h=exe.aprovada_hash)
    return exe


# --- trava ---


@pytest.mark.parametrize(("sql", "extra"), TODAS.values(), ids=TODAS)
def test_so_o_dono_da_trava_viva(
    sql: str, extra: dict[str, Any], confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    pendente = _owner(
        owner_engine, "SELECT id FROM robo_execucoes WHERE etapa = 'finalizar'"
    ).scalar_one()
    for x, d in ((pendente, dono), (pendente, None), (uuid.uuid4(), dono), (None, dono)):
        assert recusa(robo_engine, sql, x=x, d=d, **extra) == "lease_perdida"
    exe = pegar(robo_engine, dono)
    antes = linha(owner_engine, exe.id)
    for d in (uuid.uuid4(), None):  # outro dono
        assert recusa(robo_engine, sql, x=exe.id, d=d, **extra) == "lease_perdida"
    assert linha(owner_engine, exe.id) == antes
    vencer_lease(owner_engine)
    antes = linha(owner_engine, exe.id)
    assert recusa(robo_engine, sql, x=exe.id, d=dono, **extra) == "lease_perdida"
    assert linha(owner_engine, exe.id) == antes


@pytest.mark.parametrize(("sql", "extra"), TODAS.values(), ids=TODAS)
def test_etapa_do_preparo_e_recusada(
    sql: str, extra: dict[str, Any], disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono)
    antes = linha(owner_engine, pega.id)
    assert recusa(robo_engine, sql, x=pega.id, d=dono, **extra) == "lease_perdida"
    assert linha(owner_engine, pega.id) == antes


def test_trava_vencida_depois_do_clique_fica_para_conferir(
    confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    """Sem protocolo em mãos, a próxima busca marca a conferência; daí em diante nada conclui."""
    dono = uuid.uuid4()
    exe = clicar(robo_engine, dono)
    vencer_lease(owner_engine)
    trava = {"x": exe.id, "d": dono}
    assert recusa(robo_engine, INDETERMINADO, **trava, m="sem_protocolo") == "lease_perdida"
    assert reivindicar(robo_engine, uuid.uuid4(), "finalizar") is None
    gravada = linha(owner_engine, exe.id)
    assert (gravada["situacao"], gravada["motivo"]) == ("envio_indeterminado", "lease_vencida")
    assert status_par(owner_engine, confirmada)[0] == "envio_indeterminado"
    assert recusa(robo_engine, CONCLUIR, **trava, p=PROTOCOLO) == "lease_perdida"
    assert linha(owner_engine, exe.id) == gravada


def test_trava_vencida_depois_do_clique_ainda_grava_o_protocolo(
    confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    exe = clicar(robo_engine, dono)
    vencer_lease(owner_engine)
    antes = linha(owner_engine, exe.id)
    for d in (uuid.uuid4(), None):  # outro dono
        assert recusa(robo_engine, CONCLUIR, x=exe.id, d=d, p=PROTOCOLO) == "lease_perdida"
    assert linha(owner_engine, exe.id) == antes
    chamar(robo_engine, CONCLUIR, x=exe.id, d=dono, p=PROTOCOLO)
    gravada = linha(owner_engine, exe.id)
    assert (gravada["situacao"], gravada["protocolo_seguradora"]) == ("enviado", PROTOCOLO)
    assert status_par(owner_engine, confirmada) == ("enviado", PROTOCOLO)
    assert reivindicar(robo_engine, uuid.uuid4(), "finalizar") is None


def test_conclusao_atrasada_espera_a_recuperacao_e_e_recusada(
    confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    exe = clicar(robo_engine, dono)
    vencer_lease(owner_engine)
    with ThreadPoolExecutor(1) as pool, robo_engine.connect() as conn:
        busca = "SELECT * FROM robo_svc_reivindicar('excelsior', 'finalizar', :d, 900)"
        assert conn.execute(text(busca), {"d": uuid.uuid4()}).first() is None
        valores = {"x": exe.id, "d": dono, "p": PROTOCOLO}
        outra = pool.submit(_codigo, robo_engine, CONCLUIR, valores)
        _esperar_trava(owner_engine, conn)
        conn.commit()
        assert outra.result(timeout=10) == "lease_perdida"
    assert linha(owner_engine, exe.id)["situacao"] == "envio_indeterminado"


# --- intenção de clique ---


def _vencer_previa(owner_engine: Engine) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE robo_execucoes DISABLE TRIGGER robo_previa_imutavel"))
        conn.execute(
            text(
                "UPDATE robo_execucoes SET expira_em = now() - interval '1 minute'"
                " WHERE etapa = 'preparar'"
            )
        )
        conn.execute(text("ALTER TABLE robo_execucoes ENABLE TRIGGER robo_previa_imutavel"))


def _desfazer_previa(owner_engine: Engine) -> None:
    """A prévia ligada à execução deixa de ser uma prévia pronta."""
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE robo_execucoes DISABLE TRIGGER robo_previa_imutavel"))
        conn.execute(
            text(
                "UPDATE robo_execucoes SET situacao = 'revisao_manual', previa = NULL,"
                " dados_sha256 = NULL, previa_sha256 = NULL, config_versao = NULL,"
                " expira_em = NULL WHERE etapa = 'preparar'"
            )
        )
        conn.execute(text("ALTER TABLE robo_execucoes ENABLE TRIGGER robo_previa_imutavel"))


def _sql(comando: str) -> Callable[[Engine], Any]:
    return lambda owner_engine: _owner(owner_engine, comando)


RECUSAS: dict[str, tuple[Callable[[Engine], Any], str]] = {
    "previa_vencida": (_vencer_previa, "previa_expirada"),
    "previa_desfeita": (_desfazer_previa, "hash_divergente"),
    "dados_mudaram": (
        _sql("UPDATE pedido_dados_bancarios SET conta = '99999'"),
        "hash_divergente",
    ),
    "envio_desligado": (
        _sql("UPDATE seguradora_config SET envio_real_ativo = false"),
        "envio_real_desligado",
    ),
    "canario": (_sql("DELETE FROM robo_canario_execucoes"), "canario_falhou"),
    "sem_aceite": (
        _sql("UPDATE pedido_aceites SET seguradoras_ciencia = '{}'"),
        "sem_aceite_seguradora",
    ),
    "par_mudou": (
        _sql("UPDATE pedido_seguradoras SET status = 'em_analise'"),
        "transicao_invalida",
    ),
}


@pytest.mark.parametrize(("preparo", "codigo"), RECUSAS.values(), ids=RECUSAS)
def test_intencao_recusada_como_no_caminho_atual(
    preparo: Callable[[Engine], Any],
    codigo: str,
    confirmada: str,
    robo_engine: Engine,
    owner_engine: Engine,
) -> None:
    dono = uuid.uuid4()
    exe = pegar(robo_engine, dono)
    preparo(owner_engine)
    antes = linha(owner_engine, exe.id)
    # a consulta de antes do navegador já diz o mesmo, sem gravar nada
    assert chamar(robo_engine, MOTIVO, x=exe.id, d=dono) == [(codigo,)]
    assert finalizar.motivo_recusa(owner_engine, exe) == codigo
    assert recusa(robo_engine, INTENCAO, x=exe.id, d=dono, h=exe.aprovada_hash) == codigo
    with pytest.raises(robo.Parada) as parada:
        finalizar.registrar_intencao(owner_engine, exe, dono, exe.aprovada_hash)
    assert parada.value.motivo == codigo
    assert linha(owner_engine, exe.id) == antes and antes["intencao_clique_em"] is None


@pytest.mark.parametrize("hash_lido", [HASH, None, b""], ids=["trocado", "nulo", "vazio"])
def test_intencao_recusa_hash_que_nao_e_o_aprovado(
    hash_lido: bytes | None, confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    exe = pegar(robo_engine, dono)
    assert recusa(robo_engine, INTENCAO, x=exe.id, d=dono, h=hash_lido) == "hash_divergente"
    gravada = linha(owner_engine, exe.id)
    assert gravada["intencao_clique_em"] is None
    assert bytes(gravada["aprovada_hash"]) == exe.aprovada_hash


def test_pausa_no_meio_recusa_e_devolve_a_fila(
    confirmada: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    dono = uuid.uuid4()
    exe = pegar(robo_engine, dono)
    assert chamar(robo_engine, MOTIVO, x=exe.id, d=dono) == [(None,)]  # pode finalizar
    _pausa(equipe["gestor"], "teste")
    assert chamar(robo_engine, MOTIVO, x=exe.id, d=dono) == [("robo_pausado",)]
    assert recusa(robo_engine, INTENCAO, x=exe.id, d=dono, h=exe.aprovada_hash) == "robo_pausado"
    chamar(robo_engine, DEVOLVER, x=exe.id, d=dono)
    assert reivindicar(robo_engine, uuid.uuid4(), "finalizar") is None
    _pausa(equipe["gestor"], None)
    assert clicar(robo_engine, uuid.uuid4()).id == exe.id  # a mesma confirmação


def test_intencao_so_uma_vez(confirmada: str, robo_engine: Engine, owner_engine: Engine) -> None:
    dono = uuid.uuid4()
    exe = clicar(robo_engine, dono)
    antes = linha(owner_engine, exe.id)
    assert antes["intencao_clique_em"] is not None
    assert recusa(robo_engine, INTENCAO, x=exe.id, d=dono, h=exe.aprovada_hash) == "lease_perdida"
    assert linha(owner_engine, exe.id) == antes


@pytest.mark.parametrize("rascunho", [None, "corretora-ficticia"])
@pytest.mark.parametrize("nome", ["abortar", "devolver"])
def test_depois_da_intencao_nao_aborta_nem_devolve(
    nome: str,
    rascunho: str | None,
    confirmada: str,
    robo_engine: Engine,
    owner_engine: Engine,
) -> None:
    dono = uuid.uuid4()
    exe = clicar(robo_engine, dono)
    _owner(
        owner_engine,
        "UPDATE robo_execucoes SET provedor_rascunho_id = :r WHERE id = :x",
        r=rascunho,
        x=exe.id,
    )
    antes = linha(owner_engine, exe.id)
    sql, extra = TODAS[nome]
    assert recusa(robo_engine, sql, x=exe.id, d=dono, **extra) == "intencao_registrada"
    assert linha(owner_engine, exe.id) == antes
    chamar(robo_engine, INDETERMINADO, x=exe.id, d=dono, m="sem_protocolo")
    assert linha(owner_engine, exe.id)["situacao"] == "envio_indeterminado"
    assert reivindicar(robo_engine, uuid.uuid4(), "finalizar") is None  # nunca reenvia


def test_sem_intencao_nao_conclui_nem_fica_indeterminado(
    confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    exe = pegar(robo_engine, dono)
    antes = linha(owner_engine, exe.id)
    assert recusa(robo_engine, CONCLUIR, x=exe.id, d=dono, p=PROTOCOLO) == "lease_perdida"
    assert recusa(robo_engine, INDETERMINADO, x=exe.id, d=dono, m="tela") == "sem_intencao"
    assert linha(owner_engine, exe.id) == antes
    assert status_par(owner_engine, confirmada)[0] == "pronto_para_envio"


@pytest.mark.parametrize("protocolo", [None, "", "  ", "x" * 101])
def test_protocolo_invalido_nao_conclui(
    protocolo: str | None, confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    exe = clicar(robo_engine, dono)
    assert recusa(robo_engine, CONCLUIR, x=exe.id, d=dono, p=protocolo) == "parametro_invalido"
    assert linha(owner_engine, exe.id)["situacao"] == "rodando"


@pytest.mark.parametrize(
    "situacao",
    ["pendente", "rodando", "erro", "enviado", "envio_indeterminado", "bloqueado", "cancelada",
     "previa_pronta", "faltam_documentos", None],
)  # fmt: skip
def test_abortar_so_aceita_os_finais_de_antes_do_clique(
    situacao: str | None, confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    exe = pegar(robo_engine, dono)
    valores = {"x": exe.id, "d": dono, "s": situacao, "m": "tela", "diag": None}
    assert recusa(robo_engine, ABORTAR, **valores) == "situacao_invalida"
    assert linha(owner_engine, exe.id)["situacao"] == "rodando"


@pytest.mark.parametrize(
    "diag",
    [{"causa": "outro"}, {**DIAG_VALIDO, "explicacao_pt": "CNPJ 11.222.333/0001-81"}, []],
    ids=["incompleto", "com_documento", "lista"],
)
def test_abortar_confere_o_diagnostico(
    diag: Any, confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    exe = pegar(robo_engine, dono)
    antes = linha(owner_engine, exe.id)
    valores: dict[str, Any] = {"x": exe.id, "d": dono, "s": "abortada", "m": "tela"}
    codigo = recusa(robo_engine, ABORTAR, **valores, diag=json.dumps(diag))
    assert codigo == "parametro_invalido"
    assert linha(owner_engine, exe.id) == antes
    com_hora = json.dumps({**DIAG_VALIDO, "em": "2020-01-01"})  # a hora do robô é descartada
    chamar(robo_engine, ABORTAR, **valores, diag=com_hora)
    assert linha(owner_engine, exe.id)["diagnostico"] == DIAG_VALIDO


# --- os dois caminhos ---

DIAG = json.dumps(DIAG_VALIDO)


def _atual(engine: Engine, exe: finalizar.Finalizacao, dono: uuid.UUID, fim: str) -> None:
    if fim in ("abortada", "ja_cadastrado", "revisao_manual"):
        assert finalizar.abortar(engine, exe, dono, fim, "tela", diagnostico=DIAG)
        return
    if fim == "devolvida":
        assert finalizar.devolver_a_fila(engine, exe, dono)
        return
    finalizar.registrar_intencao(engine, exe, dono, exe.aprovada_hash)
    if fim == "indeterminado":
        finalizar.indeterminado(engine, exe, "sem_protocolo")
        return
    if fim == "status_mudou":
        _owner(engine, "UPDATE pedido_seguradoras SET status = 'cancelado'")
    finalizar.concluir(engine, exe, dono, PROTOCOLO)


def _novo(
    engine: Engine, owner_engine: Engine, exe: finalizar.Finalizacao, dono: uuid.UUID, fim: str
) -> None:
    trava: dict[str, Any] = {"x": exe.id, "d": dono}
    if fim in ("abortada", "ja_cadastrado", "revisao_manual"):
        chamar(engine, ABORTAR, **trava, s=fim, m="tela", diag=DIAG)
        return
    if fim == "devolvida":
        chamar(engine, DEVOLVER, **trava)
        return
    chamar(engine, INTENCAO, **trava, h=exe.aprovada_hash)
    if fim == "indeterminado":
        chamar(engine, INDETERMINADO, **trava, m="sem_protocolo")
        return
    if fim == "status_mudou":
        _owner(owner_engine, "UPDATE pedido_seguradoras SET status = 'cancelado'")
    chamar(engine, CONCLUIR, **trava, p=PROTOCOLO)


@pytest.mark.parametrize(
    ("fim", "situacao"),
    [
        ("abortada", "abortada"),
        ("ja_cadastrado", "ja_cadastrado"),
        ("revisao_manual", "revisao_manual"),
        ("devolvida", "pendente"),
        ("indeterminado", "envio_indeterminado"),
        ("status_mudou", "envio_indeterminado"),
        ("enviado", "enviado"),
    ],
)
def test_mesmo_resultado_nos_dois_caminhos(
    fim: str, situacao: str, confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    """A mesma execução passa pelos dois caminhos; entre eles, uma cópia dela volta à fila.

    Única diferença: se o par mudou no meio do envio, o novo guarda o protocolo na execução.
    """
    vistos = []
    for caminho in ("atual", "novo"):
        dono = uuid.uuid4()
        marco = _owner(
            owner_engine, "SELECT coalesce(max(id), 0) FROM pedido_historico"
        ).scalar_one()
        exe = pegar(robo_engine, dono)
        if caminho == "atual":
            _atual(owner_engine, exe, dono, fim)
        else:
            _novo(robo_engine, owner_engine, exe, dono, fim)
        gravada = linha(owner_engine, exe.id)
        assert (gravada["intencao_clique_em"] is None) == (situacao not in (
            "enviado", "envio_indeterminado"
        ))  # fmt: skip
        fora = VOLATEIS | {"intencao_clique_em", "trava_dono"}
        historico = _owner(
            owner_engine,
            "SELECT de::text, para::text, origem, observacao, usuario_id FROM pedido_historico"
            " WHERE id > :m ORDER BY id",
            m=marco,
        ).all()
        vistos.append(
            (
                {k: v for k, v in gravada.items() if k not in fora},
                {k: gravada[k] is None for k in fora},
                status_par(owner_engine, confirmada),
                historico,
            )
        )
        if caminho == "atual":
            _copia_na_fila(owner_engine, exe.id, confirmada)
    if fim == "status_mudou":
        assert vistos[1][0]["protocolo_seguradora"] == PROTOCOLO
        assert vistos[1][2] == ("cancelado", None)  # o par fica como estava
    assert vistos[0] == vistos[1]
    assert vistos[1][0]["situacao"] == situacao
    assert bool(vistos[1][3]) == (fim in ("enviado", "indeterminado"))


def _copia_na_fila(owner_engine: Engine, execucao_id: uuid.UUID, par_id: str) -> None:
    """Troca a execução encerrada por outra igual à que o gestor confirmou."""
    _owner(
        owner_engine,
        "WITH velha AS (DELETE FROM robo_execucoes WHERE id = :x RETURNING *)"
        " INSERT INTO robo_execucoes (tenant_id, par_id, etapa, pedido_por, previa_execucao_id,"
        " aprovada_por, aprovada_em, aprovada_hash) SELECT tenant_id, par_id, etapa, pedido_por,"
        " previa_execucao_id, aprovada_por, aprovada_em, aprovada_hash FROM velha",
        x=execucao_id,
    )
    _owner(
        owner_engine,
        "UPDATE pedido_seguradoras SET status = 'pronto_para_envio', protocolo_seguradora = NULL"
        " WHERE id = :p",
        p=par_id,
    )


def test_previa_aprovada_e_a_da_propria_execucao(
    confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    aprovada = previa_gravada(owner_engine)
    # um preparo mais novo do mesmo par não troca a aprovada
    outra = _owner(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, situacao, previa, dados_sha256,"
        " previa_sha256, config_versao, expira_em) SELECT tenant_id, par_id, situacao, '[]',"
        " dados_sha256, previa_sha256, config_versao, expira_em FROM robo_execucoes"
        " WHERE etapa = 'preparar' RETURNING id",
    ).scalar_one()
    exe = pegar(robo_engine, dono)
    assert outra != exe.previa_execucao_id
    assert chamar(robo_engine, PREVIA, x=exe.id, d=dono) == [(aprovada,)]


# --- duas conexões ---


def _esperar_trava(owner_engine: Engine, conn: Connection) -> None:
    esperando = "SELECT count(*) FROM pg_locks WHERE NOT granted"
    for _ in range(100):
        if _owner(owner_engine, esperando).scalar_one():
            return
        conn.execute(text("SELECT pg_sleep(0.05)"))
    pytest.fail("a segunda conexão não esperou a primeira")


def _codigo(engine: Engine, sql: str, valores: dict[str, Any]) -> str:
    try:
        chamar(engine, sql, **valores)
    except DBAPIError as erro:
        orig: Any = erro.orig
        return str(orig.diag.message_primary)
    return "ok"


@pytest.mark.parametrize(
    ("segunda", "codigo"),
    [
        ("intencao", "lease_perdida"),
        ("abortar", "intencao_registrada"),
        ("devolver", "intencao_registrada"),
    ],
)
def test_segunda_conexao_espera_a_intencao_e_e_recusada(
    segunda: str, codigo: str, confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    exe = pegar(robo_engine, dono)
    sql, extra = TODAS[segunda]
    valores = {"x": exe.id, "d": dono, **extra}
    if segunda == "intencao":
        valores["h"] = exe.aprovada_hash
    with ThreadPoolExecutor(1) as pool, robo_engine.connect() as conn:
        conn.execute(text(INTENCAO), {"x": exe.id, "d": dono, "h": exe.aprovada_hash})
        outra = pool.submit(_codigo, robo_engine, sql, valores)
        _esperar_trava(owner_engine, conn)
        conn.commit()
        assert outra.result(timeout=10) == codigo
    gravada = linha(owner_engine, exe.id)
    assert gravada["situacao"] == "rodando" and gravada["intencao_clique_em"] is not None


@pytest.mark.parametrize("nome", ["abortar", "devolver"])
def test_intencao_que_chega_depois_do_fim_e_recusada(
    nome: str, confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    exe = pegar(robo_engine, dono)
    sql, extra = TODAS[nome]
    with ThreadPoolExecutor(1) as pool, robo_engine.connect() as conn:
        conn.execute(text(sql), {"x": exe.id, "d": dono, **extra})
        intencao = {"x": exe.id, "d": dono, "h": exe.aprovada_hash}
        outra = pool.submit(_codigo, robo_engine, INTENCAO, intencao)
        _esperar_trava(owner_engine, conn)
        conn.commit()
        assert outra.result(timeout=10) == "lease_perdida"
    assert linha(owner_engine, exe.id)["intencao_clique_em"] is None


def test_prazo_que_vence_na_espera_recusa_a_intencao(
    confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    """O gestor segura o par enquanto a trava do robô vence: não pode sair clique."""
    dono = uuid.uuid4()
    exe = pegar(robo_engine, dono)
    _owner(
        owner_engine,
        "UPDATE robo_execucoes SET trava_ate = clock_timestamp() + interval '2 seconds'"
        " WHERE id = :x",
        x=exe.id,
    )
    with ThreadPoolExecutor(1) as pool, owner_engine.connect() as gestor:
        gestor.execute(text("SELECT 1 FROM pedido_seguradoras FOR UPDATE"))
        intencao = {"x": exe.id, "d": dono, "h": exe.aprovada_hash}
        outra = pool.submit(_codigo, robo_engine, INTENCAO, intencao)
        _esperar_trava(owner_engine, gestor)
        gestor.execute(text("SELECT pg_sleep(2.2)"))
        gestor.commit()
        assert outra.result(timeout=10) == "lease_perdida"
    assert linha(owner_engine, exe.id)["intencao_clique_em"] is None


# --- migração ---


def test_desce_so_o_que_criou_e_sobe_de_novo(owner_engine: Engine) -> None:
    propria = _alembic("downgrade", "0114")  # sem as migrações de cima
    assert propria.returncode == 0, propria.stderr  # o volta_ao_head repõe a cabeça
    nomes = "SELECT p.proname, p.prosrc, p.proacl::text FROM pg_proc p"
    nomes += " WHERE p.proname LIKE 'robo\\_svc\\_%' ORDER BY 1"
    antigas, todas = _antigas(owner_engine), _owner(owner_engine, nomes).all()
    novas = {f"robo_svc_{nome}" for nome in TODAS}
    assert novas < {f.proname for f in todas}
    try:
        desce = _alembic("downgrade", "0113")
        assert desce.returncode == 0, desce.stderr
        ficaram = _owner(owner_engine, nomes).all()
        assert len(ficaram) == 15 and not novas & {f.proname for f in ficaram}
        assert set(ficaram) <= set(todas)
        assert _antigas(owner_engine) == antigas
    finally:
        sobe = _alembic("upgrade", "0114")
        assert sobe.returncode == 0, sobe.stderr
    assert _owner(owner_engine, nomes).all() == todas
    assert _antigas(owner_engine) == antigas
