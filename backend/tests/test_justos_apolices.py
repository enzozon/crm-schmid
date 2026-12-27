"""Situação e contas de uma apólice da Justos (spec 052): só dados fictícios, sem portal real."""

from dataclasses import replace
from datetime import date
from itertools import combinations_with_replacement
from types import SimpleNamespace
from typing import Any

import pytest
from playwright.sync_api import Page

from app.cadastros.listas import FalhaLista
from app.justos import conferencia
from app.justos.apolices import (
    Guardada,
    devolvido,
    interpretar,
    ler_lista,
    pago_comprovado,
    segredo,
    situar,
)
from app.justos.coletor import Emissao, _linha
from tests.test_justos_coletor import (  # noqa: F401
    Api,
    api,
    calcular,
    linha,
    navegador,
    pagina,
)

DEZ = Emissao(None, date(2026, 3, 2), 100000, "ficticia", True, 10)
TRES = replace(DEZ, centavos=30000, parcelas=3)
VISTA = Guardada(10, 100000, 0, None)


def item(**campos: Any) -> dict[str, Any]:
    return {
        "apolice": "a",
        "tipo": "annual",
        "situacao": "inactive",
        "inicio": "2026-03-02T03:00:00Z",
        "fim": "2026-07-01T03:00:00Z",
    } | campos


@pytest.mark.parametrize(
    ("campos", "esperado"),
    [
        ({}, "cancelada"),
        ({"fim": "2027-03-02T03:00:00Z"}, "vigente"),  # fim natural
        ({"fim": "2027-02-25"}, "vigente"),
        ({"situacao": "suspended"}, "vigente"),
        ({"situacao": "active", "fim": None}, "ativa"),
    ],
)
def test_situacao_da_anual(campos: dict[str, Any], esperado: str) -> None:
    assert interpretar({"linhas": [item(**campos)]}) == {"a": esperado}


def test_mensal_nao_entra_na_lista_e_formato_novo_recusa() -> None:
    assert interpretar({"linhas": [item(tipo="monthly", fim=None)]}) == {}
    for campos in ({"situacao": "canceled"}, {"tipo": None}, {"apolice": None}, {"fim": None}):
        with pytest.raises(FalhaLista, match="formato_novo"):
            interpretar({"linhas": [item(**campos)]})
    with pytest.raises(FalhaLista, match="linha_repetida"):
        interpretar({"linhas": [item(), item()]})


@pytest.mark.parametrize(
    ("emissao", "situacao", "antes", "esperado"),
    [
        (DEZ, "vigente", None, VISTA),
        (TRES, "cancelada", VISTA, Guardada(10, 100000, 70000, None)),
        # reativada com o número de volta: nada cancelado
        (DEZ, "vigente", Guardada(10, 100000, 70000, None), VISTA),
        # sumiu do extrato sem número guardado e voltou: também não estima
        (
            TRES,
            "vigente",
            Guardada(None, 30000, 0, "fora_do_extrato"),
            Guardada(None, 30000, 0, "original_desconhecido"),
        ),
        # já encolhida na primeira vista, e mesmo se voltar a vigente: nunca estima
        (TRES, "cancelada", None, Guardada(None, 30000, 0, "original_desconhecido")),
        (
            TRES,
            "vigente",
            Guardada(None, 30000, 0, "original_desconhecido"),
            Guardada(None, 30000, 0, "original_desconhecido"),
        ),
        (DEZ, "cancelada", VISTA, Guardada(10, 100000, 0, "sem_reducao")),
        (TRES, "vigente", VISTA, Guardada(10, 100000, 0, "parcelas_mudaram")),
        (
            replace(DEZ, parcelas=1),
            "cancelada",
            Guardada(1, 100000, 0, None),
            Guardada(1, 100000, 0, "a_vista"),
        ),
        # fora da lista: fica o que já se sabia
        (TRES, None, VISTA, Guardada(10, 100000, 0, "fora_da_lista")),
        (DEZ, None, None, Guardada(None, 100000, 0, "fora_da_lista")),
    ],
)
def test_emitido_e_cancelado(
    emissao: Emissao, situacao: Any, antes: Guardada | None, esperado: Guardada
) -> None:
    assert situar(emissao, situacao, True, antes, 30000) == esperado


