# ruff: noqa: F811  (fixtures de integração importadas)
"""Situação gravada na Base de Corretores conclui o pedido aberto (#438, spec 033). Fictício."""

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.cadastros.conciliar_base import MAPA
from tests.test_cadastro_conciliar_base import _corretor, _estado, _executar, _pedido
from tests.test_cadastro_db import CNPJ_A, CNPJ_B, MUDAR, Cad, chamar, par_de, portal_para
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


def _marcar(
    equipe: Equipe, cid: str, situacao: str | None, quem: str = "gestor", seg: str = "excelsior"
) -> Any:
    r = equipe[quem].put(f"/base-corretores/{cid}/vinculos/{seg}", json={"situacao": situacao})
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
        "'rodando', gen_random_uuid(), now() + interval '5 minutes', NULL",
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


@pytest.mark.parametrize("situacao", ["pendente", "rodando"])
def test_acao_da_metlife_em_andamento_conta_como_robo(
    base: tuple[Cad, Equipe, str], owner_engine: Engine, publico_engine: Engine, situacao: str
) -> None:
    cad, equipe, cid = base
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO seguradora_config (tenant_id, seguradora, valores_fixos, requisitos)"
                """ VALUES (:t, 'metlife', '{}', '{"campos": [], "documentos": []}')"""
            ),
            {"t": cad.tenant},
        )
    _pedido(owner_engine, publico_engine, CNPJ_A, ("metlife",), "portal", "em_analise")
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO metlife_acoes (tenant_id, par_id, usuario_id, acao, fonte,"
                " parametros, situacao) SELECT tenant_id, id, :u, 'validar_documentos',"
                " repeat('a', 64), '{}', :s FROM pedido_seguradoras"
            ),
            {"u": equipe.ids["gestor"], "s": situacao},
        )
    com_robo = {"pedidos_concluidos": 0, "pedidos_com_robo": 1}
    assert _marcar(equipe, cid, "cadastrado", seg="metlife") == com_robo
    assert _status(owner_engine) == {"metlife": "em_analise"}


@pytest.mark.parametrize("com_robo", [False, True])
def test_pedido_da_equipe_fica_fora_para_o_comercial(
    base: tuple[Cad, Equipe, str], owner_engine: Engine, publico_engine: Engine, com_robo: bool
) -> None:
    """Spec 044: o comercial não lê pedido `equipe`; a resposta não pode revelar que existe."""
    _, equipe, cid = base
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",), "equipe")
    if com_robo:
        _executar(
            owner_engine,
            "INSERT INTO robo_execucoes (tenant_id, par_id, situacao)"
            " SELECT tenant_id, id, 'pendente' FROM pedido_seguradoras",
        )
    assert _marcar(equipe, cid, "cadastrado", "ana") == NADA
    assert _status(owner_engine) == {"excelsior": "solicitado"}
    assert _rastro(owner_engine) == ([], [])
    if not com_robo:
        assert _marcar(equipe, cid, "cadastrado", "adm") == UM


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


def _item(owner: Engine, cad: Cad, tipo: str, cid: str | None, **payload: Any) -> int:
    """Item da fila sobre a Excelsior; match_nome também ganha o alias pendente do código."""
    with owner.begin() as conn:
        if tipo == "match_nome":
            conn.execute(
                text(
                    "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo,"
                    " nome_na_seguradora, confianca, status_revisao)"
                    " VALUES (:t, 'excelsior', '77', 'CORRETORA FICTICIA', 95, 'pendente')"
                ),
                {"t": cad.tenant},
            )
        fila: int = conn.execute(
            text(
                "INSERT INTO fila_revisao (tenant_id, tipo, corretor_id, payload)"
                " VALUES (:t, CAST(:tipo AS tipo_revisao), :c, CAST(:p AS jsonb)"
                " || jsonb_build_object('seguradora',"
                " (SELECT nome FROM seguradoras WHERE codigo = 'excelsior'))) RETURNING id"
            ),
            {"t": cad.tenant, "tipo": tipo, "c": cid, "p": json.dumps(payload)},
        ).scalar_one()
    return fila


def _divergencia(owner: Engine, cad: Cad, cid: str) -> int:
    return _item(
        owner,
        cad,
        "divergencia_status",
        cid,
        motivo="status_diverge",
        status_verificado="cadastrado",
    )


def _match(owner: Engine, cad: Cad, cid: str) -> int:
    candidatos = [{"corretor_id": cid, "score": 95}]
    return _item(
        owner, cad, "match_nome", None, codigo="77", candidatos=candidatos, pre_aprovar=True
    )


