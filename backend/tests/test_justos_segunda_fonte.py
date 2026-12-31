from dataclasses import replace
from datetime import date
from typing import Any
from uuid import UUID

import pytest

from app.justos import apolices, coleta, segunda_fonte
from app.justos.coletor import apurar, extrato, meses_ate
from app.justos.prova import Situacoes
from app.producao.segunda_fonte import ItemSegundaFonte
from tests.test_justos_coletor import bruto, linha

CORTE = date(2026, 3, 15)
JANEIRO = date(2026, 1, 1)
FEVEREIRO = date(2026, 2, 1)
MARCO = date(2026, 3, 1)
TENANT = UUID(int=42)
CHAVE = b"segredo-ficticio-para-os-testes"
APOLICE = "apolice-ficticia"


@pytest.mark.parametrize("tipo", ["annual", "monthly"])
@pytest.mark.parametrize("status", ["active", "suspended", "inactive"])
def test_inclui_todos_os_tipos_e_situacoes(tipo: str, status: str) -> None:
    bruto_lista = {
        "linhas": [
            {
                "apolice": APOLICE,
                "tipo": tipo,
                "situacao": status,
                "inicio": str(FEVEREIRO),
                "fim": "2027-02-01",
            },
        ]
    }
    chamadas: list[tuple[str, int]] = []

    class Pagina:
        def evaluate(self, script: str, ano: int) -> dict[str, Any]:
            chamadas.append((script, ano))
            return bruto_lista

    _, situacoes = coleta._ler_lista(Pagina(), CORTE)  # type: ignore[arg-type]
    extratos = [extrato(mes, bruto(f"{mes:%Y-%m}", [])) for mes in meses_ate(CORTE)]
    apuracao = apurar(extratos, CORTE)
    itens = segunda_fonte._itens(
        TENANT, CHAVE, CORTE, extratos, apuracao, situacoes, apuracao.meses
    )
    [apolice] = [i for i in itens[FEVEREIRO] if i.item_tipo == "apolice"]
    assert chamadas == [(apolices._LER_LISTA, CORTE.year)]
    assert apolice.item == apolices._codigo(CHAVE, TENANT, APOLICE)
    assert (apolice.situacao, apolice.motivo) == ("sem_explicacao", "fora_do_extrato")


@pytest.mark.parametrize(
    ("emissao", "inicio", "faltou", "situacao", "motivo"),
    [
        (FEVEREIRO, date(2026, 2, 10), False, "confere", None),
        (FEVEREIRO, MARCO, False, "sem_prova", "datas_diferentes"),
        (FEVEREIRO, None, False, "sem_explicacao", "fora_da_lista"),
        (None, FEVEREIRO, False, "sem_explicacao", "fora_do_extrato"),
        (None, FEVEREIRO, True, "sem_prova", "primeira_fonte_ausente"),
        (None, date(2025, 3, 1), False, "explicada", "fora_do_historico"),
        (None, date(2026, 3, 16), False, "sem_prova", "corte_diferente"),
        (FEVEREIRO, date(2026, 4, 1), False, "sem_prova", "corte_diferente"),
    ],
)
def test_classifica(
    emissao: date | None, inicio: date | None, faltou: bool, situacao: str, motivo: str | None
) -> None:
    lidos = {JANEIRO, MARCO} if faltou else {JANEIRO, FEVEREIRO, MARCO}
    assert segunda_fonte._situar(emissao, inicio, CORTE, lidos, False) == (situacao, motivo)


@pytest.mark.parametrize("inicio", [None, "data-invalida"])
def test_lista_incompleta_nao_vira_lista_vazia(inicio: str | None) -> None:
    extratos = [
        extrato(
            mes,
            bruto(
                f"{mes:%Y-%m}",
                [linha(APOLICE, "10.00", str(mes), (1, 1))] if mes == FEVEREIRO else [],
            ),
        )
        for mes in meses_ate(CORTE)
    ]
    apuracao = apurar(extratos, CORTE)
    itens = segunda_fonte._itens(
        TENANT,
        CHAVE,
        CORTE,
        extratos,
        apuracao,
        {APOLICE: ("active", inicio, None)},
        apuracao.meses,
    )
    [total] = itens[FEVEREIRO]
    assert total.situacao == "sem_prova" and total.motivo == "lista_nao_lida"
    assert total.valor_crm == 1 and total.valor_fonte is None


def itens_do_cenario(
    lista: dict[str, str], documentos: int = 0, ilegiveis: list[date] | None = None
) -> dict[date, list[ItemSegundaFonte]]:
    extratos = [extrato(mes, bruto(f"{mes:%Y-%m}", [])) for mes in meses_ate(CORTE)]
    apuracao = replace(apurar(extratos, CORTE), ilegiveis=ilegiveis or [])
    meses = [m.model_copy(update={"documents": documentos}) for m in apuracao.meses]
    situacoes: Situacoes = {a: ("active", inicio, None) for a, inicio in lista.items()}
    return segunda_fonte._itens(TENANT, CHAVE, CORTE, extratos, apuracao, situacoes, meses)


@pytest.mark.parametrize("inicio", ["2024-07-01", "2025-03-01", "2025-05-01", "2025-12-01"])
def test_fora_do_recorte_nao_entra_em_item_nenhum(inicio: str) -> None:
    por_mes = itens_do_cenario({APOLICE: inicio})
    assert [i.item_tipo for itens in por_mes.values() for i in itens] == ["mes"] * 3
    assert {i.situacao for itens in por_mes.values() for i in itens} == {"confere"}


def test_total_do_crm_sem_item_que_explique_nunca_confere() -> None:
    [total] = itens_do_cenario({}, documentos=1)[FEVEREIRO]
    assert (total.situacao, total.motivo) == ("sem_prova", "corte_diferente")
    assert (total.valor_crm, total.valor_fonte) == (1, 0)


def test_mes_ilegivel_que_nao_e_o_do_inicio_nao_acusa_falta() -> None:
    por_mes = itens_do_cenario({APOLICE: str(FEVEREIRO)}, ilegiveis=[JANEIRO])
    assert {i.situacao for i in por_mes[FEVEREIRO]} == {"sem_prova"}
    assert {i.motivo for i in por_mes[FEVEREIRO]} == {"primeira_fonte_ausente"}
