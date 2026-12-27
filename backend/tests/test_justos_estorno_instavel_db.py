# ruff: noqa: F811, E402
"""Estorno que some e volta em volta da virada (specs 052 e 053, #557): a conferência avisa e segura
o fechamento do mês. Só dados fictícios, PostgreSQL com RLS e disco temporário."""

import os
from datetime import date
from typing import Any

import pytest

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from tests.test_justos_coleta_db import portal  # noqa: F401
from tests.test_justos_coletor import bruto, pagas
from tests.test_justos_conferencia_canceladas_db import FEV, VIRADA, ver
from tests.test_justos_db import sql
from tests.test_justos_dois_meses_db import despublicar
from tests.test_justos_fechamento_db import DEZ, JAN, NOV, UTIL, Cenario, na_tela
from tests.test_justos_prova_parcial_db import (
    AMBOS,
    DUAS,
    E1,
    E2,
    FIM,
    ativar,
    cancelar,
    jan,
    vazio,  # noqa: F401
    vender,
    volta,
)
from tests.test_metas_c1 import Time, time_a  # noqa: F401

E1_20, E2_20 = volta(1, 2, valor="20.00"), volta(2, 2, "2026-12-21", "20.00")


def tres(*estornos: int) -> list[Any]:
    """Três parcelas de 50, com estes estornos."""
    cobradas = pagas("a", "50.00", "2026-12-10", 3)
    return [*cobradas, *(volta(n, 3, valor=f"{x}.00") for n, x in enumerate(estornos, 1) if x)]


CASOS: dict[str, Any] = {
    "a": [(FIM, AMBOS), (jan(2), [*DUAS, E2]), (jan(3), AMBOS), (UTIL, AMBOS),
          (jan(5), [*DUAS, E1]), (jan(6), [*DUAS, E2])],
    "b": [(FIM, [*DUAS, E2]), (UTIL, [*DUAS, E2]), (jan(5), AMBOS), (jan(6), [*DUAS, E1]),
          (jan(7), AMBOS), (jan(8), [*DUAS, E2]), (jan(9), AMBOS), (jan(10), [*DUAS, E1])],
    # o estorno volta com outro valor: o certo em janeiro é -3000
    "outro_valor": [(FIM, [*DUAS, E1_20]), (UTIL, [*DUAS, E1_20]), (jan(5), [*DUAS, E2]),
                    (jan(6), [*DUAS, E1, E2_20]), (jan(7), [*DUAS, E1])],
    # a parcela 1 volta com menos e nada troca na mesma coleta: o certo em janeiro é 0
    "voltou_menor": [(date(2026, 12, 30), AMBOS), (FIM, [*DUAS, E2]), (jan(2), [*DUAS, E1_20, E2]),
                     (UTIL, [*DUAS, E1_20, E2]), (jan(5), [*DUAS, E1_20, E2_20]),
                     (jan(6), [*DUAS, E2_20])],
    # o de dezembro diminui quando outro cresce, e depois os outros somem: o certo é 0
    "troca": [(FIM, tres(50)), (jan(2), tres(50, 20, 20)), (UTIL, tres(50, 20, 20)),
              (jan(5), tres(20, 20, 50)), (jan(6), tres(20, 0, 50)), (jan(7), tres(20))],
}  # fmt: skip
UTIL_FEV = date(2027, 2, 2)
FEV_10, UTIL_MAR = date(2027, 2, 10), date(2027, 3, 2)
MAR = date(2027, 3, 1)


def instaveis(c: Cenario) -> list[str]:
    return [texto for _, texto in c.portal.avisos if "sumiu" in texto]


def lancar(c: Cenario, mes: date) -> None:
    sql(
        c.engine,
        "INSERT INTO metas_vendas(tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)"
        " VALUES(:t,:u,'justos',:v,:m,1000)",
        t=c.time.tenant,
        u=c.time.ids["davi"],
        v=f"ficticia-{mes}",
        m=mes,
    )


