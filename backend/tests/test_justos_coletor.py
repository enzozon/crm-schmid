"""Coletor da Justos (spec 046, entrega 1): só dados fictícios, sem rede e sem portal real."""

import json
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import Browser, Page, Route, sync_playwright

from app.cadastros import listas
from app.cadastros.listas import FalhaLista
from app.justos import coletor
from app.justos.coletor import Apuracao, apurar, extrato, meses_ate

HOJE = date(2026, 6, 15)
CNPJ = "11111111000191"  # fictício


def linha(
    apolice: str,
    premio: str,
    quando: str,
    parcela: tuple[int, int] | None = None,
    comissao: str | None = "1.00",
    corretora: str | None = CNPJ,
) -> dict[str, Any]:
    return {
        "tipo": "annual" if parcela else "monthly",
        "apolice": apolice,
        "premio": premio,
        "comissao": comissao,
        "movido_em": quando if "T" in quando else f"{quando}T12:00:00-03:00",
        "parcela": [str(parcela[0]), str(parcela[1])] if parcela else None,
        "corretora": corretora,
    }


def pagas(apolice: str, premio: str, quando: str, parcelas: int, **k: Any) -> list[dict[str, Any]]:
    """Todas as parcelas de uma anual cobradas; da 2 em diante o portal repete a data da emissão."""
    return [linha(apolice, premio, quando, (n, parcelas), **k) for n in range(1, parcelas + 1)]


def bruto(mes: str, linhas: list[dict[str, Any]], /, **resumo: Any) -> dict[str, Any]:
    return {
        "linhas": linhas,
        "total": len(linhas),
        "resumo": {
            "mes": mes,
            "premio": str(sum(Decimal(li["premio"]) for li in linhas)),
            "comissao": str(sum(Decimal(li["comissao"] or 0) for li in linhas)),
            "provisorio": mes == "2026-06",
        }
        | resumo,
    }


def calcular(por_mes: dict[str, list[dict[str, Any]]]) -> Apuracao:
    extratos = [
        extrato(m, bruto(f"{m:%Y-%m}", por_mes.get(f"{m:%Y-%m}", []))) for m in meses_ate(HOJE)
    ]
    return apurar(extratos, HOJE)


def metas(a: Apuracao) -> dict[str, int]:
    return {d.date.isoformat(): d.premium_cents for d in a.dias}


def test_meses_desde_abril_de_2025() -> None:
    meses = meses_ate(date(2026, 1, 1))
    assert (meses[0], meses[-1], len(meses)) == (date(2025, 4, 1), date(2026, 1, 1), 10)


def test_anual_em_10_parcelas_conta_uma_vez() -> None:
    a = calcular(
        {
            "2026-01": [linha("a", "100.07", "2026-01-10", (1, 10))],
            "2026-02": [linha("a", "100.07", "2026-02-10", (2, 10))],
        }
    )
    assert metas(a) == {"2026-01-10": 100070}
    assert [m.premium_cents for m in a.meses[:2]] == [100070, 0]
    assert [m.movement_cents for m in a.meses[:2]] == [10007, 10007]
    assert [m.commission_panel_cents for m in a.meses[:2]] == [100, 100]


def test_anual_a_vista() -> None:
    a = calcular({"2026-03": [linha("a", "1234.56", "2026-03-02", (1, 1))]})
    assert metas(a) == {"2026-03-02": 123456}


def test_mensal_com_5_cobrancas_conta_so_a_primeira() -> None:
    a = calcular({f"2026-0{m}": [linha("m", f"{50 + m}.10", f"2026-0{m}-05")] for m in range(1, 6)})
    assert metas(a) == {"2026-01-05": 5110}
    assert [m.commission_panel_cents for m in a.meses] == [100] * 5 + [0]


def test_mensal_que_comecou_em_2025_nao_entra() -> None:
    a = calcular(
        {
            "2025-12": [linha("m", "50.00", "2025-12-05")],
            "2026-01": [linha("m", "50.00", "2026-01-05")],
        }
    )
    assert metas(a) == {}
    assert a.meses[0].movement_rows == 1


def test_estorno_reduz_comissao_e_nao_as_metas() -> None:
    a = calcular(
        {
            "2026-01": [
                linha("m", "-80.00", "2026-01-20", comissao="-8.00"),
                linha("m", "80.00", "2026-01-05", comissao="8.00"),
            ],
            "2026-02": [linha("m", "-80.00", "2026-02-05", comissao="-8.00")],
        }
    )
    assert metas(a) == {"2026-01-05": 8000}
    assert [m.commission_panel_cents for m in a.meses[:2]] == [0, -800]


def test_mensal_so_com_estorno_no_primeiro_mes_fica_pendente() -> None:
    a = calcular(
        {
            "2026-01": [linha("m", "-80.00", "2026-01-05")],
            "2026-02": [linha("m", "80.00", "2026-02-05")],
        }
    )
    assert metas(a) == {}
    assert a.mensais_sem_cobranca == 1


def test_renovacao_anual_conta_como_emissao_nova() -> None:
    a = calcular(
        {
            "2025-05": [linha("velha", "10.00", "2025-05-04", (1, 2))],
            "2026-05": [linha("nova", "20.00", "2026-05-04", (1, 2))],
        }
    )
    assert metas(a) == {"2026-05-04": 4000}


def test_anual_sem_parcela_1_so_e_pendencia_se_surgiu_em_2026() -> None:
    a = calcular(
        {
            "2025-04": [linha("antiga", "10.00", "2025-04-04", (7, 10))],
            "2026-01": [
                linha("antiga", "10.00", "2026-01-04", (8, 10)),
                linha("orfa", "10.00", "2026-01-04", (2, 10)),
                linha("boa", "10.00", "2026-01-04", (1, 1)),
            ],
            "2026-02": [linha("orfa", "10.00", "2026-02-04", (3, 10))],
        }
    )
    assert a.anuais_sem_parcela_1 == 1
    assert metas(a) == {"2026-01-04": 1000}


