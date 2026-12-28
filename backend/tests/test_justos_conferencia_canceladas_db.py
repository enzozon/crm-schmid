# ruff: noqa: F811, E402
"""Cancelada e líquida no segundo cálculo da Justos (specs 052 e 053): relógio e portal falsos, só
dados fictícios, PostgreSQL com RLS e disco temporário (CRM_RAIZ do conftest)."""

import json
import os
from dataclasses import replace
from datetime import date, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos import apolices, coleta, conferencia, prova
from app.justos.coletor import FUSO
from tests.test_justos_coleta_db import (
    configurar,
    portal,  # noqa: F401
)
from tests.test_justos_coletor import linha, pagas
from tests.test_justos_db import sql
from tests.test_justos_fechamento_db import DEZ, JAN, NOV, UTIL, Cenario
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401

FEV = date(2027, 2, 1)
INTEIRA = [linha("a", "10.00", "2026-12-10", (1, 10))]
ENCOLHIDA = pagas("a", "10.00", "2026-12-10", 3)
ATIVA, CANCELADA = {"a": "ativa"}, {"a": "cancelada"}
SEM_LISTA = ("sem_prova", "lista_nao_lida")


@pytest.fixture
def c(time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch) -> Cenario:
    """Dezembro/2026 com a anual de 10 x 10,00 ativa, publicado pelo editor no dia 29."""
    return publicado(owner_engine, time_a, portal, monkeypatch)


def publicado(engine: Engine, time: Time, portal: Any, mp: pytest.MonkeyPatch) -> Cenario:
    c = Cenario(engine, time, portal, mp)
    assert c.coletar(date(2026, 12, 29), INTEIRA, ATIVA) is True
    assert c.publicar() == 200
    return c


def ver(c: Cenario, mes: date, medida: str = "cancelada") -> tuple[Any, ...]:
    """Situação, motivo, arquivo e banco."""
    [r] = sql(
        c.engine,
        "SELECT situacao,motivo,arquivo,banco FROM conferencias"
        " WHERE tenant_id=:t AND mes=:m AND medida=:d",
        t=c.time.tenant,
        m=mes,
        d=medida,
    )
    return tuple(r)


def certo(centavos: int) -> tuple[Any, ...]:
    return "confere", None, centavos, centavos


def test_cancelada_com_3_parcelas_pagas_confere(c: Cenario) -> None:
    assert (ver(c, DEZ), ver(c, DEZ, "liquida")) == (certo(0), certo(10000))
    for dia in (30, 31):  # repetir a coleta não muda nada
        assert c.coletar(date(2026, 12, dia), ENCOLHIDA, CANCELADA)
        assert (ver(c, DEZ), ver(c, DEZ, "liquida")) == (certo(7000), certo(3000))
        assert ver(c, NOV) == certo(0)


def test_cancelada_depois_de_o_mes_fechar_e_estorno_em_mes_posterior(c: Cenario) -> None:
    assert c.coletar(UTIL, INTEIRA, ATIVA) and c.aberta == JAN
    assert c.coletar(date(2027, 1, 5), ENCOLHIDA, CANCELADA)
    assert (ver(c, DEZ), ver(c, JAN), ver(c, JAN, "liquida")) == (
        certo(0), certo(7000), certo(-7000),
    )  # fmt: skip
    estornada = [*ENCOLHIDA, linha("a", "-10.00", "2027-02-10", (3, 3))]
    for dia in (10, 11):
        assert c.coletar(date(2027, 2, dia), estornada, CANCELADA)
        assert [ver(c, m) for m in (DEZ, JAN, FEV)] == [certo(0), certo(7000), certo(1000)]
    # reativada no mês seguinte: o desconto volta ali
    assert c.coletar(date(2027, 3, 2), INTEIRA, ATIVA)
    assert [ver(c, m) for m in (DEZ, JAN, FEV, date(2027, 3, 1))] == [
        certo(0), certo(7000), certo(1000), certo(-8000),
    ]  # fmt: skip


@pytest.mark.parametrize("quem", ["publicado", "pago", "duas_vezes"])
def test_valor_errado_no_que_vai_ser_publicado_diverge(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, quem: str
) -> None:
    if quem == "pago":  # o primeiro cálculo erra e guarda o desconto errado
        monkeypatch.setattr(apolices, "pago_comprovado", lambda *_: 2900)
    else:
        original, erro = coleta.montar_pacote, -100 if quem == "publicado" else -7000

        def mudar(x: Any) -> Any:
            return x.model_copy(update={"adjustment_cents": x.adjustment_cents + erro})

        def errado(apuracao: Any, *resto: Any) -> Any:
            dias = [mudar(d) if d.date == date(2026, 12, 30) else d for d in apuracao.dias]
            meses = [mudar(m) if m.month == DEZ else m for m in apuracao.meses]
            return original(replace(apuracao, dias=dias, meses=meses), *resto)

        monkeypatch.setattr(coleta, "montar_pacote", errado)
    assert c.coletar(date(2026, 12, 30), ENCOLHIDA, CANCELADA)
    banco = {"publicado": 7100, "pago": 7100, "duas_vezes": 14000}[quem]
    assert ver(c, DEZ) == ("diverge", "calculo", 7000, banco)
    assert ver(c, DEZ, "liquida")[0] == "diverge"
    assert ver(c, DEZ, "emitida") == certo(10000)