@pytest.mark.parametrize(
    ("parcelas", "pago"),
    [
        ([(1, "100.00"), (2, "100.00"), (3, "100.00")], 30000),
        ([(1, "100.00"), (2, "150.00"), (3, "150.00")], 40000),
        ([(1, "100.00"), (2, "80.00"), (3, "80.00")], 26000),
        ([(1, "100.00"), (2, "100.00"), (3, "100.00"), (3, "-100.00")], 20000),  # devolvida
        ([(1, "100.00"), (2, "100.00"), (3, "100.00"), (3, "-30.00")], 27000),
        # devolvida e cobrada de novo
        ([(1, "100.00"), (2, "100.00"), (3, "9.00"), (3, "-9.00"), (3, "9.00")], 20900),
        ([(1, "100.00"), (2, "100.00")], None),  # falta a 3
        ([(1, "100.00"), (3, "100.00")], None),
        ([(1, "100.00"), (2, "0.00"), (3, "100.00")], None),
        ([(1, "100.00"), (2, "100.00"), (3, "-100.00")], None),  # estorno sem a cobrança
        ([(1, "100.00"), (2, "100.00"), (2, "100.00"), (3, "100.00")], None),  # cobrada duas vezes
        ([(1, "100.00"), (2, "100.00"), (3, "100.00"), (3, "-900.00")], None),
        ([], None),
    ],
)
def test_so_vale_o_que_o_extrato_prova_que_foi_pago(
    parcelas: list[tuple[int, str]], pago: int | None
) -> None:
    linhas = [_linha(linha("a", v, "2026-03-02", (n, 3))) for n, v in parcelas]
    assert pago_comprovado(linhas, 3) == pago


@pytest.mark.parametrize(
    ("parcela_2", "pago"),
    [
        (["100.00", "100.00", "-1.00"], None),
        (["100.00", "100.00", "-10.00", "-10.00"], None),
        (["100.00", "-100.00", "100.00"], 30000),  # devolvida inteira e cobrada de novo
    ],
)
def test_parcela_nao_vale_mais_que_a_maior_cobranca_dela(
    parcela_2: list[str], pago: int | None
) -> None:
    """Uma linha por mês: no mesmo mês a coleta já recusa a parcela repetida."""
    linhas = [linha("a", "100.00", "2026-03-02", (n, 3)) for n in (1, 3)] + [
        linha("a", v, f"2026-{mes:02}-02", (2, 3)) for mes, v in enumerate(parcela_2, start=3)
    ]
    assert pago_comprovado([_linha(li) for li in linhas], 3) == pago


@pytest.mark.parametrize(
    "parcelas", [[(1, 3), (2, 10), (3, 10)], [(1, 3), (2, 3), (3, 3), (4, 10)]]
)
def test_totais_de_parcelas_diferentes_nao_provam_o_pago(parcelas: list[tuple[int, int]]) -> None:
    linhas = [_linha(linha("a", "100.00", "2026-03-02", p)) for p in parcelas]
    assert pago_comprovado(linhas, 3) is None


@pytest.mark.parametrize(
    ("pago", "antes", "esperado"),
    [
        (40000, VISTA, Guardada(10, 100000, 60000, None)),
        (26000, VISTA, Guardada(10, 100000, 74000, None)),
        (120000, VISTA, Guardada(10, 100000, 0, None)),  # pagou mais que o emitido
        (None, VISTA, Guardada(10, 100000, 0, "pagamento_sem_prova")),
        (None, Guardada(10, 100000, 70000, None), Guardada(10, 100000, 0, "pagamento_sem_prova")),
        # descontada em mês fechado pela regra anterior: guarda a diferença e não se mexe
        (
            40000,
            Guardada(10, 100000, 70000, None, None, True),
            Guardada(10, 100000, 70000, None, 10000),
        ),
        # estorno de 50,00 depois disso: só ele entra
        (
            35000,
            Guardada(10, 100000, 70000, None, 10000, True),
            Guardada(10, 100000, 75000, None, 10000),
        ),
        (
            None,
            Guardada(10, 100000, 70000, None, 10000, True),
            Guardada(10, 100000, 70000, "pagamento_sem_prova", 10000),
        ),
        # pela regra anterior, com o mês ainda aberto: vale a nova
        (40000, Guardada(10, 100000, 70000, None, None), Guardada(10, 100000, 60000, None)),
    ],
)
def test_cancelado_e_o_emitido_menos_o_pago(
    pago: int | None, antes: Guardada, esperado: Guardada
) -> None:
    assert situar(TRES, "cancelada", True, antes, pago) == esperado