def test_virada_do_mes_no_fuso_de_sao_paulo() -> None:
    a = calcular(
        {
            "2026-01": [
                linha("ano-anterior", "10.00", "2026-01-01T02:59:59Z", (1, 1)),
                linha("a", "20.00", "2026-02-01T02:59:59Z", (1, 1)),
                linha("b", "30.00", "2026-02-01T03:00:00Z", (1, 1)),
            ]
        }
    )
    assert metas(a) == {"2026-01-31": 2000, "2026-02-01": 3000}
    assert [m.documents for m in a.meses[:2]] == [1, 1]
    assert a.dia_fora_do_extrato == 2


def test_parcela_1_repetida_recusa_mesmo_em_meses_diferentes() -> None:
    with pytest.raises(FalhaLista, match="^parcela_1_repetida$"):
        calcular(
            {
                "2025-06": [linha("a", "10.00", "2025-06-04", (1, 10))],
                "2026-01": [linha("a", "10.00", "2026-01-04", (1, 10))],
            }
        )


def test_estorno_anual_da_mesma_parcela_no_mesmo_mes() -> None:
    venda = linha("a", "100.00", "2026-01-10", (1, 10), "7.00")
    estorno = linha("a", "-100.00", "2026-01-10", (1, 10), "-7.00")
    terceira = [linha("b", v, "2026-01-05", (3, 10), c) for v, c in (("50", "5"), ("-50", "-5"))]
    for linhas in ([venda, estorno, *terceira], [*terceira, estorno, venda]):
        a = calcular({"2026-01": linhas})
        assert metas(a) == {"2026-01-10": 100000}  # nem venda nova, nem desconto por conta própria
        assert [m.documents for m in a.meses[:2]] == [1, 0]
        assert (a.meses[0].movement_cents, a.meses[0].commission_panel_cents) == (0, 0)
        assert a.anuais_com_estorno == 1  # a "b" não tem emissão no extrato


def test_estorno_anual_da_parcela_1_em_outro_mes() -> None:
    a = calcular(
        {
            "2026-01": [linha("a", "100.00", "2026-01-10", (1, 10), "7.00")],
            "2026-03": [linha("a", "-100.00", "2026-01-10", (1, 2), "-7.00")],
        }
    )
    assert metas(a) == {"2026-01-10": 100000}  # as parcelas são as da venda, não as do estorno
    assert [m.commission_panel_cents for m in a.meses[:3]] == [700, 0, -700]
    assert (a.anuais_com_estorno, a.dia_fora_do_extrato) == (1, 0)


def test_coleta_sem_estorno_da_os_mesmos_numeros() -> None:
    a = calcular(
        {
            "2026-01": [
                linha("a", "100.07", "2026-01-10", (1, 10), "7.01"),
                linha("m", "80.00", "2026-01-05", comissao="8.00"),
            ],
            "2026-02": [
                linha("a", "100.07", "2026-01-10", (2, 10), "7.01"),
                linha("m", "-80.00", "2026-02-05", comissao="-8.00"),
            ],
        }
    )
    assert metas(a) == {"2026-01-05": 8000, "2026-01-10": 100070}
    assert [m.commission_panel_cents for m in a.meses[:2]] == [1501, -99]
    assert (a.anuais_com_estorno, a.anuais_sem_parcela_1, a.dia_fora_do_extrato) == (0, 0, 0)


@pytest.mark.parametrize(
    ("valores", "motivo"),
    [
        (("100.00", "-100.01"), "linha_repetida 2026-01"),  # devolve mais que a venda
        (("100.00", "-100.00", "-100.00"), "linha_repetida 2026-01"),  # um estorno por venda
        (("100.00", "-100.00", "100.00"), "linha_repetida 2026-01"),  # repetição positiva
        (("-100.00", "-100.00"), "linha_repetida 2026-01"),
        (("0.00", "0.00"), "linha_repetida 2026-01"),
    ],
)
def test_o_que_nao_e_estorno_segue_recusado(valores: tuple[str, ...], motivo: str) -> None:
    linhas = [linha("a", v, "2026-01-10", (1, 10)) for v in valores]
    with pytest.raises(FalhaLista, match=f"^{motivo}$"):
        calcular({"2026-01": linhas})


@pytest.mark.parametrize(
    "meses", [("-60.00", "100.00"), ("-100.00", "100.00"), ("100.00", "-100.00", "100.00")]
)
def test_parcela_1_em_outro_mes_que_nao_e_estorno(meses: tuple[str, ...]) -> None:
    with pytest.raises(FalhaLista, match="^parcela_1_repetida$"):
        calcular(
            {
                f"2026-0{n}": [linha("a", v, f"2026-0{n}-10", (1, 10))]
                for n, v in enumerate(meses, 1)
            }
        )


def test_segundo_estorno_da_mesma_parcela_em_outro_mes_fica_a_conferir() -> None:
    maio = [
        linha("a", "20.00", "2026-05-02", (1, 3), "2.00"),
        linha("a", "20.00", "2026-05-03", (2, 3), "2.00"),
        linha("a", "-20.00", "2026-05-04", (2, 3), "-2.00"),
    ]
    a = calcular(
        {
            "2026-05": maio,
            "2026-06": [linha("a", "-20.00", "2026-06-04", (2, 3), None)],
        }
    )
    assert metas(a) == {"2026-05-02": 6000}
    assert (a.anuais_com_estorno, a.estornos_sem_cobranca) == (1, 1)
    # cada devolução com a própria cobrança, uma em cada mês
    a = calcular(
        {
            "2026-04": [linha("a", "20.00", "2026-04-03", (2, 3), "2.00")],
            "2026-05": maio,
            "2026-06": [linha("a", "-20.00", "2026-06-04", (2, 3), None)],
        }
    )
    assert (a.anuais_com_estorno, a.estornos_sem_cobranca) == (1, 0)


def test_estorno_da_parcela_2_vale_em_mes_seguinte_mesmo_com_outro_total() -> None:
    a = calcular(
        {
            "2026-01": [linha("a", "20.00", "2026-01-10", (1, 10))],
            "2026-02": [linha("a", "20.00", "2026-01-10", (2, 10))],
            "2026-04": [linha("a", "-20.00", "2026-01-10", (2, 2), "-1.00")],
        }
    )
    assert metas(a) == {"2026-01-10": 20000}
    assert (a.anuais_com_estorno, a.estornos_sem_cobranca) == (1, 0)


