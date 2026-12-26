# ruff: noqa: F811, E402
"""Cotações da Justos gravadas por corretora e mês (#564): só dados fictícios, PostgreSQL com
RLS."""

import os
import subprocess
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos.coletor import FUSO, PESSOA_FISICA
from app.justos.cotacoes import Leitura, gravar_cotacoes, lidas_sem_falha
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto, gerar_cnpj, inserir_corretor
from tests.test_justos_db import sql
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401

A, B = (gerar_cnpj(f"{n}0000000000{n}"[:12]) for n in (1, 2))
FEV = date(2026, 2, 1)
TABELAS = ("justos_cotacoes", "justos_cotacoes_meses")


def semear(engine: Engine, time: Time, *linhas: tuple[str, str | None, int]) -> None:
    sql(
        engine,
        "INSERT INTO justos_cotacoes_meses(tenant_id,competencia,lida_em,incompleto,"
        "tem_sem_ligacao) VALUES(:t,:m,now(),false,:l)",
        t=time.tenant,
        m=FEV,
        l=any(documento is None for _, documento, _ in linhas),
    )
    for slug, documento, total in linhas:
        sql(
            engine,
            "INSERT INTO justos_cotacoes(tenant_id,competencia,slug,documento,a_conferir,total,"
            "lida_em) VALUES(:t,:m,:s,:d,:a,:n,now())",
            t=time.tenant,
            m=FEV,
            s=slug,
            d=documento,
            a=None if documento else "sem_ligacao",
            n=total,
        )


def visiveis(app_engine: Engine, owner_engine: Engine, time: Time, quem: str) -> list[str]:
    token = criar_sessao(owner_engine, time.tenant, time.ids[quem])
    with app_engine.begin() as conn:
        contexto(conn, time.tenant, token)
        return list(conn.execute(text("SELECT slug FROM justos_cotacoes ORDER BY slug")).scalars())


def test_isolamento_entre_inquilinos_e_so_leitura(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine
) -> None:
    semear(owner_engine, time_a, ("alfa", A, 5))
    semear(owner_engine, time_b, ("beta", A, 7))
    for time, slug in ((time_a, "alfa"), (time_b, "beta")):
        assert visiveis(app_engine, owner_engine, time, "editor") == [slug]
        token = criar_sessao(owner_engine, time.tenant, time.ids["editor"])
        with app_engine.begin() as conn:
            contexto(conn, time.tenant, token)
            for tabela in TABELAS:
                donos = conn.execute(text(f"SELECT tenant_id FROM {tabela}")).scalars()
                assert list(donos) == [time.tenant]
    with app_engine.begin() as conn:  # sem sessão não há papel
        contexto(conn, time_a.tenant, None)
        for tabela in TABELAS:
            assert conn.execute(text(f"SELECT count(*) FROM {tabela}")).scalar_one() == 0
    grants = sql(
        owner_engine,
        "SELECT r,t,p FROM unnest(ARRAY['crm_app','crm_auth','crm_publico']) r,"
        " unnest(CAST(:t AS text[])) t,"
        " unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) p"
        " WHERE has_table_privilege(r,t,p)",
        t=list(TABELAS),
    )
    assert {tuple(g) for g in grants} == {("crm_app", t, "SELECT") for t in TABELAS}


def test_comercial_so_ve_a_propria_carteira(
    time_a: Time, app_engine: Engine, owner_engine: Engine
) -> None:
    with owner_engine.begin() as conn:
        for quem, documento in (("davi", A), ("lia", B)):
            inserir_corretor(
                conn, time_a.tenant, time_a.ids[quem], quem, tipo="pj", documento=documento
            )
    semear(owner_engine, time_a, ("alfa", A, 5), ("beta", B, 7), ("sem-ligacao", None, 9))
    assert visiveis(app_engine, owner_engine, time_a, "davi") == ["alfa"]
    assert visiveis(app_engine, owner_engine, time_a, "gestor") == ["alfa", "beta", "sem-ligacao"]


INCOERENTES = (
    "total=NULL",  # sem contagem e sem falha
    "total=-1",
    "mensais=1",  # divisão pela metade
    "mensais=1, anuais=1",  # não soma o total
    "documento=NULL",  # sem ligação e sem motivo
    "a_conferir='sem_ligacao'",  # ligada e a conferir
    "falha='Texto livre'",
)