@pytest.mark.parametrize(
    ("primeiro", "depois", "cancelado"),
    [(46000, 10000, 100000), (120000, 110000, 70000)],
    ids=["nunca_passa_do_emitido", "pago_ainda_cobre_o_emitido"],
)
def test_estorno_depois_do_mes_fechado_respeita_o_emitido(
    primeiro: int, depois: int, cancelado: int
) -> None:
    """Emitido 1.000,00 e 700,00 já descontados em mês fechado pela regra anterior."""
    antes = Guardada(10, 100000, 70000, None, None, True)
    comparada = situar(TRES, "cancelada", True, antes, primeiro)
    assert comparada.cancelado == 70000
    for _ in range(2):  # repetir a coleta não muda
        comparada = situar(TRES, "cancelada", True, replace(comparada, em_mes_fechado=True), depois)
        assert (comparada.cancelado, comparada.a_conferir) == (cancelado, None)


@pytest.mark.parametrize(
    ("premios", "cancelado", "motivo"),
    [
        (["1000.00", "-1000.00"], 100000, None),
        (["1000.00", "-600.00"], 60000, None),
        (["1000.00", "-600.00", "-400.00"], 100000, None),
        (["1000.00"], 0, "a_vista"),  # sem estorno
        (["-600.00"], 0, "a_vista"),  # estorno sem a cobrança
        (["1000.00", "-400.00", "-400.00"], 0, "a_vista"),  # o mesmo estorno repetido
        (["1000.00", "-1000.00", "-1000.00"], 0, "a_vista"),
        (["1000.00", "-1000.00", "1000.00"], 0, "a_vista"),  # devolvida e cobrada de novo
    ],
)
def test_a_vista_cancelada_desconta_o_que_o_extrato_prova_que_voltou(
    premios: list[str], cancelado: int, motivo: str | None
) -> None:
    a_vista = replace(DEZ, parcelas=1)
    linhas = [_linha(linha("a", v, "2026-03-02", (1, 1))) for v in premios]
    antes = Guardada(1, 100000, 0, None)
    pago, voltou = pago_comprovado(linhas, 1), devolvido(linhas)
    esperado = Guardada(1, 100000, cancelado, motivo)
    assert situar(a_vista, "cancelada", True, antes, pago, voltou) == esperado
    # com a apólice ativa, a parcela devolvida não desconta
    assert situar(a_vista, "ativa", True, antes, pago, voltou) == antes


@pytest.mark.parametrize(
    ("premios", "cancelado", "motivo"),
    [
        ([(1, "100.00"), (2, "100.00"), (2, "-100.00")], 10000, None),
        ([(1, "100.00"), (1, "-100.00"), (2, "100.00"), (2, "-100.00")], 20000, None),
        ([(1, "100.00"), (2, "80.00"), (1, "-100.00"), (2, "-80.00")], 18000, None),  # só o pago
        ([(1, "100.00"), (2, "150.00"), (1, "-100.00"), (2, "-150.00")], 20000, None),  # o emitido
        ([(1, "100.00"), (2, "150.00"), (2, "-50.00")], 0, None),  # o pago ainda cobre o emitido
        ([(1, "100.00"), (2, "100.00")], 0, "sem_reducao"),
        ([(1, "100.00"), (1, "-100.00")], 0, "sem_reducao"),  # a 2 nunca foi cobrada
    ],
)
def test_cancelada_sem_reducao_nunca_desconta_mais_que_o_pago_nem_o_emitido(
    premios: list[tuple[int, str]], cancelado: int, motivo: str | None
) -> None:
    duas = replace(DEZ, centavos=20000, parcelas=2)
    linhas = [_linha(linha("a", v, "2026-03-02", (n, 2))) for n, v in premios]
    nova = situar(
        duas, "cancelada", True, Guardada(2, 20000, 0, None),
        pago_comprovado(linhas, 2), devolvido(linhas),
    )  # fmt: skip
    assert nova == Guardada(2, 20000, cancelado, motivo)


def test_os_dois_calculos_leem_o_mesmo_pago_e_o_mesmo_estorno() -> None:
    """Toda combinação de até 4 linhas em duas parcelas, com estorno repetido e cobrança dobrada."""
    opcoes = [(n, v) for n in (1, 2) for v in ("100.00", "80.00", "-100.00", "-30.00")]
    for tamanho in range(5):
        for caso in combinations_with_replacement(opcoes, tamanho):
            linhas = [_linha(linha("a", v, "2026-03-02", (n, 2))) for n, v in caso]
            lancamentos = [
                conferencia._Lancamento("a", True, n, 2, li.movido_em, li.premio, None)
                for (n, _), li in zip(caso, linhas, strict=True)
            ]
            pago = pago_comprovado(linhas, 2)
            assert conferencia._pago(lancamentos, 2) == pago, caso
            if pago is not None:
                assert conferencia._devolvido(lancamentos) == devolvido(linhas), caso