@pytest.mark.parametrize(
    "devolucao",
    [
        ("-19.99", "2026-04", "2026-04-01", 2),  # valor diferente
        ("-20.00", "2026-04", "2026-04-01", 3),  # outra parcela
        ("-20.00", "2026-04", "2026-01-31", 2),  # instante anterior ao da cobrança
        ("-20.00", "2026-01", "2026-02-20", 2),  # extrato anterior ao da cobrança
    ],
)
def test_devolucao_sem_cobranca_propria_fica_a_conferir(
    devolucao: tuple[str, str, str, int],
) -> None:
    valor, mes, dia, parcela = devolucao
    por_mes = {
        "2026-01": [linha("a", "20.00", "2026-01-10", (1, 10))],
        "2026-02": [linha("a", "20.00", "2026-02-10", (2, 10))],
    }
    por_mes[mes] = [*por_mes.get(mes, []), linha("a", valor, dia, (parcela, 10), "-1.00")]
    a = calcular(por_mes)
    assert metas(a) == {"2026-01-10": 20000}
    assert (a.anuais_com_estorno, a.estornos_sem_cobranca) == (0, 1)


@pytest.mark.parametrize(
    "meses",
    [
        (("100.00", "-60.00"),),
        (("100.00",), ("-60.00",)),
        (("100.00",), ("-60.00",), ("-40.00",)),
        (("100.00",), ("-60.00",), ("-60.00",)),  # passa do cobrado: a spec 052 não desconta
    ],
)
def test_estorno_parcial_da_parcela_1_nao_derruba_a_coleta(
    meses: tuple[tuple[str, ...], ...],
) -> None:
    a = calcular(
        {
            f"2026-0{n}": [linha("a", v, f"2026-0{n}-10", (1, 1)) for v in valores]
            for n, valores in enumerate(meses, 1)
        }
    )
    assert metas(a) == {"2026-01-10": 10000}
    assert a.estornos_sem_cobranca == sum(map(len, meses)) - 1  # segue na pendência


def test_devolucao_da_parcela_1_anterior_a_cobranca_recusa() -> None:
    linhas = [
        linha("a", "-20.00", "2026-06-01", (1, 3), None),
        linha("a", "20.00", "2026-06-09", (1, 3), None),
    ]
    for ordem in (linhas, linhas[::-1]):
        with pytest.raises(FalhaLista, match="^parcela_1_repetida$"):
            calcular({"2026-06": ordem})
    # no mesmo dia, o que vale é a hora, com o fuso
    linhas = [
        linha("a", "-20.00", "2026-06-09T12:00:00Z", (1, 3), None),
        linha("a", "20.00", "2026-06-09T10:00:00-03:00", (1, 3), None),
    ]
    with pytest.raises(FalhaLista, match="^parcela_1_repetida$"):
        calcular({"2026-06": linhas})


@pytest.mark.parametrize(
    ("linhas", "motivo"),
    [
        ([linha("a", "-1.00", "2026-01-04", (1, 1))], "parcela_1_sem_premio"),
        ([linha("a", "0.00", "2026-01-04", (1, 1))], "parcela_1_sem_premio"),
        ([linha("a", "1.00", "2026-01-04", (3, 10))] * 2, "linha_repetida 2026-01"),
        ([linha("m", "1.00", "2026-01-04")] * 2, "linha_repetida 2026-01"),
        (
            [linha("a", "1.00", "2026-01-04", (1, 1)), linha("a", "1.00", "2026-01-04")],
            "apolice_anual_e_mensal",
        ),
        ([linha("a", "1.00", "2026-06-16", (1, 1))], "emissao_futura"),
        ([linha("a", "99999999.00", "2026-01-04", (1, 12))], "valor_fora_do_limite"),
    ],
)
def test_recusa_sem_resultado_parcial(linhas: list[dict[str, Any]], motivo: str) -> None:
    with pytest.raises(FalhaLista, match=f"^{motivo}$"):
        calcular({"2026-01": linhas})


@pytest.mark.parametrize(
    ("campo", "motivo"),
    [("premio", "premio_diverge_do_resumo"), ("comissao", "comissao_diverge_do_resumo")],
)
def test_divergencia_acima_de_1_centavo_por_linha(campo: str, motivo: str) -> None:
    linhas = [linha(str(i), "10.00", "2025-04-04", comissao="10.00") for i in range(3)]
    abril = date(2025, 4, 1)
    apurar([extrato(abril, bruto("2025-04", linhas, **{campo: "30.03"}))], date(2025, 4, 30))
    with pytest.raises(FalhaLista, match=f"^{motivo} 2025-04$"):
        apurar([extrato(abril, bruto("2025-04", linhas, **{campo: "30.04"}))], date(2025, 4, 30))


def test_mes_provisorio_vem_sem_comissao_por_linha() -> None:
    linhas = [linha("m", "50.00", "2026-06-05", comissao=None)]
    e = extrato(date(2026, 6, 1), bruto("2026-06", linhas, comissao="7.50"))
    anteriores = [extrato(m, bruto(f"{m:%Y-%m}", [])) for m in meses_ate(HOJE)[:-1]]
    a = apurar([*anteriores, e], HOJE)
    assert (a.meses[-1].commission_panel_cents, a.meses[-1].commission_provisional) == (750, True)
    assert metas(a) == {"2026-06-05": 5000}


@pytest.mark.parametrize(
    ("mes", "comissoes"), [("2026-05", [None, None]), ("2026-06", [None, "1.00"])]
)
def test_comissao_vazia_em_mes_fechado_ou_em_parte_das_linhas_recusa(
    mes: str, comissoes: list[str | None]
) -> None:
    linhas = [linha(f"m{i}", "50.00", f"{mes}-05", comissao=c) for i, c in enumerate(comissoes)]
    with pytest.raises(FalhaLista, match=f"comissao_vazia {mes}"):
        calcular({mes: linhas})


def test_data_da_emissao_repetida_nas_parcelas_seguintes_nao_e_alerta() -> None:
    a = calcular(
        {
            "2026-01": [linha("a", "10.00", "2026-01-10", (1, 10))],
            "2026-02": [linha("a", "10.00", "2026-01-10", (2, 10))],
            "2026-03": [linha("m", "10.00", "2026-02-10")],
        }
    )
    assert a.dia_fora_do_extrato == 1


