# ruff: noqa: F811, E402
"""Desconto da Justos que perde a prova, inteira ou em parte (specs 052 e 053, #557): os dois
cálculos na mesma coleta. Só dados fictícios, PostgreSQL com RLS e disco temporário."""

import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos import apolices, prova
from tests.test_justos_coleta_db import portal  # noqa: F401
from tests.test_justos_coletor import linha, pagas
from tests.test_justos_conferencia_canceladas_db import (
    ATIVA,
    CANCELADA,
    FEV,
    MOVIMENTO,
    VIRADA,
    certo,
    marcar,
    ver,
)
from tests.test_justos_db import sql
from tests.test_justos_fechamento_db import DEZ, JAN, UTIL, Cenario
from tests.test_metas_c1 import Time, time_a  # noqa: F401

FIM = date(2026, 12, 31)
PARCIAL = ("parcial", "historico_incompleto")
INSTAVEL = ("parcial", "estorno_instavel")


def retido(centavos: int) -> tuple[Any, ...]:
    """Mês fechado que guarda um desconto sem prova: o valor não muda, mas não é "confere"."""
    return *PARCIAL, centavos, centavos


def jan(dia: int) -> date:
    return date(2027, 1, dia)


def volta(n: int, de: int, dia: str = "2026-12-20", valor: str = "50.00") -> Any:
    return linha("a", f"-{valor}", dia, (n, de))


DUAS = pagas("a", "50.00", "2026-12-10", 2)
E1, E2 = volta(1, 2), volta(2, 2, "2026-12-21")
TRES = pagas("a", "10.00", "2026-12-10", 3)
E3 = volta(3, 3, valor="10.00")
QUATRO = pagas("a", "10.00", "2026-12-10", 4)
# Vendida, com a prova inteira, depois de perder parte, descontado antes e o que segue provado.
PARCIAIS: dict[str, tuple[Any, Any, Any, int, int]] = {
    "duas_parcelas": (DUAS, [*DUAS, E1, E2], [*DUAS, E2], 10000, 5000),
    "com_reducao": (
        [linha("a", "10.00", "2026-12-10", (1, 10))], [*TRES, E3], TRES, 8000, 7000,
    ),
    "estorno_menor": (DUAS, [*DUAS, E1], [*DUAS, volta(1, 2, valor="20.00")], 5000, 2000),
}  # fmt: skip
parciais = pytest.mark.parametrize("caso", PARCIAIS)


