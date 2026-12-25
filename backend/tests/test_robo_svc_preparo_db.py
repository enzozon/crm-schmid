"""Spec 057, parte 3: funções do preparo (robo_svc_*), chamadas de fato como crm_robo.

Só dados fictícios. A referência é o caminho atual (app.robos.excelsior, como crm_owner).
"""

import importlib.util
import json
import uuid
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from app.robos import bradesco_cadastro, canario, finalizar, mapfre, suhai, youse
from app.robos import excelsior as robo
from app.robos.campos import descrever, diagnostico_campos
from app.robos.catalogo import CATALOGO as ORIENTACOES
from app.robos.diagnostico import Diagnostico, ElementoProvavel
from app.robos.previa import previa_sha256
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import _owner, execucao, falso
from tests.test_robo_excelsior import disparado as disparado
from tests.test_robo_excelsior import par as par
from tests.test_robo_excelsior import pronta as pronta
from tests.test_robo_finalizar import _pausa, exec_final, status_par, vencer_lease
from tests.test_robo_finalizar import confirmada as confirmada

BACKEND = Path(__file__).resolve().parents[1]
REIVINDICAR = "SELECT * FROM robo_svc_reivindicar(:s, :e, :d, :l)"
CONCLUIR = (
    "SELECT robo_svc_concluir_preparo(:x, :d, :s, :m, CAST(:previa AS jsonb), :dh, :ph, :cv, :pr,"
    " CAST(:tempos AS jsonb), CAST(:diag AS jsonb))"
)
COM_TRAVA = {
    "renovar": "SELECT robo_svc_renovar(:x, :d)",
    "snapshot": "SELECT * FROM robo_svc_snapshot(:x, :d)",
    "documentos": "SELECT * FROM robo_svc_documentos(:x, :d)",
    "concluir": "SELECT robo_svc_concluir_preparo(:x, :d, 'revisao_manual', 'tela', NULL, NULL,"
    " NULL, NULL, NULL, NULL, NULL)",
}
DIAG = {"causa": "outro", "explicacao_pt": "Falhou.", "seletor_sugerido": None, "confianca": 1}
# muda a cada execução, no caminho atual também
VOLATEIS = {"id", "trava_ate", "criado_em", "iniciado_em", "concluido_em", "expira_em"}


def _pegar(conn: Connection, dono: uuid.UUID, etapa: str = "preparar", lease: int = 900) -> Any:
    return conn.execute(
        text(REIVINDICAR), {"s": "excelsior", "e": etapa, "d": dono, "l": lease}
    ).one_or_none()


def reivindicar(engine: Engine, dono: uuid.UUID, etapa: str = "preparar", lease: int = 900) -> Any:
    with engine.begin() as conn:
        return _pegar(conn, dono, etapa, lease)


def chamar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.begin() as conn:
        return conn.execute(text(sql), params).all()


def recusa(engine: Engine, sql: str, **params: Any) -> str:
    with pytest.raises(DBAPIError) as erro:
        chamar(engine, sql, **params)
    orig: Any = erro.value.orig
    assert orig.sqlstate == "P0001", orig
    return str(orig.diag.message_primary)


def concluir(engine: Engine, execucao_id: uuid.UUID, dono: uuid.UUID, **valores: Any) -> None:
    vazio = dict.fromkeys(("m", "previa", "dh", "ph", "cv", "pr", "tempos", "diag"))
    chamar(engine, CONCLUIR, **{**vazio, **valores, "x": execucao_id, "d": dono})


def nova_execucao(owner_engine: Engine, par_id: str) -> uuid.UUID:
    novo: uuid.UUID = _owner(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, pedido_por)"
        " SELECT tenant_id, par_id, pedido_por FROM robo_execucoes WHERE par_id = :p"
        " ORDER BY criado_em LIMIT 1 RETURNING id",
        p=par_id,
    ).scalar_one()
    return novo


def linha(owner_engine: Engine, execucao_id: uuid.UUID) -> dict[str, Any]:
    return dict(
        _owner(owner_engine, "SELECT * FROM robo_execucoes WHERE id = :x", x=execucao_id)
        .mappings()
        .one()
    )


def _copia_pedido(owner_engine: Engine, tenant_id: uuid.UUID, razao_social: str) -> uuid.UUID:
    pedido_id = uuid.uuid4()
    novo = {
        "id": str(pedido_id),
        "tenant_id": str(tenant_id),
        "protocolo": pedido_id.hex[:10].upper(),
        "razao_social": razao_social,
        "token_hash": None,
        "corretor_id": None,
        "responsavel_id": None,
    }
    _owner(
        owner_engine,
        "INSERT INTO pedidos_cadastro SELECT n.* FROM pedidos_cadastro p,"
        " jsonb_populate_record(p, CAST(:n AS jsonb)) n"
        " WHERE p.id = (SELECT id FROM pedidos_cadastro ORDER BY criado_em, id LIMIT 1)",
        n=json.dumps(novo),
    )
    return pedido_id


