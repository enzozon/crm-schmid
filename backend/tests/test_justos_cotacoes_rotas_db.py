# ruff: noqa: F811, E402
"""Rota das cotações da Justos por corretora (#564): só dados fictícios, PostgreSQL com RLS."""

import os
from datetime import date, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.auth.deps import nome_cookie
from app.justos.coletor import FUSO
from tests.conftest import criar_sessao, criar_usuario, logar, novo_cliente
from tests.test_carteira_db import gerar_cnpj, inserir_corretor
from tests.test_justos_db import sql
from tests.test_metas_c1 import Time, time_a, time_b, vincular  # noqa: F401

A, B, C, D, E = (gerar_cnpj(f"{n}0000000000{n}"[:12]) for n in range(1, 6))
FEV = date(2026, 2, 1)
DURANTE = datetime(2026, 2, 28, 23, 0, tzinfo=FUSO)  # já é março em UTC
DEPOIS = datetime(2026, 3, 1, 6, 0, tzinfo=FUSO)
MAIS_TARDE = datetime(2026, 3, 2, 6, 0, tzinfo=FUSO)
LISTAS = ("cotam_e_nao_vendem", "sem_cotacao", "sem_dado")


def cadastrar(
    engine: Engine, time: Time, nome: str, documento: str, quem: str = "davi", **extra: Any
) -> UUID:
    with engine.begin() as conn:
        return inserir_corretor(
            conn, time.tenant, time.ids[quem], nome,
            tipo="pj", nome=nome, documento=documento, **extra,
        )  # fmt: skip


def cotacoes(
    engine: Engine, time: Time, *linhas: tuple[str, str | None, int | None, datetime | None],
    incompleto: bool = False,
) -> None:  # fmt: skip
    """Cada linha: slug, CNPJ, total e data da leitura; sem total, a leitura falhou."""
    sql(
        engine,
        "INSERT INTO justos_cotacoes_meses(tenant_id,competencia,lida_em,incompleto)"
        " VALUES(:t,:m,:em,:i)",
        t=time.tenant, m=FEV, em=DEPOIS, i=incompleto,
    )  # fmt: skip
    for slug, documento, total, lida_em in linhas:
        sql(
            engine,
            "INSERT INTO justos_cotacoes(tenant_id,competencia,slug,documento,a_conferir,total,"
            "lida_em,falha) VALUES(:t,:m,:s,:d,:a,:n,:em,:f)",
            t=time.tenant, m=FEV, s=slug, d=documento, n=total, em=lida_em,
            a=None if documento else "sem_ligacao",
            f="tempo_esgotado" if total is None else None,
        )  # fmt: skip


def producao(
    engine: Engine, time: Time, *linhas: tuple[str, int], quando: datetime = DEPOIS
) -> None:
    sql(
        engine,
        "INSERT INTO justos_corretoras_meses(tenant_id,competencia,atualizado_em)"
        " VALUES(:t,:m,:em)",
        t=time.tenant, m=FEV, em=quando,
    )  # fmt: skip
    for documento, quantidade in linhas:
        sql(
            engine,
            "INSERT INTO justos_corretoras(tenant_id,competencia,documento,premio_centavos,"
            "quantidade) VALUES(:t,:m,:d,1000,:q)",
            t=time.tenant, m=FEV, d=documento, q=quantidade,
        )  # fmt: skip


def ler(time: Time, quem: str, mes: date = FEV) -> Any:
    r = time.cliente(quem).get("/justos/cotacoes", params={"competencia": str(mes)})
    assert r.status_code == 200, r.text
    return r.json()


def nomes(resposta: Any) -> dict[str, list[str]]:
    return {lista: [i["nome"] for i in resposta[lista]] for lista in LISTAS}


def test_soma_os_slugs_do_cnpj_antes_da_taxa_e_separa_as_listas(
    time_a: Time, owner_engine: Engine
) -> None:
    a = cadastrar(owner_engine, time_a, "Alfa", A)
    for nome, documento in (("Beta", B), ("Gama", C), ("Delta", D)):
        cadastrar(owner_engine, time_a, nome, documento)
    # Parceria encerrada sem movimento não é cobrada em lista nenhuma.
    cadastrar(owner_engine, time_a, "Encerrada", E, etapa="encerrado")
    cotacoes(
        owner_engine, time_a,
        ("alfa-1", A, 30, MAIS_TARDE), ("alfa-2", A, 10, DEPOIS), ("beta", B, 7, DEPOIS),
        ("gama", C, 0, DEPOIS), ("solta", None, 9, DEPOIS), ("encerrada", E, 0, DEPOIS),
    )  # fmt: skip
    producao(owner_engine, time_a, (A, 5))
    r = ler(time_a, "editor", date(2026, 2, 17))  # qualquer dia vale pelo mês
    assert (r["competencia"], r["completo"]) == ("2026-02-01", True)
    assert "com repetição" in r["regra"]
    alfa = r["itens"][0]
    assert datetime.fromisoformat(alfa.pop("lida_em")) == DEPOIS  # a mais antiga das somadas
    assert alfa == {
        "corretor_id": str(a),
        "nome": "Alfa",
        "cotacoes": 40,
        "emitidas": 5,
        "conversao_bp": 1250,
    }
    assert [(i["nome"], i["cotacoes"], i["emitidas"], i["conversao_bp"]) for i in r["itens"]] == [
        ("Alfa", 40, 5, 1250),
        ("Beta", 7, 0, 0),
        ("Gama", 0, 0, None),  # sem cotação não há taxa
        ("Delta", None, 0, None),
    ]
    assert nomes(r) == {
        "cotam_e_nao_vendem": ["Beta"],
        "sem_cotacao": ["Gama"],
        "sem_dado": ["Delta"],
    }