@pytest.fixture
def vazio(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> Cenario:
    return Cenario(owner_engine, time_a, portal, monkeypatch)


def vender(c: Cenario, linhas: Any) -> None:
    assert c.coletar(date(2026, 12, 29), linhas, ATIVA)
    assert c.publicar() == 200


def cancelar(c: Cenario, dia: date | datetime, linhas: Any) -> None:
    assert c.coletar(dia, linhas, CANCELADA)


def descontos(c: Cenario) -> dict[date, int]:
    linhas = sql(
        c.engine, "SELECT dia,centavos FROM justos_apolices_movimentos WHERE centavos<>0 ORDER BY 1"
    )
    return {r.dia: r.centavos for r in linhas}


def motivo(c: Cenario) -> str | None:
    [(valor,)] = sql(c.engine, "SELECT a_conferir FROM justos_apolices")
    return valor  # type: ignore[no-any-return]


@parciais
def test_parte_sem_prova_volta_no_dia_do_desconto(vazio: Cenario, caso: str) -> None:
    c = vazio
    venda, com, sem, antes, resta = PARCIAIS[caso]
    vender(c, venda)
    cancelar(c, FIM, com)
    assert descontos(c) == {FIM: antes}
    for dia in (VIRADA, VIRADA, UTIL):  # a coleta do dia 4 é a que fecha dezembro
        cancelar(c, dia, sem)
        assert descontos(c) == {FIM: resta}
        assert (c.nas_metas(JAN), ver(c, DEZ), ver(c, JAN)) == (0, certo(resta), certo(0))
    assert c.aberta == JAN
    # fechado o mês, o arquivo não diz se a parte se perdeu antes ou depois disso
    for dia in (jan(5), date(2027, 2, 2)):
        cancelar(c, dia, sem)
        assert descontos(c) == {FIM: resta}
        assert ver(c, DEZ) == (*PARCIAL, resta, resta)
        assert ver(c, JAN) == (*PARCIAL, 0, 0)
    assert ver(c, FEV) == certo(0)


@parciais
def test_parte_sem_prova_com_o_mes_fechado_nao_muda_nada(vazio: Cenario, caso: str) -> None:
    c = vazio
    venda, com, sem, antes, resta = PARCIAIS[caso]
    vender(c, venda)
    for dia in (FIM, UTIL):
        cancelar(c, dia, com)
    assert c.aberta == JAN
    for n in (5, 6, 7):
        cancelar(c, jan(n), sem)
        assert descontos(c) == {FIM: antes} and motivo(c)
        assert ver(c, DEZ) == retido(antes)
        assert ver(c, JAN) == ("parcial", motivo(c), 0, 0)
    for n in (8, 9):  # a prova volta: nada desconta duas vezes
        cancelar(c, jan(n), com)
        assert descontos(c) == {FIM: antes} and motivo(c) is None
        assert (ver(c, DEZ), ver(c, JAN)[2:]) == (certo(antes), (0, 0))
        if caso == "com_reducao":  # um estorno só
            assert ver(c, JAN)[0] == "confere"
        else:  # some e volta com mais de um valor: avisa, mesmo com a conta certa
            assert ver(c, JAN)[:2] == INSTAVEL


@parciais
def test_prova_parcial_que_some_e_volta(vazio: Cenario, caso: str) -> None:
    c = vazio
    venda, com, sem, antes, resta = PARCIAIS[caso]
    vender(c, venda)
    cancelar(c, FIM, com)
    for dia in (VIRADA, UTIL):
        cancelar(c, dia, sem)
    for n in (6, 7):  # com dezembro já fechado, o desconto é do dia em que a prova volta
        cancelar(c, jan(n), com)
        assert descontos(c) == {FIM: resta, jan(6): antes - resta}
        assert ver(c, DEZ) == (*PARCIAL, resta, resta)
        motivo_jan = PARCIAL if caso == "com_reducao" else INSTAVEL
        assert ver(c, JAN) == (*motivo_jan, 0, antes - resta)
    cancelar(c, jan(8), sem)  # e some de novo: sai do dia novo, não de dezembro
    assert descontos(c) == {FIM: resta}


def test_perda_parcial_junto_com_parcela_paga_nova(vazio: Cenario) -> None:
    """10 x 10, 3 pagas, a 3ª estornada: -80. Some o estorno (10, volta em dezembro) e entra a 4ª
    paga (10, fato novo: volta no dia da coleta)."""
    c = vazio
    vender(c, PARCIAIS["com_reducao"][0])
    cancelar(c, FIM, [*TRES, E3])
    for _ in range(2):
        cancelar(c, VIRADA, QUATRO)
        assert descontos(c) == {FIM: 7000, VIRADA: -1000}
        assert (ver(c, DEZ), ver(c, JAN)) == (certo(7000), certo(-1000))


def test_perda_parcial_de_mes_fechado_junto_com_parcela_paga_nova(vazio: Cenario) -> None:
    c = vazio
    vender(c, PARCIAIS["com_reducao"][0])
    for dia in (FIM, UTIL):
        cancelar(c, dia, [*TRES, E3])
    for n in (5, 6):  # só a parcela paga volta; a parte sem prova de dezembro fica
        cancelar(c, jan(n), QUATRO)
        assert descontos(c) == {FIM: 8000, jan(5): -1000} and motivo(c) == "pagamento_sem_prova"
        assert ver(c, DEZ) == retido(8000)
        assert ver(c, JAN) == ("parcial", "pagamento_sem_prova", -1000, -1000)


def test_parcela_paga_nova_segue_no_dia_da_coleta(vazio: Cenario) -> None:
    c = vazio
    vender(c, PARCIAIS["com_reducao"][0])
    cancelar(c, FIM, TRES)
    cancelar(c, VIRADA, QUATRO)
    assert descontos(c) == {FIM: 7000, VIRADA: -1000}
    assert (ver(c, DEZ), ver(c, JAN)) == (certo(7000), certo(-1000))


@pytest.mark.parametrize("some", ["o_de_dezembro", "o_de_janeiro"])
@pytest.mark.parametrize("fechado", [False, True])
def test_cada_estorno_volta_no_mes_em_que_descontou(
    vazio: Cenario, some: str, fechado: bool
) -> None:
    c = vazio
    vender(c, DUAS)
    cancelar(c, FIM, [*DUAS, E1])
    if fechado:
        cancelar(c, UTIL, [*DUAS, E1])
    dia = jan(5) if fechado else VIRADA
    cancelar(c, dia, [*DUAS, E1, E2])
    assert descontos(c) == {FIM: 5000, dia: 5000}
    cancelar(c, jan(6) if fechado else jan(3), [*DUAS, E2 if some == "o_de_dezembro" else E1])
    if some == "o_de_janeiro":
        assert descontos(c) == {FIM: 5000}
        # a ponta de janeiro é a própria coleta: o arquivo de hoje só prova dezembro
        assert (ver(c, DEZ)[2:], ver(c, JAN)[2:]) == ((5000, 5000), (0, 0))
    elif fechado:
        assert descontos(c) == {FIM: 5000, dia: 5000}
        assert ver(c, DEZ) == retido(5000)
    else:
        assert descontos(c) == {dia: 5000}
        assert (ver(c, DEZ), ver(c, JAN)) == ((*PARCIAL, 0, 0), (*PARCIAL, 0, 5000))
    assert "diverge" not in (ver(c, DEZ)[0], ver(c, JAN)[0])


@pytest.mark.parametrize("prova_de", ["nenhuma", "so_a_ultima"])
def test_sem_o_arquivo_da_coleta_anterior_nada_quebra(
    vazio: Cenario, monkeypatch: pytest.MonkeyPatch, prova_de: str
) -> None:
    """Sem arquivo que explique o desconto não dá para separar a perda do fato novo: vale o dia da
    coleta. Com a última coleta sem prova, a busca vai à anterior que explica o mesmo desconto."""
    c = vazio
    vender(c, DUAS)
    if prova_de == "so_a_ultima":
        cancelar(c, date(2026, 12, 30), [*DUAS, E1, E2])
    with monkeypatch.context() as mp:
        mp.setattr(prova, "conteudo", lambda *_: 1 / 0)
        cancelar(c, FIM, [*DUAS, E1, E2])
    cancelar(c, VIRADA, [*DUAS, E2])
    if prova_de == "so_a_ultima":
        assert descontos(c) == {date(2026, 12, 30): 5000}
    else:
        assert descontos(c) == {FIM: 10000, VIRADA: -5000}


@pytest.mark.parametrize("erro", ["mes_seguinte", "nao_devolveu"])
def test_parte_que_o_crm_devolve_no_mes_errado_diverge(
    vazio: Cenario, monkeypatch: pytest.MonkeyPatch, erro: str
) -> None:
    c = vazio
    vender(c, DUAS)
    cancelar(c, FIM, [*DUAS, E1, E2])
    errar = [MOVIMENTO.format("2026-12-30", 5000)]
    if erro == "mes_seguinte":
        errar.append(MOVIMENTO.format("2027-01-02", -5000))
    with monkeypatch.context() as mp:
        marcar(mp, *errar)
        cancelar(c, VIRADA, [*DUAS, E2])
    assert ver(c, DEZ) == ("diverge", "calculo", 5000, 10000)
    if erro == "mes_seguinte":
        assert ver(c, JAN) == ("diverge", "calculo", 0, -5000)
        for dia in (UTIL, jan(5), date(2027, 2, 2)):  # e o fechamento não esconde o erro
            cancelar(c, dia, [*DUAS, E2])
            assert ver(c, JAN)[0] == "diverge"


COBRADA = [linha("m", "100.00", "2026-12-29")]
DEVOLVIDA = [*COBRADA, linha("m", "-100.00", "2026-12-30")]


def test_mensal_cujo_estorno_some_volta_no_mes_do_estorno(vazio: Cenario) -> None:
    c = vazio
    vender(c, COBRADA)
    assert c.coletar(FIM, DEVOLVIDA, {})
    assert descontos(c) == {date(2026, 12, 30): 10000}
    for dia in (VIRADA, UTIL, jan(5)):
        assert c.coletar(dia, COBRADA, {})
        assert descontos(c) == {} and motivo(c) is None
        assert (c.nas_metas(DEZ), ver(c, DEZ), ver(c, JAN)) == (10000, certo(0), certo(0))
    assert c.coletar(jan(6), DEVOLVIDA, {})  # o estorno volta com dezembro já fechado
    assert descontos(c) == {jan(6): 10000}
    assert ver(c, JAN) == ("parcial", "estorno_de_mes_fechado", 0, 10000)


def test_mensal_cujo_estorno_some_com_o_mes_fechado_nao_muda(vazio: Cenario) -> None:
    c = vazio
    vender(c, COBRADA)
    for dia in (FIM, UTIL):
        assert c.coletar(dia, DEVOLVIDA, {})
    for n in (5, 6):
        assert c.coletar(jan(n), COBRADA, {})
        assert descontos(c) == {date(2026, 12, 30): 10000} and motivo(c) == "pagamento_sem_prova"
        assert ver(c, DEZ) == ("parcial", "so_o_crm_prova", 0, 10000)
        assert ver(c, JAN) == certo(0)
    assert c.coletar(jan(7), DEVOLVIDA, {})
    assert descontos(c) == {date(2026, 12, 30): 10000} and motivo(c) is None
    assert ver(c, DEZ) == certo(10000)


@pytest.mark.parametrize("erro", ["mes_seguinte", "nao_devolveu"])
def test_mensal_que_o_crm_nao_devolve_no_mes_do_estorno_diverge(
    vazio: Cenario, monkeypatch: pytest.MonkeyPatch, erro: str
) -> None:
    c = vazio
    vender(c, COBRADA)
    assert c.coletar(FIM, DEVOLVIDA, {})
    errar = [MOVIMENTO.format("2026-12-31", 10000)]
    if erro == "mes_seguinte":
        errar.append(MOVIMENTO.format("2027-01-02", -10000))
    with monkeypatch.context() as mp:
        marcar(mp, *errar)
        assert c.coletar(VIRADA, COBRADA, {})
    assert ver(c, DEZ) == ("diverge", "calculo", 0, 10000)
    if erro == "mes_seguinte":
        for dia in (UTIL, jan(5)):
            assert c.coletar(dia, COBRADA, {})
            assert (ver(c, DEZ)[0], ver(c, JAN)[0]) == ("diverge", "diverge")


# O estorno de 30 desconta em janeiro, que fecha; o de 40, em fevereiro. Depois se perde tudo: some
# a cobrança da parcela 1 devolvida, ou os estornos.
A_VISTA = [linha("a", "100.00", "2026-12-10", (1, 1))]
V1, V2 = volta(1, 1, "2027-01-05", "30.00"), volta(1, 1, "2027-02-02", "40.00")


def test_parte_em_mes_aberto_volta_e_a_de_mes_fechado_fica(vazio: Cenario) -> None:
    c = vazio
    vender(c, A_VISTA)
    cancelar(c, UTIL, A_VISTA)
    for dia in (jan(5), FEV):
        cancelar(c, dia, [*A_VISTA, V1])
    assert c.aberta == FEV
    cancelar(c, date(2027, 2, 2), [*A_VISTA, V1, V2])
    assert descontos(c) == {jan(5): 3000, date(2027, 2, 2): 4000}
    for n in (3, 4):
        cancelar(c, date(2027, 2, n), A_VISTA)
        assert descontos(c) == {jan(5): 3000} and motivo(c) == "a_vista"
        assert (c.nas_metas(JAN), c.nas_metas(FEV)) == (-3000, 0)
        assert (ver(c, JAN), ver(c, FEV)) == (retido(3000), ("parcial", "a_vista", 0, 0))
    for n in (5, 6):  # volta só o de fevereiro: 40 provados, e 30 já saíram em janeiro
        cancelar(c, date(2027, 2, n), [*A_VISTA, V2])
        assert descontos(c) == {jan(5): 3000, date(2027, 2, 5): 1000}
    cancelar(c, date(2027, 2, 8), [*A_VISTA, V1, V2])  # e a prova inteira: 70, uma vez só
    assert sum(descontos(c).values()) == 7000 and descontos(c)[jan(5)] == 3000
    assert "diverge" not in (ver(c, JAN)[0], ver(c, FEV)[0])


@pytest.mark.parametrize("erro", [False, True])
def test_parte_aberta_que_o_crm_devolve_depois_do_mes_dela_diverge(
    vazio: Cenario, monkeypatch: pytest.MonkeyPatch, erro: bool
) -> None:
    """Dezembro fechado (10), janeiro aberto (20), e a prova se perde em 01/02."""
    c = vazio
    w1, w2 = volta(1, 1, "2026-12-20", "10.00"), volta(1, 1, "2027-01-20", "20.00")
    vender(c, A_VISTA)
    for dia in (FIM, UTIL):
        cancelar(c, dia, [*A_VISTA, w1])
    cancelar(c, jan(29), [*A_VISTA, w1, w2])
    assert (ver(c, DEZ), ver(c, JAN)) == (certo(1000), certo(2000))
    if erro:  # devolve em fevereiro, com janeiro ainda aberto
        marcar(
            monkeypatch, MOVIMENTO.format("2027-01-28", 2000), MOVIMENTO.format("2027-02-01", -2000)
        )
    cancelar(c, FEV, A_VISTA)
    assert (descontos(c)[FIM], ver(c, DEZ)) == (1000, retido(1000))
    if erro:
        assert (ver(c, JAN)[0], ver(c, FEV)[0]) == ("diverge", "diverge")
    else:
        assert descontos(c) == {FIM: 1000}
        assert (ver(c, JAN), ver(c, FEV)) == (("parcial", "a_vista", 0, 0),) * 2


def test_o_desconto_guardado_nao_passa_do_que_a_conta_permite(vazio: Cenario) -> None:
    """Em toda ordem de perda e volta dos dois estornos: 0 <= desconto <= pago, sem dobro."""
    c = vazio
    vender(c, DUAS)
    provas = [[E1, E2], [E1], [E2], [], [E1, E2], [E2], [E1, E2]]
    for n, estornos in enumerate(provas):
        cancelar(c, jan(2 + n), [*DUAS, *estornos])
        total = sum(descontos(c).values())
        assert len(estornos) * 5000 <= total <= 10000
    assert total == 10000 and apolices.segredo()


# Vendida e cancelada entre duas coletas: a primeira que a vê já a mostra cancelada.
OUTRA = [linha("x", "1.00", "2026-12-05", (1, 12))]
JA = {"x": "ativa", "a": "cancelada"}


def anterior(c: Cenario) -> None:
    assert c.coletar(date(2026, 12, 9), OUTRA, {"x": "ativa"})
    assert c.publicar() == 200


def da_anual(c: Cenario) -> tuple[Any, ...]:
    [r] = sql(
        c.engine,
        "SELECT parcelas_originais,a_conferir FROM justos_apolices"
        " WHERE emissao='2026-12-10' OR emissao='2026-11-10'",
    )
    return tuple(r)


@pytest.mark.parametrize("valor", ["100.00", "60.00"])
def test_a_vista_ja_cancelada_na_primeira_vista_desconta_o_estorno(
    vazio: Cenario, valor: str
) -> None:
    c, centavos = vazio, int(valor[:-3]) * 100
    anterior(c)
    linhas = [*OUTRA, *A_VISTA, volta(1, 1, valor=valor)]
    for dia in (FIM, FIM, VIRADA, UTIL, jan(5), date(2027, 2, 2)):
        assert c.coletar(dia, linhas, JA)
        assert descontos(c) == {FIM: centavos} and da_anual(c) == (None, None)
        assert c.nas_metas(DEZ) == 1200 + 10000 - centavos
        assert ver(c, DEZ) == certo(centavos)
    # some o estorno: com dezembro fechado, nada muda
    assert c.coletar(date(2027, 2, 3), [*OUTRA, *A_VISTA], JA)
    assert descontos(c) == {FIM: centavos} and da_anual(c) == (None, "original_desconhecido")
    assert ver(c, DEZ) == retido(centavos)


def test_a_vista_ja_cancelada_que_perde_a_prova_volta_no_mes_aberto(vazio: Cenario) -> None:
    c = vazio
    anterior(c)
    assert c.coletar(FIM, [*OUTRA, *A_VISTA, volta(1, 1)], JA)
    assert c.coletar(VIRADA, [*OUTRA, *A_VISTA, volta(1, 1, valor="20.00")], JA)
    assert descontos(c) == {FIM: 2000} and ver(c, DEZ) == certo(2000)
    assert c.coletar(jan(3), [*OUTRA, *A_VISTA], JA)
    assert descontos(c) == {} and da_anual(c) == (None, "original_desconhecido")
    assert "diverge" not in (ver(c, DEZ)[0], ver(c, JAN)[0])


def test_a_vista_ja_cancelada_reativada_devolve_no_dia_da_coleta(vazio: Cenario) -> None:
    c = vazio
    anterior(c)
    linhas = [*OUTRA, *A_VISTA, volta(1, 1)]
    assert c.coletar(FIM, linhas, JA)
    for _ in range(2):
        assert c.coletar(VIRADA, linhas, JA | {"a": "ativa"})
        assert descontos(c) == {FIM: 5000, VIRADA: -5000}
        assert da_anual(c) == (None, "original_desconhecido")
        assert "diverge" not in (ver(c, DEZ)[0], ver(c, JAN)[0])


NOVEMBRO = [linha("a", "100.00", "2026-11-10", (1, 1)), volta(1, 1, "2026-11-20")]


@pytest.mark.parametrize(
    "linhas",
    [
        A_VISTA,
        [*DUAS, E1],
        NOVEMBRO,
    ],
    ids=["sem_estorno", "parcelada", "venda_de_mes_fechado"],
)
def test_ja_cancelada_sem_prova_parcelada_ou_de_mes_fechado_fica_a_conferir(
    vazio: Cenario, linhas: Any
) -> None:
    c = vazio
    anterior(c)
    for dia in (FIM, VIRADA):
        assert c.coletar(dia, [*OUTRA, *linhas], JA)
        assert descontos(c) == {} and da_anual(c) == (None, "original_desconhecido")
        assert ver(c, DEZ)[2:] == (0, 0) and ver(c, DEZ)[0] != "diverge"


def test_estorno_de_venda_que_ja_fechou_sem_desconto_continua_a_conferir(vazio: Cenario) -> None:
    c = vazio
    anterior(c)
    for dia in (FIM, UTIL):
        assert c.coletar(dia, [*OUTRA, *A_VISTA], JA)
    assert c.aberta == JAN
    for n in (5, 6):
        assert c.coletar(jan(n), [*OUTRA, *A_VISTA, volta(1, 1, "2027-01-05")], JA)
        assert descontos(c) == {} and da_anual(c) == (None, "original_desconhecido")
        assert (c.nas_metas(JAN), ver(c, JAN)[2:]) == (0, (0, 0))
        assert ver(c, JAN)[0] != "diverge"


def test_a_vista_ja_cancelada_em_mes_manual_nao_desconta(vazio: Cenario) -> None:
    """A venda não contou: dezembro é lançado à mão."""
    c = vazio
    sql(
        c.engine,
        "INSERT INTO metas_vendas(tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)"
        " VALUES(:t,:u,'justos','ficticia',:m,1000)",
        t=c.time.tenant,
        u=c.time.ids["davi"],
        m=DEZ,
    )
    assert c.coletar(VIRADA, OUTRA, {"x": "ativa"})
    assert c.publicar() == 200
    assert c.coletar(jan(3), [*OUTRA, *A_VISTA, volta(1, 1)], JA)
    assert (c.nas_metas(DEZ), c.nas_metas(JAN)) == (None, 0)


def test_ja_cancelada_que_o_crm_nao_desconta_diverge(
    vazio: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = vazio
    anterior(c)
    marcar(monkeypatch, "UPDATE justos_apolices_movimentos SET centavos=0 WHERE tenant_id=:t")
    assert c.coletar(FIM, [*OUTRA, *A_VISTA, volta(1, 1)], JA)
    assert ver(c, DEZ) == ("diverge", "calculo", 5000, 0)


# As regras que não tinham teste (item 5 da revisão da #557).


@pytest.mark.parametrize("parcelas", [10, 12])
def test_reativada_volta_no_dia_da_coleta_mesmo_com_outras_parcelas(
    vazio: Cenario, parcelas: int
) -> None:
    c = vazio
    vender(c, [linha("a", "10.00", "2026-12-10", (1, 10))])
    cancelar(c, FIM, TRES)
    for _ in range(2):
        assert c.coletar(VIRADA, [linha("a", "10.00", "2026-12-10", (1, parcelas))], ATIVA)
        assert descontos(c) == {FIM: 7000, VIRADA: -7000}
        assert motivo(c) == (None if parcelas == 10 else "parcelas_mudaram")
        assert "diverge" not in (ver(c, DEZ)[0], ver(c, JAN)[0])


def test_com_mes_ilegivel_o_desconto_de_venda_de_mes_fechado_espera(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Março ilegível deixa parado o registro da venda de novembro: o CRM não devolve, e a
    conferência não pode dizer que ele errou."""
    c = Cenario(owner_engine, time_a, portal, monkeypatch, aberta=date(2026, 11, 1))
    venda = [linha("a", "100.00", "2026-11-10", (1, 1))]
    assert c.coletar(date(2026, 11, 28), venda, ATIVA)
    assert c.publicar() == 200
    assert c.coletar(date(2026, 12, 1), venda, ATIVA)
    assert c.aberta == DEZ
    cancelar(c, FIM, [*venda, volta(1, 1)])
    assert descontos(c) == {FIM: 5000} and ver(c, DEZ) == certo(5000)
    ruim = [linha("y", "5.00", "2026-03-05", (3, 10))] * 2
    for _ in range(2):
        cancelar(c, VIRADA, [*ruim, *venda])
        assert descontos(c) == {FIM: 5000}
        assert "diverge" not in (ver(c, DEZ)[0], ver(c, JAN)[0])
    cancelar(c, jan(3), venda)  # o portal corrige março, com dezembro ainda aberto
    assert descontos(c) == {}
    assert "diverge" not in (ver(c, DEZ)[0], ver(c, JAN)[0])


def test_prova_perdida_nao_desfaz_a_parcela_paga_que_ja_devolveu(vazio: Cenario) -> None:
    """O desconto é de dezembro, fechado. Em janeiro só há a devolução da parcela paga: ela não é
    desconto a devolver."""
    c = vazio
    vender(c, [linha("a", "10.00", "2026-12-10", (1, 10))])
    for dia in (FIM, UTIL):
        cancelar(c, dia, TRES)
    cancelar(c, jan(5), QUATRO)
    assert descontos(c) == {FIM: 7000, jan(5): -1000}
    for dia in (FEV, date(2027, 2, 2)):  # na primeira, janeiro ainda está aberto
        cancelar(c, dia, [QUATRO[0], *QUATRO[2:]])
        assert descontos(c) == {FIM: 7000, jan(5): -1000}
        assert (ver(c, DEZ), ver(c, JAN)) == (retido(7000), certo(-1000))
        assert ver(c, FEV) == ("parcial", "pagamento_sem_prova", 0, 0)


@pytest.mark.parametrize("dia", [jan(6), date(2027, 2, 2)])
def test_estorno_que_volta_junto_com_parcela_paga_nao_conta_duas_vezes(
    vazio: Cenario, dia: date
) -> None:
    """14 de estorno sem prova ficam em dezembro, fechado. Voltam 4 com uma parcela paga de 10:
    só a parcela mexe no desconto, porque os 4 já estavam descontados."""
    c = vazio
    vender(c, [linha("a", "10.00", "2026-12-10", (1, 10))])
    for quando in (FIM, UTIL):
        cancelar(c, quando, [*TRES, E3, volta(2, 3, valor="4.00")])
    cancelar(c, jan(5), TRES)
    assert descontos(c) == {FIM: 8400}
    for _ in range(2):
        cancelar(c, dia, [*QUATRO, volta(2, 4, valor="4.00")])
        assert descontos(c) == {FIM: 8400, dia: -1000}
        assert ver(c, DEZ) == retido(8400)
        assert ver(c, dia.replace(day=1))[2:] == (-1000, -1000)


@pytest.mark.parametrize("juntos", [True, False])
def test_estorno_que_entrou_junto_com_parcela_paga_volta_no_mes_dele(
    vazio: Cenario, juntos: bool
) -> None:
    """Em janeiro, 10 de estorno e 10 de parcela paga se anulam. O estorno some em 01/02, com
    janeiro ainda aberto: sobra em janeiro só a parcela paga."""
    c = vazio
    vender(c, [linha("a", "10.00", "2026-12-10", (1, 10))])
    for quando in (FIM, UTIL):
        cancelar(c, quando, TRES)
    if not juntos:
        cancelar(c, jan(5), [*TRES, E3])
    cancelar(c, jan(6), [*QUATRO, volta(3, 4, valor="10.00")])
    assert c.nas_metas(JAN) == 0 and ver(c, JAN) == certo(0)
    for dia in (FEV, date(2027, 2, 2)):
        cancelar(c, dia, QUATRO)
        assert descontos(c) == {FIM: 7000, jan(6): -1000}
        assert (ver(c, DEZ), ver(c, JAN)[2:]) == (certo(7000), (-1000, -1000))
        assert "diverge" not in (ver(c, JAN)[0], ver(c, FEV)[0])


# Reativação e estorno que volta ou cresce (revisão da #557).
AMBOS = [*DUAS, E1, E2]
TRINTA = date(2026, 12, 30)


def ativar(c: Cenario, dia: date) -> None:
    assert c.coletar(dia, DUAS, ATIVA)


def test_reativada_e_cancelada_de_novo_devolve_so_do_ultimo_desconto(vazio: Cenario) -> None:
    c = vazio
    vender(c, DUAS)
    cancelar(c, TRINTA, AMBOS)
    ativar(c, FIM)
    cancelar(c, VIRADA, AMBOS)
    for dia in (jan(3), UTIL, jan(5)):
        cancelar(c, dia, [*DUAS, E2])
        assert descontos(c) == {TRINTA: 10000, FIM: -10000, VIRADA: 5000}
        assert (c.nas_metas(DEZ), c.nas_metas(JAN)) == (10000, -5000)
        assert (ver(c, DEZ), ver(c, JAN)) == (certo(0), certo(5000))
    cancelar(c, jan(6), DUAS)
    assert descontos(c) == {TRINTA: 10000, FIM: -10000}
    assert (ver(c, DEZ), ver(c, JAN)[2:]) == (certo(0), (0, 0))


@pytest.mark.parametrize("fechado", [True, False])
@pytest.mark.parametrize("resta", [[E2], []], ids=["some_um", "somem_os_dois"])
def test_reativada_na_virada_devolve_so_em_janeiro(
    vazio: Cenario, fechado: bool, resta: Any
) -> None:
    c, d = vazio, 5 if fechado else 1
    vender(c, DUAS)
    cancelar(c, FIM, AMBOS)
    if fechado:
        cancelar(c, UTIL, AMBOS)
    ativar(c, jan(d))
    cancelar(c, jan(d + 1), AMBOS)
    sobra = 5000 * len(resta)
    for dia in (jan(d + 2), jan(8)):
        cancelar(c, dia, [*DUAS, *resta])
        fica = {jan(d + 1): sobra} if sobra else {}
        assert descontos(c) == {FIM: 10000, jan(d): -10000} | fica
        assert ver(c, DEZ) == certo(10000)
        # nenhuma ponta mostra a reativação: o mês dela fica em dúvida, sem acusar o CRM
        assert (ver(c, JAN)[0], ver(c, JAN)[3]) == ("parcial", sobra - 10000)


def test_estorno_que_some_e_volta_antes_de_outro_sumir(vazio: Cenario) -> None:
    c = vazio
    vender(c, DUAS)
    cancelar(c, FIM, AMBOS)
    cancelar(c, VIRADA, [*DUAS, E2])
    cancelar(c, jan(3), AMBOS)
    for dia in (UTIL, jan(5)):
        cancelar(c, dia, [*DUAS, E1])
        assert descontos(c) == {jan(3): 5000}
        assert (c.nas_metas(DEZ), c.nas_metas(JAN)) == (10000, -5000)
        assert (ver(c, DEZ)[0], ver(c, JAN)[0]) == ("parcial", "parcial")


def test_estorno_que_cresce_e_some(vazio: Cenario) -> None:
    c = vazio
    vender(c, DUAS)
    cancelar(c, FIM, [*DUAS, volta(1, 2, valor="20.00")])
    cancelar(c, VIRADA, AMBOS)
    assert descontos(c) == {FIM: 2000, VIRADA: 8000}
    for dia in (jan(3), UTIL):
        cancelar(c, dia, [*DUAS, E2])
        assert descontos(c) == {VIRADA: 5000}
        assert (ver(c, DEZ)[0], ver(c, JAN)[0]) == ("parcial", "parcial")


@pytest.mark.parametrize("some", ["o_de_dezembro", "o_de_janeiro"])
def test_estorno_que_volta_com_o_mes_fechado_nao_sai_de_janeiro(vazio: Cenario, some: str) -> None:
    """A parte de dezembro ficou presa e a volta dela não descontou nada: janeiro só devolve o
    outro estorno, que é dele."""
    c = vazio
    vender(c, TRES)
    f1, f2 = (volta(n, 3, valor="10.00") for n in (1, 2))
    for dia in (FIM, UTIL):
        cancelar(c, dia, [*TRES, f1])
    cancelar(c, jan(5), TRES)
    cancelar(c, jan(6), [*TRES, f1, f2])
    assert descontos(c) == {FIM: 1000, jan(6): 1000}
    cancelar(c, jan(7), [*TRES, f2 if some == "o_de_dezembro" else f1])
    de_janeiro = {jan(6): 1000} if some == "o_de_dezembro" else {}
    assert descontos(c) == {FIM: 1000} | de_janeiro
    assert "diverge" not in (ver(c, DEZ)[0], ver(c, JAN)[0])


def test_estorno_que_voltou_em_janeiro_fica_quando_o_de_dezembro_fechado_some(
    vazio: Cenario,
) -> None:
    c = vazio
    vender(c, TRES)
    f1, f2 = (volta(n, 3, valor="10.00") for n in (1, 2))
    cancelar(c, FIM, [*TRES, f1, f2])
    cancelar(c, VIRADA, [*TRES, f2])
    for dia in (jan(3), UTIL):
        cancelar(c, dia, [*TRES, f1, f2])
    assert descontos(c) == {FIM: 1000, jan(3): 1000} and c.aberta == JAN
    cancelar(c, jan(5), [*TRES, f1])
    assert descontos(c) == {FIM: 1000, jan(3): 1000}


def test_estornos_que_somem_e_voltam_com_o_mes_fechado_ainda_devolvem_o_de_janeiro(
    vazio: Cenario,
) -> None:
    c = vazio
    vender(c, DUAS)
    for dia in (FIM, UTIL):
        cancelar(c, dia, [*DUAS, E1])
    assert c.aberta == JAN
    cancelar(c, jan(5), AMBOS)
    assert descontos(c) == {FIM: 5000, jan(5): 5000}
    cancelar(c, jan(6), DUAS)
    assert descontos(c) == {FIM: 5000}
    cancelar(c, jan(7), AMBOS)
    assert descontos(c) == {FIM: 5000, jan(7): 5000}
    cancelar(c, jan(8), [*DUAS, E1])
    assert descontos(c) == {FIM: 5000}
    assert (c.nas_metas(DEZ), c.nas_metas(JAN)) == (5000, 0)
    assert "diverge" not in (ver(c, DEZ)[0], ver(c, JAN)[0])


def test_dia_do_desconto_sem_arquivo_nao_devolve_no_mes_seguinte(
    vazio: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = vazio
    vender(c, DUAS)
    with monkeypatch.context() as mp:
        mp.setattr(prova, "conteudo", lambda *_: 1 / 0)
        cancelar(c, FIM, AMBOS)
    cancelar(c, VIRADA, AMBOS)
    cancelar(c, jan(3), [*DUAS, E2])
    assert descontos(c) == {FIM: 5000}


@pytest.mark.parametrize("some", ["um", "os_dois"])
def test_desconto_que_o_crm_nao_devolveu_nao_vira_confere_no_fechamento(
    vazio: Cenario, monkeypatch: pytest.MonkeyPatch, some: str
) -> None:
    c = vazio
    vender(c, DUAS)
    cancelar(c, FIM, AMBOS)
    resta = [*DUAS, E2] if some == "um" else DUAS
    with monkeypatch.context() as mp:
        marcar(mp, "UPDATE justos_apolices_movimentos SET centavos=10000 WHERE tenant_id=:t")
        for dia in (VIRADA, UTIL):
            cancelar(c, dia, resta)
            assert ver(c, DEZ)[0] == "diverge"
        for dia in (jan(5), date(2027, 2, 2)):
            cancelar(c, dia, resta)
            assert ver(c, DEZ)[0] != "confere"


def test_arquivo_que_nao_abre_vale_como_ausente(
    vazio: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = vazio
    vender(c, DUAS)
    cancelar(c, FIM, AMBOS)
    original = Path.read_bytes

    def negar(caminho: Path) -> bytes:
        if caminho.parent.parent == prova.raiz_provas():
            raise PermissionError
        return original(caminho)

    with monkeypatch.context() as mp:
        mp.setattr(Path, "read_bytes", negar)
        cancelar(c, VIRADA, [*DUAS, E2])
    [(falha,)] = sql(c.engine, "SELECT apolices_falha FROM justos_coleta_config")
    assert falha is None and descontos(c) == {FIM: 10000, VIRADA: -5000}