@pytest.mark.parametrize(
    ("caso", "publicado"),
    [("a", -5000), ("b", 0), ("outro_valor", -5000), ("voltou_menor", -2000), ("troca", -2000)],
)
def test_estorno_que_some_e_volta_avisa_e_segura_o_mes(
    vazio: Cenario, caso: str, publicado: int
) -> None:
    c = vazio
    vender(c, tres() if caso == "troca" else DUAS)
    for dia, linhas in CASOS[caso]:
        cancelar(c, dia, linhas)
    assert c.aberta == JAN and c.nas_metas(JAN) == publicado  # o cálculo não muda nesta tarefa
    for medida in ("cancelada", "liquida"):
        situacao, motivo, *_ = ver(c, JAN, medida)
        assert situacao in ("parcial", "diverge") and motivo == "estorno_instavel"
    assert ver(c, DEZ)[1] != "estorno_instavel"
    for dia in (FEV, UTIL_FEV, date(2027, 2, 3)):  # nem a coleta nem o editor fecham janeiro
        cancelar(c, dia, linhas)
        assert c.publicar() == 200
        assert c.aberta == JAN and ver(c, JAN)[1] == "estorno_instavel"
        assert ver(c, FEV)[1] != "estorno_instavel"
    [aviso] = instaveis(c)  # um só, por mais que a coleta repita
    assert aviso.endswith("em 2027-01.") and "depois da virada do mês" in aviso
    pendente = na_tela(c, date(2027, 2, 3))["fechamento_pendente"]
    assert pendente["competencias"] == [str(JAN)]
    assert "sumiu" in pendente["motivo"] and "defeito" not in pendente["motivo"]
    assert "não desconta mais sozinho" in pendente["motivo"]
    # conferido por uma pessoa: o valor certo entra à mão, e o fechamento segue
    despublicar(c, JAN)
    lancar(c, JAN)
    assert c.publicar() == 200
    cancelar(c, date(2027, 2, 4), linhas)
    assert c.aberta == FEV
    assert na_tela(c, date(2027, 2, 4))["fechamento_pendente"] is None
    # a mesma apólice muda de novo: o mês novo também fica preso
    cancelar(c, FEV_10, tres(20, 50) if caso == "troca" else AMBOS)
    assert ver(c, FEV)[1] == "estorno_instavel"
    cancelar(c, UTIL_MAR, tres(20, 50) if caso == "troca" else AMBOS)
    assert c.aberta == FEV


@pytest.mark.parametrize("reativada", [date(2027, 2, 4), FEV_10])
@pytest.mark.parametrize(("caso", "devolvido"), [("a", 10000), ("outro_valor", 7000)])
def test_reativada_depois_do_mes_lancado_a_mao_segura_o_mes(
    vazio: Cenario, caso: str, devolvido: int, reativada: date
) -> None:
    """A reativação devolve o que o CRM guardou, e não o que a pessoa lançou: o certo é 5000."""
    c = vazio
    vender(c, DUAS)
    for dia, linhas in [*CASOS[caso], (UTIL_FEV, CASOS[caso][-1][1])]:
        cancelar(c, dia, linhas)
    despublicar(c, JAN)
    lancar(c, JAN)
    assert c.publicar() == 200
    if reativada == FEV_10:  # janeiro fecha antes; no outro caso, na coleta que vê a reativação
        cancelar(c, date(2027, 2, 4), linhas)
        assert ver(c, FEV)[1] != "estorno_instavel"
    ativar(c, reativada)
    assert c.aberta == FEV and c.nas_metas(FEV) == devolvido
    assert ver(c, FEV)[1] == "estorno_instavel"
    ativar(c, UTIL_MAR)
    assert c.aberta == FEV
    avisos = instaveis(c)
    assert len(avisos) == 2 and avisos[-1].endswith("em 2027-02.")
    pendente = na_tela(c, UTIL_MAR)["fechamento_pendente"]
    assert "02/2027" in pendente["motivo"] and "lance o valor certo" in pendente["motivo"]
    despublicar(c, FEV)
    lancar(c, FEV)
    assert c.publicar() == 200
    ativar(c, date(2027, 3, 3))
    assert c.aberta == MAR and ver(c, MAR)[1] != "estorno_instavel"
    # o desconto zerou: a próxima reativação já não devolve o valor antigo
    cancelar(c, date(2027, 3, 4), linhas)
    ativar(c, date(2027, 3, 5))
    assert ver(c, MAR)[1] != "estorno_instavel" and len(instaveis(c)) == 2