def test_mes_incompleto_ou_sem_leitura_vira_sem_dado(time_a: Time, owner_engine: Engine) -> None:
    for nome, documento in (("Alfa", A), ("Beta", B), ("Gama", C)):
        cadastrar(owner_engine, time_a, nome, documento)
    todas = {"cotam_e_nao_vendem": [], "sem_cotacao": [], "sem_dado": ["Alfa", "Beta", "Gama"]}
    r = ler(time_a, "editor")  # nada lido
    assert r["completo"] is False and nomes(r) == todas
    assert {(i["cotacoes"], i["emitidas"], i["lida_em"]) for i in r["itens"]} == {
        (None, None, None)
    }
    # Um dos slugs da Alfa nunca foi lido: a soma parcial não vale.
    cotacoes(
        owner_engine, time_a,
        ("alfa-1", A, 4, DEPOIS), ("alfa-2", A, None, None), ("beta", B, 3, DEPOIS),
        ("gama", C, 0, DEPOIS), incompleto=True,
    )  # fmt: skip
    producao(owner_engine, time_a, (B, 1))
    r = ler(time_a, "editor")
    assert r["completo"] is False
    assert {i["nome"]: (i["cotacoes"], i["conversao_bp"]) for i in r["itens"]} == {
        "Alfa": (None, None),
        "Beta": (3, None),
        "Gama": (0, None),
    }
    assert {k: sorted(v) for k, v in nomes(r).items()} == todas


@pytest.mark.parametrize("quando", [None, DURANTE])
def test_producao_ausente_ou_lida_antes_do_fim_deixa_o_mes_incompleto(
    time_a: Time, owner_engine: Engine, quando: datetime | None
) -> None:
    cadastrar(owner_engine, time_a, "Alfa", A)
    cotacoes(owner_engine, time_a, ("alfa", A, 3, DEPOIS))
    if quando:
        producao(owner_engine, time_a, quando=quando)
    r = ler(time_a, "editor")
    assert r["completo"] is False
    assert nomes(r) == {"cotam_e_nao_vendem": [], "sem_cotacao": [], "sem_dado": ["Alfa"]}
    # Sem o detalhe da produção, "não emitiu" não foi lido: não é zero.
    assert r["itens"][0]["emitidas"] == (0 if quando else None)


def test_comercial_so_recebe_a_propria_carteira(time_a: Time, owner_engine: Engine) -> None:
    cadastrar(owner_engine, time_a, "Alfa", A)
    cadastrar(owner_engine, time_a, "Beta", B, quem="lia")
    cadastrar(owner_engine, time_a, "Gama", C, quem="lia")  # sem leitura: também não vaza
    cotacoes(owner_engine, time_a, ("alfa", A, 3, DEPOIS), ("beta", B, 4, DEPOIS))
    producao(owner_engine, time_a, (A, 1), (B, 2))
    r = ler(time_a, "davi")
    assert [(i["nome"], i["cotacoes"], i["emitidas"]) for i in r["itens"]] == [("Alfa", 3, 1)]
    assert nomes(r) == {lista: [] for lista in LISTAS}
    for quem in ("editor", "lia"):  # gestores
        assert [i["nome"] for i in ler(time_a, quem)["itens"]] == ["Beta", "Alfa", "Gama"]


def test_mesma_permissao_da_rota_por_corretora(time_a: Time, owner_engine: Engine) -> None:
    a = cadastrar(owner_engine, time_a, "Alfa", A)
    externo = criar_usuario(
        owner_engine, time_a.tenant, "externo@exemplo.test", "corretor", corretor_id=a
    )
    criar_usuario(owner_engine, time_a.tenant, "adm@exemplo.test", "administrativo")
    criar_usuario(owner_engine, time_a.tenant, "adm2@exemplo.test", "administrativo")
    assert vincular("adm2@exemplo.test", "--editor", "on") == 0
    corretor = novo_cliente()
    corretor.cookies.set(nome_cookie(), criar_sessao(owner_engine, time_a.tenant, externo))
    for cliente, esperado in (
        (novo_cliente(), 401),
        (corretor, 403),
        (time_a.cliente("gestor"), 403),  # sem acesso às metas
        (logar(novo_cliente(), "adm@exemplo.test"), 403),
        (logar(novo_cliente(), "adm2@exemplo.test"), 200),
        (time_a.cliente("editor"), 200),
        (time_a.cliente("davi"), 200),
    ):
        for rota in ("/justos/corretoras", "/justos/cotacoes"):
            assert cliente.get(rota, params={"competencia": str(FEV)}).status_code == esperado


def test_isolamento_entre_inquilinos(time_a: Time, time_b: Time, owner_engine: Engine) -> None:
    for time, nome, total in ((time_a, "Alfa", 3), (time_b, "Outra", 8)):
        cadastrar(owner_engine, time, nome, A)  # o mesmo CNPJ nos dois
        cotacoes(owner_engine, time, ("alfa", A, total, DEPOIS))
        producao(owner_engine, time, (A, 1))
    for time, nome, total in ((time_a, "Alfa", 3), (time_b, "Outra", 8)):
        for quem in ("editor", "davi"):
            itens = ler(time, quem)["itens"]
            assert [(i["nome"], i["cotacoes"], i["emitidas"]) for i in itens] == [(nome, total, 1)]
