# ruff: noqa: F811  (fixture de integração importada de test_cadastro_db)
"""CLI cadastros conciliar-base (017l, spec 033): pares abertos x base. Dados fictícios."""

import json
import re
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, event, text

from app.cadastros.conciliar_base import conciliar
from app.cli import main
from tests.test_cadastro_db import CNPJ_A, CNPJ_B, Cad, cnpj_ficticio, criar, dados, portal_para
from tests.test_cadastro_db import cad as fixture_cad  # noqa: F401

CNPJ_C = cnpj_ficticio("111222330001")
CNPJ_D = cnpj_ficticio("444555660001")
NADA = {"concluidos": 0, "em_analise": 0, "recusados": 0, "cancelados": 0, "mudou": {}}


def _pedido(
    owner: Engine,
    publico: Engine,
    cnpj: str,
    seguradoras: tuple[str, ...],
    origem: str = "importado",
    status: str = "solicitado",
) -> UUID:
    protocolo = criar(publico, dados(cnpj=cnpj, seguradoras=seguradoras))
    with owner.begin() as conn:
        pedido: UUID = conn.execute(
            text("UPDATE pedidos_cadastro SET origem = :o WHERE protocolo = :p RETURNING id"),
            {"o": origem, "p": protocolo},
        ).scalar_one()
        conn.execute(
            text(
                "UPDATE pedido_seguradoras SET status = CAST(:s AS status_pedido_seguradora)"
                " WHERE pedido_id = :p"
            ),
            {"s": status, "p": pedido},
        )
    return pedido


def _corretor(
    owner: Engine, tenant: UUID, responsavel: UUID, cnpj: str, vinculos: dict[str, Any]
) -> None:
    with owner.begin() as conn:
        corretor = conn.execute(
            text(
                "INSERT INTO corretores (tenant_id, tipo, documento, nome, responsavel_id)"
                " VALUES (:t, 'pj', :d, 'Corretora Ficticia', :r) RETURNING id"
            ),
            {"t": tenant, "d": cnpj, "r": responsavel},
        ).scalar_one()
        for seguradora, (planilha, verificado) in vinculos.items():
            conn.execute(
                text(
                    "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
                    " status_planilha, status_verificado, fonte)"
                    " VALUES (:t, :c, :s, CAST(:p AS status_vinculo),"
                    " CAST(:v AS status_vinculo), 'planilha')"
                ),
                {"t": tenant, "c": corretor, "s": seguradora, "p": planilha, "v": verificado},
            )


def _estado(owner: Engine) -> list[tuple[Any, ...]]:
    with owner.connect() as conn:
        return [
            tuple(linha)
            for linha in conn.execute(
                text(
                    "SELECT p.cnpj, s.seguradora, s.status::text, p.tenant_id"
                    " FROM pedido_seguradoras s JOIN pedidos_cadastro p ON p.id = s.pedido_id"
                    " ORDER BY p.cnpj, s.seguradora, p.tenant_id"
                )
            )
        ]


def _rodar(tenant: UUID | str, capsys: pytest.CaptureFixture[str], *extra: str) -> Any:
    assert main(["cadastros", "conciliar-base", "--tenant", str(tenant), *extra]) == 0
    captura = capsys.readouterr()
    for doc in (CNPJ_A, CNPJ_B, CNPJ_C, CNPJ_D, "Ficticia"):
        assert doc not in captura.out + captura.err
    return json.loads(captura.out)