def test_reativada_sem_mes_instavel_nao_e_segurada_pelo_lancamento_a_mao(vazio: Cenario) -> None:
    c = vazio
    vender(c, DUAS)
    for dia, linhas in ((FIM, [*DUAS, E1]), (UTIL, [*DUAS, E1]), (jan(5), AMBOS)):
        cancelar(c, dia, linhas)
    despublicar(c, JAN)  # suspende a automática: a coleta de 01/02 não fecha janeiro
    cancelar(c, FEV, AMBOS)
    lancar(c, JAN)
    assert c.publicar() == 200
    cancelar(c, UTIL_FEV, AMBOS)
    assert c.aberta == FEV
    ativar(c, FEV_10)
    assert ver(c, FEV)[1] != "estorno_instavel"
    ativar(c, UTIL_MAR)
    assert c.aberta == MAR and instaveis(c) == []


NORMAIS: dict[str, Any] = {
    "um_so_que_some_e_volta": [[*DUAS, E1], [*DUAS, E1], DUAS, [*DUAS, E1], DUAS, [*DUAS, E1]],
    "entra_e_fica": [[*DUAS, E1], [*DUAS, E1], AMBOS, AMBOS, AMBOS, AMBOS],
    "some_e_nao_volta": [AMBOS, AMBOS, AMBOS, [*DUAS, E2], [*DUAS, E2], [*DUAS, E2]],
    "reativada": [AMBOS, AMBOS, None, AMBOS, AMBOS, AMBOS],
    "tudo_antes_da_virada": [AMBOS, AMBOS, AMBOS, AMBOS, AMBOS, AMBOS],
}


@pytest.mark.parametrize("caso", NORMAIS)
def test_o_caso_comum_nao_e_segurado(vazio: Cenario, caso: str) -> None:
    c = vazio
    vender(c, DUAS)
    if caso == "tudo_antes_da_virada":
        cancelar(c, date(2026, 12, 30), AMBOS)
        cancelar(c, date(2026, 12, 30), [*DUAS, E2])
    dias = (FIM, UTIL, jan(5), jan(6), jan(7), UTIL_FEV)
    for dia, linhas in zip(dias, NORMAIS[caso], strict=True):
        if linhas is None:
            ativar(c, dia)
        else:
            cancelar(c, dia, linhas)
        assert ver(c, dia.replace(day=1))[1] != "estorno_instavel"
    assert c.aberta == FEV and instaveis(c) == []


def test_com_dezembro_ainda_aberto_nada_e_segurado(vazio: Cenario) -> None:
    c = vazio
    vender(c, DUAS)
    for dia, linhas in ((FIM, AMBOS), (VIRADA, [*DUAS, E2]), (jan(3), AMBOS), (UTIL, AMBOS)):
        cancelar(c, dia, linhas)
    assert c.aberta == JAN and instaveis(c) == []