def test_a_vista_descontada_em_mes_fechado_fica_sem_a_prova_e_soma_o_estorno_novo() -> None:
    a_vista = replace(DEZ, parcelas=1)
    antes = Guardada(1, 100000, 60000, None, 0, True)
    sem_prova = situar(a_vista, "cancelada", True, antes, None)
    assert sem_prova == Guardada(1, 100000, 60000, "a_vista")
    assert situar(a_vista, "cancelada", True, antes, 0, 100000).cancelado == 100000


def test_sem_lista_mantem_o_que_ja_se_sabia() -> None:
    cancelada = Guardada(10, 100000, 70000, None)
    assert situar(TRES, None, False, cancelada, None) == cancelada


def test_voltou_ao_extrato_sem_a_lista_mantem_o_cancelado() -> None:
    antes = Guardada(10, 100000, 70000, "fora_do_extrato")
    assert situar(TRES, None, False, antes, None) == Guardada(10, 100000, 70000, None)


@pytest.mark.parametrize(
    ("depois", "cancelado", "motivo"),
    [
        ([("-80.00", "2026-01-20")], 8000, None),
        ([("80.00", "2026-02-05")], 0, None),
        ([("80.00", "2026-02-05"), ("-80.00", "2026-02-20")], 0, None),  # devolveu a segunda
        ([("-30.00", "2026-01-20")], 0, None),
        ([("-80.00", "2026-01-20"), ("80.00", "2026-02-05")], 0, "cobrada_de_novo"),
    ],
)
def test_mensal_so_desconta_a_primeira_cobranca_devolvida(
    depois: list[tuple[str, str]], cancelado: int, motivo: str | None
) -> None:
    por_mes: dict[str, list[dict[str, Any]]] = {"2026-01": [linha("m", "80.00", "2026-01-05")]}
    for premio, dia in depois:
        por_mes.setdefault(dia[:7], []).append(linha("m", premio, dia))
    [e] = calcular(por_mes).emissoes
    assert situar(e, None, True, None, None) == Guardada(1, 8000, cancelado, motivo)


@pytest.mark.parametrize("fim", ["0001-01-01T00:00:00Z", "9999-12-31T23:59:59-12:00"])
def test_data_fora_do_calendario_e_formato_novo_e_nao_derruba_a_coleta(
    fim: str, capsys: Any
) -> None:
    bruto = {"linhas": [item(fim=fim)]}
    with pytest.raises(FalhaLista, match="^formato_novo vigencia$"):
        interpretar(bruto)
    tela: Any = SimpleNamespace(evaluate=lambda *_: bruto)
    assert ler_lista(tela, date(2026, 6, 15)) is None
    assert "formato_novo vigencia" in capsys.readouterr().out


def test_segredo_curto_vale_como_ausente(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JUSTOS_APOLICE_SEGREDO", "curto")
    assert segredo() is None


def test_le_a_lista_inteira_e_falha_sem_derrubar(
    pagina: Page,  # noqa: F811
    api: Api,  # noqa: F811
    capsys: Any,
) -> None:
    api.sem_resumo = True
    api.itens = [
        {
            "uuid": f"outro-{n}",  # id da lista, que não é o da Produção
            "policy_uuid": f"uuid-{n}",
            "policy_type": "annual",
            "status": "inactive" if n else "active",
            "valid_from": "2026-03-02T03:00:00Z",
            "valid_until": "2026-07-01T03:00:00Z",
            "insured": {"name": "Segurado Fictício"},
        }
        for n in range(101)
    ]
    hoje = date(2026, 6, 15)
    lista = ler_lista(pagina, hoje)
    assert lista and len(lista) == 101
    assert (lista["uuid-0"], lista["uuid-1"]) == ("ativa", "cancelada")
    assert len(api.pedidos) == 2 and "created_to=2026-12-31" in api.pedidos[0][0]
    api.cortar_pagina_2 = True
    assert ler_lista(pagina, hoje) is None
    api.status = 403
    assert ler_lista(pagina, hoje) is None
    saida = capsys.readouterr().out
    assert "paginacao_incompleta" in saida and "erro_portal" in saida
    assert "uuid" not in saida and "Segurado" not in saida
