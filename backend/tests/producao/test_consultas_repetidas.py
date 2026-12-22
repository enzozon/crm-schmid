"""Auditoria de performance P5 e P6: menos consultas, com a mesma resposta byte a byte."""

from datetime import date
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, event, text
from sqlalchemy.orm import Session

import tests.test_producao_db as db
from app.db import get_engine
from app.producao import consultas as q
from app.producao import indicadores
from tests.conftest import novo_cliente
from tests.test_producao_api import entrar, snapshot_bi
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


def rotas(corretor: UUID) -> list[str]:
    base = "/producao"
    filtros = ("", "?produto=auto", "?busca=ficticia+alfa", "?periodo=ano")
    modos = ("", "?modo=ano_cheio", "?busca=ficticia", "?produto=auto")
    ordens = ("", "?ordem=nome:asc", "?ordem=pct_obj:asc&periodo=ano", "?busca=sem")
    return [
        *(f"{base}/visao-geral{f}" for f in filtros),
        *(f"{base}/comparativo{m}" for m in modos),
        f"{base}/comparativo.csv",
        *(f"{base}/corretoras{o}" for o in ordens),
        f"{base}/corretoras.csv",
        f"{base}/corretoras/{corretor}",
    ]


def pedir(pessoa: Pessoa, urls: list[str]) -> tuple[list[tuple[int, bytes]], list[list[str]]]:
    """Respostas e, por requisição, as consultas de produção feitas."""
    feitas: list[str] = []

    def anotar(_c: Any, _cur: Any, sql: str, params: Any, *_: Any) -> None:
        if any(t in sql for t in ("producao", "premio_aceito")):
            feitas.append(f"{sql} {params}")

    respostas, consultas = [], []
    event.listen(get_engine(), "before_cursor_execute", anotar)
    try:
        with novo_cliente() as cliente:
            entrar(cliente, pessoa)
            for url in urls:
                feitas.clear()
                r = cliente.get(url)
                respostas.append((r.status_code, r.content))
                consultas.append(list(feitas))
    finally:
        event.remove(get_engine(), "before_cursor_execute", anotar)
    return respostas, consultas


@pytest.mark.parametrize("com_producao", [True, False])
def test_resposta_igual_e_sem_consulta_repetida(
    app_engine: Engine,
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corretores: dict[str, UUID],
    monkeypatch: pytest.MonkeyPatch,
    com_producao: bool,
) -> None:
    if com_producao:
        cenario(app_engine, owner_engine, equipe, corretores)
    urls = rotas(corretores["x"])
    antes_total = depois_total = 0
    for quem in ("gestor", "comercial"):
        with monkeypatch.context() as antigo:
            antigo.setattr(q, "pel", pel_pela_view)
            antigo.setattr(indicadores, "cache", lambda f: f)  # relê a cada uso, como antes
            antes, consultas_antes = pedir(equipe[quem], urls)
        depois, consultas = pedir(equipe[quem], urls)
        assert depois == antes
        for url, feitas in zip(urls, consultas, strict=True):
            assert len(feitas) == len(set(feitas)), url
        antes_total += sum(map(len, consultas_antes))
        depois_total += sum(map(len, consultas))
        if com_producao:
            assert [r[0] for r in depois] == [200] * len(urls)
    print(f"consultas de produção: {antes_total} -> {depois_total}")
    assert depois_total < antes_total if com_producao else depois_total <= antes_total
