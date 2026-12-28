# ruff: noqa: F811, E402
"""Dezembro e janeiro fechando juntos (specs 045 e 052, #488): o desconto de janeiro vale para a
emissão que a posição gravada agora leva para dezembro. Só dados fictícios, PostgreSQL com RLS."""

import os
from datetime import date
from typing import Any

import pytest
from sqlalchemy import Engine

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.cadastros.listas import FalhaLista
from app.justos import apolices
from tests.test_justos_coleta_db import (
    configurar,
    portal,  # noqa: F401
)
from tests.test_justos_coletor import linha, pagas
from tests.test_justos_db import sql
from tests.test_justos_fechamento_db import DEZ, JAN, UTIL, Cenario, Emissoes
from tests.test_metas_c1 import Time, time_a  # noqa: F401

FEV = date(2027, 2, 1)
MAR = date(2027, 3, 1)
# Já publicada em dezembro antes de a apólice do caso aparecer: R$ 1,00 em toda conta.
ANTES = linha("x", "1.00", "2026-12-05")
DEVOLVIDA = [ANTES, linha("m", "100.00", "2026-12-30"), linha("m", "-100.00", "2027-01-10")]
ANUAL: Emissoes = {"a": (date(2026, 12, 10), "10.00", 10)}
ENCOLHIDA: Emissoes = {"a": (date(2026, 12, 10), "10.00", 3)}
CANCELADA = {"a": "cancelada"}


