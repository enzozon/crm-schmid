# ruff: noqa: F811  (fixtures de integração importadas)
"""Situação gravada na Base de Corretores conclui o pedido aberto (#438, spec 033). Fictício."""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.cadastros.conciliar_base import MAPA
from tests.test_cadastro_conciliar_base import _corretor, _estado, _executar, _pedido
from tests.test_cadastro_db import CNPJ_A, Cad, portal_para
from tests.test_cadastro_db import cad as fixture_cad  # noqa: F401
from tests.test_corretores_api import Equipe
from tests.test_corretores_api import equipe as fixture_equipe  # noqa: F401

NADA = {"pedidos_concluidos": 0, "pedidos_com_robo": 0}
UM = {"pedidos_concluidos": 1, "pedidos_com_robo": 0}


@pytest.fixture
def base(
    fixture_cad: Cad, fixture_equipe: Equipe, owner_engine: Engine
) -> Iterator[tuple[Cad, Equipe, str]]:
    """Corretora da carteira da Ana, sem situação em nenhuma seguradora."""
    _corretor(owner_engine, fixture_cad.tenant, fixture_equipe.ids["ana"], CNPJ_A, {})
    with owner_engine.connect() as conn:
        cid = str(conn.execute(text("SELECT id FROM corretores")).scalar_one())
    yield fixture_cad, fixture_equipe, cid


def _marcar(equipe: Equipe, cid: str, situacao: str | None, quem: str = "gestor") -> Any:
    r = equipe[quem].put(f"/base-corretores/{cid}/vinculos/excelsior", json={"situacao": situacao})
    assert r.status_code == 200, r.text
    return r.json()


def _status(owner: Engine) -> dict[str, str]:
    return {linha[1]: linha[2] for linha in _estado(owner)}


def _rastro(owner: Engine) -> tuple[list[Any], list[Any]]:
    with owner.connect() as conn:
        historico = conn.execute(
            text(
                "SELECT de::text, para::text, origem::text, observacao, usuario_id"
                " FROM pedido_historico WHERE observacao LIKE 'conciliar_base:%'"
            )
        ).all()
        auditoria = conn.execute(
            text(
                "SELECT seguradora, usuario_id FROM auditoria_cadastro"
                " WHERE acao = 'conciliar_base'"
            )
        ).all()
    return [tuple(x) for x in historico], [tuple(x) for x in auditoria]


@pytest.mark.parametrize("situacao", ["cadastrado", "filial"])
@pytest.mark.parametrize("de", MAPA["cadastrado"].de)  # mesmos status da CLI
def test_conclui_so_a_seguradora_marcada_com_historico_e_auditoria(
    base: tuple[Cad, Equipe, str],
    owner_engine: Engine,
    publico_engine: Engine,
    situacao: str,
    de: str,
) -> None:
    _, equipe, cid = base
    pedido = _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior", "bradesco"), "portal", de)
    assert _marcar(equipe, cid, situacao) == UM
    assert _status(owner_engine) == {"excelsior": "concluido", "bradesco": de}
    gestor = equipe.ids["gestor"]
    assert _rastro(owner_engine) == (
        [(de, "concluido", "interno", f"conciliar_base:{situacao}", gestor)],
        [("excelsior", gestor)],
    )
    with owner_engine.connect() as conn:
        ligado = conn.execute(
            text("SELECT corretor_id FROM pedidos_cadastro WHERE id = :p"), {"p": pedido}
        ).scalar_one()
    assert str(ligado) == cid
    assert _marcar(equipe, cid, situacao) == NADA  # já final