def test_mapeamento_filtro_historico_idempotencia_e_dry_run(
    fixture_cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    t, r = fixture_cad.tenant, fixture_cad.com.id
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior", "bradesco"))
    _corretor(
        owner_engine,
        t,
        r,
        CNPJ_A,
        {"excelsior": ("em_processo", "cadastrado"), "bradesco": ("em_processo", None)},
    )
    _pedido(owner_engine, publico_engine, CNPJ_B, ("excelsior", "bradesco"))
    _corretor(owner_engine, t, r, CNPJ_B, {"excelsior": ("sem_cadastro", None)})
    # fora do escopo: em_processo só vale a partir de solicitado; documentação incompleta
    _pedido(owner_engine, publico_engine, CNPJ_C, ("excelsior",), "portal", "pendente")
    _corretor(owner_engine, t, r, CNPJ_C, {"excelsior": ("em_processo", None)})
    _pedido(owner_engine, publico_engine, CNPJ_D, ("excelsior",), status="documentacao_incompleta")
    _corretor(owner_engine, t, r, CNPJ_D, {"excelsior": ("cadastrado", None)})
    antes = _estado(owner_engine)

    esperado = {
        "concluidos": 1,
        "em_analise": 1,
        "recusados": 0,
        "cancelados": 0,
        "mudou": {"bradesco": {"em_processo": 1}, "excelsior": {"cadastrado": 1}},
        "sem_mudanca": {
            "bradesco": {"sem_vinculo": 1},
            "excelsior": {"em_processo": 1, "sem_cadastro": 1},
        },
    }
    simulado = _rodar(t, capsys, "--dry-run")
    assert simulado == {"dry_run": True, **esperado}
    assert _estado(owner_engine) == antes

    assert _rodar("Schmid", capsys) == {"dry_run": False, **esperado}
    assert [linha[:3] for linha in _estado(owner_engine)] == sorted(
        [
            (CNPJ_A, "bradesco", "em_analise"),
            (CNPJ_A, "excelsior", "concluido"),
            (CNPJ_B, "bradesco", "solicitado"),
            (CNPJ_B, "excelsior", "solicitado"),
            (CNPJ_C, "excelsior", "pendente"),
            (CNPJ_D, "excelsior", "documentacao_incompleta"),
        ]
    )
    with owner_engine.connect() as conn:
        historico = conn.execute(
            text(
                "SELECT s.seguradora, h.de::text, h.para::text, h.origem, h.usuario_id,"
                " h.observacao FROM pedido_historico h JOIN pedido_seguradoras s"
                " ON s.id = h.par_id WHERE h.observacao LIKE 'conciliar_base:%'"
                " ORDER BY s.seguradora"
            )
        ).all()
        auditoria = conn.execute(
            text(
                "SELECT seguradora, usuario_id, tenant_id, par_id IS NOT NULL,"
                " pedido_id IS NOT NULL FROM auditoria_cadastro"
                " WHERE acao = 'conciliar_base' ORDER BY seguradora"
            )
        ).all()
    assert [tuple(h) for h in historico] == [
        ("bradesco", "solicitado", "em_analise", "importacao", None, "conciliar_base:em_processo"),
        ("excelsior", "solicitado", "concluido", "importacao", None, "conciliar_base:cadastrado"),
    ]
    assert [tuple(a) for a in auditoria] == [
        ("bradesco", None, t, True, True),
        ("excelsior", None, t, True, True),
    ]

    depois = _estado(owner_engine)
    assert _rodar(t, capsys) == {
        "dry_run": False,
        **NADA,
        "sem_mudanca": {
            "bradesco": {"em_processo": 1, "sem_vinculo": 1},
            "excelsior": {"em_processo": 1, "sem_cadastro": 1},
        },
    }
    assert _estado(owner_engine) == depois
    with owner_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM auditoria_cadastro WHERE acao = 'conciliar_base'")
            )
            == 2
        )