def test_mensal_com_duas_cobrancas_no_primeiro_mes_usa_a_primeira_e_avisa() -> None:
    linhas = [linha("m", "70.00", "2026-01-20"), linha("m", "50.00", "2026-01-05")]
    for ordem in (linhas, linhas[::-1]):
        a = calcular({"2026-01": ordem})
        assert (metas(a), a.mensais_com_duas_cobrancas) == ({"2026-01-05": 5000}, 1)


def test_mensal_com_premio_zero_no_primeiro_mes_fica_pendente() -> None:
    a = calcular(
        {
            "2026-01": [linha("m", "0.00", "2026-01-05")],
            "2026-02": [linha("m", "50.00", "2026-02-05")],
        }
    )
    assert (metas(a), a.mensais_sem_cobranca) == ({}, 1)


def test_total_de_linhas_e_mes_faltando() -> None:
    abril = date(2025, 4, 1)
    dados = bruto("2025-04", [linha("a", "10.00", "2025-04-04")]) | {"total": 2}
    with pytest.raises(FalhaLista, match="total_de_linhas_diverge 2025-04"):
        apurar([extrato(abril, dados)], abril)
    with pytest.raises(FalhaLista, match="mes_faltando"):
        apurar([extrato(abril, bruto("2025-04", []))], HOJE)


@pytest.mark.parametrize(
    "troca",
    [
        {"tipo": "weekly"},
        {"apolice": None},
        {"premio": None},
        {"premio": "NaN"},
        {"comissao": "dez"},
        {"parcela": None},
        {"parcela": [None, None]},
        {"parcela": ["0", "10"]},
        {"parcela": ["11", "10"]},
        {"movido_em": None},
        {"movido_em": "ontem"},
    ],
)
def test_formato_novo_recusa(troca: dict[str, Any]) -> None:
    dados = bruto("2025-04", [linha("a", "10.00", "2025-04-04", (1, 10))])
    dados["linhas"][0] |= troca
    with pytest.raises(FalhaLista, match="^formato_novo "):
        extrato(date(2025, 4, 1), dados)


def test_data_sem_fuso_e_resumo_de_outro_mes() -> None:
    abril = date(2025, 4, 1)
    with pytest.raises(FalhaLista, match="data_sem_fuso"):
        extrato(abril, bruto("2025-04", [linha("a", "1", "2025-04-04T00:00:00")]))
    for resumo in ({"mes": "2025-05"}, {"mes": None}, {"provisorio": None}):
        with pytest.raises(FalhaLista, match="formato_novo resumo"):
            extrato(abril, bruto("2025-04", [], **resumo))


# --- defeito em mês já fechado (regra 15): junho é o mês aberto ---

ABERTO = date(2026, 6, 1)
MARCO = date(2026, 3, 1)


def isolar(
    por_mes: dict[str, list[dict[str, Any]]],
    guardadas: dict[str, date] | None = None,
    resumo: dict[str, str] | None = None,
) -> Apuracao:
    """Como `calcular`, com os meses antes de junho fechados; `resumo` muda o de março."""
    extratos = [
        extrato(
            m,
            bruto(
                f"{m:%Y-%m}", por_mes.get(f"{m:%Y-%m}", []), **(resumo or {} if m == MARCO else {})
            ),
        )
        for m in meses_ate(HOJE)
    ]
    return apurar(extratos, HOJE, ABERTO, guardadas)


NOVA = linha("nova", "20.00", "2026-06-10", (1, 2), None)
REPETIDA = linha("x", "10.00", "2026-03-04", (3, 10))


@pytest.mark.parametrize(
    ("linhas", "resumo", "motivo"),
    [
        ([REPETIDA] * 2, {}, "linha_repetida 2026-03"),
        ([REPETIDA], {"premio": "99"}, "premio_diverge_do_resumo 2026-03"),
        ([REPETIDA], {"comissao": "99"}, "comissao_diverge_do_resumo 2026-03"),
        ([REPETIDA | {"comissao": None}], {}, "comissao_vazia 2026-03"),
        ([linha("x", "0.00", "2026-03-04", (1, 1))], {}, "parcela_1_sem_premio"),
        ([REPETIDA, linha("x", "10.00", "2026-03-04")], {}, "apolice_anual_e_mensal"),
    ],
)
def test_defeito_em_mes_fechado_nao_impede_o_atual(
    linhas: list[dict[str, Any]], resumo: dict[str, str], motivo: str
) -> None:
    a = isolar({"2026-03": linhas, "2026-06": [NOVA]}, resumo=resumo)
    assert a.defeitos == {MARCO: motivo}
    assert metas(a) == {"2026-06-10": 4000}


def test_defeito_no_mes_aberto_recusa_mesmo_com_os_outros_fechados() -> None:
    for linhas, motivo in (
        ([linha("x", "10.00", "2026-06-04", (3, 10), None)] * 2, "linha_repetida 2026-06"),
        ([linha("x", "0.00", "2026-06-04", (1, 1), None)], "parcela_1_sem_premio"),
    ):
        with pytest.raises(FalhaLista, match=f"^{motivo}$"):
            isolar({"2026-06": linhas})
    # a parcela 1 repetida chega ao mês aberto: contaria como venda nova
    with pytest.raises(FalhaLista, match="^parcela_1_repetida$"):
        isolar({"2026-03": [linha("a", "9", "2026-03-04", (1, 2))], "2026-06": [
            linha("a", "9", "2026-06-04", (1, 2), None)]})  # fmt: skip
    # a linha do mês com defeito cai, em São Paulo, no mês aberto
    with pytest.raises(FalhaLista, match="^linha_repetida 2026-03$"):
        isolar({"2026-03": [REPETIDA, REPETIDA, linha("a", "9", "2026-06-01", (1, 2))]})


def test_sem_defeito_o_mes_fechado_nao_muda_a_conta() -> None:
    por_mes = {
        "2026-03": [linha("a", "10.00", "2026-03-04", (1, 10)), linha("m", "5.00", "2026-03-05")],
        "2026-06": [NOVA, linha("m", "5.00", "2026-06-05", comissao=None)],
    }
    for a in (calcular(por_mes), isolar(por_mes), isolar(por_mes, {})):
        # 10,00 x 10 e a mensal de 5,00 em março; 20,00 x 2 em junho
        assert metas(a) == {"2026-03-04": 10000, "2026-03-05": 500, "2026-06-10": 4000}
        assert [
            (
                m.month.month,
                m.premium_cents,
                m.documents,
                m.movement_cents,
                m.commission_panel_cents,
            )
            for m in a.meses
        ] == [
            (1, 0, 0, 0, 0),
            (2, 0, 0, 0, 0),
            (3, 10500, 2, 1500, 200),
            (4, 0, 0, 0, 0),
            (5, 0, 0, 0, 0),
            (6, 4000, 1, 2500, 0),
        ]
        assert (a.defeitos, a.mensais_a_conferir) == ({}, 0)