@pytest.mark.parametrize("criar_item", [_divergencia, _match])
def test_decisao_individual_na_fila_de_revisao_tambem_conclui(
    base: tuple[Cad, Equipe, str], owner_engine: Engine, publico_engine: Engine, criar_item: Any
) -> None:
    cad, equipe, cid = base
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",))
    fila = criar_item(owner_engine, cad, cid)
    r = equipe["gestor"].post(f"/base-corretores/revisao/{fila}/decisao", json={"acao": "aprovar"})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": fila, "decisao": "aprovar", **UM}
    assert _status(owner_engine) == {"excelsior": "concluido"}


def test_lote_de_pre_aprovados_grava_o_vinculo_sem_concluir(
    base: tuple[Cad, Equipe, str], owner_engine: Engine, publico_engine: Engine
) -> None:
    cad, equipe, cid = base
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",))
    _match(owner_engine, cad, cid)
    r = equipe["gestor"].post("/base-corretores/revisao/pre-aprovados/aprovar")
    assert r.status_code == 200, r.text
    assert r.json() == {"aplicados": 1, "erros": []}
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT status_verificado::text FROM vinculos_seguradora")
            ).scalar_one()
            == "cadastrado"
        )
    assert _status(owner_engine) == {"excelsior": "solicitado"}
    assert _rastro(owner_engine) == ([], [])


@pytest.mark.parametrize("caminho", ["ficha", "divergencia", "match", "nova"])
def test_gravacao_e_mudar_status_concorrentes_nao_dao_deadlock(
    base: tuple[Cad, Equipe, str],
    owner_engine: Engine,
    publico_engine: Engine,
    app_engine: Engine,
    caminho: str,
) -> None:
    """mudar_status entra na fila da trava do CNPJ antes da gravação. Se a gravação já tivesse
    o corretor (ou o CNPJ novo) ao esperar a trava, as duas se cruzariam."""
    cad, equipe, cid = base
    cnpj = CNPJ_B if caminho == "nova" else CNPJ_A  # CNPJ_B: ainda fora da base
    _pedido(owner_engine, publico_engine, cnpj, ("excelsior",), "portal", "enviado")
    par = par_de(owner_engine, "excelsior")
    acao = "aprovar"
    if caminho == "divergencia":
        fila = _divergencia(owner_engine, cad, cid)
    elif caminho == "match":
        fila = _match(owner_engine, cad, cid)
    elif caminho == "nova":
        acao = "nova"
        fila = _item(
            owner_engine,
            cad,
            "novo_no_portal",
            None,
            codigo="77",
            documento=cnpj,
            nome_na_seguradora="CORRETORA FICTICIA",
        )
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO usuarios (tenant_id, email, nome, papel, senha_hash, ativo,"
                    " sistema) VALUES (:t, format('a-distribuir+%s@sistema.invalid',"
                    " CAST(:t AS text)), 'A distribuir', 'comercial', '!sem-login', true, true)"
                ),
                {"t": cad.tenant},
            )

    def gravar() -> Any:
        if caminho == "ficha":
            return equipe["gestor"].put(
                f"/base-corretores/{cid}/vinculos/excelsior", json={"situacao": "cadastrado"}
            )
        return equipe["gestor"].post(
            f"/base-corretores/revisao/{fila}/decisao", json={"acao": acao}
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        with owner_engine.begin() as conn:
            conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:chave, 0))"),
                {"chave": f"cadastro:{cad.tenant}:{cnpj}"},
            )

            def esperar(quantos: int) -> None:
                limite = monotonic() + 10
                while (
                    conn.execute(
                        text(
                            "SELECT count(*) FROM pg_locks l JOIN pg_database d"
                            " ON d.oid = l.database WHERE d.datname = current_database()"
                            " AND l.locktype = 'advisory' AND NOT l.granted"
                        )
                    ).scalar_one()
                    < quantos
                ):
                    assert monotonic() < limite
                    sleep(0.01)

            mudou = pool.submit(chamar, app_engine, cad.gestor, MUDAR, p=par, s="concluido", o=None)
            esperar(1)
            gravou = pool.submit(gravar)
            esperar(2)
        mudou.result(timeout=15)
        r = gravou.result(timeout=15)
    # "nova" perde a corrida: mudar_status já criou o corretor com esse CNPJ
    assert r.status_code == (409 if caminho == "nova" else 200), r.text
    assert _status(owner_engine) == {"excelsior": "concluido"}