@pytest.mark.parametrize(
    ("situacao", "status"),
    [
        ("em_processo", "solicitado"),
        ("outra_assessoria", "solicitado"),
        ("sem_cadastro", "solicitado"),
        (None, "solicitado"),
        ("cadastrado", "documentacao_incompleta"),
        ("cadastrado", "enviado"),
        ("cadastrado", "recusado"),
        ("cadastrado", "cancelado"),
    ],
)
def test_outra_situacao_ou_pedido_fora_dos_abertos_nao_muda(
    base: tuple[Cad, Equipe, str],
    owner_engine: Engine,
    publico_engine: Engine,
    situacao: str | None,
    status: str,
) -> None:
    _, equipe, cid = base
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",), "portal", status)
    assert _marcar(equipe, cid, situacao) == NADA
    assert _status(owner_engine) == {"excelsior": status}
    assert _rastro(owner_engine) == ([], [])


@pytest.mark.parametrize(
    "execucao",
    [
        "'pendente', NULL, NULL, NULL",
        "'erro', NULL, NULL, now()",  # clicou em enviar e ninguém reconciliou
    ],
)
def test_par_com_robo_fica_aberto_e_a_resposta_avisa(
    base: tuple[Cad, Equipe, str], owner_engine: Engine, publico_engine: Engine, execucao: str
) -> None:
    _, equipe, cid = base
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",), "portal", "pronto_para_envio")
    _executar(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, situacao, trava_dono, trava_ate,"
        f" intencao_clique_em) SELECT tenant_id, id, {execucao} FROM pedido_seguradoras",
    )
    assert _marcar(equipe, cid, "cadastrado") == {"pedidos_concluidos": 0, "pedidos_com_robo": 1}
    assert _status(owner_engine) == {"excelsior": "pronto_para_envio"}


def test_outro_tenant_nao_muda(
    base: tuple[Cad, Equipe, str], owner_engine: Engine, publico_engine: Engine
) -> None:
    cad, equipe, cid = base
    portal_para(owner_engine, cad.tenant2)
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",))
    assert _marcar(equipe, cid, "cadastrado") == NADA
    assert _status(owner_engine) == {"excelsior": "solicitado"}


def test_permissao_e_a_de_quem_grava_a_situacao(
    base: tuple[Cad, Equipe, str],
    owner_engine: Engine,
    publico_engine: Engine,
    app_engine: Engine,
) -> None:
    cad, equipe, cid = base
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",))
    rota = f"/base-corretores/{cid}/vinculos/excelsior"
    corpo = {"situacao": "cadastrado"}
    assert equipe["bruno"].put(rota, json=corpo).status_code == 404  # comercial não dono
    assert _status(owner_engine) == {"excelsior": "solicitado"}
    # a função só fecha o que o próprio usuário gravou na mesma transação
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(cad.tenant)})
        assert tuple(conn.execute(text("SELECT * FROM cadastro_concluir_pela_base()")).one()) == (
            0,
            0,
        )
    # comercial dono fecha pelo efeito da marcação, sem ganhar a mudança de status
    assert _marcar(equipe, cid, "cadastrado", "ana") == UM
    assert _rastro(owner_engine)[1] == [("excelsior", equipe.ids["ana"])]


def test_decisao_na_fila_de_revisao_tambem_conclui(
    base: tuple[Cad, Equipe, str], owner_engine: Engine, publico_engine: Engine
) -> None:
    cad, equipe, cid = base
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",))
    with owner_engine.begin() as conn:
        fila = conn.execute(
            text(
                "INSERT INTO fila_revisao (tenant_id, tipo, corretor_id, payload)"
                " VALUES (:t, 'divergencia_status', :c, jsonb_build_object("
                " 'seguradora', (SELECT nome FROM seguradoras WHERE codigo = 'excelsior'),"
                " 'motivo', 'status_diverge', 'status_verificado', 'cadastrado')) RETURNING id"
            ),
            {"t": cad.tenant, "c": cid},
        ).scalar_one()
    r = equipe["gestor"].post(f"/base-corretores/revisao/{fila}/decisao", json={"acao": "aprovar"})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": fila, "decisao": "aprovar", **UM}
    assert _status(owner_engine) == {"excelsior": "concluido"}