def test_mensal_nao_vira_venda_nova_por_faltar_o_mes_em_que_comecou() -> None:
    mensais = ("lida", "velha", "ja", "?")
    junho = [NOVA, *(linha(a, "50.00", "2026-06-05", comissao=None) for a in mensais)]
    por_mes = {
        "2026-03": [REPETIDA, REPETIDA, linha("lida", "50.00", "2026-03-05")],
        "2026-06": junho,
    }
    guardadas = {"velha": date(2026, 3, 9), "ja": date(2026, 6, 5)}
    a = isolar(por_mes, guardadas)
    # só a que o CRM já tinha visto nascer em junho; as que ninguém conhece ficam a conferir,
    # também a lida em março, que não foi lido inteiro
    assert metas(a) == {"2026-06-05": 5000, "2026-06-10": 4000}
    assert a.mensais_a_conferir == 2
    with pytest.raises(FalhaLista, match="^linha_repetida 2026-03$"):
        isolar(por_mes)  # sem o que já foi guardado, não há como separar
    # a anual conhecida de outro mês não é venda nova
    with pytest.raises(FalhaLista, match="^parcela_1_repetida$"):
        isolar(por_mes, guardadas | {"nova": date(2026, 3, 1)})


def test_mensal_lida_em_mes_ilegivel_usa_a_emissao_que_o_crm_conhece() -> None:
    por_mes = {
        "2026-03": [REPETIDA, REPETIDA, linha("m", "50.00", "2026-03-05")],
        "2026-06": [NOVA, linha("m", "50.00", "2026-06-05", comissao=None)],
    }
    a = isolar(por_mes, {"m": date(2026, 6, 5)})  # nasceu em junho: a linha de março é espúria
    assert (metas(a), a.mensais_a_conferir) == ({"2026-06-05": 5000, "2026-06-10": 4000}, 0)
    a = isolar(por_mes, {"m": date(2026, 3, 5)})  # nasceu em março: junho é só mais uma cobrança
    assert (metas(a), a.mensais_a_conferir) == ({"2026-06-10": 4000}, 0)
    a = isolar(por_mes, {})  # ninguém a conhece: não some calada
    assert (metas(a), a.mensais_a_conferir) == ({"2026-06-10": 4000}, 1)
    # um mês lido inteiro prova que ela é anterior a junho
    por_mes["2026-05"] = [linha("m", "50.00", "2026-05-05")]
    a = isolar(por_mes, {})
    assert (metas(a), a.mensais_a_conferir) == ({"2026-06-10": 4000}, 0)


def test_segredo_valido_sem_apolice_conhecida_nao_derruba_a_anual() -> None:
    por_mes = {
        "2026-03": [REPETIDA] * 2,
        "2026-06": [NOVA, linha("m", "50.00", "2026-06-05", comissao=None)],
    }
    a = isolar(por_mes, {})
    assert (metas(a), a.mensais_a_conferir) == ({"2026-06-10": 4000}, 1)
    with pytest.raises(FalhaLista, match="^linha_repetida 2026-03$"):
        isolar(por_mes, None)


@pytest.mark.parametrize(
    ("linhas", "resumo", "motivo"),
    [
        # resumo absurdo, que não bate com as linhas
        ([REPETIDA], {"premio": "999999999.00"}, "premio_diverge_do_resumo 2026-03"),
        ([REPETIDA], {"comissao": "999999999.00"}, "comissao_diverge_do_resumo 2026-03"),
        # tudo bate, mas a emissão passa do teto: 99.999.999 x 12
        ([linha("x", "99999999.00", "2026-03-04", (1, 12))], {}, "valor_fora_do_limite"),
    ],
)
def test_total_fora_do_limite_em_mes_fechado_fica_no_mes(
    linhas: list[dict[str, Any]], resumo: dict[str, str], motivo: str
) -> None:
    abril = linha("b", "10.00", "2026-04-04", (1, 2))
    a = isolar({"2026-03": linhas, "2026-04": [abril], "2026-06": [NOVA]}, resumo=resumo)
    assert a.defeitos == {MARCO: motivo}
    assert metas(a) == {"2026-04-04": 2000, "2026-06-10": 4000}
    with pytest.raises(FalhaLista, match="^valor_fora_do_limite$"):
        isolar({"2026-06": [linha("x", "99999999.00", "2026-06-04", (1, 12), None)]})


def test_mudanca_de_tipo_olha_todas_as_linhas_da_apolice() -> None:
    mensal, anual = linha("a", "10.00", "2026-03-04"), linha("a", "10.00", "2026-06-04", (2, 3))
    with pytest.raises(FalhaLista, match="^apolice_anual_e_mensal$"):
        isolar({"2026-03": [mensal], "2026-06": [NOVA, anual | {"comissao": None}]})
    em_maio = anual | {"movido_em": "2026-05-04T12:00:00-03:00"}
    a = isolar({"2026-03": [mensal], "2026-05": [em_maio], "2026-06": [NOVA]})
    motivo = "apolice_anual_e_mensal"
    assert a.defeitos == {MARCO: motivo, date(2026, 5, 1): motivo}
    assert metas(a) == {"2026-06-10": 4000}


def test_estorno_sem_cobranca_lida_fica_a_conferir_e_nao_vale_como_estorno() -> None:
    estorno = linha("a", "-9.00", "2026-06-04", (1, 2), None)
    # a repetida é de outra apólice: março ilegível não prova que a "a" foi cobrada nele
    a = isolar({"2026-03": [REPETIDA] * 2, "2026-06": [estorno, NOVA]})
    assert metas(a) == {"2026-06-10": 4000}
    assert (a.estornos_sem_cobranca, a.anuais_com_estorno) == (1, 0)
    assert a.anuais_sem_parcela_1 == 1  # a "x"
    with pytest.raises(FalhaLista, match="^parcela_1_sem_premio$"):
        isolar({"2026-06": [estorno, NOVA]})


