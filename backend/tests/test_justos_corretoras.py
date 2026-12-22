"""Divisão da Justos por corretora (spec 051): a conta, sem banco e só com dados fictícios."""

from datetime import date
from typing import Any

import pytest

from app.cadastros.listas import FalhaLista
from app.justos.coletor import apurar, extrato, meses_ate
from app.justos.corretoras import Detalhe, Producao, detalhar
from tests.test_justos_coletor import CNPJ, HOJE, bruto, linha

OUTRA = "22222222000191"


def dividir(
    por_mes: dict[str, list[dict[str, Any]]], resumo: dict[str, Any] | None = None, erro: int = 0
) -> dict[date, Detalhe]:
    extratos = [
        extrato(m, bruto(f"{m:%Y-%m}", por_mes.get(f"{m:%Y-%m}", []), **(resumo or {})))
        for m in meses_ate(HOJE)
    ]
    a = apurar(extratos, HOJE)
    a.meses[0].premium_cents += erro
    return {d.mes: d for d in detalhar(extratos, a)}


def test_soma_bate_e_comissao_segue_a_linha() -> None:
    d = dividir(
        {
            "2026-01": [
                linha("a", "100.07", "2026-01-10", (1, 10), "5.00"),
                linha("b", "50.00", "2026-01-11", comissao="2.50", corretora=OUTRA),
                linha("c", "30.00", "2026-01-11", comissao="1.50", corretora="pf"),
            ],
            "2026-02": [
                linha("a", "100.07", "2026-01-10", (2, 10), "5.00"),
                linha("b", "-50.00", "2026-02-11", comissao="-2.50", corretora=OUTRA),
            ],
        }
    )
    assert d[date(2026, 1, 1)].corretoras == {
        CNPJ: Producao(100070, 1, 500),
        OUTRA: Producao(5000, 1, 250),
        None: Producao(3000, 1, 150),
    }
    # parcela e estorno: só comissão
    assert d[date(2026, 2, 1)].corretoras == {
        CNPJ: Producao(0, 0, 500),
        OUTRA: Producao(0, 0, -250),
    }
    assert d[date(2026, 3, 1)].corretoras == {}
    assert CNPJ not in repr(d)


def test_um_centavo_de_diferenca_recusa_tudo() -> None:
    linhas = {"2026-01": [linha("a", "10.00", "2026-01-10", (1, 1))]}
    with pytest.raises(FalhaLista, match="^corretoras_divergem 2026-01$"):
        dividir(linhas, erro=1)


def test_linha_sem_corretora_recusa_so_o_detalhe() -> None:
    linhas = [linha("a", "10.00", "2026-03-10", (1, 1), corretora=None)]
    with pytest.raises(FalhaLista, match="^corretora_sem_documento 2026-03$"):
        dividir({"2026-03": linhas})
    # antes de 2026 não entra no detalhe
    antiga = linha("a", "10.00", "2025-05-10", (1, 1), corretora=None)
    assert dividir({"2025-05": [antiga]})


def test_comissao_dentro_da_tolerancia_fica_vazia_com_premio() -> None:
    linhas = [
        linha("a", "10.00", "2026-01-10", (1, 1), "0.504"),
        linha("b", "10.00", "2026-01-10", (1, 1), "0.504", OUTRA),
    ]  # 1,008 no portal; 50 + 50 centavos aqui
    d = dividir({"2026-01": linhas})[date(2026, 1, 1)]
    assert (d.comissao_vazia, d.comissao, d.total) == ("diverge", None, (2000, 2))
    assert {p.comissao for p in d.corretoras.values()} == {None}


@pytest.mark.parametrize("comissao", [None, "1.00"])  # o portal pode já ter preenchido as linhas
def test_mes_provisorio_fica_sem_comissao(comissao: str | None) -> None:
    linhas = [linha("a", "10.00", "2026-06-10", (1, 1), comissao=comissao)]
    d = dividir({"2026-06": linhas})[date(2026, 6, 1)]
    assert d.comissao_vazia == "provisoria" and d.corretoras == {CNPJ: Producao(1000, 1, None)}
