"""Spec 057, parte 5: canário, batimento e diagnóstico (robo_svc_*), chamados como crm_robo.

Só dados fictícios. A referência é o caminho atual (app.robos, como crm_owner).
"""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text

from app.robos import batimento, canario, canario_zurich, diagnostico, suhai
from app.robos import excelsior as robo
from tests.test_cadastro_db import _alembic
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_documentos import interno
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_robo_excelsior import _owner, execucao
from tests.test_robo_excelsior import disparado as disparado
from tests.test_robo_excelsior import par as par
from tests.test_robo_finalizar import vencer_lease
from tests.test_robo_svc_preparo_db import (
    DIAG,
    RECUSADOS,
    _antigas,
    _gravados_hoje,
    chamar,
    linha,
    recusa,
    reivindicar,
)
from tests.test_robo_svc_preparo_db import do_t2 as do_t2
from tests.test_robos_ia_avisos import FALHA, IA_OK, _execucao, _resposta, _texto

ESTADO = "SELECT * FROM robo_svc_canario_estado(:t, :s)"
GRAVAR = "SELECT robo_svc_canario_gravar(:t, :s, :e1, :fx, :falhos, :erro)"
PEGAR = "SELECT * FROM robo_svc_pedido_canario_pegar()"
CONCLUIR = "SELECT robo_svc_pedido_canario_concluir(:p, :ok)"
BATER = "SELECT robo_svc_bater(:r, :res, :prox, :etapa, 'v1')"
ULTIMA = "SELECT * FROM robo_svc_ultima_batida(:r)"
RESERVAR = "SELECT robo_svc_diagnostico_reservar(:x, :d, :passo, :chave)"
GRAVAR_DIAG = "SELECT robo_svc_diagnostico_gravar(:x, :d, CAST(:diag AS jsonb))"
CATALOGAR = "SELECT robo_svc_diagnostico_catalogo(:x, :d, CAST(:diag AS jsonb))"
OK = json.dumps({**DIAG, "estado": "ok"})
FINALIZAR = "#btnFinalizar"


@pytest.fixture(autouse=True)
def sem_batidas(owner_engine: Engine) -> None:
    _owner(owner_engine, "DELETE FROM robo_batimentos")


def gravar_canario(
    engine: Engine, tenant_id: uuid.UUID, seguradora: str, e1: bool, fx: bool, **extra: Any
) -> None:
    valores = {"falhos": [], "erro": None, **extra}
    chamar(engine, GRAVAR, t=tenant_id, s=seguradora, e1=e1, fx=fx, **valores)


def reservar(engine: Engine, execucao_id: Any, dono: Any = None, **extra: Any) -> bool:
    valores = {"passo": "empresa", "chave": True, **extra}
    ((reservou,),) = chamar(engine, RESERVAR, x=execucao_id, d=dono, **valores)
    assert isinstance(reservou, bool)
    return reservou


def linhas(owner_engine: Engine, tabela: str, *volateis: str) -> list[dict[str, Any]]:
    todas = _owner(owner_engine, f"SELECT * FROM {tabela} ORDER BY 1").mappings()
    return [{k: v for k, v in r.items() if k not in volateis} for r in todas]


# --- canário ---