def test_mensal_com_devolucao_em_mes_ilegivel_sai_da_conferencia() -> None:
    """Sem a linha da devolução, o cancelamento já descontado voltaria como crédito."""
    a = isolar({"2026-02": [linha("m", "50.00", "2026-02-05")], "2026-03": [REPETIDA] * 2})
    assert a.emissoes == []


def test_leitura_isola_so_o_mes_fechado() -> None:
    def pagina(ruim: str, resposta: dict[str, Any]) -> MagicMock:
        pg = MagicMock(url="https://assessorias.justos.com.br/producao")
        pg.locator.return_value.count.return_value = 0
        pg.evaluate.side_effect = lambda _js, mes: resposta if mes == ruim else bruto(mes, [])
        return pg

    sem_data = bruto("2026-03", [REPETIDA, REPETIDA | {"apolice": "y", "movido_em": None}])
    [e] = [e for e in coletor.ler_extratos(pagina("2026-03", sem_data), HOJE, ABERTO) if e.defeito]
    assert (e.mes, e.defeito, [li.apolice for li in e.linhas]) == (
        MARCO,
        "formato_novo data",
        ["x"],
    )
    faltou = {"erro": "paginacao_incompleta"}
    extratos = coletor.ler_extratos(pagina("2026-03", faltou), HOJE, ABERTO)
    assert apurar(extratos, HOJE, ABERTO).defeitos == {MARCO: "paginacao_incompleta"}
    for mes, resposta, abertura in (
        ("2026-06", faltou, ABERTO),
        ("2026-03", faltou, None),
        ("2026-03", {"erro": "erro_portal"}, ABERTO),
        ("2026-03", {"erro": "navegador_sem_login"}, ABERTO),
    ):
        with pytest.raises(FalhaLista, match=f"^{resposta['erro']}$"):
            coletor.ler_extratos(pagina(mes, resposta), HOJE, abertura)


# --- leitura na página (Chromium real, API simulada, sem rede) ---

SEGREDOS = ("Segurado Fictício", "ABC1D23", "00000000191", "token-ficticio", "Corretora Fictícia")


def _item(n: int) -> dict[str, Any]:
    return {
        "leg": "annual",
        "policy_uuid": f"uuid-{n}",
        "signed_premium_base": 10.1,
        "commission": 1.01,
        "moved_at": "2025-04-04T12:00:00Z",
        "installment": {"current": 1, "total": 10},
        "partner": {"slug": "x", "legal_name": SEGREDOS[4], "cpf_cnpj": CNPJ},
        "insured_name": SEGREDOS[0],
        "plate": SEGREDOS[1],
        "document": SEGREDOS[2],
    }


class Api:
    """API falsa: `itens` por mês e desvios que os testes ligam."""

    def __init__(self) -> None:
        self.itens = [_item(n) for n in range(101)]
        self.status = 200
        self.cortar_pagina_2 = False
        self.total_pagina_2: int | None = None
        self.sem_resumo = False
        self.corpo: str | None = None  # resposta 200 que não é o JSON esperado
        self.emitidos: int | None = None
        self.apolices: list[dict[str, Any]] | None = None  # a lista, se não for a de `itens`
        self.quedas = 0  # quantas consultas a rede ainda derruba
        self.pedidos: list[tuple[str, str | None]] = []

    def responder(self, rota: Route) -> None:
        url = urlsplit(rota.request.url)
        if url.hostname == "assessorias.justos.com.br":
            senha = '<input type="password">' if url.path == "/login" else ""
            rota.fulfill(content_type="text/html", body=f"<p>Produção</p>{senha}")
            return
        if url.hostname != "api.justos.com.br":
            rota.abort()
            return
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.pedidos.append((url.query, rota.request.headers.get("authorization")))
        if self.quedas:
            self.quedas -= 1
            rota.abort("connectionreset")
            return
        if self.corpo is not None:
            rota.fulfill(headers={"access-control-allow-origin": "*"}, body=self.corpo)
            return
        n = int(q["page"])
        da_lista = self.apolices is not None and url.path.endswith("/policies")
        itens = (self.apolices or []) if da_lista else self.itens
        dados = itens[(n - 1) * 100 : n * 100]
        if self.cortar_pagina_2 and n == 2:
            dados = []
        total = self.total_pagina_2 if n == 2 and self.total_pagina_2 else len(itens)
        corpo: dict[str, Any] = {"data": dados, "meta": {"total": total}}
        if not self.sem_resumo:
            corpo["summary"] = {
                "month": q.get("month"),
                "rate": 0.1,
                "statement_gross": round(1.01 * len(self.itens), 2),
                "signed_premium_base_total": round(10.1 * len(self.itens), 2),
                "is_provisional": False,
                "bilhetes_issued": self.emitidos,
            }
        rota.fulfill(
            status=self.status,
            headers={"access-control-allow-origin": "*"},
            content_type="application/json",
            body=json.dumps(corpo),
        )


@pytest.fixture(scope="module")
def navegador() -> Iterator[Browser]:
    with sync_playwright() as pw:
        try:
            nav = pw.chromium.launch(headless=True)
        except Exception:
            pytest.skip("chromium indisponível")
        yield nav
        nav.close()


@pytest.fixture
def api() -> Api:
    return Api()


@pytest.fixture
def pagina(navegador: Browser, api: Api) -> Iterator[Page]:
    contexto = navegador.new_context()
    contexto.route("**/*", api.responder)
    pg = contexto.new_page()
    pg.goto("https://assessorias.justos.com.br/producao")
    pg.evaluate("localStorage.setItem('token', 'token-ficticio')")
    yield pg
    contexto.close()