def test_isolamento_por_tenant(
    fixture_cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",))
    _corretor(
        owner_engine,
        fixture_cad.tenant,
        fixture_cad.com.id,
        CNPJ_A,
        {"excelsior": ("cadastrado", None)},
    )
    portal_para(owner_engine, fixture_cad.tenant2)
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",))
    antes = _estado(owner_engine)

    # o corretor do tenant 1 não serve para o par do tenant 2
    assert _rodar(fixture_cad.tenant2, capsys) == {
        "dry_run": False,
        **NADA,
        "sem_mudanca": {"excelsior": {"sem_vinculo": 1}},
    }
    assert _estado(owner_engine) == antes

    assert _rodar(fixture_cad.tenant, capsys)["concluidos"] == 1
    status = {linha[3]: linha[2] for linha in _estado(owner_engine)}
    assert status == {fixture_cad.tenant: "concluido", fixture_cad.tenant2: "solicitado"}
    with owner_engine.connect() as conn:
        assert conn.scalar(
            text("SELECT array_agg(DISTINCT tenant_id) FROM auditoria_cadastro")
        ) == [fixture_cad.tenant]


def _executar(owner: Engine, sql: str, **p: Any) -> None:
    with owner.begin() as conn:
        conn.execute(text(sql), p)


@pytest.mark.parametrize(
    ("situacao", "de", "para", "motivo", "texto"),
    [
        ("cadastrado", "pendente", "concluido", None, None),
        ("em_processo", "solicitado", "em_analise", None, None),
        ("outra_assessoria", "em_analise", "recusado", "outra_assessoria", None),
        ("filial", "pronto_para_envio", "concluido", None, None),
        ("nao_tem_interesse", "pendente", "cancelado", None, None),
        ("nao_aprovado", "solicitado", "recusado", "outro", "não aprovada pela seguradora"),
        ("sem_cadastro", "pendente", None, None, None),  # inclui a inativa da Ezze (regra 6)
        ("nao_verificado", "pendente", None, None, None),
    ],
)
def test_cada_situacao_da_regra_5(
    fixture_cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    capsys: pytest.CaptureFixture[str],
    situacao: str,
    de: str,
    para: str | None,
    motivo: str | None,
    texto: str | None,
) -> None:
    pedido = _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",), "portal", de)
    _corretor(
        owner_engine,
        fixture_cad.tenant,
        fixture_cad.com.id,
        CNPJ_A,
        {"excelsior": ("nao_verificado", situacao)},
    )
    _executar(owner_engine, "UPDATE vinculos_seguradora SET verificado_em = now()")

    simulado = _rodar(fixture_cad.tenant, capsys, "--dry-run")
    assert _estado(owner_engine)[0][2] == de
    real = _rodar(fixture_cad.tenant, capsys)
    assert simulado == {**real, "dry_run": True}
    lado = "mudou" if para else "sem_mudanca"
    assert real[lado] == {"excelsior": {situacao: 1}}

    with owner_engine.connect() as conn:
        par = conn.execute(
            text(
                "SELECT s.status::text, s.motivo_recusa, s.motivo_recusa_texto,"
                " p.corretor_id IS NOT NULL FROM pedido_seguradoras s"
                " JOIN pedidos_cadastro p ON p.id = s.pedido_id WHERE p.id = :p"
            ),
            {"p": pedido},
        ).one()
        historico = conn.execute(
            text(
                "SELECT de::text, para::text, origem, observacao FROM pedido_historico"
                " WHERE observacao LIKE 'conciliar_base:%'"
            )
        ).all()
        acoes = (
            conn.execute(
                text("SELECT acao FROM auditoria_cadastro WHERE pedido_id = :p ORDER BY id"),
                {"p": pedido},
            )
            .scalars()
            .all()
        )
        assert conn.scalar(text("SELECT count(*) FROM fila_revisao")) == 0
    # só o concluído liga o pedido ao corretor, que já existe: nada vai para a revisão
    assert tuple(par) == (para or de, motivo, texto, para == "concluido")
    assert [tuple(h) for h in historico] == (
        [(de, para, "importacao", f"conciliar_base:{situacao}")] if para else []
    )
    assert acoes == (["conciliar_base"] if para else [])

    segunda = _rodar(fixture_cad.tenant, capsys)
    assert {k: segunda[k] for k in NADA} == NADA


@pytest.mark.parametrize("situacao", ["nao_tem_interesse", "nao_aprovado"])
def test_regra_8_so_fecha_pedido_anterior_a_informacao(
    fixture_cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    capsys: pytest.CaptureFixture[str],
    situacao: str,
) -> None:
    t = fixture_cad.tenant
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",), "portal", "pendente")
    _corretor(owner_engine, t, fixture_cad.com.id, CNPJ_A, {"excelsior": (situacao, None)})
    aberto = {"excelsior": {f"{situacao}_pedido_mais_novo": 1}}

    # sem data nenhuma não há como provar que o pedido é anterior
    assert _rodar(t, capsys, "--dry-run")["sem_mudanca"] == aberto
    # informação verificada antes do pedido: novo interesse, mesmo com carga posterior
    _executar(
        owner_engine,
        "UPDATE vinculos_seguradora SET verificado_em = now() - interval '1 day'",
    )
    _executar(
        owner_engine,
        "INSERT INTO procedencia_campos (tenant_id, corretor_id, campo, valor_hash, fonte)"
        " SELECT tenant_id, id, 'nome', 'hash-ficticio', 'planilha' FROM corretores"
        " WHERE documento = :d",
        d=CNPJ_A,
    )
    assert _rodar(t, capsys)["sem_mudanca"] == aberto
    # sem data de verificação vale a carga da planilha, posterior ao pedido
    _executar(owner_engine, "UPDATE vinculos_seguradora SET verificado_em = NULL")
    assert _rodar(t, capsys)["mudou"] == {"excelsior": {situacao: 1}}


def test_regra_8_par_importado_usa_a_data_do_forms(
    fixture_cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Os dois pares nasceram depois da informação; só o da importação herda a data do pedido."""
    t = fixture_cad.tenant
    pedido = _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior", "bradesco"))
    _executar(
        owner_engine,
        "UPDATE pedidos_cadastro SET criado_em = now() - interval '30 days' WHERE id = :p",
        p=pedido,
    )
    _executar(
        owner_engine,
        "UPDATE pedido_historico h SET origem = 'importacao' FROM pedido_seguradoras s"
        " WHERE s.id = h.par_id AND s.seguradora = 'excelsior' AND h.de IS NULL",
    )
    recusa = ("nao_tem_interesse", None)
    _corretor(
        owner_engine, t, fixture_cad.com.id, CNPJ_A, {"excelsior": recusa, "bradesco": recusa}
    )
    _executar(
        owner_engine,
        "UPDATE vinculos_seguradora SET verificado_em = now() - interval '10 days'",
    )
    resumo = _rodar(t, capsys)
    assert resumo["mudou"] == {"excelsior": {"nao_tem_interesse": 1}}
    assert resumo["sem_mudanca"] == {"bradesco": {"nao_tem_interesse_pedido_mais_novo": 1}}


@pytest.mark.parametrize("situacao", ["nao_tem_interesse", "nao_aprovado"])
@pytest.mark.parametrize(
    ("origem", "dias", "fecha"),
    [
        ("portal", 0, False),  # recadastro no portal depois da informação
        ("importado", 5, False),  # Forms enviado depois da informação
        ("importado", 20, True),  # importado agora, mas o Forms é anterior
    ],
)
def test_regra_8_recadastro_sem_par_novo_mantem_aberto(
    fixture_cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    capsys: pytest.CaptureFixture[str],
    situacao: str,
    origem: str,
    dias: int,
    fecha: bool,
) -> None:
    """O recadastro com par aberto vira pedido `duplicado_de` sem par (0017, regra 4)."""
    t = fixture_cad.tenant
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",), "portal", "pendente")
    antigo = "now() - interval '30 days'"
    _executar(owner_engine, f"UPDATE pedidos_cadastro SET criado_em = {antigo}")
    _executar(owner_engine, f"UPDATE pedido_seguradoras SET criado_em = {antigo}")
    _corretor(owner_engine, t, fixture_cad.com.id, CNPJ_A, {"excelsior": (situacao, None)})
    _executar(
        owner_engine,
        "UPDATE vinculos_seguradora SET verificado_em = now() - interval '10 days'",
    )
    protocolo = criar(publico_engine, dados(cnpj=CNPJ_A, seguradoras=("excelsior",)))
    _executar(
        owner_engine,
        "UPDATE pedidos_cadastro SET origem = :o, criado_em = now() - make_interval(days => :d)"
        " WHERE protocolo = :p AND duplicado_de IS NOT NULL",
        o=origem,
        d=dias,
        p=protocolo,
    )
    assert len(_estado(owner_engine)) == 1
    resumo = _rodar(t, capsys)
    if fecha:
        assert resumo["mudou"] == {"excelsior": {situacao: 1}}
    else:
        assert resumo["sem_mudanca"] == {"excelsior": {f"{situacao}_pedido_mais_novo": 1}}


def test_regra_8_recadastro_em_outro_tenant_nao_conta(
    fixture_cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    t = fixture_cad.tenant
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",), "portal", "pendente")
    _corretor(
        owner_engine, t, fixture_cad.com.id, CNPJ_A, {"excelsior": ("nao_tem_interesse", None)}
    )
    _executar(owner_engine, "UPDATE vinculos_seguradora SET verificado_em = now()")
    portal_para(owner_engine, fixture_cad.tenant2)
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",), "portal", "pendente")
    assert _rodar(t, capsys)["cancelados"] == 1


def test_trava_pedidos_antes_dos_pares(
    fixture_cad: Cad, owner_engine: Engine, publico_engine: Engine
) -> None:
    """Mesma ordem de cadastro_travar_pedido (0033); invertida, os dois se bloqueiam."""
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",))
    travadas: list[str] = []

    def anotar(_c: Any, _cur: Any, sql: str, *_: Any) -> None:
        if "FOR UPDATE" in sql and (tabela := re.search(r"FROM (\w+)", sql)):
            travadas.append(tabela[1])

    event.listen(owner_engine, "before_cursor_execute", anotar)
    try:
        with owner_engine.begin() as conn:
            conciliar(conn, str(fixture_cad.tenant), True)
    finally:
        event.remove(owner_engine, "before_cursor_execute", anotar)
    assert travadas == ["pedidos_cadastro", "pedido_seguradoras"]


@pytest.mark.parametrize(
    ("execucao", "fecha"),
    [
        ("'pendente', NULL, NULL, NULL", False),
        ("'rodando', gen_random_uuid(), now(), NULL", False),
        ("'erro', NULL, NULL, now()", False),  # clicou em enviar e ninguém reconciliou
        ("'erro', NULL, NULL, NULL", True),
    ],
)
def test_par_com_robo_em_andamento_fica_de_fora(
    fixture_cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    capsys: pytest.CaptureFixture[str],
    execucao: str,
    fecha: bool,
) -> None:
    t = fixture_cad.tenant
    _pedido(owner_engine, publico_engine, CNPJ_A, ("excelsior",), "portal", "pronto_para_envio")
    _corretor(owner_engine, t, fixture_cad.com.id, CNPJ_A, {"excelsior": ("cadastrado", None)})
    _executar(
        owner_engine,
        "INSERT INTO robo_execucoes (tenant_id, par_id, situacao, trava_dono, trava_ate,"
        f" intencao_clique_em) SELECT tenant_id, id, {execucao} FROM pedido_seguradoras",
    )
    simulado = _rodar(t, capsys, "--dry-run")
    real = _rodar(t, capsys)
    assert simulado == {**real, "dry_run": True}
    assert real["concluidos"] == int(fecha)
    assert real["sem_mudanca"] == ({} if fecha else {"excelsior": {"robo_em_andamento": 1}})
    assert _estado(owner_engine)[0][2] == ("concluido" if fecha else "pronto_para_envio")


def test_tenant_inexistente(fixture_cad: Cad, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["cadastros", "conciliar-base", "--tenant", "Nao existe"]) == 3
    assert capsys.readouterr().err.strip() == "tenant_inexistente"