@pytest.mark.parametrize("faltando", [[], [FINALIZAR], ["#documento"]], ids=["bom", "2_3", "1"])
def test_canario_grava_o_mesmo_nos_dois_caminhos(
    faltando: list[str],
    disparado: str,
    do_t2: str,
    robo_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    """Um inquilino por caminho, cada um com a sua fila de um pedido."""
    atual, novo = equipe["gestor"].tenant, equipe["gestor_t2"].tenant
    assert canario.rodar(owner_engine, lambda: faltando, atual) == ("falha" if faltando else "ok")
    assert linha_do_par(owner_engine, do_t2)["situacao"] == "pendente"  # a fila do outro não cai
    e1 = "#documento" not in faltando
    gravar_canario(robo_engine, novo, "excelsior", e1, FINALIZAR not in faltando, falhos=faltando)

    a, b = linhas(owner_engine, "robo_canario_execucoes", "id", "tenant_id", "executado_em")
    assert a == b
    pares = [linha_do_par(owner_engine, p) for p in (disparado, do_t2)]
    esperado = ("cancelada", "canario_falhou") if faltando else ("pendente", None)
    assert [(p["situacao"], p["motivo"]) for p in pares] == [esperado] * 2
    notas = [
        _owner(
            owner_engine,
            "SELECT de, para, origem, observacao FROM pedido_historico WHERE par_id = :p"
            " AND origem = 'robo'",
            p=p,
        ).all()
        for p in (disparado, do_t2)
    ]
    assert notas[0] == notas[1] and len(notas[0]) == bool(faltando)
    for tenant_id in (atual, novo):
        ((situacao, _),) = chamar(robo_engine, ESTADO, t=tenant_id, s="excelsior")
        assert (situacao == "falha") is robo.canario_falhou(owner_engine, tenant_id)


def linha_do_par(owner_engine: Engine, par_id: str) -> dict[str, Any]:
    sql = "SELECT * FROM robo_execucoes WHERE par_id = :p"
    return dict(_owner(owner_engine, sql, p=par_id).mappings().one())


def test_estado_e_o_ultimo_da_seguradora_e_do_inquilino(
    robo_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    t1, t2 = equipe["gestor"].tenant, equipe["gestor_t2"].tenant
    assert chamar(robo_engine, ESTADO, t=t1, s="mapfre") == []  # nunca rodou
    gravar_canario(robo_engine, t1, "mapfre", True, False)
    gravar_canario(robo_engine, t1, "mapfre", False, True)
    gravar_canario(robo_engine, t1, "suhai", True, True)
    gravar_canario(robo_engine, t2, "mapfre", True, True)
    (lido,) = chamar(robo_engine, ESTADO, t=t1, s="mapfre")
    assert lido._asdict() == {"situacao": "falha", "fixtures_ok": True}


@pytest.mark.parametrize(
    ("seguradora", "e1", "fx", "cancela"),
    [
        ("mapfre", False, True, False),
        ("mapfre", True, False, True),
        ("mapfre", False, False, True),
        ("zurich", False, True, False),
        ("zurich", True, False, True),
        ("suhai", False, True, True),
        ("youse", False, False, True),
        ("bradesco", False, True, True),
        ("excelsior", False, True, True),
        ("excelsior", True, True, False),
    ],
)
def test_so_cancela_a_fila_no_caso_atual(
    seguradora: str,
    e1: bool,
    fx: bool,
    cancela: bool,
    disparado: str,
    robo_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    _owner(owner_engine, "UPDATE pedido_seguradoras SET seguradora = :s", s=seguradora)
    gravar_canario(robo_engine, equipe["gestor"].tenant, seguradora, e1, fx, erro="x" * 300)
    assert execucao(owner_engine)["situacao"] == ("cancelada" if cancela else "pendente")
    (gravada,) = linhas(owner_engine, "robo_canario_execucoes")
    assert gravada["situacao"] == ("ok" if e1 and fx else "falha")
    assert gravada["erro_resumo"] == "x" * 200


def test_falha_de_outra_seguradora_nao_mexe_na_fila(
    disparado: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gravar_canario(robo_engine, equipe["gestor"].tenant, "suhai", False, False)
    assert execucao(owner_engine)["situacao"] == "pendente"


def test_zurich_so_a_pagina_grava_o_mesmo_nos_dois_caminhos(
    robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    t1 = equipe["gestor"].tenant
    _owner(
        owner_engine,
        "INSERT INTO seguradora_config (tenant_id, seguradora) VALUES (:t, 'zurich')"
        " ON CONFLICT DO NOTHING",
        t=t1,
    )
    _owner(
        owner_engine,
        "DELETE FROM seguradora_config WHERE seguradora = 'zurich' AND tenant_id <> :t",
        t=t1,
    )
    monkeypatch.setattr(canario_zurich, "conferir_regras", lambda: [])

    def fora() -> None:
        raise AssertionError

    assert canario_zurich.verificar_canario(owner_engine, fora) is False
    (atual,) = linhas(owner_engine, "robo_canario_execucoes", "id", "executado_em")
    gravar_canario(robo_engine, t1, "zurich", False, True, erro=atual["erro_resumo"])
    assert linhas(owner_engine, "robo_canario_execucoes", "id", "executado_em") == [atual] * 2


@pytest.mark.parametrize("campo", ["t", "s", "e1", "fx"])
def test_canario_recusa_parametro_vazio(
    campo: str, robo_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    valores = {"t": equipe["gestor"].tenant, "s": "excelsior", "e1": True, "fx": True}
    valores[campo] = None
    assert recusa(robo_engine, GRAVAR, falhos=[], erro=None, **valores) == "parametro_invalido"
    if campo in ("t", "s"):
        lidos = {"t": valores["t"], "s": valores["s"]}
        assert recusa(robo_engine, ESTADO, **lidos) == "parametro_invalido"


# --- pedido de canário ---


def pedir(gestor: Pessoa) -> None:
    assert interno(gestor).post("/robos/canario/disparar").status_code == 202


def consumir_novo(conn: Connection, faltando: list[str]) -> bool:
    """O app.robos.canario.consumir_pedido, só com as funções novas."""
    pedido = conn.execute(text(PEGAR)).one_or_none()
    if pedido is None:
        return False
    ok = not faltando
    valores = {"t": pedido.tenant_id, "s": "excelsior", "e1": True, "fx": ok, "falhos": faltando}
    conn.execute(text(GRAVAR), {**valores, "erro": None})
    conn.execute(text(CONCLUIR), {"p": pedido.id, "ok": ok})
    ultima = conn.execute(text(ULTIMA), {"r": "canario"}).one_or_none()
    conn.execute(
        text(BATER),
        {
            "r": "canario",
            "res": "ok" if ok else "erro",
            "prox": ultima.proxima_em if ultima else None,
            "etapa": "ciclo",
        },
    )
    return True


@pytest.mark.parametrize("faltando", [[], [FINALIZAR]], ids=["bom", "falha"])
def test_pedido_de_canario_igual_nos_dois_caminhos(
    faltando: list[str],
    par: str,
    robo_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(canario, "VERSAO", "v1")
    proxima = datetime(2030, 1, 2, 11, tzinfo=UTC)
    batimento.bater(owner_engine, "canario", "ok", proxima)
    tabelas = {
        "robo_pedidos": ("id", "criado_em", "iniciado_em", "concluido_em"),
        "robo_canario_execucoes": ("id", "executado_em"),
        "robo_batimentos": ("ultimo_em", "resultado_desde"),
    }
    vistos = []
    for caminho in ("atual", "novo"):
        pedir(equipe["gestor"])
        if caminho == "atual":
            assert canario.consumir_pedido(owner_engine, lambda: faltando)
        else:
            with robo_engine.begin() as conn:
                assert consumir_novo(conn, faltando)
                assert not consumir_novo(conn, faltando)
        vistos.append({t: linhas(owner_engine, t, *v) for t, v in tabelas.items()})
        (pedido,) = linhas(owner_engine, "robo_pedidos")
        assert pedido["concluido_em"] > pedido["iniciado_em"]
        for tabela in ("robo_pedidos", "robo_canario_execucoes"):
            _owner(owner_engine, f"DELETE FROM {tabela}")
    assert vistos[0] == vistos[1]
    assert vistos[1]["robo_batimentos"][0]["proxima_em"] == proxima


def test_pedido_velho_expira_e_nao_e_entregue(
    par: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    pedir(equipe["gestor"])
    _owner(owner_engine, "UPDATE robo_pedidos SET criado_em = now() - interval '16 minutes'")
    assert chamar(robo_engine, PEGAR) == []
    (pedido,) = linhas(owner_engine, "robo_pedidos")
    assert (pedido["situacao"], pedido["resultado"]) == ("expirado", "pedido_expirado")
    assert (pedido["concluido_em"] - pedido["criado_em"]).total_seconds() == 15 * 60


def test_pedido_e_de_quem_pegou_e_volta_se_o_robo_cair(
    par: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    pedir(equipe["gestor"])
    with robo_engine.connect() as a, robo_engine.connect() as b:
        b.execute(text("SET LOCAL lock_timeout = '5s'"))
        pedido = a.execute(text(PEGAR)).one()
        assert pedido._fields == ("id", "tenant_id")
        assert b.execute(text(PEGAR)).all() == []  # pula o travado
        b.rollback()
        # em outra conexão ele ainda está pendente: não dá para concluir o que não pegou
        assert recusa(robo_engine, CONCLUIR, p=pedido.id, ok=True) == "pedido_perdido"
        a.rollback()
    assert linhas(owner_engine, "robo_pedidos")[0]["situacao"] == "pendente"
    with robo_engine.begin() as conn:
        assert consumir_novo(conn, [])
    assert recusa(robo_engine, CONCLUIR, p=pedido.id, ok=False) == "pedido_perdido"  # já concluído
    assert recusa(robo_engine, CONCLUIR, p=pedido.id, ok=None) == "parametro_invalido"


@pytest.mark.parametrize(("minutos", "situacao"), [(16, "expirado"), (14, "rodando")])
def test_pedido_que_ficou_rodando_nao_prende_o_botao(
    minutos: int,
    situacao: str,
    par: str,
    robo_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    """O robô gravou que pegou e caiu: outra conexão só vê `rodando` quando não há mais ninguém."""
    pedir(equipe["gestor"])
    assert len(chamar(robo_engine, PEGAR)) == 1  # commit no meio
    _owner(
        owner_engine,
        "UPDATE robo_pedidos SET iniciado_em = now() - make_interval(mins => :m)",
        m=minutos,
    )
    assert chamar(robo_engine, PEGAR) == []
    (pedido,) = linhas(owner_engine, "robo_pedidos")
    assert pedido["situacao"] == situacao
    if situacao == "expirado":
        assert pedido["resultado"] == "pedido_expirado"
        assert (pedido["concluido_em"] - pedido["iniciado_em"]).total_seconds() == 15 * 60
        assert recusa(robo_engine, CONCLUIR, p=pedido["id"], ok=True) == "pedido_perdido"
        pedir(equipe["gestor"])
        assert len(chamar(robo_engine, PEGAR)) == 1


# --- batimento ---


def test_batida_igual_nos_dois_caminhos(
    robo_engine: Engine, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(batimento, "VERSAO", "v1")
    proxima = datetime(2030, 1, 2, 11, tzinfo=UTC)

    def bater(robo_nome: str, resultado: str | None, prox: datetime | None = None) -> None:
        if robo_nome == "suhai" and resultado is None:
            batimento.presenca(owner_engine, "suhai")
        elif robo_nome == "suhai":
            assert resultado is not None
            batimento.bater(owner_engine, "suhai", resultado, prox)
        else:
            chamar(robo_engine, BATER, r=robo_nome, res=resultado, prox=prox, etapa="ciclo")

    def iguais() -> dict[str, Any]:
        volateis = ("robo", "ultimo_em", "resultado_desde")
        a, b = linhas(owner_engine, "robo_batimentos", *volateis)
        assert a == b
        manteve = _owner(
            owner_engine, "SELECT DISTINCT resultado_desde < ultimo_em FROM robo_batimentos"
        ).scalars()
        return a | {"manteve": manteve.one()}  # o "desde" andou junto nos dois

    vistos = []
    for resultado, prox in ((None, None), ("ok", proxima), ("erro", proxima), (None, None)):
        for nome in ("suhai", "youse"):
            bater(nome, resultado, prox)
        visto = iguais()
        vistos.append((visto["resultado"], visto["proxima_em"], visto["manteve"]))
    assert vistos == [
        ("ok", None, False),
        ("ok", proxima, True),
        ("erro", proxima, False),
        ("erro", proxima, True),  # presença não mexe no resultado nem na próxima
    ]
    (ultima,) = chamar(robo_engine, ULTIMA, r="youse")
    assert ultima._fields == ("ultimo_em", "proxima_em") and ultima.proxima_em == proxima


def test_batida_so_mexe_na_linha_do_robo(robo_engine: Engine, owner_engine: Engine) -> None:
    for nome in ("backup", "mapfre"):
        batimento.bater(owner_engine, nome, "ok")
    antes = linhas(owner_engine, "robo_batimentos")
    chamar(robo_engine, BATER, r="youse", res="login", prox=None, etapa="sessao")
    assert chamar(robo_engine, ULTIMA, r="youse") == []  # sessão não é o ciclo
    chamar(robo_engine, BATER, r="youse", res="ok", prox=None, etapa="ciclo")
    depois = linhas(owner_engine, "robo_batimentos")
    assert [r for r in depois if r["robo"] != "youse"] == antes
    assert {(r["etapa"], r["resultado"]) for r in depois if r["robo"] == "youse"} == {
        ("sessao", "login"),
        ("ciclo", "ok"),
    }


@pytest.mark.parametrize("nome", ["backup", "expurgo", "bradesco", "leitura_portais", None])
def test_robo_nao_bate_nem_le_servico_do_dono(nome: str | None, robo_engine: Engine) -> None:
    valores = {"r": nome, "res": "ok", "prox": None, "etapa": "ciclo"}
    assert recusa(robo_engine, BATER, **valores) == "parametro_invalido"
    assert recusa(robo_engine, ULTIMA, r=nome) == "parametro_invalido"


def test_batida_sem_etapa_e_recusada(robo_engine: Engine) -> None:
    valores = {"r": "suhai", "res": "ok", "prox": None, "etapa": None}
    assert recusa(robo_engine, BATER, **valores) == "parametro_invalido"


# --- diagnóstico ---


def ocupar_o_dia(owner_engine: Engine, tenant_id: Any, par_id: str, vagas: int) -> None:
    """Deixa só `vagas` livres hoje: uma ocupada pela coleta do Bradesco e o resto por execuções."""
    diag = "jsonb_build_object('estado', 'ok', 'em', now())"
    _owner(
        owner_engine,
        "INSERT INTO coletas_bradesco (tenant_id, situacao, diagnostico)"
        f" VALUES (:t, 'erro', {diag})",
        t=tenant_id,
    )
    _owner(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, situacao, concluido_em, diagnostico)"
        f" SELECT :t, :p, 'revisao_manual', now(), {diag} FROM generate_series(1, :n)",
        t=tenant_id,
        p=par_id,
        n=diagnostico.TETO_DIA - 1 - vagas,
    )
    # a de ontem não conta
    _owner(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, situacao, concluido_em, diagnostico)"
        " VALUES (:t, :p, 'revisao_manual', now(),"
        " jsonb_build_object('estado', 'ok', 'em', now() - interval '25 hours'))",
        t=tenant_id,
        p=par_id,
    )


@pytest.mark.parametrize("vagas", [1, 0], ids=["com_vaga", "sem_vaga"])
@pytest.mark.parametrize("api", ["ok", "erro"])
def test_diagnostico_igual_nos_dois_caminhos(
    api: str,
    vagas: int,
    par: str,
    robo_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = equipe["gestor"].tenant
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-ficticia")
    ocupar_o_dia(owner_engine, tenant_id, par, vagas)
    vistos = []
    for caminho in ("atual", "novo"):
        id = _execucao(owner_engine, tenant_id, par)
        cliente = _resposta(_texto(IA_OK)) if api == "ok" else _resposta({}, 503)
        if caminho == "atual":
            diagnostico.diagnosticar_execucao(owner_engine, id, FALHA, cliente)
        elif reservar(robo_engine, id, passo=diagnostico._passo(FALHA)):
            reserva = linha(owner_engine, id)["diagnostico"]
            assert reserva["estado"] == "chamando"
            lido, _ = diagnostico.chamar(FALHA, cliente)
            dados = {**lido.model_dump(), "estado": "ok"} if lido else {"estado": "erro"}
            chamar(robo_engine, GRAVAR_DIAG, x=id, d=None, diag=json.dumps(dados))
            assert linha(owner_engine, id)["diagnostico"]["em"] == reserva["em"]
        exe = linha(owner_engine, id)
        diag = exe["diagnostico"]
        if diag is not None:
            assert datetime.fromisoformat(diag.pop("em")).tzinfo
        vistos.append((exe["passo"], diag))
        _owner(owner_engine, "DELETE FROM robo_execucoes WHERE id = :x", x=id)  # devolve a vaga
    assert vistos[0] == vistos[1]
    assert vistos[1][0] == "empresa"
    assert vistos[1][1] is None if not vagas else vistos[1][1]["estado"] == api


def test_sem_chave_grava_so_o_passo(
    par: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    id = _execucao(owner_engine, equipe["gestor"].tenant, par)
    for chave in (False, None):
        assert reservar(robo_engine, id, chave=chave) is False
    exe = linha(owner_engine, id)
    assert (exe["passo"], exe["diagnostico"]) == ("empresa", None)


def test_diagnostico_nao_troca_campo_preenchido(
    par: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    id = _execucao(owner_engine, equipe["gestor"].tenant, par, passo="abrir")
    # sem reserva não grava: seria um diagnóstico fora do limite do dia
    assert recusa(robo_engine, GRAVAR_DIAG, x=id, d=None, diag=OK) == "sem_reserva"
    assert reservar(robo_engine, id) is True
    assert linha(owner_engine, id)["passo"] == "abrir"
    assert reservar(robo_engine, id) is False  # uma por execução
    for ruim in (None, "null", "[]", "{}", '{"estado": "chamando"}'):
        assert recusa(robo_engine, GRAVAR_DIAG, x=id, d=None, diag=ruim) == "parametro_invalido"
    chamar(robo_engine, GRAVAR_DIAG, x=id, d=None, diag=OK)
    gravado = linha(owner_engine, id)
    assert reservar(robo_engine, id, passo="outro") is False
    outro = json.dumps({"estado": "erro", "em": "2020-01-01"})
    assert recusa(robo_engine, GRAVAR_DIAG, x=id, d=None, diag=outro) == "sem_reserva"
    assert linha(owner_engine, id) == gravado


def test_diagnostico_da_ia_nao_apaga_o_do_catalogo(
    par: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    id = _execucao(owner_engine, equipe["gestor"].tenant, par)
    assert reservar(robo_engine, id) is True
    do_catalogo = json.loads(OK)
    del do_catalogo["estado"]
    chamar(robo_engine, CATALOGAR, x=id, d=None, diag=json.dumps(do_catalogo))
    gravado = linha(owner_engine, id)
    assert (
        recusa(robo_engine, GRAVAR_DIAG, x=id, d=None, diag='{"estado": "erro"}') == "sem_reserva"
    )
    assert linha(owner_engine, id) == gravado


def test_diagnostico_com_a_trava_ou_ate_15_minutos_do_fim(
    disparado: str, robo_engine: Engine, owner_engine: Engine
) -> None:
    dono = uuid.uuid4()

    def recusadas(execucao_id: Any, quem: Any) -> None:
        reserva = {"x": execucao_id, "d": quem, "passo": "abrir", "chave": True}
        assert recusa(robo_engine, RESERVAR, **reserva) == "lease_perdida"
        gravar = {"x": execucao_id, "d": quem, "diag": OK}
        assert recusa(robo_engine, GRAVAR_DIAG, **gravar) == "lease_perdida"
        catalogar = {"x": execucao_id, "d": quem, "diag": json.dumps(DIAG)}
        assert recusa(robo_engine, CATALOGAR, **catalogar) == "lease_perdida"

    recusadas(execucao(owner_engine)["id"], dono)  # pendente
    recusadas(uuid.uuid4(), dono)
    id = reivindicar(robo_engine, dono).id
    recusadas(id, uuid.uuid4())  # outro dono
    recusadas(id, None)
    vencer_lease(owner_engine)
    recusadas(id, dono)
    assert linha(owner_engine, id)["passo"] is None
    _owner(owner_engine, "UPDATE robo_execucoes SET trava_ate = now() + interval '1 minute'")
    assert reservar(robo_engine, id, dono) is True  # trava viva

    encerrar = (
        "UPDATE robo_execucoes SET situacao = 'revisao_manual', motivo = 'tela',"
        " trava_dono = NULL, trava_ate = NULL, concluido_em = now() - CAST(:ha AS interval)"
    )
    _owner(owner_engine, encerrar, ha="15 minutes 1 second")
    recusadas(id, dono)
    assert linha(owner_engine, id)["diagnostico"]["estado"] == "chamando"
    _owner(owner_engine, encerrar, ha="14 minutes")
    chamar(robo_engine, GRAVAR_DIAG, x=id, d=dono, diag=OK)
    assert linha(owner_engine, id)["diagnostico"]["estado"] == "ok"
    chamar(robo_engine, CATALOGAR, x=id, d=dono, diag=json.dumps({**DIAG, "anexos_orfaos": True}))
    assert linha(owner_engine, id)["diagnostico"]["anexos_orfaos"] is True


@pytest.mark.parametrize("diag", RECUSADOS.values(), ids=RECUSADOS)
def test_gravar_e_catalogo_recusam_o_que_a_tela_nao_le(
    diag: Any, par: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    id = _execucao(owner_engine, equipe["gestor"].tenant, par)
    valores = {"x": id, "d": None, "diag": json.dumps(diag)}
    assert reservar(robo_engine, id) is True
    assert recusa(robo_engine, GRAVAR_DIAG, **valores) == "parametro_invalido"
    assert linha(owner_engine, id)["diagnostico"]["estado"] == "chamando"
    assert recusa(robo_engine, CATALOGAR, **valores) == "parametro_invalido"
    assert linha(owner_engine, id)["diagnostico"].keys() == {"estado", "em"}


ANTES = {
    "vazio": None,
    "ia_fora": {"estado": "erro", "em": "2026-12-01T12:00:00+00:00"},
    "ia_ok": {**DIAG, "explicacao_pt": "Da IA.", "estado": "ok", "em": "2026-12-01T12:00:00+00:00"},
}


@pytest.mark.parametrize("extra", [{}, {"anexos_orfaos": True, "zeros_perdidos": True}], ids=str)
@pytest.mark.parametrize("antes", ANTES.values(), ids=ANTES)
def test_diagnostico_do_catalogo_igual_ao_da_suhai(
    antes: Any, extra: dict[str, Any], par: str, robo_engine: Engine, owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:  # fmt: skip
    """Inclusive com o dia cheio: não passa pela IA e não gasta vaga."""
    tenant_id = equipe["gestor"].tenant
    ocupar_o_dia(owner_engine, tenant_id, par, vagas=1)
    a, b = (_execucao(owner_engine, tenant_id, par) for _ in range(2))
    suhai.gravar_diagnostico(owner_engine, a, "site_fora", extra)
    do_catalogo = linha(owner_engine, a)["diagnostico"]
    _owner(
        owner_engine,
        "UPDATE robo_execucoes SET diagnostico = CAST(:d AS jsonb) WHERE id IN (:a, :b)",
        d=json.dumps(antes) if antes else None,
        a=a,
        b=b,
    )
    suhai.gravar_diagnostico(owner_engine, a, "site_fora", extra)
    enviado = json.dumps({**do_catalogo, "em": "lixo"})
    chamar(robo_engine, CATALOGAR, x=b, d=None, diag=enviado)
    gravado = linha(owner_engine, b)["diagnostico"]
    assert gravado == linha(owner_engine, a)["diagnostico"]
    # não ocupou a única vaga do dia
    assert reservar(robo_engine, _execucao(owner_engine, tenant_id, par)) is True


def test_catalogo_aceita_o_que_cada_robo_grava_hoje(
    par: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    id = _execucao(owner_engine, equipe["gestor"].tenant, par)
    formatos = _gravados_hoje(owner_engine, id)
    for nome in ("mapfre", "suhai", "suhai_enviado", "bradesco", "youse", "metlife"):
        _owner(owner_engine, "UPDATE robo_execucoes SET diagnostico = NULL")
        chamar(robo_engine, CATALOGAR, x=id, d=None, diag=json.dumps(formatos[nome]))
        assert linha(owner_engine, id)["diagnostico"] == formatos[nome], nome


def test_catalogo_nao_troca_o_que_ja_esta_gravado(
    par: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    id = _execucao(owner_engine, equipe["gestor"].tenant, par)
    for ruim in ({"estado": "erro"}, {**DIAG, "estado": "ok"}):  # estado é só da IA
        valores = {"x": id, "d": None, "diag": json.dumps(ruim)}
        assert recusa(robo_engine, CATALOGAR, **valores) == "parametro_invalido"
    assert recusa(robo_engine, CATALOGAR, x=id, d=None, diag=None) == "parametro_invalido"
    primeiro = {**DIAG, "protocolo_lido": "123"}
    outro: dict[str, Any] = {
        **DIAG,
        "causa": "login",
        "explicacao_pt": "Outra.",
        "campos": [],
        "protocolo_lido": "456",
        "anexos_orfaos": True,
    }
    for diag in (primeiro, outro):
        chamar(robo_engine, CATALOGAR, x=id, d=None, diag=json.dumps(diag))
    assert linha(owner_engine, id)["diagnostico"] == {**primeiro, "anexos_orfaos": True}


@pytest.mark.parametrize("nivel", ["REPEATABLE READ", "SERIALIZABLE"])
def test_reserva_so_no_nivel_que_ve_as_outras(
    nivel: str, par: str, robo_engine: Engine, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    """Com foto antiga da tabela, a 31ª do dia passaria."""
    id = _execucao(owner_engine, equipe["gestor"].tenant, par)
    preso = robo_engine.execution_options(isolation_level=nivel)
    valores = {"x": id, "d": None, "passo": "abrir", "chave": True}
    assert recusa(preso, RESERVAR, **valores) == "isolamento_invalido"
    assert linha(owner_engine, id)["diagnostico"] is None


@pytest.mark.parametrize("primeiro", ["novo", "atual"])
def test_duas_reservas_ao_mesmo_tempo_respeitam_o_limite(
    primeiro: str,
    par: str,
    robo_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    """A segunda espera a primeira terminar, também quando ela vem do caminho atual."""
    tenant_id = equipe["gestor"].tenant
    ocupar_o_dia(owner_engine, tenant_id, par, vagas=1)
    a, b = (_execucao(owner_engine, tenant_id, par) for _ in range(2))
    esperando = "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
    engine = robo_engine if primeiro == "novo" else owner_engine
    with ThreadPoolExecutor(1) as pool, engine.connect() as conn:
        if primeiro == "novo":
            valores = {"x": a, "d": None, "passo": "abrir", "chave": True}
            assert conn.execute(text(RESERVAR), valores).scalar_one() is True
        else:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('robo_diagnostico'))"))
            sql = diagnostico.RESERVAR.format(t="robo_execucoes")
            teto = {"id": a, "teto": diagnostico.TETO_DIA}
            assert conn.execute(text(sql), teto).scalar_one() == tenant_id
        segunda = pool.submit(reservar, robo_engine, b)
        for _ in range(100):
            if _owner(owner_engine, esperando).scalar_one():
                break
            conn.execute(text("SELECT pg_sleep(0.05)"))
        else:
            pytest.fail("a segunda reserva não esperou a primeira")
        conn.commit()
        assert segunda.result(timeout=10) is False
    assert linha(owner_engine, b)["diagnostico"] is None


# --- migração ---


def test_desce_so_o_que_criou_e_sobe_de_novo(owner_engine: Engine) -> None:
    propria = _alembic("downgrade", "0113")  # sem as migrações de cima
    assert propria.returncode == 0, propria.stderr  # o volta_ao_head repõe a cabeça
    nomes = "SELECT p.proname, p.prosrc, p.proacl::text FROM pg_proc p"
    nomes += " WHERE p.proname LIKE 'robo\\_svc\\_%' ORDER BY 1"
    antigas, todas = _antigas(owner_engine), _owner(owner_engine, nomes).all()
    da_0112 = ("reivindicar", "renovar", "snapshot", "documentos", "concluir_preparo", "config")
    preparo = [f for f in todas if f.proname.removeprefix("robo_svc_") in da_0112]
    assert len(preparo) == 6
    try:
        desce = _alembic("downgrade", "0112")
        assert desce.returncode == 0, desce.stderr
        assert _owner(owner_engine, nomes).all() == preparo
        assert _antigas(owner_engine) == antigas
    finally:
        sobe = _alembic("upgrade", "0113")
        assert sobe.returncode == 0, sobe.stderr
    assert _owner(owner_engine, nomes).all() == todas
    assert _antigas(owner_engine) == antigas