def test_le_todas_as_paginas_sem_nome_placa_documento_nem_token(pagina: Page, api: Api) -> None:
    dados = pagina.evaluate(coletor._LER_MES, "2025-04")
    assert (len(dados["linhas"]), dados["total"]) == (101, 101)
    assert dados["linhas"][0] == {
        "tipo": "annual",
        "apolice": "uuid-0",
        "premio": "10.1",
        "comissao": "1.01",
        "movido_em": "2025-04-04T12:00:00Z",
        "parcela": ["1", "10"],
        "corretora": CNPJ,
    }
    assert not [s for s in SEGREDOS if s in json.dumps(dados, ensure_ascii=False)]
    assert api.pedidos == [
        (f"month=2025-04&page={n}&per_page=100", "Bearer token-ficticio") for n in (1, 2)
    ]
    abril = date(2025, 4, 1)
    extratos = coletor.ler_extratos(pagina, abril)
    assert apurar(extratos, date(2025, 4, 30)).meses == []
    assert "uuid-" not in repr(extratos)


@pytest.mark.parametrize(
    ("partner", "esperado"),
    [
        ({"cpf_cnpj": SEGREDOS[2]}, "pf"),  # o CPF não sai da página
        ({"cpf_cnpj": "11.111.111/0001-91"}, None),
        ({"cpf_cnpj": None}, None),
        ({"cpf_cnpj": 11111111000191}, None),
        (None, None),
    ],
)
def test_corretora_cpf_ou_formato_estranho(
    pagina: Page, api: Api, partner: Any, esperado: str | None
) -> None:
    api.itens = [_item(0) | {"partner": partner}]
    dados = pagina.evaluate(coletor._LER_MES, "2025-04")
    assert dados["linhas"][0]["corretora"] == esperado
    assert SEGREDOS[2] not in json.dumps(dados)
    [e] = coletor.ler_extratos(pagina, date(2025, 4, 1))  # a coleta total segue
    assert e.linhas[0].corretora == esperado


def test_mes_sem_linhas(pagina: Page, api: Api) -> None:
    api.itens = []
    assert coletor.ler_extratos(pagina, date(2025, 4, 1))[0].linhas == []


def test_falhas_da_leitura(pagina: Page, api: Api) -> None:
    def motivo() -> str:
        with pytest.raises(FalhaLista) as falha:
            coletor.ler_extratos(pagina, date(2025, 4, 1))
        return str(falha.value)

    api.total_pagina_2 = 102
    assert motivo() == "paginacao_incompleta"
    api.total_pagina_2 = None
    api.cortar_pagina_2 = True
    assert motivo() == "paginacao_incompleta"
    api.sem_resumo = True
    assert motivo() == "formato_novo resposta"
    api.status = 500
    assert motivo() == "erro_portal"
    api.status = 401
    assert motivo() == "navegador_sem_login"
    pagina.evaluate("localStorage.clear()")
    assert motivo() == "navegador_sem_login"


