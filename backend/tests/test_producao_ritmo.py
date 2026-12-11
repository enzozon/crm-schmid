"""Ritmo da meta do mês (spec 023). Só dados fictícios."""

import uuid
from datetime import date

import pytest
from sqlalchemy import Engine, text

import tests.test_producao_db as db
from app.base_corretores.dias_uteis import feriados
from app.producao.ritmo import calcular, uteis
from tests.conftest import novo_cliente
from tests.test_producao_api import BASE, entrar
from tests.test_producao_db import Pessoa
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import equipe as equipe

# set/2026: 7/9 (nacional) e 8/9 (aniversário de Vitória) caem em seg e ter -> 20 dias úteis
SET = date(2026, 9, 10)


def test_dias_uteis_descontam_feriado_de_vitoria() -> None:
    assert date(2026, 9, 8) in feriados(2026)
    assert len(uteis(date(2026, 9, 1), date(2026, 9, 30))) == 20


def test_esperado_diferenca_e_selo_atras() -> None:
    r = calcular({"total": (500, 2000)}, SET)
    assert r is not None
    assert (r.dias_uteis_mes, r.dias_uteis_ate_ref, r.dias_uteis_restantes) == (20, 6, 14)
    t = r.linhas[0]
    assert t.esperado == pytest.approx(600)
    assert t.diferenca == pytest.approx(-100)
    assert t.diferenca_pct == pytest.approx(-100 / 6)
    assert t.pct_atingido == pytest.approx(25)
    assert t.selo == "atras"


def test_selo_a_frente() -> None:
    r = calcular({"total": (700, 2000)}, SET)
    assert r is not None and r.linhas[0].selo == "a_frente"


def test_falta_por_dia_e_semana_com_semana_atual_parcial() -> None:
    r = calcular({"total": (500, 2000)}, SET)
    assert r is not None
    t = r.linhas[0]
    assert t.falta_por_dia == pytest.approx(1500 / 14)
    assert [(w.inicio, w.fim, w.dias_uteis) for w in t.semanas] == [
        (date(2026, 9, 11), date(2026, 9, 11), 1),
        (date(2026, 9, 14), date(2026, 9, 18), 5),
        (date(2026, 9, 21), date(2026, 9, 25), 5),
        (date(2026, 9, 28), date(2026, 9, 30), 3),
    ]
    assert [w.valor for w in t.semanas] == pytest.approx(
        [1500 / 14, 1500 * 5 / 14, 1500 * 5 / 14, 1500 * 3 / 14]
    )
    assert sum(w.valor for w in t.semanas) == pytest.approx(1500)


def test_meta_batida_sem_falta() -> None:
    r = calcular({"total": (2500, 2000)}, SET)
    assert r is not None
    t = r.linhas[0]
    assert (t.selo, t.falta_por_dia, t.semanas) == ("meta_atingida", None, [])


def test_ref_no_ultimo_dia_util_sem_divisao_por_zero() -> None:
    r = calcular({"total": (500, 2000)}, date(2026, 9, 30))
    assert r is not None and r.dias_uteis_restantes == 0
    t = r.linhas[0]
    assert (t.falta_por_dia, t.semanas, t.selo) == (None, [], "atras")


@pytest.mark.parametrize("obj", [0, -5])
def test_objetivo_zero_ou_ausente(obj: float) -> None:
    assert calcular({"total": (500, obj)}, SET) is None
    assert calcular({}, SET) is None
    r = calcular({"total": (500, 2000), "auto": (10, obj)}, SET)
    assert r is not None and [x.produto for x in r.linhas] == ["total"]


def grupo_mes(
    app_engine: Engine, gestor: Pessoa, ref: date, valores: dict[str, tuple[float, float]]
) -> None:
    with app_engine.begin() as conn:
        db.entrar(conn, gestor)
        importacao = db.nova_previa(conn, "mapa_pdf", ref)
        for produto, (realizado, objetivo) in valores.items():
            conn.execute(
                text(
                    "INSERT INTO producao_grupo (tenant_id, importacao_id, produto, periodo,"
                    " realizado, objetivo) VALUES (app_current_tenant(), :i,"
                    " CAST(:p AS produto_producao), 'mes', :r, :o)"
                ),
                {"i": importacao, "p": produto, "r": realizado, "o": objetivo},
            )
        db.preparar(conn, importacao)
        db.publicar(conn, importacao, motivo="Conferência sintética")


@pytest.mark.parametrize("papel", ["gestor", "administrativo", "comercial"])
def test_visao_geral_traz_ritmo_do_grupo_inclusive_na_carteira(
    equipe: dict[str, Pessoa], app_engine: Engine, papel: str
) -> None:
    grupo_mes(
        app_engine,
        equipe["gestor"],
        SET,
        {"total": (500, 2000), "auto": (300, 1000), "residencial": (200, 1000)},
    )
    with novo_cliente() as cliente:
        entrar(cliente, equipe[papel])
        dados = cliente.get(f"{BASE}/visao-geral", params={"periodo": "ano"}).json()
    assert dados["escopo"] == ("carteira" if papel == "comercial" else "grupo")
    ritmo = dados["ritmo_meta"]
    assert ritmo["referencia"] == "2026-09-10"
    assert [x["produto"] for x in ritmo["linhas"]] == ["total", "auto", "residencial"]
    assert ritmo["linhas"][0]["selo"] == "atras"


def test_visao_geral_sem_objetivo_nao_traz_ritmo(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    grupo_mes(app_engine, equipe["gestor"], SET, {"total": (500, 0)})
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        assert cliente.get(f"{BASE}/visao-geral").json()["ritmo_meta"] is None


def test_funcao_grupo_mes_so_do_tenant_e_so_do_interno(
    equipe: dict[str, Pessoa],
    corretores: dict[str, uuid.UUID],
    owner_engine: Engine,
    app_engine: Engine,
) -> None:
    grupo_mes(app_engine, equipe["gestor"], SET, {"total": (500, 2000), "auto": (300, 1000)})
    corretor = Pessoa(
        owner_engine, equipe["gestor"].tenant, "portal@exemplo.test", "corretor", corretores["x"]
    )
    sql = text("SELECT produto, realizado, objetivo FROM producao_grupo_mes(:ref)")

    def le(pessoa: Pessoa) -> list[tuple[str, float, float]]:
        with app_engine.begin() as conn:
            db.entrar(conn, pessoa)
            return sorted((r[0], float(r[1]), float(r[2])) for r in conn.execute(sql, {"ref": SET}))

    esperado = [("auto", 300.0, 1000.0), ("total", 500.0, 2000.0)]
    assert le(equipe["comercial"]) == esperado
    assert le(equipe["administrativo"]) == esperado
    assert le(equipe["gestor_t2"]) == []  # outro tenant
    assert le(corretor) == []  # papel fora do _interno
    with app_engine.begin() as conn:
        db.entrar(conn, equipe["comercial"])
        # a tabela continua fechada ao comercial: só a função expõe os agregados
        assert conn.execute(text("SELECT count(*) FROM producao_grupo")).scalar_one() == 0
