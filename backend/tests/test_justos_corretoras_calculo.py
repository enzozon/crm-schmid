from datetime import date
from uuid import UUID

import pytest

from app.justos.corretoras_calculo import (
    Apolices,
    fechado,
    insights,
    insights_cancelamento,
    meses_comparacao,
    participacao,
    situacao,
    variacao,
)

JAN, FEV, MAR, ABR = (date(2026, mes, 1) for mes in range(1, 5))


def test_participacao() -> None:
    assert [participacao(a, 3) for a in (1, 2)] == [3333, 6667]
    assert participacao(1, 32) == 313
    assert participacao(1, 0) is None
    assert participacao(1, -1) is None


@pytest.mark.parametrize(
    ("a", "b", "gravada", "esperado", "delta"),
    [
        (10, None, False, "indisponivel", None),
        (10, None, True, "nova", None),
        (10, 0, True, "nova", None),
        (0, 10, True, "parou", -10000),
        (10, 10, True, "cresceu", 0),
        (8, 10, True, "caiu", -2000),
        (2, 3, True, "caiu", -3330),
        (4, 3, True, "cresceu", 3330),
        (0, 0, True, None, None),
    ],
)
def test_situacao(
    a: int, b: int | None, gravada: bool, esperado: str | None, delta: int | None
) -> None:
    assert situacao(a, b, base_gravada=gravada) == esperado
    assert variacao(a, b) == delta


def test_abertura_do_tenant_define_os_meses_da_comparacao() -> None:
    assert meses_comparacao(ABR, MAR) == (FEV, JAN)
    assert meses_comparacao(MAR, MAR) == (FEV, JAN)
    assert not fechado(MAR, MAR)
    assert fechado(FEV, MAR)
    assert meses_comparacao(JAN, MAR) == (JAN, None)
    assert meses_comparacao(JAN, JAN) == (None, None)


def test_insights_em_ordem_e_com_periodo() -> None:
    a, b, c, d = (UUID(int=i) for i in range(4))
    atual = {a: ("A", 400000), b: ("B", 100000), c: ("C", 100000)}
    base = {a: ("A", 100000), b: ("B", 100000), d: ("D", 200000)}
    frases = dict(insights(MAR, FEV, atual, base, 800000, 2, [JAN], [ABR], ABR))
    assert list(frases) == list("abcde")
    assert "02/2026 a 03/2026" in frases["a"] and "A (R$ 3.000,00)" in frases["a"]
    assert "D (R$ 2.000,00)" in frases["a"]
    assert frases["b"] == "1 corretora parou em 03/2026; em 02/2026 somava R$ 2.000,00."
    assert "75,0% de 03/2026" in frases["c"]
    assert (
        "2 corretoras ativas" in frases["d"]
        and "nos meses com detalhe (faltam 01/2026)" in frases["d"]
    )
    assert frases["e"] == "1 mês sem detalhe: 04/2026."
    assert [regra for regra, _ in insights(MAR, FEV, atual, base, None, None, [], [ABR], ABR)] == [
        "a",
        "e",
    ]
    assert insights(MAR, FEV, None, None, None, None, [], [], ABR) == []


def test_insights_de_cancelamento() -> None:
    alfa, beta, gama = (UUID(int=n) for n in (1, 2, 3))
    jan: dict[UUID | None, Apolices] = {
        alfa: Apolices("Alfa", 1000, 0),
        beta: Apolices("Beta", 1000, 500),
    }
    fev: dict[UUID | None, Apolices] = {
        alfa: Apolices("Alfa", 1000, 400),
        beta: Apolices("Beta", 1000, 100),
        gama: Apolices("Gama", 0, 50),  # sem emitida não há percentual, mas o aumento conta
        None: Apolices("", 1000, 50),
    }
    assert insights_cancelamento(FEV, JAN, {JAN: jan, FEV: fev}) == [
        (
            "f",
            "Cancelamento acima da média de 02/2026 (20,0%) em 1 corretora; maior: Alfa (40,0%).",
        ),
        (
            "g",
            "01/2026 a 02/2026: o cancelamento aumentou em 2 corretoras; "
            "maior aumento: Alfa (R$ 4,00).",
        ),
    ]
    assert [r for r, _ in insights_cancelamento(JAN, None, {JAN: jan})] == ["f"]
    igual: dict[UUID | None, Apolices] = {
        i: Apolices(n, 1000, 100) for i, n in ((alfa, "Alfa"), (beta, "Beta"))
    }
    assert insights_cancelamento(FEV, JAN, {JAN: igual, FEV: igual}) == []
    assert insights_cancelamento(None, None, {JAN: jan}) == []
    assert insights_cancelamento(FEV, JAN, {}) == []


def test_aumento_do_cancelamento_ignora_mes_anterior_negativo() -> None:
    alfa = UUID(int=1)
    jan: dict[UUID | None, Apolices] = {alfa: Apolices("Alfa", 1000, -5000)}
    fev: dict[UUID | None, Apolices] = {alfa: Apolices("Alfa", 1000, 100)}
    frases = dict(insights_cancelamento(FEV, JAN, {JAN: jan, FEV: fev}))
    assert frases["g"].endswith("maior aumento: Alfa (R$ 1,00).")