def test_banco_recusa_linha_incoerente(time_a: Time, owner_engine: Engine) -> None:
    semear(owner_engine, time_a, ("alfa", A, 5))
    for mudanca in INCOERENTES:  # um teste só: preparar o banco custa segundos
        with pytest.raises(DBAPIError, match="violates check constraint"):
            sql(owner_engine, f"UPDATE justos_cotacoes SET {mudanca}")
            pytest.fail(f"o banco aceitou {mudanca}")
    with pytest.raises(DBAPIError, match="violates check constraint"):
        sql(owner_engine, "UPDATE justos_cotacoes_meses SET competencia='2026-02-02'")


def test_migracao_desce_e_sobe(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def alembic(*args: str, recusa: str = "") -> None:
        raiz = Path(__file__).resolve().parents[1]
        r = subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)
        assert (r.returncode != 0) is bool(recusa) and recusa in r.stderr, r.stderr

    semear(owner_engine, time_a, ("alfa", A, 5))
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    alembic("downgrade", "0115", recusa="0118 recusado")
    assert sql(owner_engine, "SELECT total FROM justos_cotacoes")[0].total == 5
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    try:
        alembic("downgrade", "0115")
        for tabela in TABELAS:
            assert sql(owner_engine, "SELECT to_regclass(:t)", t=tabela)[0][0] is None
    finally:
        alembic("upgrade", "head")
    semear(owner_engine, time_a, ("alfa", A, 5))


DURANTE = datetime(2026, 2, 28, 23, 0, tzinfo=FUSO)  # já é março em UTC
DEPOIS = datetime(2026, 3, 1, 6, 0, tzinfo=FUSO)
MAIS_TARDE = datetime(2026, 3, 2, 6, 0, tzinfo=FUSO)
LIGADAS = (("alfa", A), ("beta", B))


def gravar(
    engine: Engine,
    time: Time,
    *leituras: Leitura,
    ligacoes: Iterable[tuple[str, str | None]] = LIGADAS,
    quando: datetime = DEPOIS,
) -> bool:
    with Session(engine) as db, db.begin():
        return gravar_cotacoes(db, time.tenant, FEV, leituras, ligacoes, quando)


def guardadas(engine: Engine, time: Time) -> dict[str, tuple[Any, ...]]:
    linhas = sql(
        engine,
        "SELECT slug,documento,a_conferir,total,mensais,anuais,falha FROM justos_cotacoes"
        " WHERE tenant_id=:t AND competencia=:m",
        t=time.tenant,
        m=FEV,
    )
    return {r[0]: tuple(r[1:]) for r in linhas}


def mes_incompleto(engine: Engine, time: Time) -> bool:
    [linha] = sql(
        engine, "SELECT incompleto FROM justos_cotacoes_meses WHERE tenant_id=:t", t=time.tenant
    )
    return bool(linha[0])


def test_reler_o_mes_atualiza_sem_duplicar_nem_tocar_outro_inquilino(
    time_a: Time, time_b: Time, owner_engine: Engine
) -> None:
    assert gravar(owner_engine, time_b, Leitura("alfa", 99)) is False
    # No último dia o mês ainda não acabou, mesmo já sendo março em UTC.
    assert gravar(owner_engine, time_a, Leitura("alfa", 5, 3, 2), quando=DURANTE) is True
    assert mes_incompleto(owner_engine, time_a) is True
    assert gravar(owner_engine, time_a, Leitura("alfa", 8), Leitura("beta", 0, 0, 0)) is False
    assert mes_incompleto(owner_engine, time_a) is False
    assert guardadas(owner_engine, time_a) == {
        "alfa": (A, None, 8, None, None, None),
        "beta": (B, None, 0, 0, 0, None),
    }
    assert guardadas(owner_engine, time_b) == {"alfa": (A, None, 99, None, None, None)}


def test_falha_guarda_o_que_havia_e_deixa_o_mes_incompleto(
    time_a: Time, owner_engine: Engine
) -> None:
    gravar(owner_engine, time_a, Leitura("alfa", 5, 3, 2))
    falha = "tempo_esgotado"
    lidas = Leitura("alfa", falha=falha), Leitura("beta", falha=falha)
    assert gravar(owner_engine, time_a, *lidas, quando=MAIS_TARDE) is True
    assert guardadas(owner_engine, time_a) == {
        "alfa": (A, None, 5, 3, 2, falha),
        "beta": (B, None, None, None, None, falha),  # nunca lida: sem total, nunca zero
    }
    datas = dict(map(tuple, sql(owner_engine, "SELECT slug,lida_em FROM justos_cotacoes")))
    assert datas == {"alfa": DEPOIS, "beta": None}  # a data é a do total guardado
    # Só a que faltava foi relida: a outra ainda tem falha.
    assert gravar(owner_engine, time_a, Leitura("beta", 1)) is True
    assert gravar(owner_engine, time_a, Leitura("alfa", 6)) is False


