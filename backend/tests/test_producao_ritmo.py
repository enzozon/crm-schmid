"""Ritmo da meta do mês (spec 023). Só dados fictícios."""

import uuid
from collections.abc import Mapping
from datetime import date

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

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
    assert t.falta_por_dia == 107.14  # 1500 / 14, arredondado a centavo
    assert [(w.inicio, w.fim, w.dias_uteis) for w in t.semanas] == [
        (date(2026, 9, 11), date(2026, 9, 11), 1),
        (date(2026, 9, 14), date(2026, 9, 18), 5),
        (date(2026, 9, 21), date(2026, 9, 25), 5),
        (date(2026, 9, 28), date(2026, 9, 30), 3),
    ]
    # centavos truncados por semana; o resto vai para a última
    assert [w.valor for w in t.semanas] == [107.14, 535.71, 535.71, 321.44]
    assert sum(round(w.valor * 100) for w in t.semanas) == 150000


def test_valores_em_centavos_e_semanas_somam_a_falta() -> None:
    r = calcular({"total": (333.336, 1000.0)}, SET)
    assert r is not None
    t = r.linhas[0]
    for v in (t.realizado, t.objetivo, t.esperado, t.diferenca, t.falta_por_dia):
        assert v is not None and v == round(v, 2)
    assert (t.realizado, t.esperado, t.diferenca, t.falta_por_dia) == (333.34, 300.0, 33.34, 47.62)
    assert [w.valor for w in t.semanas] == [47.61, 238.09, 238.09, 142.87]
    assert sum(round(w.valor * 100) for w in t.semanas) == 66666  # 1000,00 - 333,34


def test_empate_exato_em_centavos() -> None:
    quase = 0.7 - 0.4  # 0.29999999999999993 em float
    r = calcular({"total": (quase, 1.0)}, SET)  # esperado 1.0 * 6/20 = 0.30
    assert r is not None
    t = r.linhas[0]
    assert (t.esperado, t.diferenca, t.selo) == (0.3, 0.0, "a_frente")
    r = calcular({"total": (quase, 0.3)}, SET)
    assert r is not None
    t = r.linhas[0]
    assert (t.selo, t.falta_por_dia, t.semanas) == ("meta_atingida", None, [])


@pytest.mark.parametrize(
    "ref",
    [date(2026, 8, 1), date(2027, 1, 1), date(2027, 1, 3)],
    ids=["sabado-dia-1", "feriado-dia-1", "domingo-apos-feriado"],
)
def test_ref_antes_do_primeiro_dia_util_fica_sem_base(ref: date) -> None:
    r = calcular({"total": (500, 2000)}, ref)
    assert r is not None and r.dias_uteis_ate_ref == 0
    t = r.linhas[0]
    assert (t.esperado, t.diferenca_pct, t.selo) == (0.0, 0.0, "sem_base")
    assert sum(round(w.valor * 100) for w in t.semanas) == 150000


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
    app_engine: Engine,
    gestor: Pessoa,
    ref: date,
    valores: Mapping[str, tuple[float | None, ...]],
    fonte: str = "mapa_pdf",
) -> None:
    """`valores`: produto -> (realizado, objetivo[, pct_real_obj])."""
    with app_engine.begin() as conn:
        db.entrar(conn, gestor)
        importacao = db.nova_previa(conn, fonte, ref)
        for produto, (realizado, objetivo, *pct) in valores.items():
            conn.execute(
                text(
                    "INSERT INTO producao_grupo (tenant_id, importacao_id, produto, periodo,"
                    " realizado, objetivo, pct_real_obj) VALUES (app_current_tenant(), :i,"
                    " CAST(:p AS produto_producao), 'mes', :r, :o, :pct)"
                ),
                {
                    "i": importacao,
                    "p": produto,
                    "r": realizado,
                    "o": objetivo,
                    "pct": pct[0] if pct else None,
                },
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


def grupo_mes_lido(app_engine: Engine, gestor: Pessoa) -> dict[str, tuple[float, float | None]]:
    with app_engine.begin() as conn:
        db.entrar(conn, gestor)
        linhas = conn.execute(
            text("SELECT produto, realizado, objetivo FROM producao_grupo_mes(:ref)"), {"ref": SET}
        )
        return {r[0]: (float(r[1]), None if r[2] is None else float(r[2])) for r in linhas}


def test_bi_sem_objetivo_deriva_do_pct_real_obj(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    # export do Power BI: realizado e % Real/Obj, sem coluna de objetivo
    valores = {"total": (500, None, 25), "auto": (100, None, 30)}
    grupo_mes(app_engine, equipe["gestor"], SET, valores, fonte="bi_xlsx")
    assert grupo_mes_lido(app_engine, equipe["gestor"]) == {
        "total": (500.0, 2000.0),
        "auto": (100.0, 333.33),  # 100 / 30 * 100, arredondado a centavos
    }
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        ritmo = cliente.get(f"{BASE}/visao-geral").json()["ritmo_meta"]
    assert ritmo is not None
    assert [(x["produto"], x["objetivo"]) for x in ritmo["linhas"]] == [
        ("total", 2000.0),
        ("auto", 333.33),
    ]


@pytest.mark.parametrize("pct", [0, None, -5, 0.5, float("nan")])
def test_bi_sem_objetivo_e_pct_abaixo_de_1_ou_nan_nao_deriva(
    equipe: dict[str, Pessoa], app_engine: Engine, pct: float | None
) -> None:
    grupo_mes(app_engine, equipe["gestor"], SET, {"total": (500, None, pct)}, fonte="bi_xlsx")
    assert grupo_mes_lido(app_engine, equipe["gestor"]) == {"total": (500.0, None)}
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        assert cliente.get(f"{BASE}/visao-geral").json()["ritmo_meta"] is None


def test_objetivo_explicito_do_mapa_vence_o_derivado_do_bi(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    grupo_mes(app_engine, equipe["gestor"], SET, {"total": (600, None, 25)}, fonte="bi_xlsx")
    grupo_mes(app_engine, equipe["gestor"], SET, {"total": (500, 3000)})
    assert grupo_mes_lido(app_engine, equipe["gestor"]) == {"total": (500.0, 3000.0)}


def test_bi_com_realizado_nulo_nao_chega_a_funcao(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    # `producao_grupo.realizado` é NOT NULL: a derivação nunca vê realizado nulo com pct > 0
    with pytest.raises(IntegrityError, match="realizado"):
        grupo_mes(app_engine, equipe["gestor"], SET, {"total": (None, None, 25)}, fonte="bi_xlsx")
    assert grupo_mes_lido(app_engine, equipe["gestor"]) == {}


def test_mapa_sem_objetivo_cede_a_linha_inteira_do_bi(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    # par de uma só fonte: a linha com objetivo utilizável vence, nunca 500 do mapa com 2400 do BI
    grupo_mes(app_engine, equipe["gestor"], SET, {"total": (600, None, 25)}, fonte="bi_xlsx")
    grupo_mes(app_engine, equipe["gestor"], SET, {"total": (500, None)})
    assert grupo_mes_lido(app_engine, equipe["gestor"]) == {"total": (600.0, 2400.0)}


def test_sem_objetivo_utilizavel_fica_o_mapa_sem_objetivo(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    grupo_mes(app_engine, equipe["gestor"], SET, {"total": (600, None, 0.5)}, fonte="bi_xlsx")
    grupo_mes(app_engine, equipe["gestor"], SET, {"total": (500, None)})
    assert grupo_mes_lido(app_engine, equipe["gestor"]) == {"total": (500.0, None)}
