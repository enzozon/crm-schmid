# ruff: noqa: F811  (fixture de integração importada de test_cadastro_db)
"""CLI cadastros conciliar-base (017l): pares importados x base de corretores. Dados fictícios."""

import json
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from app.cli import main
from tests.test_cadastro_db import CNPJ_A, CNPJ_B, Cad, cnpj_ficticio, criar, dados, portal_para
from tests.test_cadastro_db import cad as fixture_cad  # noqa: F401

CNPJ_C = cnpj_ficticio("111222330001")
CNPJ_D = cnpj_ficticio("444555660001")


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
    _corretor(owner_engine, t, r, CNPJ_B, {"excelsior": ("outra_assessoria", None)})
    # fora do escopo: pedido do portal e par importado que já saiu de solicitado
    _pedido(owner_engine, publico_engine, CNPJ_C, ("excelsior",), origem="portal")
    _corretor(owner_engine, t, r, CNPJ_C, {"excelsior": ("cadastrado", None)})
    _pedido(owner_engine, publico_engine, CNPJ_D, ("excelsior",), status="em_analise")
    _corretor(owner_engine, t, r, CNPJ_D, {"excelsior": ("cadastrado", None)})
    antes = _estado(owner_engine)

    esperado = {
        "concluidos": 1,
        "em_analise": 1,
        "sem_mudanca": {"outra_assessoria": 1, "sem_vinculo": 1},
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
            (CNPJ_C, "excelsior", "solicitado"),
            (CNPJ_D, "excelsior", "em_analise"),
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
        "concluidos": 0,
        "em_analise": 0,
        "sem_mudanca": {"outra_assessoria": 1, "sem_vinculo": 1},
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
        "concluidos": 0,
        "em_analise": 0,
        "sem_mudanca": {"sem_vinculo": 1},
    }
    assert _estado(owner_engine) == antes

    assert _rodar(fixture_cad.tenant, capsys)["concluidos"] == 1
    status = {linha[3]: linha[2] for linha in _estado(owner_engine)}
    assert status == {fixture_cad.tenant: "concluido", fixture_cad.tenant2: "solicitado"}
    with owner_engine.connect() as conn:
        assert conn.scalar(
            text("SELECT array_agg(DISTINCT tenant_id) FROM auditoria_cadastro")
        ) == [fixture_cad.tenant]


def test_tenant_inexistente(fixture_cad: Cad, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["cadastros", "conciliar-base", "--tenant", "Nao existe"]) == 3
    assert capsys.readouterr().err.strip() == "tenant_inexistente"