def test_falha_da_conferencia_nao_solta_o_mes(
    vazio: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = vazio
    vender(c, DUAS)
    for dia, linhas in CASOS["b"]:
        cancelar(c, dia, linhas)
    monkeypatch.setattr("app.justos.conferencia._instaveis", lambda *_: 1 / 0)
    for dia in (FEV, UTIL_FEV):
        cancelar(c, dia, linhas)
        assert ver(c, JAN)[:2] == ("sem_prova", "conferencia_falhou")
        assert c.aberta == JAN
    assert any("segundo cálculo" in texto for _, texto in c.portal.avisos)


@pytest.mark.parametrize("falha", ["sem_nenhuma_linha", "mes_com_defeito"])
def test_falha_passageira_do_portal_nao_segura_o_mes(vazio: Cenario, falha: str) -> None:
    c = vazio
    vender(c, DUAS)
    for dia in (FIM, UTIL):
        cancelar(c, dia, AMBOS)
    # a linha repetida tomou o lugar de um estorno: dezembro, já fechado, vem com defeito
    cancelar(c, jan(5), [] if falha == "sem_nenhuma_linha" else [*DUAS, E2, E2])
    defeitos = na_tela(c, jan(5))["meses_com_defeito"]
    assert [m["competencia"] for m in defeitos] == (
        [str(DEZ)] if falha != "sem_nenhuma_linha" else []
    )
    for dia in (jan(6), jan(7), UTIL_FEV):
        cancelar(c, dia, AMBOS)
        assert c.nas_metas(JAN) == 0 and ver(c, JAN)[1] != "estorno_instavel"
    assert c.aberta == FEV and instaveis(c) == []


def ilegivel(c: Cenario, dia: date, linhas: Any) -> None:
    """Dezembro, já fechado, vem com uma linha a menos que o total do portal."""

    def faltando(mes: str, li: Any, **resumo: Any) -> Any:
        return bruto(mes, li, **resumo) | {"total": len(li) + (mes == "2026-12")}

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("tests.test_justos_fechamento_db.bruto", faltando)
        cancelar(c, dia, linhas)
    assert [m["competencia"] for m in na_tela(c, dia)["meses_com_defeito"]] == [str(DEZ)]


# Nada descontado em dezembro: o mês ilegível faz o cálculo errar o dia da queda de um estorno.
@pytest.mark.parametrize(
    ("antes", "lido", "depois", "publicado"),
    [
        # o certo é -5000
        (AMBOS, DUAS, [[*DUAS, E2], AMBOS, [*DUAS, E2]], -10000),
        # nenhum estorno volta, só caem: o certo é -2000
        ([*DUAS, E2_20], [*DUAS, E1, E2_20],
         [[*DUAS, E1, E2_20], [*DUAS, E1], [*DUAS, E1_20]], -4000),
    ],
    ids=["volta", "so_quedas"],
)  # fmt: skip
def test_sem_desconto_em_mes_fechado_o_mes_ilegivel_tambem_segura(
    vazio: Cenario, antes: Any, lido: Any, depois: list[Any], publicado: int
) -> None:
    c = vazio
    vender(c, DUAS)
    cancelar(c, UTIL, antes)
    ilegivel(c, jan(5), lido)
    for n, linhas in enumerate(depois, 6):
        cancelar(c, jan(n), linhas)
    for dia in (FEV, UTIL_FEV):
        cancelar(c, dia, linhas)
    assert c.nas_metas(JAN) == publicado  # o cálculo não muda nesta tarefa
    assert c.aberta == JAN and ver(c, JAN)[1] == "estorno_instavel"
    assert instaveis(c)[0].endswith("em 2027-01.")


def test_mes_ilegivel_com_extrato_que_so_cresce_nao_segura(vazio: Cenario) -> None:
    c = vazio
    vender(c, DUAS)
    cancelar(c, UTIL, [*DUAS, E1])
    ilegivel(c, jan(5), DUAS)
    for dia, linhas in ((jan(6), [*DUAS, E1]), (jan(7), AMBOS), (UTIL_FEV, AMBOS)):
        cancelar(c, dia, linhas)
        assert ver(c, JAN)[1] != "estorno_instavel"
    assert c.aberta == FEV and c.nas_metas(JAN) == -10000 and instaveis(c) == []


def test_defeito_em_mes_anterior_a_venda_nao_cala_o_aviso(vazio: Cenario) -> None:
    """O cálculo segue descontando com um mês antigo ilegível, e isso pode durar semanas."""
    c = vazio
    velha = pagas("velha", "10.00", "2026-11-10", 1)
    vender(c, [*DUAS, *velha])
    for dia, linhas in CASOS["a"]:
        cancelar(c, dia, [*linhas, *velha, *velha])
        assert [m["competencia"] for m in na_tela(c, dia)["meses_com_defeito"]] == [str(NOV)]
    assert c.aberta == JAN and ver(c, JAN)[1] == "estorno_instavel"