def test_queda_de_rede_repete_uma_vez_com_espera(
    pagina: Page, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    esperas: list[float] = []
    monkeypatch.setattr(pagina, "wait_for_timeout", esperas.append)
    api.itens = [_item(0)]
    api.quedas = 1
    maio = date(2025, 5, 1)
    assert [e.total for e in coletor.ler_extratos(pagina, maio)] == [1, 1]
    assert esperas == [coletor.ESPERA_REDE_MS] and coletor.ESPERA_REDE_MS >= 10_000
    assert len(api.pedidos) == 3  # abril duas vezes, maio uma
    api.quedas, api.pedidos = 5, []
    with pytest.raises(FalhaLista, match="^erro_portal$"):
        coletor.ler_extratos(pagina, maio, date(2025, 5, 1))  # nem isola o mês fechado
    assert len(api.pedidos) == 2


@pytest.mark.parametrize(
    ("status", "motivo"), [(429, "excesso_de_consultas"), (500, "erro_portal")]
)
def test_resposta_de_erro_nao_repete_na_hora(
    pagina: Page, api: Api, monkeypatch: pytest.MonkeyPatch, status: int, motivo: str
) -> None:
    monkeypatch.setattr(pagina, "wait_for_timeout", lambda _: pytest.fail("não deveria esperar"))
    api.status = status
    with pytest.raises(FalhaLista, match=f"^{motivo}$"):
        coletor.ler_extratos(pagina, date(2025, 5, 1), date(2025, 5, 1))
    assert len(api.pedidos) == 1


@pytest.mark.parametrize("corpo", ["<html>manutenção</html>", '{"data": [', "", "null"])
def test_resposta_200_que_nao_e_json_valido_nao_e_queda_de_rede(
    pagina: Page, api: Api, monkeypatch: pytest.MonkeyPatch, corpo: str
) -> None:
    monkeypatch.setattr(pagina, "wait_for_timeout", lambda _: pytest.fail("não deveria esperar"))
    api.corpo = corpo
    abril, maio = date(2025, 4, 1), date(2025, 5, 1)
    with pytest.raises(FalhaLista, match="^formato_novo resposta$"):
        coletor.ler_extratos(pagina, abril, abril)  # mês aberto
    assert len(api.pedidos) == 1
    [e] = coletor.ler_extratos(pagina, abril, maio)  # mês fechado
    assert (e.defeito, len(api.pedidos)) == ("formato_novo resposta", 2)


def test_queda_de_rede_nao_faz_login(
    pagina: Page, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uuid import uuid4

    from app.justos import coleta

    api.quedas = 1

    def ler_na_aba(seguradora: str, leitor: Any, *, reservar_login: Any) -> Any:
        return listas._ler(pagina, leitor, reservar_login, listas._TELA_LOGIN[seguradora])

    monkeypatch.setattr(pagina, "wait_for_timeout", lambda _: None)
    monkeypatch.setattr(listas, "ler_na_aba", ler_na_aba)
    monkeypatch.setattr(listas, "entrar", lambda _: pytest.fail("não deveria entrar"))
    monkeypatch.setattr(coleta, "_reservar_login", lambda *_: pytest.fail("não deveria reservar"))
    extratos, *_ = coleta._ler_portal(MagicMock(), uuid4(), date(2025, 4, 30), com_lista=False)
    assert [e.total for e in extratos] == [101]


@pytest.mark.parametrize(
    ("valor", "lido"), [("12", 12), (None, None), ("1.5", None), ("-1", None), ("9" * 30, None)]
)
def test_emissoes_do_portal_nunca_recusam_a_leitura(valor: str | None, lido: int | None) -> None:
    assert extrato(date(2026, 1, 1), bruto("2026-01", [], emissoes=valor)).emissoes == lido
    assert extrato(date(2026, 1, 1), bruto("2026-01", [])).emissoes is None


def test_le_a_situacao_crua_junto_com_a_lista(
    pagina: Page, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uuid import uuid4

    from app.justos import coleta

    api.itens = []
    api.emitidos = 7
    monkeypatch.setattr(listas, "ler_na_aba", lambda _s, leitor, **_: leitor(pagina))

    def ler() -> Any:
        return coleta._ler_portal(MagicMock(), uuid4(), date(2025, 4, 30), com_lista=True)

    [lido], lista, situacoes = ler()
    assert (lido.emissoes, lista, situacoes) == (7, {}, {})
    api.apolices = [
        {
            "policy_uuid": tipo,
            "policy_type": tipo,
            "status": "active",
            "valid_from": "2026-03-02T03:00:00Z",
            "valid_until": "2027-03-02T03:00:00Z",
            "insured": {"name": "Segurado Fictício"},
        }
        for tipo in ("annual", "monthly")
    ]
    _, lista, situacoes = ler()
    crua = ("active", "2026-03-02T03:00:00Z", "2027-03-02T03:00:00Z")
    assert lista == {"annual": "ativa"} and situacoes == {"annual": crua, "monthly": crua}
    api.apolices[0]["status"] = "outro"  # a lista recusada também não vira prova
    assert ler()[1:] == (None, None)


def test_401_com_a_tela_aberta_entra_uma_vez_e_volta_a_tela(
    pagina: Page, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from uuid import uuid4

    from app.justos import coleta

    api.itens = []
    api.status = 401
    logins: list[str] = []

    def ler_na_aba(seguradora: str, leitor: Any, *, reservar_login: Any) -> Any:
        return listas._ler(pagina, leitor, reservar_login, listas._TELA_LOGIN[seguradora])

    def entrar(pg: Page) -> None:
        logins.append(pg.url)
        api.status = 200
        pg.goto("https://assessorias.justos.com.br/inicio")

    monkeypatch.setattr(listas, "ler_na_aba", ler_na_aba)
    monkeypatch.setattr(listas, "entrar", entrar)
    monkeypatch.setattr(coleta, "_reservar_login", lambda *_: logins.append("reserva"))
    extratos, *listas_lidas = coleta._ler_portal(
        MagicMock(), uuid4(), date(2025, 4, 30), com_lista=False
    )
    assert listas_lidas == [None, None]
    assert [e.mes for e in extratos] == [date(2025, 4, 1)]
    assert logins == ["reserva", "https://assessorias.justos.com.br/login"]
    assert pagina.url == "https://assessorias.justos.com.br/producao"


@pytest.mark.parametrize(
    ("no_login", "depois", "motivo", "tela"),
    [
        ("login_recusado", 401, "login_recusado", "producao"),
        ("login_campo_vazio", 401, "login_campo_vazio", "producao"),
        (None, 500, "erro_portal", "producao"),
        # estes uma pessoa resolve na própria tela
        ("login_captcha", 401, "login_captcha", "login"),
        ("login_codigo", 401, "login_codigo", "login"),
    ],
)
def test_falha_depois_do_login_volta_a_tela(
    pagina: Page, api: Api, monkeypatch: pytest.MonkeyPatch,
    no_login: str | None, depois: int, motivo: str, tela: str,
) -> None:  # fmt: skip
    from uuid import uuid4

    from app.justos import coleta

    api.status = 401

    def ler_na_aba(seguradora: str, leitor: Any, *, reservar_login: Any = None) -> Any:
        return listas._ler(pagina, leitor, reservar_login, listas._TELA_LOGIN[seguradora])

    def entrar(pg: Page) -> None:
        api.status = depois
        if no_login:
            raise FalhaLista(no_login)
        pg.goto("https://assessorias.justos.com.br/inicio")

    monkeypatch.setattr(listas, "ler_na_aba", ler_na_aba)
    monkeypatch.setattr(listas, "entrar", entrar)
    monkeypatch.setattr(coleta, "_reservar_login", lambda *_: None)
    with pytest.raises(FalhaLista) as falha:
        coleta._ler_portal(MagicMock(), uuid4(), date(2025, 4, 30), com_lista=True)
    assert str(falha.value) == motivo
    assert pagina.url == f"https://assessorias.justos.com.br/{tela}"


# --- comando ---


@pytest.fixture
def aba(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    fake = MagicMock()
    monkeypatch.setattr(listas, "trava_chrome", nullcontext)
    monkeypatch.setattr(listas, "ler_na_aba", fake)
    return fake


def _extratos_do_dia() -> list[coletor.Extrato]:
    from datetime import datetime

    return [
        extrato(
            m,
            bruto(
                f"{m:%Y-%m}",
                [linha("uuid-x", "123.45", "2026-01-04", (1, 10))] if m == date(2026, 1, 1) else [],
            ),
        )
        for m in meses_ate(datetime.now(coletor.FUSO).date())
    ]


def test_comando_so_mostra_reais_com_valores(
    aba: MagicMock, capsys: pytest.CaptureFixture[str]
) -> None:
    aba.return_value = _extratos_do_dia()
    assert coletor.main(["--conferir"]) == 0
    saida = capsys.readouterr().out
    assert "2026-01: linhas=1 emissoes=1 provisorio=nao\n" in saida
    assert "anuais_sem_parcela_1=0" in saida
    assert "1234" not in saida and "123.45" not in saida and "uuid" not in saida
    assert coletor.main(["--conferir", "--valores"]) == 0
    saida = capsys.readouterr().out
    assert "metas=1234.50 movimentacao=123.45 comissao=1.00" in saida
    assert "uuid" not in saida


def test_comando_falha_so_com_o_motivo(aba: MagicMock, capsys: pytest.CaptureFixture[str]) -> None:
    aba.side_effect = FalhaLista("navegador_sem_login")
    assert coletor.main(["--conferir"]) == 1
    aba.side_effect = ValueError("uuid-x 123.45")
    assert coletor.main(["--conferir"]) == 1
    capturado = capsys.readouterr()
    assert capturado.out == ""
    assert capturado.err == "navegador_sem_login\nfalha_na_coleta\n"


def test_comando_exige_conferir(aba: MagicMock) -> None:
    with pytest.raises(SystemExit):
        coletor.main([])
    aba.assert_not_called()