def test_lidas_sem_falha_deixa_de_fora_o_que_a_carga_precisa_reler(
    time_a: Time, time_b: Time, owner_engine: Engine
) -> None:
    gravar(owner_engine, time_b, Leitura("alheia", 1))
    gravar(owner_engine, time_a, Leitura("alfa", 5), Leitura("beta", 1))
    falhas = Leitura("beta", falha="erro_portal"), Leitura("gama", falha="teto_da_rodada")
    gravar(owner_engine, time_a, *falhas, quando=MAIS_TARDE)
    with Session(owner_engine) as db:
        assert lidas_sem_falha(db, time_a.tenant, [FEV]) == {(FEV, "alfa"): DEPOIS}
        assert lidas_sem_falha(db, time_a.tenant, [date(2026, 1, 1)]) == {}


def test_corretora_lida_so_durante_o_mes_segura_a_taxa(time_a: Time, owner_engine: Engine) -> None:
    gravar(owner_engine, time_a, Leitura("alfa", 5), quando=DURANTE)
    assert gravar(owner_engine, time_a, Leitura("beta", 1)) is True


def test_sem_leitura_nada_e_gravado(time_a: Time, owner_engine: Engine) -> None:
    assert gravar(owner_engine, time_a) is True
    assert sql(owner_engine, "SELECT 1 FROM justos_cotacoes_meses") == []


def test_sem_ligacao_segura_fica_a_conferir(time_a: Time, owner_engine: Engine) -> None:
    slugs = ("ligada", "sem-producao", "sem-documento", "invalida", "duas", "pf", "mista")
    ligacoes = [
        ("ligada", A),
        ("ligada", A),
        ("ligada", None),  # linha sem documento não desfaz a prova
        ("sem-documento", None),
        ("invalida", "11222333000180"),
        ("duas", A),
        ("duas", B),
        ("pf", PESSOA_FISICA),
        ("mista", A),
        ("mista", PESSOA_FISICA),
    ]
    gravar(owner_engine, time_a, *(Leitura(s, 1) for s in slugs), ligacoes=ligacoes)
    assert {s: v[:2] for s, v in guardadas(owner_engine, time_a).items()} == {
        "ligada": (A, None),
        "sem-producao": (None, "sem_ligacao"),
        "sem-documento": (None, "sem_ligacao"),
        "invalida": (None, "sem_ligacao"),
        "duas": (None, "mais_de_um_documento"),
        "pf": (None, "pessoa_fisica"),
        "mista": (None, "mais_de_um_documento"),
    }


def test_mes_guarda_se_ha_cadastro_sem_ligacao(time_a: Time, owner_engine: Engine) -> None:
    def tem(*ligacoes: tuple[str, str | None]) -> bool:
        gravar(owner_engine, time_a, Leitura("alfa", 1), Leitura("beta", 1), ligacoes=ligacoes)
        [linha] = sql(owner_engine, "SELECT tem_sem_ligacao FROM justos_cotacoes_meses")
        return bool(linha[0])

    assert tem(("alfa", A)) is True
    assert tem(("beta", A), ("beta", B)) is True  # dois CNPJs: também não se sabe de quem é
    assert tem(("beta", PESSOA_FISICA)) is False  # pessoa física nunca se liga
    assert tem(("beta", B)) is False


def test_cadastro_solto_so_avisa_com_cotacao_ou_sem_leitura(
    time_a: Time, owner_engine: Engine
) -> None:
    for leitura, avisa in (
        (Leitura("solta", falha="erro_portal"), True),  # nunca lida
        (Leitura("solta", 0), False),
        (Leitura("solta", 2), True),
    ):
        gravar(owner_engine, time_a, Leitura("alfa", 1), leitura)
        [linha] = sql(owner_engine, "SELECT tem_sem_ligacao FROM justos_cotacoes_meses")
        assert linha[0] is avisa


def test_ligacao_provada_so_muda_com_outra_prova(time_a: Time, owner_engine: Engine) -> None:
    def ligar(*ligacoes: tuple[str, str | None]) -> tuple[Any, ...]:
        gravar(owner_engine, time_a, Leitura("alfa", 1), ligacoes=ligacoes)
        return guardadas(owner_engine, time_a)["alfa"][:2]

    assert ligar() == (None, "sem_ligacao")
    assert ligar(("alfa", A)) == (A, None)
    assert ligar() == (A, None)
    assert ligar(("alfa", A), ("alfa", B)) == (None, "mais_de_um_documento")
    assert ligar() == (None, "mais_de_um_documento")
    assert ligar(("alfa", B)) == (B, None)
