"""Auditoria de performance P5: a consulta nova devolve o mesmo que a antiga, para todo papel."""

from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

import tests.test_producao_db as db
from app.producao import consultas as q
from tests.test_producao_api import snapshot_bi
from tests.test_producao_db import Pessoa
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import equipe as equipe

NOMES = ["Corretora Ficticia Alfa", "Corretora Ficticia Beta", "Sem Cadastro Ficticia"]
REFS = ("2025-12-30", "2026-11-24", "2026-12-04")


def cenario(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, UUID],
) -> None:
    """BI em três datas e Mapa na última, com nome repetido e linhas vinculadas às carteiras."""
    for i, (ref, fonte) in enumerate([*((r, "bi_xlsx") for r in REFS), (REFS[-1], "mapa_pdf")]):
        valores = [(nome, 1000.0 * (n + 1) + i) for n, nome in enumerate(NOMES + NOMES[-1:])]
        snapshot_bi(
            app_engine,
            equipe["gestor"],
            ref,
            {"ano": (10_000 + i, 10.0), "mes": (900 + i, 5.0)},
            valores,
            fonte,
            mensais=tuple((n, v / 10) for n, v in valores),
            pct_corretoras=20.0 if ref != REFS[-1] else None,
        )
    with owner_engine.begin() as conn:
        for chave, nome in zip(("x", "y"), NOMES, strict=False):
            conn.execute(
                text("UPDATE producao_corretor SET corretor_id = :c WHERE nome_origem = :n"),
                {"c": corretores[chave], "n": nome},
            )


# a consulta anterior, sobre a view
def pel_pela_view(sessao: Session, ref: date | None, periodo: str) -> list[dict[str, Any]]:
    return q.linhas(
        sessao,
        """
        SELECT v.*, coalesce(c.nome, v.nome_origem) AS nome, c.documento
          FROM producao_vigente v LEFT JOIN corretores c
            ON (c.tenant_id, c.id) = (v.tenant_id, v.corretor_id)
         WHERE v.referencia = :ref AND v.periodo = :periodo
         ORDER BY v.linha_origem, v.fonte, v.produto
        """,
        ref=ref,
        periodo=periodo,
    )


def test_pel_igual_a_view_para_cada_papel(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, UUID],
) -> None:
    cenario(app_engine, owner_engine, equipe, corretores)
    for quem in ("gestor", "administrativo", "comercial", "comercial_b", "gestor_t2"):
        with Session(app_engine) as sessao, sessao.begin():
            db.entrar(sessao.connection(), equipe[quem])
            for ref in (None, *map(date.fromisoformat, REFS)):
                for periodo in ("mes", "ano"):
                    nova = q.pel(sessao, ref, periodo)
                    antiga = pel_pela_view(sessao, ref, periodo)
                    assert [list(r.items()) for r in nova] == [list(r.items()) for r in antiga]
            visiveis = q.pel(sessao, date.fromisoformat(REFS[-1]), "ano")
            assert bool(visiveis) is (quem != "gestor_t2")