def test_cancelamento_que_o_crm_nao_viu_diverge(
    c: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    situar = apolices.situar
    monkeypatch.setattr(apolices, "situar", lambda e, _s, *resto: situar(e, "ativa", *resto))
    assert c.coletar(date(2026, 12, 30), ENCOLHIDA, CANCELADA)
    assert ver(c, DEZ)[0] != "confere" and ver(c, DEZ, "liquida")[0] != "confere"


def test_estorno_ou_pagamento_sem_prova_e_parcial(c: Cenario) -> None:
    sem_a_terceira = ENCOLHIDA[:2]
    sem_cobranca = [*ENCOLHIDA[:2], linha("a", "-10.00", "2026-12-10", (3, 3))]
    for dia, linhas in ((30, sem_a_terceira), (31, sem_cobranca)):
        assert c.coletar(date(2026, 12, dia), linhas, CANCELADA)
        esperado = ("parcial", "pagamento_sem_prova")
        assert ver(c, DEZ) == (*esperado, 0, 0)
        assert ver(c, DEZ, "liquida")[:2] == esperado
    # a prova chega depois da virada: o mês em que ela entra também não passa de parcial
    assert c.coletar(date(2027, 1, 5), ENCOLHIDA, CANCELADA)
    assert ver(c, JAN) == ("parcial", "historico_incompleto", 0, 7000)
    assert ver(c, DEZ)[:2] == ("parcial", "pagamento_sem_prova")


VIRADA = date(2027, 1, 2)  # dezembro só fecha no dia 4


@pytest.mark.parametrize("a_vista", [False, True])
def test_prova_perdida_com_o_mes_aberto_devolve_no_proprio_mes(c: Cenario, a_vista: bool) -> None:
    com, sem = [*ENCOLHIDA], ENCOLHIDA[:2]
    cancelado, motivo = 7000, "pagamento_sem_prova"
    lista = CANCELADA
    if a_vista:
        com, sem = [*INTEIRA, A_VISTA, voltou("30.00", "2026-12-20")], [*INTEIRA, A_VISTA]
        cancelado, motivo = 3000, "a_vista"
        lista = ATIVA | {"b": "cancelada"}
        assert c.coletar(date(2026, 12, 30), sem, ATIVA | {"b": "ativa"})
    assert c.coletar(date(2026, 12, 31), com, lista)
    assert ver(c, DEZ) == certo(cancelado)
    for dia in (VIRADA, UTIL, date(2027, 1, 5)):
        assert c.coletar(dia, sem, lista)
        assert (ver(c, DEZ), ver(c, JAN)) == (("parcial", motivo, 0, 0),) * 2
    # a prova volta em janeiro, com dezembro já fechado: o desconto é de janeiro
    for n in (6, 7):
        assert c.coletar(date(2027, 1, n), com, lista)
        assert ver(c, DEZ) == ("parcial", "historico_incompleto", 0, 0)
        assert ver(c, JAN) == ("parcial", "historico_incompleto", 0, cancelado)
    assert c.coletar(date(2027, 2, 2), com, lista)
    assert ver(c, FEV) == certo(0)
    assert (ver(c, DEZ)[0], ver(c, JAN)[0]) == ("parcial", "parcial")


def test_prova_perdida_e_reativada_antes_da_ultima_coleta_do_mes_e_parcial(c: Cenario) -> None:
    assert c.coletar(date(2026, 12, 31), ENCOLHIDA, CANCELADA)
    assert c.coletar(VIRADA, ENCOLHIDA[:2], CANCELADA)
    for dia in (UTIL, date(2027, 1, 5), date(2027, 2, 1), date(2027, 2, 2)):
        assert c.coletar(dia, INTEIRA, ATIVA)
        parcial = ("parcial", "historico_incompleto", 0, 0)
        assert (ver(c, DEZ), ver(c, JAN)) == (parcial, parcial)
    assert ver(c, FEV) == certo(0)


def test_prova_perdida_com_o_mes_fechado_nao_muda_o_mes(c: Cenario) -> None:
    assert c.coletar(date(2026, 12, 31), ENCOLHIDA, CANCELADA)
    assert c.coletar(UTIL, ENCOLHIDA, CANCELADA) and c.aberta == JAN
    for dia in (5, 6):
        assert c.coletar(date(2027, 1, dia), ENCOLHIDA[:2], CANCELADA)
        assert ver(c, DEZ) == ("parcial", "historico_incompleto", 7000, 7000)
        assert ver(c, JAN) == ("parcial", "pagamento_sem_prova", 0, 0)


@pytest.mark.parametrize("erro", ["mes_seguinte", "nao_devolveu"])
def test_prova_perdida_que_o_crm_nao_devolve_no_proprio_mes_diverge(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, erro: str
) -> None:
    assert c.coletar(date(2026, 12, 31), ENCOLHIDA, CANCELADA)
    if erro == "nao_devolveu":
        marcar(monkeypatch, MOVIMENTO.format("2026-12-30", 7000))
    else:
        marcar(
            monkeypatch, MOVIMENTO.format("2026-12-30", 7000), MOVIMENTO.format("2027-01-02", -7000)
        )
    assert c.coletar(VIRADA, ENCOLHIDA[:2], CANCELADA)
    assert ver(c, DEZ) == ("diverge", "calculo", 0, 7000)


def test_apolice_fora_da_lista_e_parcial(c: Cenario) -> None:
    assert c.coletar(date(2026, 12, 30), ENCOLHIDA, {"outra": "ativa"})
    assert ver(c, DEZ) == ("parcial", "fora_da_lista", 0, 0)
    assert ver(c, DEZ, "liquida")[:2] == ("parcial", "fora_da_lista")
    assert c.coletar(date(2026, 12, 31), ENCOLHIDA, CANCELADA)
    assert ver(c, DEZ) == certo(7000)


def test_cancelada_que_some_do_extrato_no_mesmo_mes_e_parcial(c: Cenario) -> None:
    assert c.coletar(UTIL, ENCOLHIDA, CANCELADA) and c.aberta == JAN
    assert ver(c, JAN) == certo(7000)
    for dia in (5, 6):  # o desconto de mês fechado continua, mas nada mais o prova
        assert c.coletar(date(2027, 1, dia), [], {})
        assert ver(c, JAN) == ("parcial", "fora_do_extrato", 0, 7000)


def test_premio_que_mudou_depois_de_fechar_com_mes_ilegivel_nao_diverge(c: Cenario) -> None:
    """Com mês ilegível o CRM guarda a emitida do mês fechado, e o portal mostrou outro prêmio."""
    assert c.coletar(UTIL, INTEIRA, ATIVA) and c.aberta == JAN
    ilegivel = [linha("x", "5.00", "2026-11-05", (3, 10))] * 2
    maior = [linha("a", "20.00", "2026-12-10", (1, 10)), *ilegivel]
    assert c.coletar(date(2027, 1, 5), maior, ATIVA)
    assert c.coletar(date(2027, 1, 6), [*ENCOLHIDA, *ilegivel], CANCELADA)
    assert ver(c, JAN) == ("parcial", "so_o_crm_prova", 0, 7000)


def test_desconto_so_do_crm_no_mes_da_primeira_coleta_e_parcial(c: Cenario) -> None:
    ilegivel = [linha("x", "5.00", "2026-11-05", (3, 10))] * 2
    for dia in (30, 31):
        assert c.coletar(date(2026, 12, dia), [*ENCOLHIDA, *ilegivel], CANCELADA)
        situacao, _, arquivo, banco = ver(c, DEZ)
        assert (situacao, arquivo, banco) == ("parcial", 7000, 7000)
    # e some; na mesma hora a prova não é regravada: o arquivo a mostra e só o CRM a exclui
    assert c.coletar(date(2026, 12, 31), [], {})
    assert ver(c, DEZ) == ("parcial", "so_o_crm_exclui", 7000, 0)


def test_sem_a_lista_nada_confere_e_a_proxima_retoma(c: Cenario) -> None:
    assert c.coletar(date(2026, 12, 30), ENCOLHIDA, CANCELADA)
    assert c.coletar(date(2026, 12, 31), ENCOLHIDA, None)
    for medida, banco in (("cancelada", 7000), ("liquida", 3000)):
        assert ver(c, DEZ, medida) == (*SEM_LISTA, None, banco)
    assert ver(c, DEZ, "movimento") == certo(3000)
    # a última do mês não tem a lista: vale a do dia 30
    assert c.coletar(date(2027, 1, 5), ENCOLHIDA, CANCELADA)
    assert (ver(c, DEZ), ver(c, JAN)) == (certo(7000), certo(0))


@pytest.mark.parametrize("nome", ["a_vista", "sem_reducao", "ja_cancelada"])
def test_cancelada_sem_valor_provado_e_parcial_so_no_mes_em_que_aparece(
    c: Cenario, nome: str
) -> None:
    antes = {
        "a_vista": [linha("b", "50.00", "2026-12-11", (1, 1))],
        "sem_reducao": pagas("b", "50.00", "2026-12-11", 4),
        "ja_cancelada": [],
    }[nome]
    depois = antes or pagas("b", "50.00", "2026-12-11", 2)
    motivo = {"ja_cancelada": "original_desconhecido"}.get(nome, nome)
    assert c.coletar(date(2026, 12, 30), [*INTEIRA, *antes], ATIVA | {"b": "ativa"})
    lista = ATIVA | {"b": "cancelada"}
    assert c.coletar(date(2026, 12, 31), [*INTEIRA, *depois], lista)
    assert ver(c, DEZ) == ("parcial", motivo, 0, 0)
    assert c.coletar(date(2027, 1, 5), [*INTEIRA, *depois], lista)
    assert (ver(c, DEZ)[1], ver(c, JAN)) == (motivo, certo(0))


A_VISTA = linha("b", "50.00", "2026-12-11", (1, 1))


def voltou(valor: str, dia: str = "2027-01-04", parcela: tuple[int, int] = (1, 1)) -> Any:
    return linha("b", f"-{valor}", dia, parcela)


@pytest.mark.parametrize(
    ("antes", "estornos", "cancelado"),
    [
        ([A_VISTA], [voltou("50.00")], 5000),
        ([A_VISTA], [voltou("30.00")], 3000),
        ([A_VISTA], [voltou("30.00", "2026-12-20")], 3000),  # no extrato da própria cobrança
        ([A_VISTA], [voltou("20.00", "2026-12-20"), voltou("30.00")], 5000),
        (pagas("b", "50.00", "2026-12-11", 4), [voltou("50.00", parcela=(4, 4))], 5000),
        (pagas("b", "50.00", "2026-12-11", 4), [voltou("20.00", parcela=(1, 4))], 2000),
    ],
    ids=["total", "parcial", "no_mesmo_mes", "em_duas_vezes", "sem_reducao", "da_parcela_1"],
)
def test_cancelada_sem_reducao_com_estorno_confere(
    c: Cenario, antes: Any, estornos: Any, cancelado: int
) -> None:
    lista = ATIVA | {"b": "ativa"}
    assert c.coletar(UTIL, [*INTEIRA, *antes], lista) and c.aberta == JAN
    dezembro = c.nas_metas(DEZ)
    # devolvida com a apólice ativa: não desconta
    linhas = [*INTEIRA, *antes, *estornos]
    assert c.coletar(date(2027, 1, 5), linhas, lista)
    assert (c.nas_metas(JAN), ver(c, JAN)) == (0, certo(0))
    for dia in (6, 7):  # repetir a coleta não desconta de novo
        assert c.coletar(date(2027, 1, dia), linhas, lista | {"b": "cancelada"})
        assert (c.nas_metas(DEZ), c.nas_metas(JAN)) == (dezembro, -cancelado)
        assert (ver(c, DEZ), ver(c, JAN)) == (certo(0), certo(cancelado))
    # sem o estorno, com o mês do desconto já fechado: nada muda
    assert c.coletar(date(2027, 2, 1), linhas, lista | {"b": "cancelada"}) and c.aberta == FEV
    assert c.coletar(date(2027, 2, 2), [*INTEIRA, *antes], lista | {"b": "cancelada"})
    assert [c.nas_metas(m) for m in (DEZ, JAN, FEV)] == [dezembro, -cancelado, 0]
    assert ver(c, JAN) == ("parcial", "historico_incompleto", cancelado, cancelado)
    assert ver(c, FEV)[0] == "parcial"


@pytest.mark.parametrize(
    "linhas",
    [
        [A_VISTA],
        [A_VISTA, voltou("20.00", "2026-12-20"), voltou("40.00")],
        pagas("b", "50.00", "2026-12-11", 4)[:3] + [voltou("50.00", parcela=(3, 4))],
    ],
    ids=["sem_estorno", "passa_do_pago", "falta_uma_parcela"],
)
def test_cancelada_sem_reducao_sem_prova_fica_a_conferir(c: Cenario, linhas: Any) -> None:
    n = int(linhas[0]["parcela"][1])
    primeira = linhas[:1]
    lista = ATIVA | {"b": "ativa"}
    assert c.coletar(UTIL, [*INTEIRA, *primeira], lista) and c.aberta == JAN
    motivo = "a_vista" if n == 1 else "sem_reducao"
    for dia in (5, 6):
        assert c.coletar(date(2027, 1, dia), [*INTEIRA, *linhas], lista | {"b": "cancelada"})
        assert c.nas_metas(JAN) == 0
        assert ver(c, JAN) == ("parcial", motivo, 0, 0)


def test_estorno_que_o_crm_so_passou_a_descontar_depois_e_parcial(
    c: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Estorno já no extrato antes da regra da #557: o arquivo prova o valor, não o mês."""
    lista = ATIVA | {"b": "ativa"}
    assert c.coletar(UTIL, [*INTEIRA, A_VISTA], lista) and c.aberta == JAN
    linhas, lista = [*INTEIRA, A_VISTA, voltou("30.00")], lista | {"b": "cancelada"}
    with monkeypatch.context() as mp:
        mp.setattr(apolices, "devolvido", lambda _: 0)
        assert c.coletar(date(2027, 1, 5), linhas, lista)
        assert ver(c, JAN) == ("diverge", "calculo", 3000, 0)
        assert c.coletar(date(2027, 2, 1), linhas, lista) and c.aberta == FEV
    for dia in (2, 3):
        assert c.coletar(date(2027, 2, dia), linhas, lista)
        assert (c.nas_metas(JAN), c.nas_metas(FEV)) == (0, -3000)
        parcial = ("parcial", "historico_incompleto", 0)
        assert (ver(c, JAN), ver(c, FEV)) == ((*parcial, 0), (*parcial, 3000))


def test_fim_do_contrato_e_suspensa_nao_sao_canceladas(c: Cenario) -> None:
    assert c.coletar(date(2026, 12, 30), INTEIRA, {"a": "vigente"})
    assert ver(c, DEZ) == certo(0)


def test_mes_ilegivel_nunca_confere(c: Cenario) -> None:
    assert c.coletar(UTIL, INTEIRA, ATIVA)
    assert c.coletar(date(2027, 1, 5), ENCOLHIDA, CANCELADA)
    repetida = [*ENCOLHIDA, *[linha("x", "5.00", "2026-12-05", (3, 10))] * 2]
    assert c.coletar(date(2027, 1, 6), repetida, CANCELADA)
    assert ver(c, DEZ)[:2] == ("sem_prova", "mes_com_defeito")
    assert ver(c, JAN)[0] == "parcial" and ver(c, JAN, "liquida")[0] == "parcial"
    assert ver(c, NOV) == certo(0)
    assert c.coletar(date(2027, 1, 7), ENCOLHIDA, CANCELADA)
    assert (ver(c, DEZ), ver(c, JAN)) == (certo(0), certo(7000))


def antigo(monkeypatch: pytest.MonkeyPatch) -> None:
    """A prova como era gravada no formato 1."""
    original = prova.conteudo

    def conteudo(*args: Any) -> bytes:
        doc = json.loads(original(*args))
        doc["formato"] = 1
        del doc["lista_lida"], doc["apolices"]
        if doc["resumo"]:
            del doc["resumo"]["emissoes"]
        return (prova._json(doc) + "\n").encode()

    monkeypatch.setattr(prova, "conteudo", conteudo)


def test_arquivo_do_formato_anterior_continua_lido(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as mp:
        antigo(mp)
        c = publicado(owner_engine, time_a, portal, monkeypatch)
        assert c.coletar(date(2026, 12, 30), ENCOLHIDA, CANCELADA)
        velhos = {r.sha256 for r in sql(owner_engine, "SELECT sha256 FROM justos_provas")}
        for medida, banco in (("cancelada", 7000), ("liquida", 3000)):
            esperado = ("sem_prova", "falta_situacao_da_apolice", None, banco)
            assert ver(c, DEZ, medida) == esperado
        for medida in ("emitida", "emissoes", "movimento", "linhas"):
            assert ver(c, DEZ, medida)[0] == "confere"
    # o arquivo antigo prova o original, mas não em que mês ela foi vista cancelada
    assert c.coletar(date(2026, 12, 31), ENCOLHIDA, CANCELADA)
    assert ver(c, DEZ) == ("parcial", "historico_incompleto", 0, 7000)
    assert ver(c, DEZ, "emitida") == certo(10000)
    assert all(prova.ler(time_a.tenant, sha) for sha in velhos)
    estornada = [*ENCOLHIDA, linha("a", "-10.00", "2027-01-10", (3, 3))]
    assert c.coletar(date(2027, 1, 10), estornada, CANCELADA)
    assert ver(c, JAN) == certo(1000)


def test_o_que_nunca_contou_nao_sai_das_metas(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = Cenario(owner_engine, time_a, portal, monkeypatch, aberta=DEZ)
    novembro = [linha("a", "10.00", "2026-11-10", (1, 10))]  # mês fechado e nunca publicado
    assert c.coletar(date(2026, 12, 29), novembro, ATIVA)
    assert c.coletar(date(2026, 12, 30), pagas("a", "10.00", "2026-11-10", 3), CANCELADA)
    assert sql(owner_engine, "SELECT 1 FROM justos_apolices_movimentos")
    assert ver(c, DEZ) == certo(0)


@pytest.mark.parametrize("visto", [date(2027, 1, 11), date(2027, 2, 2)])
def test_mensal_devolvida_sai_no_dia_do_estorno(c: Cenario, visto: date) -> None:
    mensal = [*INTEIRA, linha("m", "30.00", "2026-12-20")]
    devolvida = [*mensal, linha("m", "-30.00", "2027-01-10")]
    assert c.coletar(date(2026, 12, 30), mensal, ATIVA)
    assert c.coletar(UTIL, mensal, ATIVA) and c.aberta == JAN
    fechou = visto >= FEV
    if fechou:  # janeiro fecha antes de o estorno aparecer: ele sai em fevereiro
        assert c.coletar(date(2027, 2, 1), mensal, ATIVA) and c.aberta == FEV
    assert c.coletar(visto, devolvida, ATIVA)
    if fechou:
        assert ver(c, FEV) == ("parcial", "estorno_de_mes_fechado", 0, 3000)
        assert ver(c, JAN) == certo(0)
    else:
        assert (ver(c, DEZ), ver(c, JAN)) == (certo(0), certo(3000))


def test_o_publicado_e_igual_com_e_sem_a_conferencia(
    time_a: Time, time_b: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    vistos = []
    for time in (time_a, time_b):
        with monkeypatch.context() as mp:
            if time is time_a:
                mp.setattr(conferencia, "conferir", lambda *_: [])
            c = publicado(owner_engine, time, portal, mp)
            assert c.coletar(UTIL, INTEIRA, ATIVA)
            assert c.coletar(date(2027, 1, 5), ENCOLHIDA, CANCELADA)
        posicoes = sql(
            owner_engine,
            "SELECT payload->'days' AS d,payload->'months' AS m,com_apolices,ativa"
            " FROM justos_renda_importacoes WHERE tenant_id=:t ORDER BY gerado_em",
            t=time.tenant,
        )
        vistos.append((posicoes, c.nas_metas(DEZ), c.nas_metas(JAN), c.aberta))
    assert vistos[0] == vistos[1] and vistos[0][1:] == (10000, -7000, JAN)


def marcar(monkeypatch: pytest.MonkeyPatch, *comandos: str) -> None:
    """O CRM guarda uma marca errada e publica com ela."""
    original = apolices._descontos

    def descontos(db: Any, tenant: Any, *args: Any, **k: Any) -> Any:
        for comando in comandos:
            db.execute(text(comando), {"t": tenant})
        return original(db, tenant, *args, **k)

    monkeypatch.setattr(apolices, "_descontos", descontos)


def somar_ao_publicado(monkeypatch: pytest.MonkeyPatch, mes: date, erro: int) -> None:
    original = coleta.montar_pacote

    def mudar(x: Any) -> Any:
        return x.model_copy(update={"adjustment_cents": x.adjustment_cents + erro})

    def errado(apuracao: Any, *resto: Any) -> Any:
        ultimo = max(d.date for d in apuracao.dias if d.date.replace(day=1) == mes)
        dias = [mudar(d) if d.date == ultimo else d for d in apuracao.dias]
        meses = [mudar(m) if m.month == mes else m for m in apuracao.meses]
        return original(replace(apuracao, dias=dias, meses=meses), *resto)

    monkeypatch.setattr(coleta, "montar_pacote", errado)


MOVIMENTO = (
    "INSERT INTO justos_apolices_movimentos(tenant_id,codigo,dia,centavos)"
    " SELECT tenant_id,codigo,'{}',{} FROM justos_apolices WHERE tenant_id=:t"
)
MARCAS = {
    "nunca_contou": ["UPDATE justos_apolices SET nunca_contou=true WHERE tenant_id=:t"],
    "vista_em": [
        "UPDATE justos_apolices SET vista_em='2027-01-05'"
        " WHERE tenant_id=:t AND parcelas_originais=10",
    ],
    "fora": ["UPDATE justos_apolices SET a_conferir='fora_do_extrato' WHERE tenant_id=:t"],
    "primeiro_desconto": [
        "UPDATE justos_renda_importacoes SET com_apolices=false WHERE tenant_id=:t AND id IN"
        " (SELECT importacao_id FROM justos_renda_competencias WHERE tenant_id=:t)",
        MOVIMENTO.format("2027-01-02", 1),
        MOVIMENTO.format("2027-01-03", -1),
    ],
    "emissao": [  # novembro nunca foi publicado
        "UPDATE justos_apolices SET emissao='2026-11-10'"
        " WHERE tenant_id=:t AND parcelas_originais=10",
    ],
}


@pytest.mark.parametrize("erro", [0, -100], ids=["so_a_marca", "e_valor_errado"])
@pytest.mark.parametrize("marca", MARCAS)
def test_valor_provado_que_so_uma_marca_do_crm_exclui_e_parcial(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, marca: str, erro: int
) -> None:
    outra = [linha("b", "50.00", "2026-12-11", (1, 12))]  # a marca de uma não depende da outra
    lista = {"b": "ativa"}
    mes, dia = (DEZ, date(2026, 12, 30)) if marca == "fora" else (JAN, date(2027, 1, 5))
    if mes == JAN:
        assert c.coletar(UTIL, [*INTEIRA, *outra], ATIVA | lista) and c.aberta == JAN
    marcar(monkeypatch, *MARCAS[marca])
    if erro:
        somar_ao_publicado(monkeypatch, mes, erro)
    venda = [linha("m", "30.00", str(dia))]  # dá ao mês um dia com valor
    assert c.coletar(dia, [*ENCOLHIDA, *outra, *venda], CANCELADA | lista)
    esperado = ("diverge", "calculo") if erro else ("parcial", "so_o_crm_exclui")
    assert ver(c, mes) == (*esperado, 7000, -erro)
    assert ver(c, mes, "liquida")[0] == esperado[0]


def test_cancelamento_que_so_conta_pela_emissao_do_crm_e_parcial(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """O arquivo a põe em novembro, nunca publicado; o CRM, em dezembro, e desconta."""
    c = Cenario(owner_engine, time_a, portal, monkeypatch, aberta=DEZ)
    novembro = [linha("a", "10.00", "2026-11-10", (1, 10))]
    assert c.coletar(date(2026, 12, 29), novembro, ATIVA)
    marcar(monkeypatch, "UPDATE justos_apolices SET emissao='2026-12-10' WHERE tenant_id=:t")
    assert c.coletar(date(2026, 12, 30), pagas("a", "10.00", "2026-11-10", 3), CANCELADA)
    assert ver(c, DEZ) == ("parcial", "so_o_crm_prova", 7000, 7000)


def test_apolice_que_o_extrato_mostra_fora_nao_depende_da_marca(c: Cenario) -> None:
    assert c.coletar(date(2026, 12, 30), ENCOLHIDA, CANCELADA)
    assert c.coletar(UTIL, [], {})
    assert ver(c, DEZ) == certo(0)


ESTORNADA = [*ENCOLHIDA, linha("a", "-10.00", "2027-02-10", (3, 3))]


@pytest.mark.parametrize("caso", ["estorno", "reativada", "erro_do_crm"])
def test_o_que_muda_depois_da_primeira_coleta_com_a_lista_confere(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch, caso: str
) -> None:
    with monkeypatch.context() as mp:
        antigo(mp)
        c = publicado(owner_engine, time_a, portal, monkeypatch)
        assert c.coletar(UTIL, INTEIRA, ATIVA) and c.aberta == JAN
        assert c.coletar(date(2027, 1, 5), ENCOLHIDA, CANCELADA)
        assert c.coletar(date(2027, 2, 1), ENCOLHIDA, CANCELADA) and c.aberta == FEV
    assert c.coletar(date(2027, 2, 2), ENCOLHIDA, CANCELADA)
    antes = ("parcial", "historico_incompleto", 0, 7000)
    assert (ver(c, JAN), ver(c, FEV)) == (antes, certo(0))
    if caso == "erro_do_crm":
        monkeypatch.setattr(apolices, "pago_comprovado", lambda *_: 2900)
    linhas, lista = (INTEIRA, ATIVA) if caso == "reativada" else (ESTORNADA, CANCELADA)
    fevereiro = {
        "estorno": certo(1000),
        "reativada": certo(-7000),
        "erro_do_crm": ("diverge", "calculo", 1000, 100),
    }[caso]
    for dia in (date(2027, 2, 10), date(2027, 2, 11), date(2027, 3, 2)):
        assert c.coletar(dia, linhas, lista)
        assert (ver(c, JAN), ver(c, FEV)) == (antes, fevereiro)


def test_ausente_da_primeira_coleta_com_a_lista_ja_descontada_no_mes_confere(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """O desconto de 06/01 é anterior à primeira coleta com a lista, mas é do mês dela: a apólice
    que faltou nessa coleta e voltou ainda precisa dele."""
    nova = {n: pagas("b", "50.00", "2027-01-05", n) for n in (10, 1)}
    lista = ATIVA | {"b": "ativa"}
    with monkeypatch.context() as mp:
        antigo(mp)
        c = publicado(owner_engine, time_a, portal, monkeypatch)
        assert c.coletar(date(2027, 1, 5), [*INTEIRA, *nova[10][:1]], lista) and c.aberta == JAN
        lista["b"] = "cancelada"
        assert c.coletar(date(2027, 1, 6), [*INTEIRA, *nova[1]], lista)
    assert c.coletar(date(2027, 1, 7), INTEIRA, ATIVA)
    assert c.coletar(date(2027, 1, 8), [*INTEIRA, *nova[1]], lista)
    assert (c.nas_metas(JAN), ver(c, JAN)) == (5000, certo(45000))


@pytest.mark.parametrize("erro_do_crm", [False, True])
def test_cancelada_vista_na_ultima_coleta_do_mes_sem_prova_e_parcial(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, erro_do_crm: bool
) -> None:
    if erro_do_crm:
        monkeypatch.setattr(apolices, "pago_comprovado", lambda *_: 2900)
    with monkeypatch.context() as mp:
        mp.setattr(prova, "conteudo", lambda *_: 1 / 0)
        assert c.coletar(date(2026, 12, 31), ENCOLHIDA, CANCELADA)
        assert ver(c, DEZ)[0] == "sem_prova"
    for dia in (UTIL, date(2027, 1, 5), date(2027, 2, 2)):
        assert c.coletar(dia, ENCOLHIDA, CANCELADA)
        if erro_do_crm:
            assert (ver(c, DEZ)[0], ver(c, JAN)[0]) == ("diverge", "diverge")
        else:
            esperado = ("parcial", "historico_incompleto")
            assert (ver(c, DEZ), ver(c, JAN)) == ((*esperado, 0, 7000), (*esperado, 0, 0))


MAR = date(2027, 3, 1)


@pytest.mark.parametrize("caso", ["cancelada", "reativada", "erro_do_crm", "nao_devolveu"])
def test_apolice_que_some_na_ultima_coleta_do_mes_e_volta_no_seguinte(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, caso: str
) -> None:
    """Nenhuma ponta de janeiro a mostra: o arquivo prova o valor, não o mês."""
    nova = {n: [*INTEIRA, *pagas("b", "50.00", "2027-01-05", n)] for n in (10, 1)}
    nova[10] = nova[10][:2]
    ativa, cancelada = ATIVA | {"b": "ativa"}, ATIVA | {"b": "cancelada"}
    if caso == "erro_do_crm":
        monkeypatch.setattr(apolices, "pago_comprovado", lambda *_: 4900)
    assert c.coletar(date(2027, 1, 5), nova[10], ativa) and c.aberta == JAN
    assert c.coletar(date(2027, 1, 6), nova[1], cancelada)
    assert c.coletar(date(2027, 1, 29), INTEIRA, ATIVA)
    if caso == "nao_devolveu":
        marcar(
            monkeypatch,
            "UPDATE justos_apolices_movimentos SET centavos=0"
            " WHERE tenant_id=:t AND dia>='2027-02-01'",
        )
    ativa_de_novo = caso in ("reativada", "nao_devolveu")
    volta = (nova[10], ativa) if ativa_de_novo else (nova[1], cancelada)
    fevereiro = -45000 if caso == "reativada" else 0
    for dia in (FEV, date(2027, 2, 2), date(2027, 3, 2)):
        assert c.coletar(dia, *volta)
        if caso == "erro_do_crm":
            assert ver(c, JAN) == ("diverge", "calculo", 0, 45100)
            assert ver(c, FEV) == ("diverge", "calculo", 45000, 0)
            continue
        if caso == "nao_devolveu":
            assert ver(c, JAN) == ("diverge", "calculo", 0, 45000)
            continue
        parcial = ("parcial", "historico_incompleto", 0)
        assert (ver(c, JAN), ver(c, FEV)) == ((*parcial, 45000), (*parcial, fevereiro))
    assert ver(c, MAR) == certo(0)


def as_(dia: date, hora: int) -> datetime:
    return datetime(dia.year, dia.month, dia.day, hora, tzinfo=FUSO)


ULTIMO = date(2026, 12, 31)


@pytest.mark.parametrize("troca_titular", [False, True])
@pytest.mark.parametrize("caso", ["cancelada", "estorno", "reativada", "erro_do_crm"])
def test_segunda_coleta_do_dia_sem_prova_e_parcial(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, caso: str, troca_titular: bool
) -> None:
    """A ponta de dezembro é a das 8h; só a das 15h, sem prova, viu a mudança."""
    estornada = [*ENCOLHIDA, linha("a", "-10.00", "2026-12-30", (3, 3))]
    cedo, tarde, dezembro, provado = {
        "cancelada": ((INTEIRA, ATIVA), (ENCOLHIDA, CANCELADA), 7000, 0),
        "estorno": ((ENCOLHIDA, CANCELADA), (estornada, CANCELADA), 8000, 7000),
        "reativada": ((ENCOLHIDA, CANCELADA), (INTEIRA, ATIVA), 0, 0),
        "erro_do_crm": ((INTEIRA, ATIVA), (ENCOLHIDA, CANCELADA), 7100, 0),
    }[caso]
    if caso == "erro_do_crm":
        monkeypatch.setattr(apolices, "pago_comprovado", lambda *_: 2900)
    if caso == "reativada":  # o desconto é de um dia, e a volta de outro
        assert c.coletar(date(2026, 12, 30), *cedo)
    assert c.coletar(as_(ULTIMO, 8), *cedo)
    if troca_titular:
        assert configurar(c.time, "davi").status_code == 200
    with monkeypatch.context() as mp:
        mp.setattr(prova, "conteudo", lambda *_: 1 / 0)
        assert c.coletar(as_(ULTIMO, 15), *tarde)
    if troca_titular:
        assert configurar(c.time, "lia").status_code == 200
    for dia in (UTIL, date(2027, 1, 5), date(2027, 2, 2)):
        assert c.coletar(dia, *tarde)
        situacao, motivo, arquivo, banco = ver(c, DEZ)
        if caso == "erro_do_crm":
            assert (situacao, ver(c, JAN)[0], banco) == ("diverge", "diverge", dezembro)
        else:
            assert (situacao, arquivo, banco) == ("parcial", provado, dezembro)
            assert motivo == "historico_incompleto"
            assert ver(c, JAN) == ("parcial", "historico_incompleto", 0, 0)
    assert ver(c, FEV) == certo(0)


def test_apolice_que_some_depois_da_segunda_coleta_do_dia_e_parcial(
    c: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert c.coletar(UTIL, INTEIRA, ATIVA) and c.aberta == JAN
    dia = date(2027, 1, 29)
    assert c.coletar(as_(dia, 8), INTEIRA, ATIVA)
    with monkeypatch.context() as mp:
        mp.setattr(prova, "conteudo", lambda *_: 1 / 0)
        assert c.coletar(as_(dia, 15), ENCOLHIDA, CANCELADA)
    for dia in (FEV, date(2027, 2, 2)):
        assert c.coletar(dia, [], {})
        assert ver(c, JAN) == ("parcial", "fora_do_extrato", 0, 7000)
        assert ver(c, FEV) == ("parcial", "fora_do_extrato", 0, 0)


@pytest.mark.parametrize("erro_do_crm", [False, True])
def test_desconto_errado_das_8h_diverge_mesmo_com_outra_coleta_no_dia(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, erro_do_crm: bool
) -> None:
    if erro_do_crm:
        monkeypatch.setattr(apolices, "pago_comprovado", lambda *_: 2900)
    assert c.coletar(as_(ULTIMO, 8), ENCOLHIDA, CANCELADA)
    outra = [*ENCOLHIDA, linha("m", "30.00", "2026-12-20")]
    with monkeypatch.context() as mp:
        mp.setattr(prova, "conteudo", lambda *_: 1 / 0)
        assert c.coletar(as_(ULTIMO, 15), outra, CANCELADA)
    for dia in (UTIL, date(2027, 2, 2)):
        assert c.coletar(dia, outra, CANCELADA)
        dezembro = ("diverge", "calculo", 7000, 7100) if erro_do_crm else certo(7000)
        assert (ver(c, DEZ), ver(c, JAN)) == (dezembro, certo(0))


def sem_prova(c: Cenario, mp: pytest.MonkeyPatch, quando: Any, *lido: Any) -> None:
    with mp.context() as m:
        m.setattr(prova, "conteudo", lambda *_: 1 / 0)
        assert c.coletar(quando, *lido)


def pago(mp: pytest.MonkeyPatch, centavos: int) -> None:
    """O primeiro cálculo erra o pago comprovado, e com ele o desconto que guarda."""
    mp.setattr(apolices, "pago_comprovado", lambda *_: centavos)


DEPOIS = (UTIL, date(2027, 1, 5), date(2027, 2, 2))
HISTORICO = ("parcial", "historico_incompleto")
COM_ESTORNO = [*ENCOLHIDA, linha("a", "-10.00", "2026-12-31", (3, 3))]


@pytest.mark.parametrize("outra", [True, False])
def test_erro_provado_as_8h_que_o_crm_corrige_depois_continua_divergente(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, outra: bool
) -> None:
    lido = ([*ENCOLHIDA, linha("m", "30.00", "2026-12-20")], CANCELADA)
    with monkeypatch.context() as mp:
        pago(mp, 2900)
        assert c.coletar(as_(ULTIMO, 8), ENCOLHIDA, CANCELADA)
        if outra:
            sem_prova(c, mp, as_(ULTIMO, 15), *lido)
    for dia in DEPOIS:
        assert c.coletar(dia, *lido)
        assert ver(c, DEZ) == ("diverge", "calculo", 7000, 7100)
        assert ver(c, JAN) == ("diverge", "calculo", 0, -100)
    assert ver(c, FEV) == certo(0)


def test_erro_das_8h_corrigido_junto_com_um_estorno_novo_continua_divergente(
    c: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    mensal = linha("m", "30.00", "2026-12-20")  # sem ela a segunda coleta não grava posição
    with monkeypatch.context() as mp:
        pago(mp, 2900)
        assert c.coletar(as_(ULTIMO, 8), ENCOLHIDA, CANCELADA)
        sem_prova(c, mp, as_(ULTIMO, 15), [*ENCOLHIDA, mensal], CANCELADA)
    estornada = [*ENCOLHIDA, mensal, linha("a", "-10.00", "2027-01-04", (3, 3))]
    for dia in DEPOIS:
        assert c.coletar(dia, estornada, CANCELADA)
        assert ver(c, DEZ) == ("diverge", "calculo", 7000, 7100)
        assert ver(c, JAN) == ("diverge", "calculo", 1000, 900)


@pytest.mark.parametrize("volta", [False, True])
def test_erro_das_8h_da_apolice_que_some_depois_continua_divergente(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, volta: bool
) -> None:
    with monkeypatch.context() as mp:
        pago(mp, 2900)
        assert c.coletar(as_(ULTIMO, 8), ENCOLHIDA, CANCELADA)
        sem_prova(
            c, mp, as_(ULTIMO, 15), [*ENCOLHIDA, linha("m", "30.00", "2026-12-20")], CANCELADA
        )
        assert c.coletar(UTIL, ENCOLHIDA, {})
        assert c.coletar(date(2027, 1, 29), ENCOLHIDA, {})
        assert c.coletar(FEV, ENCOLHIDA, CANCELADA if volta else {})
    assert ver(c, DEZ) == ("diverge", "calculo", 7000, 7100)
    assert ver(c, FEV)[0] != "diverge"


@pytest.mark.parametrize("caso", ["outro_estorno", "some_e_volta"])
def test_estorno_das_15h_que_os_arquivos_confirmam_depois_e_parcial(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, caso: str
) -> None:
    """A data do estorno no extrato separa o das 15h do que veio em janeiro."""
    assert c.coletar(as_(ULTIMO, 8), ENCOLHIDA, CANCELADA)
    sem_prova(c, monkeypatch, as_(ULTIMO, 15), COM_ESTORNO, CANCELADA)
    dia, lido, janeiro = date(2027, 1, 5), COM_ESTORNO, 0
    if caso == "some_e_volta":
        assert c.coletar(date(2027, 1, 29), COM_ESTORNO, {})
        dia = FEV
    else:
        lido, janeiro = [*COM_ESTORNO, linha("a", "-10.00", "2027-01-05", (2, 3))], 1000
    for quando in (dia, date(2027, 2, 2)):
        assert c.coletar(quando, *(lido, CANCELADA))
        assert ver(c, DEZ) == (*HISTORICO, 7000, 8000)
        assert (ver(c, JAN)[0], ver(c, JAN)[3]) == ("parcial", janeiro)


@pytest.mark.parametrize("corrige", [False, True])
def test_erro_das_8h_com_estorno_as_15h_nao_culpa_o_mes_seguinte(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, corrige: bool
) -> None:
    with monkeypatch.context() as mp:
        pago(mp, 2900)
        assert c.coletar(as_(ULTIMO, 8), ENCOLHIDA, CANCELADA)
        pago(mp, 1900)
        sem_prova(c, mp, as_(ULTIMO, 15), COM_ESTORNO, CANCELADA)
        if not corrige:
            for dia in DEPOIS:
                assert c.coletar(dia, COM_ESTORNO, CANCELADA)
                assert ver(c, DEZ) == ("diverge", "calculo", 8000, 8100)
                assert ver(c, JAN) == (*HISTORICO, 0, 0)
            return
    for dia in DEPOIS:
        assert c.coletar(dia, COM_ESTORNO, CANCELADA)
        assert (ver(c, DEZ)[0], ver(c, DEZ)[3]) == ("diverge", 8100)


@pytest.mark.parametrize("estorno_as", [8, 15])
def test_erro_de_mes_sem_prova_fica_nele_e_nao_nos_meses_certos(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, estorno_as: int
) -> None:
    """Dezembro só tem a coleta sem prova, com 100 a mais; o estorno de janeiro está certo."""
    dia = date(2027, 1, 29)
    estornada = [*ENCOLHIDA, linha("a", "-10.00", "2027-01-29", (3, 3))]
    with monkeypatch.context() as mp:
        pago(mp, 2900)
        sem_prova(c, mp, ULTIMO, ENCOLHIDA, CANCELADA)
        if estorno_as == 8:
            pago(mp, 1900)
        assert c.coletar(as_(dia, 8), estornada if estorno_as == 8 else ENCOLHIDA, CANCELADA)
        pago(mp, 1900)
        com_mensal = [*estornada, linha("m", "30.00", "2027-01-20")]
        sem_prova(c, mp, as_(dia, 15), com_mensal, CANCELADA)
        for depois in (FEV, date(2027, 2, 2), date(2027, 3, 2)):
            assert c.coletar(depois, com_mensal, CANCELADA)
            assert ver(c, DEZ) == ("diverge", "calculo", 7000, 7100)
            assert (ver(c, JAN)[0], ver(c, JAN)[3]) == ("parcial", 1000)
            assert ver(c, FEV)[0] != "diverge"
    assert ver(c, MAR) == certo(0)


def test_erro_de_mes_sem_prova_corrigido_depois_continua_divergente(
    c: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    dia = date(2027, 1, 29)
    estornada = [*ENCOLHIDA, linha("a", "-10.00", "2027-01-29", (3, 3))]
    with monkeypatch.context() as mp:
        pago(mp, 2900)
        sem_prova(c, mp, ULTIMO, ENCOLHIDA, CANCELADA)
        assert c.coletar(as_(dia, 8), ENCOLHIDA, CANCELADA)
        pago(mp, 1900)
        sem_prova(c, mp, as_(dia, 15), estornada, CANCELADA)
    for depois in (FEV, date(2027, 2, 2)):
        assert c.coletar(depois, estornada, CANCELADA)
        assert ver(c, DEZ) == ("diverge", "calculo", 7000, 7100)
        assert (ver(c, JAN)[0], ver(c, JAN)[3]) == ("parcial", 1000)
        assert ver(c, FEV) == ("diverge", "calculo", 0, -100)


def test_erro_de_mes_sem_prova_da_apolice_que_some_depois_continua_divergente(
    c: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    dia = date(2027, 1, 29)
    estornada = [*ENCOLHIDA, linha("a", "-10.00", "2027-01-29", (3, 3))]
    with monkeypatch.context() as mp:
        pago(mp, 2900)
        sem_prova(c, mp, ULTIMO, ENCOLHIDA, CANCELADA)
        assert c.coletar(as_(dia, 8), ENCOLHIDA, CANCELADA)
        pago(mp, 1900)
        sem_prova(c, mp, as_(dia, 15), estornada, CANCELADA)
        assert c.coletar(FEV, estornada, {})
    assert ver(c, DEZ) == ("diverge", "calculo", 7000, 7100)
    assert (ver(c, JAN)[0], ver(c, FEV)[0]) == ("parcial", "parcial")


@pytest.mark.parametrize("caso", ["certo", "erro", "erro_e_estorno", "reativada_e_recancelada"])
def test_apolice_que_faltou_e_volta_em_dia_de_duas_coletas(
    c: Cenario, monkeypatch: pytest.MonkeyPatch, caso: str
) -> None:
    """A "b" falta na ponta de janeiro e volta em 01/02 às 8h, com outra coleta às 15h."""
    inteira = ([*INTEIRA, *pagas("b", "50.00", "2027-01-05", 10)[:1]], ATIVA | {"b": "ativa"})
    paga = [*INTEIRA, *pagas("b", "50.00", "2027-01-05", 1)]
    encolhida = (paga, ATIVA | {"b": "cancelada"})
    estornada = ([*paga, linha("b", "-10.00", "2027-02-01", (1, 1))], encolhida[1])
    tarde = encolhida if caso in ("erro", "reativada_e_recancelada") else estornada
    errado = 100 if caso.startswith("erro") else 0
    with monkeypatch.context() as mp:
        assert c.coletar(date(2027, 1, 5), *inteira)
        if errado:
            pago(mp, 4900)
        assert c.coletar(date(2027, 1, 6), *encolhida)
        assert c.coletar(date(2027, 1, 29), INTEIRA, ATIVA)
        assert c.coletar(as_(FEV, 8), *(inteira if caso.startswith("reativada") else encolhida))
        if caso == "erro_e_estorno":
            pago(mp, 3900)
        sem_prova(c, mp, as_(FEV, 15), *tarde)
        fevereiro = 1000 if tarde is estornada else 0
        for dia in (MAR, date(2027, 3, 2)):
            assert c.coletar(dia, *tarde)
            assert (ver(c, JAN)[0], ver(c, JAN)[3]) == (
                "diverge" if errado else "parcial", 45000 + errado,
            )  # fmt: skip
            assert ver(c, FEV)[3] == fevereiro
            if caso != "erro":  # sem a sobra do dia, o mês da volta também fica a ver (t061d)
                assert (ver(c, FEV)[0], ver(c, MAR)[0]) == ("parcial", "parcial")


def test_movimentos_do_dia_que_se_anulam_contam_como_movimento(
    c: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert c.coletar(date(2026, 12, 30), ENCOLHIDA, CANCELADA)
    assert c.coletar(as_(ULTIMO, 8), INTEIRA, ATIVA)
    sem_prova(c, monkeypatch, as_(ULTIMO, 15), ENCOLHIDA, CANCELADA)
    for dia in DEPOIS:
        assert c.coletar(dia, ENCOLHIDA, CANCELADA)
        assert ver(c, DEZ) == (*HISTORICO, 0, 7000)
        assert ver(c, JAN) == (*HISTORICO, 0, 0)
    assert ver(c, FEV) == certo(0)


def test_estorno_na_segunda_coleta_do_dia_da_primeira_com_a_lista(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as mp:
        antigo(mp)
        c = publicado(owner_engine, time_a, portal, monkeypatch)
        assert c.coletar(UTIL, INTEIRA, ATIVA) and c.aberta == JAN
        assert c.coletar(date(2027, 1, 5), ENCOLHIDA, CANCELADA)
        assert c.coletar(FEV, ENCOLHIDA, CANCELADA) and c.aberta == FEV
    dia = date(2027, 2, 10)
    assert c.coletar(as_(dia, 8), ENCOLHIDA, CANCELADA)
    for quando in (as_(dia, 15), as_(date(2027, 2, 11), 8), as_(date(2027, 3, 2), 8)):
        assert c.coletar(quando, ESTORNADA, CANCELADA)
        assert ver(c, JAN) == ("parcial", "historico_incompleto", 0, 7000)
        assert ver(c, FEV) == certo(1000)


def test_desconto_da_regra_antiga_e_parcial(c: Cenario) -> None:
    assert c.coletar(UTIL, INTEIRA, ATIVA)
    assert c.coletar(date(2027, 1, 5), ENCOLHIDA, CANCELADA)
    assert ver(c, JAN) == certo(7000)
    sql(
        c.engine,
        "UPDATE justos_apolices SET diferenca_regra=500 WHERE tenant_id=:t",
        t=c.time.tenant,
    )
    assert c.coletar(date(2027, 1, 6), ENCOLHIDA, CANCELADA)
    assert ver(c, JAN) == ("parcial", "desconto_da_regra_antiga", 0, 7500)


def test_parcela_cobrada_duas_vezes_com_estorno_parcial_nao_prova_o_pago(c: Cenario) -> None:
    for dia in (UTIL, date(2027, 2, 1)):
        assert c.coletar(dia, INTEIRA, ATIVA)
    linhas = [
        *ENCOLHIDA,
        linha("a", "10.00", "2027-01-10", (3, 3)),
        linha("a", "-5.00", "2027-02-02", (3, 3)),
    ]
    assert c.coletar(date(2027, 2, 3), linhas, CANCELADA)
    assert ver(c, FEV) == ("parcial", "pagamento_sem_prova", 0, 0)


def test_cancelada_com_mes_ilegivel_desde_a_emissao_nao_prova_o_valor(c: Cenario) -> None:
    for dia in (UTIL, date(2027, 2, 1)):
        assert c.coletar(dia, INTEIRA, ATIVA)
    repetida = [*ENCOLHIDA, *[linha("x", "5.00", "2027-01-05", (3, 10))] * 2]
    assert c.coletar(date(2027, 2, 2), repetida, CANCELADA)
    assert ver(c, FEV) == ("parcial", "mes_ilegivel", 0, 0)