@pytest.fixture
def aberto(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> Cenario:
    """Dezembro/2026 aberto, com a coleta ligada e nada lido."""
    return Cenario(owner_engine, time_a, portal, monkeypatch)


def publicado(c: Cenario, emissoes: Any, dia: date = date(2026, 12, 30)) -> None:
    assert c.coletar(dia, emissoes) is True
    assert c.publicar() == 200


def total(c: Cenario) -> int:
    return (c.nas_metas(DEZ) or 0) + (c.nas_metas(JAN) or 0)


def conferir(c: Cenario, dia: date, emissoes: Any, esperado: int, **k: Any) -> None:
    """Na coleta `dia` e nas seguintes o total de dezembro + janeiro é o mesmo."""
    for quando in (dia, date(2027, 2, 3), date(2027, 2, 4)):
        assert c.coletar(quando, emissoes, **k) is True
        assert total(c) == esperado


def lancar_manual(c: Cenario) -> None:
    sql(
        c.engine,
        """INSERT INTO metas_vendas(tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)
        VALUES(:t,:u,'justos','ficticia',:m,1000)""",
        t=c.time.tenant,
        u=c.time.ids["davi"],
        m=DEZ,
    )


def despublicar(c: Cenario, mes: date = DEZ) -> None:
    """Tira das Metas a leitura que está no mês."""
    [(ident,)] = sql(
        c.engine, "SELECT importacao_id FROM justos_renda_competencias WHERE competencia=:m", m=mes
    )
    r = c.time.cliente("editor").post(f"/justos/renda/{ident}/despublicar")
    assert r.status_code == 200, r.text


def test_sem_segredo_em_janeiro(aberto: Cenario) -> None:
    c = aberto
    publicado(c, [ANTES], date(2026, 12, 29))
    c.mp.delenv(apolices.SEGREDO)
    for dia in (date(2027, 1, 11), FEV):
        assert c.coletar(dia, DEVOLVIDA) is True
        assert c.aberta == DEZ
    c.mp.setenv(apolices.SEGREDO, "segredo-ficticio-" * 2)
    conferir(c, date(2027, 2, 2), DEVOLVIDA, 100)
    assert c.aberta == FEV


def test_portal_fora_janeiro_inteiro(aberto: Cenario) -> None:
    c = aberto
    publicado(c, [ANTES], date(2026, 12, 29))
    for dia in (date(2027, 1, 11), FEV):
        assert c.coletar(dia, FalhaLista("erro_portal")) is False
    conferir(c, date(2027, 2, 2), DEVOLVIDA, 100)
    assert c.aberta == FEV


def test_automatica_suspensa_ate_fevereiro(aberto: Cenario) -> None:
    c = aberto
    publicado(c, [ANTES], date(2026, 12, 21))
    configurar(c.time, ligada=False)
    configurar(c.time)
    antes = linha("x", "1.00", "2026-12-05")
    inteira = [antes, linha("a", "10.00", "2026-12-22", (1, 10))]
    encolhida = [antes, *pagas("a", "10.00", "2026-12-22", 3)]
    assert c.coletar(date(2026, 12, 23), inteira) is True
    for dia in (date(2027, 1, 8), date(2027, 2, 2)):
        assert c.coletar(dia, encolhida, CANCELADA) is True
    assert c.publicar() == 200  # o editor fecha só dezembro; a coleta seguinte, janeiro
    assert (total(c), c.aberta) == (3100, JAN)
    conferir(c, date(2027, 2, 2), encolhida, 3100, lista=CANCELADA)
    assert c.aberta == FEV


def test_apolice_que_some_antes_de_o_mes_fechar(aberto: Cenario) -> None:
    c = aberto
    publicado(c, ANUAL)
    assert c.coletar(date(2027, 1, 2), ENCOLHIDA, CANCELADA) is True
    assert (c.nas_metas(DEZ), c.nas_metas(JAN)) == (10000, -7000)
    assert c.coletar(UTIL, {}) is True
    assert (total(c), c.aberta) == (0, JAN)
    conferir(c, date(2027, 1, 5), {}, 0)


def test_apolice_que_some_e_volta_com_o_mes_aberto(aberto: Cenario) -> None:
    c = aberto
    publicado(c, ANUAL)
    assert c.coletar(date(2027, 1, 1), {}) is True
    assert total(c) == 0
    conferir(c, date(2027, 1, 2), ENCOLHIDA, 3000, lista=CANCELADA)


def test_apolice_que_volta_na_coleta_que_fecha_desconta_depois(aberto: Cenario) -> None:
    """Dezembro fecha em 04/01 com a apólice de volta: ela contou, e o cancelamento
    visto em 05/01 desconta."""
    c = aberto
    publicado(c, ANUAL)
    assert c.coletar(date(2027, 1, 1), {}) is True
    assert total(c) == 0
    assert c.coletar(UTIL, ANUAL) is True
    assert (c.nas_metas(DEZ), c.aberta) == (10000, JAN)
    conferir(c, date(2027, 1, 5), ENCOLHIDA, 3000, lista=CANCELADA)
    assert (c.nas_metas(DEZ), c.nas_metas(JAN)) == (10000, -7000)


def test_apolice_que_some_depois_de_o_mes_fechar_mantem_o_desconto(aberto: Cenario) -> None:
    c = aberto
    publicado(c, ANUAL)
    assert c.coletar(UTIL, ENCOLHIDA, CANCELADA) is True
    assert (c.nas_metas(DEZ), c.nas_metas(JAN), c.aberta) == (10000, -7000, JAN)
    conferir(c, date(2027, 1, 5), {}, 3000)


def _emissao_pulada(c: Cenario) -> None:
    """Dezembro fica de fora da posição: janeiro não desconta o que nunca contou."""
    inteira = [ANTES, linha("a", "10.00", "2026-12-10", (1, 10))]
    encolhida = [ANTES, *pagas("a", "10.00", "2026-12-10", 3)]
    assert c.coletar(date(2026, 12, 30), inteira) is True
    assert c.coletar(date(2027, 1, 2), inteira) is True
    assert c.publicar() == 200
    assert c.coletar(UTIL, encolhida, CANCELADA) is True
    [(movido,)] = sql(c.engine, "SELECT sum(centavos)::bigint FROM justos_apolices_movimentos")
    assert (movido, c.nas_metas(JAN)) == (7000, 0)


def test_mes_da_emissao_com_lancamento_manual(aberto: Cenario) -> None:
    c = aberto
    lancar_manual(c)
    _emissao_pulada(c)
    assert c.nas_metas(DEZ) is None


def test_mes_da_emissao_publicado_para_outro_titular(aberto: Cenario) -> None:
    c = aberto
    publicado(c, [ANTES])
    assert configurar(c.time, "davi").status_code == 200
    _emissao_pulada(c)
    assert c.nas_metas(DEZ) == 100


@pytest.mark.parametrize("preso", ["outro_titular", "lancamento_manual"])
def test_dezembro_liberado_depois_da_leitura_de_fevereiro(aberto: Cenario, preso: str) -> None:
    """A leitura de 01/02 não desconta em janeiro porque dezembro ainda não contava. O editor libera
    dezembro e publica essa mesma leitura: janeiro espera a coleta que recalcula o desconto."""
    c = aberto
    inteira = [ANTES, linha("a", "10.00", "2026-12-10", (1, 10))]
    encolhida = [ANTES, *pagas("a", "10.00", "2026-12-10", 3)]
    if preso == "outro_titular":
        publicado(c, [ANTES])
        assert configurar(c.time, "davi").status_code == 200
    else:
        lancar_manual(c)
    assert c.coletar(date(2026, 12, 31), inteira) is True
    for dia in (date(2027, 1, 11), FEV):  # suspensa: ninguém publica, e dezembro espera
        assert c.coletar(dia, encolhida, CANCELADA) is True
        assert c.aberta == DEZ
    if preso == "outro_titular":
        despublicar(c)
    else:
        sql(c.engine, "DELETE FROM metas_vendas")
    for _ in range(2):  # publicar de novo a mesma leitura também não fecha janeiro
        assert c.publicar() == 200
        assert (c.nas_metas(DEZ), c.nas_metas(JAN), c.aberta) == (10100, 0, JAN)
    conferir(c, date(2027, 2, 2), encolhida, 3100, lista=CANCELADA)
    assert (c.nas_metas(DEZ), c.nas_metas(JAN), c.aberta) == (10100, -7000, FEV)


COM_ANUAL = [ANTES, linha("a", "10.00", "2026-12-10", (1, 10))]
COM_CANCELADA = [ANTES, *pagas("a", "10.00", "2026-12-10", 3)]
ida_e_volta = pytest.mark.parametrize(
    ("do_antigo", "do_novo", "dezembro", "esperado"),
    [(COM_ANUAL, [ANTES], 10100, 3100), ([ANTES], COM_ANUAL, 100, 100)],
    ids=["contou", "nunca_contou"],
)


def _dezembro_do_antigo(c: Cenario, do_antigo: Any) -> None:
    """Dezembro publicado para a titular antiga com `do_antigo`; a coleta passa ao novo."""
    publicado(c, COM_ANUAL)
    assert c.coletar(date(2026, 12, 31), do_antigo) is True
    assert configurar(c.time, "davi").status_code == 200


@ida_e_volta
def test_titular_vai_e_volta_na_virada(
    aberto: Cenario, do_antigo: Any, do_novo: Any, dezembro: int, esperado: int
) -> None:
    """Dezembro fecha com a leitura da antiga: o que o novo viu não muda se a apólice contou."""
    c = aberto
    _dezembro_do_antigo(c, do_antigo)
    assert c.coletar(date(2027, 1, 2), COM_ANUAL) is True
    assert c.publicar() == 200  # janeiro é do novo; dezembro fica com a antiga
    assert c.coletar(UTIL, do_novo) is True
    assert (c.nas_metas(DEZ), c.aberta) == (dezembro, JAN)
    assert configurar(c.time, "lia").status_code == 200
    assert c.coletar(date(2027, 1, 5), COM_CANCELADA, CANCELADA) is True
    despublicar(c, JAN)
    assert c.publicar() == 200
    assert (total(c), c.nas_metas(DEZ)) == (esperado, dezembro)
    conferir(c, date(2027, 1, 6), COM_CANCELADA, esperado, lista=CANCELADA)


@ida_e_volta
def test_dezembro_passa_ao_novo_titular_depois_da_leitura(
    aberto: Cenario, do_antigo: Any, do_novo: Any, dezembro: int, esperado: int
) -> None:
    """O editor troca dezembro para a leitura do novo: conta o que está nela, não na da antiga."""
    c = aberto
    _dezembro_do_antigo(c, do_novo)
    assert c.coletar(UTIL, do_antigo) is True
    assert c.aberta == DEZ
    despublicar(c)
    assert c.publicar() == 200
    assert (c.nas_metas(DEZ), c.aberta) == (dezembro, JAN)
    conferir(c, date(2027, 1, 5), COM_CANCELADA, esperado, lista=CANCELADA)


@pytest.mark.parametrize(
    ("publicada", "nao_publicada", "dezembro", "esperado"),
    [(COM_ANUAL, [ANTES], 10100, 3100), ([ANTES], COM_ANUAL, 100, 100)],
    ids=["contou", "nunca_contou"],
)
def test_leitura_nao_publicada_nao_muda_se_a_apolice_contou(
    aberto: Cenario, publicada: Any, nao_publicada: Any, dezembro: int, esperado: int
) -> None:
    """Suspensa, a leitura do mesmo titular não vai para dezembro, que fecha com a anterior: o
    desconto de janeiro segue o que dezembro publicou, não o que essa leitura viu."""
    c = aberto
    publicado(c, COM_ANUAL)
    assert c.coletar(date(2026, 12, 31), publicada) is True
    configurar(c.time, ligada=False)
    configurar(c.time)
    assert c.coletar(date(2027, 1, 1), nao_publicada) is True
    assert configurar(c.time, "davi").status_code == 200
    assert c.coletar(date(2027, 1, 2), COM_ANUAL) is True
    assert c.publicar() == 200  # janeiro é do novo; dezembro fica com a antiga
    assert c.coletar(UTIL, COM_ANUAL) is True
    assert (c.nas_metas(DEZ), c.aberta) == (dezembro, JAN)
    assert configurar(c.time, "lia").status_code == 200
    assert c.coletar(date(2027, 1, 5), COM_CANCELADA, CANCELADA) is True
    despublicar(c, JAN)
    assert c.publicar() == 200
    assert (total(c), c.nas_metas(DEZ)) == (esperado, dezembro)
    conferir(c, date(2027, 1, 6), COM_CANCELADA, esperado, lista=CANCELADA)


def test_tres_meses_com_dois_cancelamentos(aberto: Cenario) -> None:
    """Dezembro, janeiro e fevereiro pendentes: o editor fecha dezembro e a coleta, janeiro."""
    c = aberto
    b = linha("b", "20.00", "2027-01-15", (1, 10))
    encolhidas = [*COM_CANCELADA, *pagas("b", "20.00", "2027-01-15", 4)]
    ambas = {"a": "cancelada", "b": "cancelada"}
    publicado(c, [ANTES])
    assert configurar(c.time, "davi").status_code == 200
    assert c.coletar(date(2026, 12, 31), COM_ANUAL) is True
    so_a = {"a": "cancelada", "b": "vigente"}
    assert c.coletar(date(2027, 1, 20), [*COM_CANCELADA, b], so_a) is True
    for dia in (date(2027, 2, 10), MAR):
        assert c.coletar(dia, encolhidas, ambas) is True
    despublicar(c)
    for _ in range(2):  # publicar de novo a mesma leitura fecha só dezembro
        assert c.publicar() == 200
        assert (c.nas_metas(DEZ), c.aberta) == (10100, JAN)
    for dia in (MAR, date(2027, 3, 2), date(2027, 3, 3)):
        assert c.coletar(dia, encolhidas, ambas) is True
        assert [c.nas_metas(m) for m in (DEZ, JAN, FEV)] == [10100, 13000, -12000]
        assert c.aberta == MAR


def test_lancamento_manual_apos_leitura_retira_desconto_na_coleta_seguinte(aberto: Cenario) -> None:
    c = aberto
    publicado(c, COM_ANUAL)
    assert configurar(c.time, ligada=False).status_code == 200
    assert configurar(c.time).status_code == 200
    for dia in (date(2027, 1, 11), FEV):
        assert c.coletar(dia, COM_CANCELADA, CANCELADA) is True
    despublicar(c)
    lancar_manual(c)
    assert c.publicar() == 200
    for dia in (date(2027, 2, 2), date(2027, 2, 3)):
        assert c.coletar(dia, COM_CANCELADA, CANCELADA) is True
        assert (c.nas_metas(DEZ), c.nas_metas(JAN), c.aberta) == (None, 0, FEV)


def test_republicacao_com_coleta_desligada_e_retomada_no_mesmo_dia(aberto: Cenario) -> None:
    c = aberto
    publicado(c, [ANTES])
    assert configurar(c.time, "davi").status_code == 200
    assert c.coletar(date(2026, 12, 31), COM_ANUAL) is True
    assert c.coletar(FEV, COM_CANCELADA, CANCELADA) is True
    assert configurar(c.time, "davi", ligada=False).status_code == 200
    despublicar(c)
    for _ in range(2):
        assert c.publicar() == 200
    assert configurar(c.time, "davi").status_code == 200
    assert c.publicar() == 200
    assert c.coletar(FEV, COM_CANCELADA, CANCELADA) is True
    assert (c.nas_metas(DEZ), c.nas_metas(JAN), c.nas_metas(FEV), c.aberta) == (
        10100,
        0,
        -7000,
        FEV,
    )


def test_desconto_em_mes_fechado_nao_muda_com_a_regra_do_valor_pago(aberto: Cenario) -> None:
    """Janeiro fechou descontando 10 x (10 - 3) = 70,00 pela regra anterior. O extrato prova 40,00
    pagos: pela regra nova seriam 60,00, e a troca da regra não gera movimento. O estorno que vem
    depois entra sozinho, uma vez, e segue valendo quando o mês dele fecha."""
    c = aberto
    publicado(c, ANUAL)
    for dia in (UTIL, FEV):
        assert c.coletar(dia, ENCOLHIDA, CANCELADA) is True
    assert (c.nas_metas(JAN), c.aberta) == (-7000, FEV)
    # como a versão anterior deixaria o banco com estas parcelas
    valores = ("10.00", "15.00", "15.00")
    linhas = [linha("a", v, "2026-12-10", (n, 3)) for n, v in enumerate(valores, start=1)]
    sql(c.engine, "UPDATE justos_apolices SET diferenca_regra=NULL")
    assert c.coletar(FEV, linhas[:2], CANCELADA) is True  # sem prova, o já descontado fica
    assert (c.nas_metas(JAN), c.nas_metas(FEV)) == (-7000, 0)
    for dia in (date(2027, 2, 2), date(2027, 2, 3)):
        assert c.coletar(dia, linhas, CANCELADA) is True
        assert (c.nas_metas(DEZ), c.nas_metas(JAN), c.nas_metas(FEV)) == (10000, -7000, 0)
    estorno = [*linhas, linha("a", "-15.00", "2027-02-04", (3, 3))]
    for dia in (date(2027, 2, 4), date(2027, 2, 5), MAR, date(2027, 3, 2)):
        assert c.coletar(dia, estorno, CANCELADA) is True
        assert (c.nas_metas(DEZ), c.nas_metas(JAN), c.nas_metas(FEV)) == (10000, -7000, -1500)
    assert (c.nas_metas(MAR), c.aberta) == (0, MAR)


def comparar_e_estornar(
    c: Cenario, linhas: Any, estorno: str, defeito: bool, comparacoes: Any, diferenca: int
) -> None:
    """Compara com a regra nova o desconto de 70,00 da regra anterior, sem movimento, e só depois
    traz o estorno. `defeito`: março/2026, bem antes da emissão, está ilegível nesse tempo todo."""
    ruim = [linha("y", "5.00", "2026-03-05", (3, 10))] * 2 if defeito else []

    def registro() -> Any:
        """Tudo da apólice, menos a diferença e os relógios."""
        return sql(
            c.engine,
            "SELECT to_jsonb(a)-'diferenca_regra'-'vista_em'-'conferida_em' FROM justos_apolices a"
            " WHERE emissao='2026-12-10'",
        )

    def guardado() -> tuple[Any, Any]:
        diferencas = sql(c.engine, "SELECT diferenca_regra FROM justos_apolices")
        movimentos = sql(c.engine, "SELECT dia,centavos FROM justos_apolices_movimentos ORDER BY 1")
        return [tuple(r) for r in diferencas], [tuple(r) for r in movimentos]

    sql(c.engine, "UPDATE justos_apolices SET diferenca_regra=NULL")
    antes = registro()
    _, movimentos = guardado()
    for dia in comparacoes:  # a segunda coleta igual não grava nem desconta de novo
        assert c.coletar(dia, [*linhas, *ruim], CANCELADA) is True
        assert guardado() == ([(diferenca,)], movimentos)
        assert registro() == antes
        assert (c.nas_metas(DEZ), c.nas_metas(JAN)) == (10000, -7000)
    assert (c.aberta, c.nas_metas(FEV)) == (FEV, 0)
    valor = round(float(estorno) * 100)
    com_estorno = [*linhas, linha("a", estorno, "2027-02-04", (3, 3))]
    depois = [*movimentos, (date(2027, 2, 4), -valor)]
    for dia, extra in (
        (date(2027, 2, 4), ruim),
        (date(2027, 2, 5), ruim),
        (date(2027, 2, 8), []),  # o portal corrigiu março
        (date(2027, 2, 9), []),
        (MAR, []),
        (date(2027, 3, 2), []),
    ):
        assert c.coletar(dia, [*com_estorno, *extra], CANCELADA) is True
        assert guardado() == ([(diferenca,)], depois)
        assert registro() == antes
        assert [c.nas_metas(m) for m in (DEZ, JAN, FEV)] == [10000, -7000, valor]
    assert (c.nas_metas(MAR), c.aberta) == (0, MAR)


@pytest.mark.parametrize("defeito", [False, True])
def test_estorno_depois_de_comparar_o_desconto_de_janeiro_ja_fechado(
    aberto: Cenario, defeito: bool
) -> None:
    """Descontou 70,00 e o extrato prova 40,00 pagos (seriam 60,00): a diferença é 10,00."""
    c = aberto
    publicado(c, ANUAL)
    for dia in (UTIL, FEV):
        assert c.coletar(dia, ENCOLHIDA, CANCELADA) is True
    assert (c.nas_metas(JAN), c.aberta) == (-7000, FEV)
    valores = ("10.00", "15.00", "15.00")
    linhas = [linha("a", v, "2026-12-10", (n, 3)) for n, v in enumerate(valores, start=1)]
    comparacoes = (date(2027, 2, 2), date(2027, 2, 3))
    comparar_e_estornar(c, linhas, "-15.00", defeito, comparacoes, 1000)


@pytest.mark.parametrize("defeito", [False, True])
def test_estorno_depois_de_fechar_janeiro_comparado_ainda_aberto(
    aberto: Cenario, defeito: bool
) -> None:
    """A regra nova dá os mesmos 70,00, e janeiro fecha depois da comparação."""
    c = aberto
    publicado(c, ANUAL)
    for dia in (UTIL, date(2027, 1, 5)):
        assert c.coletar(dia, ENCOLHIDA, CANCELADA) is True
    assert (c.nas_metas(JAN), c.aberta) == (-7000, JAN)
    linhas = pagas("a", "10.00", "2026-12-10", 3)
    comparacoes = (date(2027, 1, 6), date(2027, 1, 7), FEV, date(2027, 2, 2))
    comparar_e_estornar(c, linhas, "-10.00", defeito, comparacoes, 0)


def test_estorno_ja_no_extrato_na_primeira_comparacao_fica_a_conferir(aberto: Cenario) -> None:
    """Janeiro fechou descontando 70,00 pela regra anterior, e a primeira coleta com a regra nova já
    traz um estorno. Não dá para saber se ele veio antes do fechamento: o desconto fica como está, a
    conferir em toda coleta, e nem ele nem um estorno novo viram diferença ou desconto."""
    c = aberto
    publicado(c, ANUAL)
    for dia in (UTIL, FEV):
        assert c.coletar(dia, ENCOLHIDA, CANCELADA) is True
    sql(c.engine, "UPDATE justos_apolices SET diferenca_regra=NULL")
    linhas = [
        *pagas("a", "10.00", "2026-12-10", 3),
        linha("a", "-10.00", "2027-01-20", (3, 3)),
    ]
    novo = [*linhas, linha("a", "-5.00", "2027-02-04", (2, 3))]
    for dia, extrato in (
        (date(2027, 2, 2), linhas),
        (date(2027, 2, 3), linhas),
        (date(2027, 2, 4), novo),
        (date(2027, 2, 5), novo),
        (MAR, novo),
        (date(2027, 3, 2), novo),
    ):
        assert c.coletar(dia, extrato, CANCELADA) is True
        assert [c.nas_metas(m) for m in (DEZ, JAN, FEV)] == [10000, -7000, 0]
        [guardada] = sql(c.engine, "SELECT a_conferir,diferenca_regra FROM justos_apolices")
        assert tuple(guardada) == ("pagamento_sem_prova", None)
    assert (c.nas_metas(MAR), c.aberta) == (0, MAR)


def test_vista_ausente_no_fechamento_e_de_volta_cancelada_nao_desconta(aberto: Cenario) -> None:
    """#489: a leitura que fechou dezembro não tinha a apólice, que volta cancelada em fevereiro.
    Nada sai das Metas, e a tela de produção mostra o cancelado junto com a emitida."""

    def na_tela() -> dict[str, tuple[int, int]]:
        meses: dict[str, tuple[int, int]] = {}
        for ano in (2026, 2027):
            r = c.time.cliente("editor").get("/justos/cancelamentos", params={"ano": ano})
            assert r.status_code == 200, r.text
            for m in r.json()["meses"]:
                valores = (m["emitida_centavos"], m["cancelada_centavos"])
                if valores != (0, 0):
                    meses[m["competencia"]] = valores
        return meses

    c = aberto
    publicado(c, ANUAL)
    for dia in (UTIL, FEV):  # dezembro e janeiro fecham sem ela
        assert c.coletar(dia, {}) is True
    assert (c.nas_metas(DEZ), c.nas_metas(JAN), c.aberta) == (0, 0, FEV)
    assert na_tela() == {}
    for dia in (date(2027, 2, 2), date(2027, 2, 3), MAR):
        assert c.coletar(dia, ENCOLHIDA, CANCELADA) is True
        assert [c.nas_metas(m) for m in (DEZ, JAN, FEV)] == [0, 0, 0]
        assert na_tela() == {str(DEZ): (10000, 0), str(FEV): (0, 7000)}


VISTA = [linha("a", "100.00", "2026-12-10", (1, 1))]
PARCELADA = pagas("a", "10.00", "2026-12-10", 3)
# Sem a prova, com a prova e quanto sobra em dezembro.
PROVAS = {
    "parcelada": (PARCELADA[:2], PARCELADA, 3000),
    "a_vista": (VISTA, [*VISTA, linha("a", "-60.00", "2026-12-20", (1, 1))], 4000),
}


@pytest.mark.parametrize("caso", PROVAS)
def test_desconto_de_mes_aberto_que_perde_a_prova_depois_da_virada(
    aberto: Cenario, caso: str
) -> None:
    """Dezembro, ainda aberto em 02/01, já descontou. A prova some do extrato: o valor volta em
    dezembro, não em janeiro (decisão do dono, spec 052)."""
    c = aberto
    sem, com, sobra = PROVAS[caso]
    publicado(c, VISTA if caso == "a_vista" else ANUAL)
    assert c.coletar(date(2026, 12, 31), com, CANCELADA) is True
    assert c.nas_metas(DEZ) == sobra
    assert c.coletar(date(2027, 1, 2), sem, CANCELADA) is True
    assert (c.aberta, c.nas_metas(DEZ), c.nas_metas(JAN)) == (DEZ, 10000, 0)
    for dia in (UTIL, date(2027, 1, 5)):  # dezembro fecha assim, e repetir não devolve de novo
        assert c.coletar(dia, sem, CANCELADA) is True
        assert (c.aberta, c.nas_metas(DEZ), c.nas_metas(JAN)) == (JAN, 10000, 0)
    for dia in (date(2027, 1, 6), date(2027, 1, 7)):  # a prova volta: desconta de novo, uma vez
        assert c.coletar(dia, com, CANCELADA) is True
        assert (c.nas_metas(DEZ), c.nas_metas(JAN)) == (10000, sobra - 10000)


@pytest.mark.parametrize("caso", PROVAS)
def test_desconto_de_mes_fechado_que_perde_a_prova_nao_muda(aberto: Cenario, caso: str) -> None:
    c = aberto
    sem, com, sobra = PROVAS[caso]
    publicado(c, VISTA if caso == "a_vista" else ANUAL)
    for dia in (date(2026, 12, 31), UTIL):
        assert c.coletar(dia, com, CANCELADA) is True
    assert (c.aberta, c.nas_metas(DEZ)) == (JAN, sobra)
    for linhas in (sem, sem, com):  # e a volta da prova não desconta duas vezes
        assert c.coletar(date(2027, 1, 5), linhas, CANCELADA) is True
        assert (c.nas_metas(DEZ), c.nas_metas(JAN)) == (sobra, 0)


def test_reativada_depois_da_virada_volta_no_dia_em_que_a_coleta_a_ve(aberto: Cenario) -> None:
    """Regra 8: a reativação é fato novo, não falta de prova. Dezembro aberto fica como está."""
    c = aberto
    publicado(c, ANUAL)
    assert c.coletar(date(2026, 12, 31), PARCELADA, CANCELADA) is True
    assert c.coletar(date(2027, 1, 2), ANUAL) is True
    assert (c.aberta, c.nas_metas(DEZ), c.nas_metas(JAN)) == (DEZ, 3000, 7000)


def test_mensal_cobrada_de_novo_com_o_mes_do_estorno_aberto_volta_nele(aberto: Cenario) -> None:
    c = aberto
    cobrada = [ANTES, linha("m", "100.00", "2026-12-29")]
    devolvida = [*cobrada, linha("m", "-100.00", "2026-12-30")]
    publicado(c, cobrada)
    assert c.coletar(date(2026, 12, 31), devolvida) is True
    assert c.nas_metas(DEZ) == 100
    assert c.coletar(date(2027, 1, 2), [*devolvida, linha("m", "100.00", "2027-01-02")]) is True
    assert (c.aberta, c.nas_metas(DEZ), c.nas_metas(JAN)) == (DEZ, 10100, 0)