@pytest.fixture
def do_t2(disparado: str, owner_engine: Engine, equipe: dict[str, Pessoa]) -> str:
    """Cópia do pedido no segundo inquilino, com outro nome, depois na fila."""
    t2 = equipe["gestor_t2"].tenant
    pedido_id = _copia_pedido(owner_engine, t2, "Corretora Do Segundo Ltda")
    par_id = _owner(
        owner_engine,
        "INSERT INTO pedido_seguradoras (tenant_id, pedido_id, seguradora, cnpj, status)"
        " SELECT :t, :p, seguradora, cnpj, status FROM pedido_seguradoras WHERE id = :o"
        " RETURNING id",
        t=t2,
        p=pedido_id,
        o=disparado,
    ).scalar_one()
    _owner(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id) VALUES (:t, :p)",
        t=t2,
        p=par_id,
    )
    return str(par_id)


# --- trava ---


@pytest.mark.parametrize("sql", COM_TRAVA.values(), ids=COM_TRAVA)
def test_sem_trava_viva_do_proprio_dono_da_lease_perdida(
    sql: str, do_t2: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono, dono_t2 = uuid.uuid4(), uuid.uuid4()
    pendente = execucao(owner_engine)["id"]
    assert recusa(robo_engine, sql, x=pendente, d=dono) == "lease_perdida"  # ausente
    assert recusa(robo_engine, sql, x=pendente, d=None) == "lease_perdida"
    assert recusa(robo_engine, sql, x=uuid.uuid4(), d=dono) == "lease_perdida"
    minha, de_t2 = reivindicar(robo_engine, dono), reivindicar(robo_engine, dono_t2)
    assert minha.tenant_id != de_t2.tenant_id
    assert recusa(robo_engine, sql, x=minha.id, d=uuid.uuid4()) == "lease_perdida"  # outro dono
    assert recusa(robo_engine, sql, x=de_t2.id, d=dono) == "lease_perdida"  # outro inquilino
    vencer_lease(owner_engine)
    assert recusa(robo_engine, sql, x=minha.id, d=dono) == "lease_perdida"  # vencida
    assert linha(owner_engine, minha.id)["situacao"] == "rodando"  # nada foi gravado


@pytest.mark.parametrize("sql", COM_TRAVA.values(), ids=COM_TRAVA)
def test_com_a_trava_a_funcao_responde(sql: str, disparado: str, robo_engine: Engine) -> None:
    dono = uuid.uuid4()
    chamar(robo_engine, sql, x=reivindicar(robo_engine, dono).id, d=dono)


def test_prazo_da_trava_tem_teto_no_banco(
    disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    def resta(execucao_id: uuid.UUID) -> float:
        sql = "SELECT extract(epoch FROM trava_ate - now()) FROM robo_execucoes WHERE id = :x"
        return float(_owner(owner_engine, sql, x=execucao_id).scalar_one())

    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono, lease=10_000_000)
    assert 2300 < resta(pega.id) <= 2400
    _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() + interval '9 seconds'")
    chamar(robo_engine, COM_TRAVA["renovar"], x=pega.id, d=dono)
    assert 2300 < resta(pega.id) <= 2400


def test_teto_cobre_os_prazos_dos_robos() -> None:
    """Prazo maior no código seria cortado sem aviso; a renovação usa os do Bradesco."""
    prazos = [
        valor
        for modulo in (robo, suhai, youse, mapfre, bradesco_cadastro)
        for nome, valor in vars(modulo).items()
        if nome.startswith("LEASE_")
    ]
    assert max(prazos) == 2400 and robo.MAX_TENTATIVAS == 3
    assert bradesco_cadastro.LEASE_PREPARAR_SEGUNDOS == 2400
    assert bradesco_cadastro.LEASE_ENVIO_SEGUNDOS == 1800


@pytest.mark.parametrize(
    "troca", [{"d": None}, {"l": 0}, {"l": None}, {"e": "outra"}, {"e": None}], ids=str
)
def test_parametro_invalido_nao_vira_fila_vazia(
    troca: dict[str, Any], disparado: str, robo_engine: Engine
) -> None:
    valores = {"s": "excelsior", "e": "preparar", "d": uuid.uuid4(), "l": 900, **troca}
    assert recusa(robo_engine, REIVINDICAR, **valores) == "parametro_invalido"


# --- fila ---


def test_dois_inquilinos_entrega_um_e_le_so_aquele(
    disparado: str, do_t2: str, robo_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    dono = uuid.uuid4()
    with robo_engine.begin() as conn:
        linhas = conn.execute(
            text(REIVINDICAR), {"s": "excelsior", "e": "preparar", "d": dono, "l": 900}
        ).all()
    assert [(str(r.par_id), r.tenant_id) for r in linhas] == [(disparado, equipe["gestor"].tenant)]
    (lido,) = chamar(robo_engine, COM_TRAVA["snapshot"], x=linhas[0].id, d=dono)
    assert lido.snap["par"]["id"] == disparado
    assert lido.snap["pedido"]["id"] == str(linhas[0].pedido_id)
    assert "Do Segundo" not in json.dumps(lido.snap)
    segundo = reivindicar(robo_engine, uuid.uuid4())
    assert (str(segundo.par_id), segundo.tenant_id) == (do_t2, equipe["gestor_t2"].tenant)
    assert reivindicar(robo_engine, uuid.uuid4()) is None


def test_duas_conexoes_nunca_pegam_a_mesma(do_t2: str, robo_engine: Engine) -> None:
    """As transações ficam abertas ao mesmo tempo: a segunda pula a linha travada."""
    with robo_engine.connect() as a, robo_engine.connect() as b, robo_engine.connect() as c:
        for conn in (a, b, c):
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        primeira, segunda = _pegar(a, uuid.uuid4()), _pegar(b, uuid.uuid4())
        assert primeira.id != segunda.id
        assert _pegar(c, uuid.uuid4()) is None


@pytest.mark.parametrize("caminho", ["atual", "novo"])
def test_vencida_volta_ate_o_limite_e_vira_erro(
    caminho: str, disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    def pegar() -> Any:
        if caminho == "atual":
            return robo.reivindicar(owner_engine, uuid.uuid4())
        return reivindicar(robo_engine, uuid.uuid4())

    iniciado = set()
    for tentativa in range(1, robo.MAX_TENTATIVAS + 1):
        assert pegar() is not None
        exe = execucao(owner_engine)
        assert exe["tentativas"] == tentativa
        iniciado.add(exe["iniciado_em"])
        assert pegar() is None  # trava viva
        vencer_lease(owner_engine)
    assert len(iniciado) == 1
    assert pegar() is None
    exe = execucao(owner_engine)
    assert (exe["situacao"], exe["motivo"], exe["trava_dono"]) == ("erro", "tentativas", None)
    assert exe["concluido_em"] is not None


def test_outra_seguradora_nao_recebe(disparado: str, robo_engine: Engine) -> None:
    valores = {"s": "suhai", "e": "preparar", "d": uuid.uuid4(), "l": 900}
    assert chamar(robo_engine, REIVINDICAR, **valores) == []


def test_robo_pausado_nao_anda(
    disparado: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    _pausa(equipe["gestor"], "teste")
    assert reivindicar(robo_engine, uuid.uuid4()) is None
    exe = execucao(owner_engine)
    assert (exe["situacao"], exe["tentativas"]) == ("pendente", 0)
    _pausa(equipe["gestor"], None)
    assert reivindicar(robo_engine, uuid.uuid4()) is not None


def test_canario_em_falha_cancela_a_fila(
    disparado: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    tenant_id = equipe["gestor"].tenant
    assert canario.rodar(owner_engine, lambda: ["#btnFinalizar"], tenant_id) == "falha"
    assert reivindicar(robo_engine, uuid.uuid4()) is None
    exe = execucao(owner_engine)
    assert (exe["situacao"], exe["motivo"]) == ("cancelada", "canario_falhou")


def test_disparo_depois_do_canario_em_falha_termina_bloqueado_nos_dois_caminhos(
    disparado: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    """Como hoje, a fila entrega e o worker bloqueia; ler o canário é da parte 5."""
    canario.rodar(owner_engine, lambda: ["#btnFinalizar"], equipe["gestor"].tenant)
    disparar = f"/cadastros/pares/{disparado}/robo"
    assert interno(equipe["gestor"]).post(disparar).status_code == 201
    assert robo.processar_um(owner_engine, falso) == "bloqueado"
    atual = dict(execucao(owner_engine))
    assert interno(equipe["gestor"]).post(disparar).status_code == 201
    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono)
    concluir(robo_engine, pega.id, dono, s="bloqueado", m="canario_falhou")
    novo = linha(owner_engine, pega.id)
    for campo in ("situacao", "motivo", "tentativas", "previa", "expira_em"):
        assert novo[campo] == atual[campo], campo
    assert novo["motivo"] == "canario_falhou"


# --- finalizar: só a reivindicação, que é a mesma função ---


def test_reivindica_o_envio_aprovado(
    confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    assert reivindicar(robo_engine, uuid.uuid4()) is None  # não é da fila do preparo
    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono, "finalizar")
    exe = exec_final(owner_engine)
    assert (pega.id, pega.previa_execucao_id) == (exe["id"], exe["previa_execucao_id"])
    assert bytes(pega.aprovada_hash) == bytes(exe["aprovada_hash"])
    # a função do preparo não encerra um envio
    assert recusa(robo_engine, COM_TRAVA["concluir"], x=pega.id, d=dono) == "lease_perdida"
    # sem clique, a vencida aborta e não volta para a fila
    vencer_lease(owner_engine)
    assert reivindicar(robo_engine, uuid.uuid4(), "finalizar") is None
    exe = exec_final(owner_engine)
    assert (exe["situacao"], exe["motivo"]) == ("abortada", "lease_vencida")


@pytest.mark.parametrize("caminho", ["atual", "novo"])
def test_envio_vencido_depois_do_clique_fica_indeterminado(
    caminho: str, confirmada: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    reivindicar(robo_engine, dono, "finalizar")
    _owner(
        owner_engine,
        "UPDATE robo_execucoes SET intencao_clique_em = now() WHERE etapa = 'finalizar'",
    )
    vencer_lease(owner_engine)
    if caminho == "atual":
        assert finalizar.reivindicar(owner_engine, uuid.uuid4()) is None
    else:
        assert reivindicar(robo_engine, uuid.uuid4(), "finalizar") is None
    exe = exec_final(owner_engine)
    assert (exe["situacao"], exe["motivo"]) == ("envio_indeterminado", "lease_vencida")
    assert status_par(owner_engine, confirmada)[0] == "envio_indeterminado"


# --- snapshot, documentos, config ---


def _documento(
    owner_engine: Engine, chave: str, situacao: str = "ok", pedido_id: uuid.UUID | None = None
) -> None:
    """Sem pedido_id, vai para o pedido do par da Excelsior (só pode haver um)."""
    _owner(
        owner_engine,
        "INSERT INTO pedido_documentos (tenant_id, pedido_id, tipo, storage_chave, mime, tamanho,"
        " sha256, situacao) SELECT tenant_id, id, 'contrato_social', :c, 'application/pdf',"
        " 10, sha256(convert_to(:c, 'UTF8')), :s FROM pedidos_cadastro"
        " WHERE id = coalesce(CAST(:p AS uuid),"
        " (SELECT pedido_id FROM pedido_seguradoras WHERE seguradora = 'excelsior'))",
        p=pedido_id,
        c=chave,
        s=situacao,
    )


def test_documentos_so_os_ok_do_pedido(
    disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    for chave, situacao in (("f/1", "ok"), ("f/2", "quarentena"), ("f/3", "recusado")):
        _documento(owner_engine, chave, situacao)
    _documento(owner_engine, "f/4")
    dono = uuid.uuid4()
    lidos = chamar(
        robo_engine, COM_TRAVA["documentos"], x=reivindicar(robo_engine, dono).id, d=dono
    )
    assert [d.storage_chave for d in lidos] == ["f/1", "f/4"]
    assert lidos[0]._fields == (
        "id",
        "tipo",
        "socio_id",
        "storage_chave",
        "mime",
        "tamanho",
        "sha256",
    )


def test_documentos_nunca_de_outro_pedido_nem_de_outro_inquilino(
    do_t2: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono, dono_t2 = uuid.uuid4(), uuid.uuid4()
    meu, do_outro = reivindicar(robo_engine, dono), reivindicar(robo_engine, dono_t2)
    assert meu.tenant_id != do_outro.tenant_id
    vizinho = _copia_pedido(owner_engine, meu.tenant_id, "Corretora Vizinha Ltda")
    _documento(owner_engine, "f/meu", pedido_id=meu.pedido_id)
    _documento(owner_engine, "f/vizinho", pedido_id=vizinho)
    _documento(owner_engine, "f/t2", pedido_id=do_outro.pedido_id)
    for exe, quem, chave in ((meu, dono, "f/meu"), (do_outro, dono_t2, "f/t2")):
        lidos = chamar(robo_engine, COM_TRAVA["documentos"], x=exe.id, d=quem)
        assert [d.storage_chave for d in lidos] == [chave]


def test_config_da_seguradora(par: str, robo_engine: Engine, owner_engine: Engine) -> None:
    sql = "SELECT * FROM robo_svc_config(:s)"
    esperado = _owner(
        owner_engine,
        "SELECT tenant_id, versao, valores_fixos FROM seguradora_config"
        " WHERE seguradora = 'excelsior' ORDER BY tenant_id",
    ).all()
    lido = chamar(robo_engine, sql, s="excelsior")
    assert lido == esperado and lido
    assert lido[0]._fields == ("tenant_id", "versao", "valores_fixos")


# --- os dois caminhos ---


def test_mesmo_pedido_da_o_mesmo_resultado_nos_dois_caminhos(
    disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    _documento(owner_engine, "f/1")
    dono = uuid.uuid4()
    antes = robo.reivindicar(owner_engine, dono)
    assert antes is not None
    snap, dados, status = robo.snapshot(owner_engine, antes)
    previa = falso(snap)
    tempos: list[dict[str, Any]] = [{"tentativa": 1, "motivo": None, "passos": []}]
    versao = snap["config"]["versao"]
    diag = json.dumps(DIAG)
    assert robo.concluir(
        owner_engine, antes, dono, "previa_pronta", None, previa, dados, versao, ["final"], tempos,
        diagnostico=diag,
    )  # fmt: skip

    nova_execucao(owner_engine, disparado)
    agora = reivindicar(robo_engine, dono)
    (lido,) = chamar(robo_engine, COM_TRAVA["snapshot"], x=agora.id, d=dono)
    assert (lido.snap, bytes(lido.hash), lido.status) == (snap, dados, status)
    concluir(
        robo_engine,
        agora.id,
        dono,
        s="previa_pronta",
        previa=json.dumps(previa),
        dh=lido.hash,
        ph=previa_sha256(bytes(lido.hash), previa),
        cv=versao,
        pr=["final"],
        tempos=json.dumps(tempos),
        diag=diag,
    )
    a, b = linha(owner_engine, antes.id), linha(owner_engine, agora.id)
    assert {k: v for k, v in a.items() if k not in VOLATEIS} == {
        k: v for k, v in b.items() if k not in VOLATEIS
    }
    assert b["situacao"] == "previa_pronta"
    for exe in (a, b):  # calculada no banco, 24 h depois do fim
        assert (exe["expira_em"] - exe["concluido_em"]).total_seconds() == 24 * 3600


@pytest.mark.parametrize("situacao", ["ja_cadastrado", "revisao_manual", "bloqueado"])
def test_parada_nao_guarda_previa(
    situacao: str, disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono)
    concluir(robo_engine, pega.id, dono, s=situacao, m="tela", previa="[]", cv=1)
    exe = linha(owner_engine, pega.id)
    assert (exe["situacao"], exe["motivo"], exe["trava_dono"]) == (situacao, "tela", None)
    assert [exe[c] for c in ("previa", "previa_sha256", "config_versao", "expira_em")] == [None] * 4


@pytest.mark.parametrize(
    "situacao",
    [
        "pendente", "rodando", "erro", "enviado", "envio_indeterminado", "abortada", "cancelada",
        "faltam_documentos", None,
    ],
)  # fmt: skip
def test_so_aceita_os_finais_do_preparo(
    situacao: str | None, disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono)
    vazio = dict.fromkeys(("m", "previa", "dh", "ph", "cv", "pr", "tempos", "diag"))
    assert (
        recusa(robo_engine, CONCLUIR, **vazio, x=pega.id, d=dono, s=situacao) == "situacao_invalida"
    )
    assert linha(owner_engine, pega.id)["situacao"] == "rodando"


def test_previa_incompleta_e_recusada_sem_mostrar_dado(
    disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono)
    with pytest.raises(DBAPIError) as erro:
        concluir(
            robo_engine, pega.id, dono, s="previa_pronta", previa='[{"valor": "SEGREDO-FICTICIO"}]'
        )
    orig: Any = erro.value.orig
    assert orig.sqlstate == "23514"
    assert "SEGREDO" not in f"{orig} {orig.diag.message_detail} {orig.diag.context}"
    assert linha(owner_engine, pega.id)["situacao"] == "rodando"


# --- diagnóstico ---

CONFERIR = "SELECT robo_diagnostico_conferido(CAST(:diag AS jsonb))"
IA = Diagnostico(
    causa="layout_mudou",
    explicacao_pt="CPF 000.000.000-00 de fulano@exemplo.com. " + "É assim. " * 60,
    seletor_sugerido="#btnNovo",
    confianca=0.8765432101,
    elemento_provavel=ElementoProvavel(nome="Próximo … " * 30, tipo="botao", alerta_envio=True),
)
CAMPO = descrever("zurich", "documento_divergente", ["contrato_social.razao_social"])[0]


def ruim(**troca: Any) -> dict[str, Any]:
    return {**DIAG, **troca}


RECUSADOS: dict[str, Any] = {
    "nulo_json": None,
    "lista": [],
    "vazio": {},
    "so_causa": {"causa": "outro"},
    "ok_sem_campos": {"estado": "ok"},
    "sem_explicacao": {k: v for k, v in DIAG.items() if k != "explicacao_pt"},
    "sem_confianca": {k: v for k, v in DIAG.items() if k != "confianca"},
    "erro_com_causa_pela_metade": {"estado": "erro", "causa": "outro"},
    "reserva": {"estado": "chamando"},
    "estado_outro": ruim(estado="feito"),
    "chave_nova": ruim(cpf="x"),
    "causa_fora_da_lista": ruim(causa="nenhuma"),
    "confianca_texto": ruim(confianca="alta"),
    "confianca_nula": ruim(confianca=None),
    "confianca_maior": ruim(confianca=1.01),
    "confianca_menor": ruim(confianca=-0.1),
    "explicacao_longa": ruim(explicacao_pt="x" * 301),
    "explicacao_objeto": ruim(explicacao_pt={"a": "b"}),
    "seletor_longo": ruim(seletor_sugerido="x" * 201),
    "seletor_numero": ruim(seletor_sugerido=1),
    "cpf": ruim(explicacao_pt="Fulano de Tal CPF 000.000.000-00"),
    "cpf_sem_ponto": ruim(explicacao_pt="CPF 00000000000."),
    "cnpj": ruim(explicacao_pt="CNPJ 00.000.000/0001-00"),
    "telefone": ruim(explicacao_pt="Ligue (00) 00000-0000"),
    "email": ruim(explicacao_pt="fulano@exemplo.com"),
    "cpf_no_seletor": ruim(seletor_sugerido="#cpf-00000000000"),
    "marca_texto": ruim(anexos_orfaos="sim"),
    "protocolo_com_texto": ruim(protocolo_lido="Fulano de Tal"),
    "elemento_texto": ruim(elemento_provavel="Próximo"),
    "elemento_tipo": ruim(elemento_provavel={"nome": "a", "tipo": "x", "alerta_envio": False}),
    "elemento_sem_nome": ruim(elemento_provavel={"tipo": "botao", "alerta_envio": False}),
    "elemento_chave_nova": ruim(
        elemento_provavel={"nome": "a", "tipo": "botao", "alerta_envio": False, "x": 1}
    ),
    "elemento_com_cpf": ruim(
        elemento_provavel={"nome": "00000000000", "tipo": "botao", "alerta_envio": False}
    ),
    "campos_texto": ruim(campos="cpf"),
    "campos_item_texto": ruim(campos=["cpf"]),
    "campos_item_incompleto": ruim(campos=[{"campo": "cpf"}]),
    "campos_chave_nova": ruim(campos=[{**CAMPO.model_dump(), "valor": "x"}]),
    "campos_com_cpf": ruim(campos=[{**CAMPO.model_dump(), "problema": "CPF 000.000.000-00"}]),
    "pendencias_com_email": ruim(pendencias=[{"campo": "a@b.c", "codigo": "x"}]),
    "pendencias_numero": ruim(pendencias=[{"campo": 1, "codigo": "x"}]),
}


@pytest.mark.parametrize("diag", RECUSADOS.values(), ids=RECUSADOS)
def test_diagnostico_fora_do_formato_e_recusado(
    diag: Any, disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()
    pega = reivindicar(robo_engine, dono)
    vazio = dict.fromkeys(("m", "previa", "dh", "ph", "cv", "pr", "tempos"))
    valores = {**vazio, "x": pega.id, "d": dono, "s": "revisao_manual", "diag": json.dumps(diag)}
    assert recusa(robo_engine, CONCLUIR, **valores) == "parametro_invalido"
    exe = linha(owner_engine, pega.id)
    assert (exe["situacao"], exe["diagnostico"]) == ("rodando", None)


@pytest.mark.parametrize(
    "diag",
    [
        ruim(explicacao_pt="1" * 2_000_000),
        ruim(campos=[{**CAMPO.model_dump(), "problema": "x"}] * 20_000),
        ruim(campos=[{**CAMPO.model_dump(), "problema": "1-" * 90_000}]),
    ],
    ids=["texto", "lista", "texto_dentro_da_lista"],
)
def test_diagnostico_enorme_e_recusado_depressa(diag: Any, owner_engine: Engine) -> None:
    with pytest.raises(DBAPIError) as erro, owner_engine.begin() as conn:
        conn.execute(text("SET LOCAL statement_timeout = '2s'"))
        conn.execute(text(CONFERIR), {"diag": json.dumps(diag)})
    orig: Any = erro.value.orig
    assert orig.diag.message_primary == "parametro_invalido"


def _gravados_hoje(owner_engine: Engine, execucao_id: uuid.UUID) -> dict[str, dict[str, Any]]:
    """Um diagnóstico de cada formato; os que o robô grava sozinho saem da função dele."""
    campos = json.loads(diagnostico_campos("zurich", "documento_divergente", [CAMPO]) or "")
    pendencia = {"campo": "contrato_social.razao_social", "codigo": "documento_divergente"}
    metlife = {**DIAG, "causa": "dado_invalido", "explicacao_pt": "Complete os dados MetLife."}
    formatos = {
        "ia": {**IA.model_dump(), "estado": "ok"},
        "ia_sem_indicacao": {
            **IA.model_copy(
                update={"elemento_provavel": None, "seletor_sugerido": None}
            ).model_dump(),
            "estado": "ok",
        },
        "ia_fora": {"estado": "erro"},
        "campos": campos,
        "zurich": {**campos, "pendencias": [pendencia]},
        "metlife": {**metlife, "pendencias": [{"campo": "controladores.1.pep", "codigo": "x"}]},
    }
    marcas = {"anexos_orfaos": True, "zeros_perdidos": True}
    proprios: dict[str, Callable[[], None]] = {
        "mapfre": lambda: mapfre.gravar_diagnostico(owner_engine, execucao_id, "transporte_fora"),
        "suhai": lambda: suhai.gravar_diagnostico(owner_engine, execucao_id, "site_fora", marcas),
        "suhai_enviado": lambda: suhai.gravar_diagnostico(
            owner_engine, execucao_id, None, marcas, " Confira o CEP."
        ),
        "bradesco": lambda: bradesco_cadastro.gravar_diagnostico(
            owner_engine, execucao_id, "site_fora", {"protocolo_lido": "1234567890"}
        ),
        "youse": lambda: youse._anotar_falta(owner_engine, execucao_id, ["cep", "socio_nome"]),
    }
    for nome, gravar in proprios.items():
        _owner(owner_engine, "UPDATE robo_execucoes SET diagnostico = NULL")
        gravar()
        formatos[nome] = linha(owner_engine, execucao_id)["diagnostico"]
        assert formatos[nome], nome
    _owner(owner_engine, "UPDATE robo_execucoes SET diagnostico = NULL")
    return formatos


def test_todo_formato_gravado_hoje_passa_e_a_tela_le(
    disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    formatos = _gravados_hoje(owner_engine, execucao(owner_engine)["id"])
    for nome, diag in formatos.items():
        dono = uuid.uuid4()
        id = nova_execucao(owner_engine, disparado) if nome != "ia" else None
        pega = reivindicar(robo_engine, dono)
        assert id in (None, pega.id)
        # o `em` do robô não entra: a contagem do dia o converte para data
        enviado = json.dumps({**diag, "em": "lixo"})
        concluir(robo_engine, pega.id, dono, s="revisao_manual", m="tela", diag=enviado)
        gravado = linha(owner_engine, pega.id)["diagnostico"]
        assert gravado == diag, nome
        if "causa" in gravado:
            Diagnostico.model_validate(gravado)


def test_todo_texto_do_catalogo_passa(owner_engine: Engine) -> None:
    """O catálogo cita "matriz (0001)" e "porta 9223": número curto não é documento."""
    for chave, guia in ORIENTACOES.items():
        motivo = chave.rsplit(".", 1)[-1]
        nomes = [c.campo for c in descrever(guia.robo, motivo)] or ["socio_10.cpf", "banco"]
        do_robo = diagnostico_campos(guia.robo, motivo, descrever(guia.robo, motivo, nomes))
        for diag in (do_robo, json.dumps(ruim(explicacao_pt=guia.o_que_aconteceu[:300]))):
            assert diag
            lido = _owner(owner_engine, CONFERIR, diag=diag).scalar_one()
            assert lido == json.loads(diag), chave


# --- catálogo e migração ---

FUNCOES = {
    "robo_svc_reivindicar": "p_seguradora p_etapa p_dono p_lease",
    "robo_svc_renovar": "p_execucao p_dono",
    "robo_svc_snapshot": "p_execucao p_dono",
    "robo_svc_documentos": "p_execucao p_dono",
    "robo_svc_concluir_preparo": "p_execucao p_dono p_situacao p_motivo p_previa p_dados_sha256"
    " p_previa_sha256 p_config_versao p_prints p_tempos p_diagnostico",
    "robo_svc_config": "p_seguradora",
    # parte 5 (migração 0113)
    "robo_svc_canario_estado": "p_tenant p_seguradora",
    "robo_svc_canario_gravar": "p_tenant p_seguradora p_etapa1_ok p_fixtures_ok p_seletores p_erro",
    "robo_svc_pedido_canario_pegar": None,
    "robo_svc_pedido_canario_concluir": "p_pedido p_ok",
    "robo_svc_bater": "p_robo p_resultado p_proxima p_etapa p_versao",
    "robo_svc_ultima_batida": "p_robo",
    "robo_svc_diagnostico_reservar": "p_execucao p_dono p_passo p_tem_chave",
    "robo_svc_diagnostico_gravar": "p_execucao p_dono p_diagnostico",
    "robo_svc_diagnostico_catalogo": "p_execucao p_dono p_diagnostico",
    # parte 4 (migração 0114)
    "robo_svc_intencao": "p_execucao p_dono p_hash",
    "robo_svc_concluir_envio": "p_execucao p_dono p_protocolo",
    "robo_svc_indeterminado": "p_execucao p_dono p_motivo",
    "robo_svc_abortar": "p_execucao p_dono p_situacao p_motivo p_diagnostico",
    "robo_svc_devolver": "p_execucao p_dono",
    "robo_svc_previa_aprovada": "p_execucao p_dono",
    "robo_svc_motivo_finalizar": "p_execucao p_dono",
    # orçamento da IA (migração 0115)
    "robo_svc_ia_reservar": "p_execucao p_dono p_uso p_valor",
    "robo_svc_ia_acertar": "p_execucao p_dono p_reserva p_real",
}
CATALOGO = """
    SELECT p.proname, p.prosecdef, p.proconfig, p.proowner::regrole::text AS dono, p.prosrc,
           (SELECT string_agg(n, ' ' ORDER BY i) FROM unnest(p.proargnames)
              WITH ORDINALITY a(n, i) WHERE i <= p.pronargs) AS entrada,
           (SELECT array_agg(a.grantee::regrole::text ORDER BY 1) FROM aclexplode(p.proacl) a
             WHERE a.grantee <> p.proowner) AS quem
      FROM pg_proc p WHERE p.proname LIKE 'robo\\_svc\\_%'
"""


def test_regras_de_toda_robo_svc(owner_engine: Engine) -> None:
    funcoes = {f.proname: f for f in _owner(owner_engine, CATALOGO)}
    assert {nome: f.entrada for nome, f in funcoes.items()} == FUNCOES
    for nome, f in funcoes.items():
        assert f.prosecdef and f.dono == "crm_owner", nome
        assert f.proconfig == ["search_path=pg_catalog, public, pg_temp"], nome
        assert f.quem == ["crm_robo"], nome  # nem PUBLIC, nem os outros papéis
        assert "EXECUTE" not in f.prosrc and "SELECT *" not in f.prosrc, nome


def _antigas(owner_engine: Engine) -> dict[str, str]:
    return {
        r[0]: r[1]
        for r in _owner(
            owner_engine,
            # o EXECUTE do histórico para o crm_robo é da 0115: sai e volta com a descida
            "SELECT p.oid::regprocedure::text, md5(pg_get_functiondef(p.oid))"
            " || CASE WHEN p.proname = 'robo_registrar_rodada'"
            " THEN replace(p.proacl::text, ',crm_robo=X/crm_owner', '') ELSE p.proacl::text END"
            " FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.prokind = 'f'"
            " AND p.proowner = 'crm_owner'::regrole AND p.proname NOT LIKE 'robo\\_svc\\_%'"
            " AND p.proname <> 'robo_diagnostico_conferido'",
        )
    }


def test_desce_e_sobe_de_novo(owner_engine: Engine) -> None:
    propria = _alembic("downgrade", _migracao().revision)  # sem as migrações de cima
    assert propria.returncode == 0, propria.stderr  # o volta_ao_head repõe a cabeça
    nomes = "SELECT p.proname, p.prosrc, p.proacl::text FROM pg_proc p"
    nomes += " WHERE p.proname LIKE 'robo\\_svc\\_%' OR p.proname = 'robo_diagnostico_conferido'"
    nomes += " ORDER BY 1"
    antigas, novas = _antigas(owner_engine), _owner(owner_engine, nomes).all()
    assert len(novas) == 6 + 1  # as da 0112 e a interna, robo_diagnostico_conferido
    try:
        desce = _alembic("downgrade", _migracao().down_revision)
        assert desce.returncode == 0, desce.stderr
        assert _owner(owner_engine, nomes).all() == []
        assert _antigas(owner_engine) == antigas
        existe = "SELECT 1 FROM pg_roles WHERE rolname = 'crm_robo'"
        assert _owner(owner_engine, existe).scalar_one() == 1
    finally:
        sobe = _alembic("upgrade", _migracao().revision)
        assert sobe.returncode == 0, sobe.stderr
    assert _owner(owner_engine, nomes).all() == novas
    assert _antigas(owner_engine) == antigas


def _migracao() -> ModuleType:
    arquivo = BACKEND / "alembic" / "versions" / "0112_robo_svc_preparo.py"
    spec = importlib.util.spec_from_file_location("migracao_0112", arquivo)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_sem_o_papel_a_migracao_para_antes_de_mudar(monkeypatch: pytest.MonkeyPatch) -> None:
    class Vazio:
        """Banco cujo pg_roles não tem o crm_robo; anota o que a migração tentar executar."""

        executados: list[str] = []

        def get_bind(self) -> "Vazio":
            return self

        def execute(self, sql: Any, _params: Any = None) -> "Vazio":
            if "pg_roles" not in str(sql):
                self.executados.append(str(sql))
            return self

        def first(self) -> None:
            return None

    modulo, falso_op = _migracao(), Vazio()
    monkeypatch.setattr(modulo, "op", falso_op)
    with pytest.raises(RuntimeError, match="'crm_robo' não existe"):
        modulo.upgrade()
    assert falso_op.executados == []
