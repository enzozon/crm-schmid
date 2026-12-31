from datetime import date
from typing import Any
from uuid import UUID

import pytest

from app.justos import apolices, coleta, segunda_fonte
from app.justos.coletor import apurar, extrato, meses_ate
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
