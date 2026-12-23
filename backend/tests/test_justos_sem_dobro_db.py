# ruff: noqa: F811, E402
"""Falta do segredo das apólices na virada do mês (specs 045 e 052, #474 e #488): nenhum desconto
nem crédito em dobro, e nenhum caminho fecha o mês sem conferir as apólices guardadas. Relógio e
portal falsos, só dados fictícios, PostgreSQL com RLS."""

import os
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import pytest
from sqlalchemy import Engine

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos import apolices
from app.justos.coletor import FUSO
from tests.test_justos_coleta_db import (
    configurar,
    portal,  # noqa: F401
)
from tests.test_justos_coletor import linha
from tests.test_justos_db import importar, montar, sql
from tests.test_justos_fechamento_db import DEZ, JAN, NOV, UTIL, Cenario, Emissoes
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401

COBRADA = linha("m", "100.00", "2026-11-10")
ESTORNO = linha("m", "-100.00", "2026-11-20")
DE_NOVO = linha("m", "100.00", "2026-11-28")
DEVOLVIDA, COBRADA_DE_NOVO = [COBRADA, ESTORNO], [COBRADA, ESTORNO, DE_NOVO]
INTEIRA: Emissoes = {"a": (date(2026, 11, 10), "10.00", 10)}
ENCOLHIDA: Emissoes = {"a": (date(2026, 11, 10), "10.00", 3)}
PRIMEIRO_UTIL = date(2026, 12, 1)  # terça-feira
VOLTAS = [datetime(2026, 12, 1, 15, tzinfo=FUSO), date(2026, 12, 2), date(2026, 12, 5)]
NOMES = ["no_mesmo_dia", "no_dia_seguinte", "dias_depois"]
volta_do_segredo = pytest.mark.parametrize("volta", VOLTAS, ids=NOMES)


@pytest.fixture
def novembro(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> Cenario:
    """Novembro/2026 aberto, com a coleta ligada e nada lido."""
    return Cenario(owner_engine, time_a, portal, monkeypatch, NOV)


def comecar(c: Cenario, emissoes: Any) -> None:
    assert c.coletar(date(2026, 11, 11), emissoes) is True
    assert c.publicar() == 200
    assert (c.nas_metas(NOV), c.aberta) == (10000, NOV)


def sem_segredo(c: Cenario) -> None:
    c.mp.delenv(apolices.SEGREDO)


def com_segredo(c: Cenario) -> None:
    c.mp.setenv(apolices.SEGREDO, "segredo-ficticio-" * 2)


def total(c: Cenario) -> int:
    return sum(c.nas_metas(m) or 0 for m in (NOV, DEZ, JAN))


def conferir_ate_janeiro(c: Cenario, volta: Any, emissoes: Any, esperado: int, **k: Any) -> None:
    """O segredo volta: novembro fecha nessa coleta e o total não muda mais."""
    com_segredo(c)
    assert c.coletar(volta, emissoes, **k) is True
    assert (total(c), c.aberta) == (esperado, DEZ)
    fechado = c.nas_metas(NOV)
    for dia in (date(2026, 12, 7), date(2026, 12, 30), UTIL):
        assert c.coletar(dia, emissoes, **k) is True
        assert (total(c), c.nas_metas(NOV)) == (esperado, fechado)
    assert c.aberta == JAN


def trocar_titular(c: Cenario, titular: str) -> None:
    assert configurar(c.time, titular).status_code == 200


def importar_arquivo(c: Cenario, valor: int, dia: date = PRIMEIRO_UTIL) -> None:
    """Desliga a coleta e publica o arquivo do bot lido em `dia`, com `valor` em novembro."""
    configurar(c.time, ligada=False)
    pacote = montar({date(2026, 1, 1): 0, NOV: valor}, fim=dia)
    pacote["generated_at"] = f"{dia}T09:00:00-03:00"
    r = importar(c.time.cliente("editor"), c.time, pacote)
    assert r.status_code == 200, r.text
    assert c.publicar() == 200


@volta_do_segredo
def test_estorno_sem_o_segredo_nao_desconta_em_dobro(novembro: Cenario, volta: Any) -> None:
    """Achado 1: cobrada 100 e devolvida 100 dá 0, nunca -100."""
    c = novembro
    comecar(c, [COBRADA])
    sem_segredo(c)
    for dia in (date(2026, 11, 21), date(2026, 11, 30), PRIMEIRO_UTIL):
        assert c.coletar(dia, DEVOLVIDA) is True
        assert (total(c), c.aberta) == (0, NOV)
    conferir_ate_janeiro(c, volta, DEVOLVIDA, 0)


@volta_do_segredo
def test_nova_cobranca_sem_o_segredo_nao_credita_em_dobro(novembro: Cenario, volta: Any) -> None:
    """Achado 2: cobrada, devolvida e cobrada de novo dá 100, nunca 200."""
    c = novembro
    comecar(c, [COBRADA])
    assert c.coletar(date(2026, 11, 21), DEVOLVIDA) is True
    assert total(c) == 0
    sem_segredo(c)
    for dia in (date(2026, 11, 29), date(2026, 11, 30), PRIMEIRO_UTIL):
        assert c.coletar(dia, COBRADA_DE_NOVO) is True
        assert (total(c), c.aberta) == (10000, NOV)
    conferir_ate_janeiro(c, volta, COBRADA_DE_NOVO, 10000)


@pytest.mark.parametrize(
    "antes,depois,esperado",
    [([COBRADA], DEVOLVIDA, 0), (DEVOLVIDA, COBRADA_DE_NOVO, 10000)],
    ids=["estorno", "nova_cobranca"],
)
def test_editor_publicando_sem_conferencia_nao_fecha(
    novembro: Cenario, antes: Any, depois: Any, esperado: int
) -> None:
    c = novembro
    comecar(c, [COBRADA])
    assert c.coletar(date(2026, 11, 21), antes) is True
    sem_segredo(c)
    configurar(c.time, ligada=False)
    configurar(c.time)  # suspende a automática: só o editor publica
    assert c.coletar(PRIMEIRO_UTIL, depois) is True
    for _ in range(2):  # publicar de novo a mesma posição também não fecha
        assert c.publicar() == 200
        assert (total(c), c.aberta) == (esperado, NOV)
    conferir_ate_janeiro(c, date(2026, 12, 5), depois, esperado)


@pytest.mark.parametrize(
    "antes,depois,esperado",
    [([COBRADA], DEVOLVIDA, 0), (DEVOLVIDA, COBRADA_DE_NOVO, 10000)],
    ids=["estorno", "nova_cobranca"],
)
def test_arquivo_importado_nao_fecha_com_apolices_guardadas(
    novembro: Cenario, antes: Any, depois: Any, esperado: int
) -> None:
    """O arquivo do bot nunca confere as apólices: o mês espera uma coleta conferida."""
    c = novembro
    comecar(c, [COBRADA])
    assert c.coletar(date(2026, 11, 21), antes) is True
    importar_arquivo(c, esperado)
    assert (total(c), c.aberta) == (esperado, NOV)
    pendente = c.time.cliente("editor").get("/justos/coleta").json()["fechamento_pendente"]
    assert str(NOV) in pendente["competencias"] and pendente["motivo"]
    configurar(c.time)
    assert c.coletar(date(2026, 12, 5), depois) is True
    assert c.publicar() == 200
    assert c.aberta == DEZ
    for dia in (date(2026, 12, 7), UTIL):
        assert c.coletar(dia, depois) is True
        assert total(c) == esperado


def test_mes_com_lancamento_manual_nao_fecha_sem_conferencia(novembro: Cenario) -> None:
    c = novembro
    comecar(c, [COBRADA])
    sql(c.engine, "DELETE FROM justos_renda_competencias WHERE competencia=:m", m=NOV)
    sql(
        c.engine,
        """INSERT INTO metas_vendas(tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)
        VALUES(:t,:u,'justos','ficticia',:m,1000)""",
        t=c.time.tenant,
        u=c.time.ids["davi"],
        m=NOV,
    )
    sem_segredo(c)
    assert c.coletar(PRIMEIRO_UTIL, DEVOLVIDA) is True
    assert c.aberta == NOV
    assert c.publicar() == 200  # o editor publica dezembro; novembro fica pulado
    assert (c.nas_metas(NOV), c.aberta) == (None, NOV)
    conferir_ate_janeiro(c, date(2026, 12, 5), DEVOLVIDA, 0)


@pytest.mark.parametrize(
    "guardada,crua,lista,esperado",
    [
        (DEVOLVIDA, COBRADA_DE_NOVO, {}, 10000),
        (INTEIRA, ENCOLHIDA, {"a": "cancelada"}, 3000),
    ],
    ids=["nova_cobranca", "anual_cancelada"],
)
def test_mes_publicado_sem_conferencia_para_outro_titular_nao_fecha(
    novembro: Cenario, guardada: Any, crua: Any, lista: Any, esperado: int
) -> None:
    """O titular troca na virada: a posição conferida do novo pula novembro, que segue com a leitura
    crua do antigo."""
    c = novembro
    comecar(c, [COBRADA] if guardada is DEVOLVIDA else INTEIRA)
    assert c.coletar(date(2026, 11, 21), guardada) is True
    sem_segredo(c)
    assert c.coletar(date(2026, 11, 30), crua) is True
    assert (total(c), c.aberta) == (esperado, NOV)
    com_segredo(c)
    trocar_titular(c, "davi")
    assert c.coletar(date(2026, 12, 5), crua, lista) is True
    assert c.publicar() == 200
    assert c.aberta == NOV
    coleta = c.time.cliente("editor").get("/justos/coleta").json()
    [pulado] = coleta["meses_pulados"]
    assert (pulado["competencia"], pulado["motivo"]) == (str(NOV), "outro_titular")
    assert "11/2026" in (motivo := coleta["fechamento_pendente"]["motivo"])
    assert "outro titular" in motivo and "Despublique" in motivo
    [(antiga,)] = sql(
        c.engine, "SELECT importacao_id FROM justos_renda_competencias WHERE competencia=:m", m=NOV
    )
    # saída: despublicar a do titular antigo e publicar a conferida
    assert c.time.cliente("editor").post(f"/justos/renda/{antiga}/despublicar").status_code == 200
    assert c.publicar() == 200
    assert c.aberta == DEZ
    for dia in (date(2026, 12, 7), UTIL):
        assert c.coletar(dia, crua, lista) is True
        assert total(c) == esperado


def fechar_pela_automatica(c: Cenario) -> None:
    assert c.coletar(date(2026, 11, 30), [COBRADA]) is True
    assert c.publicar() == 200
    assert c.coletar(PRIMEIRO_UTIL, [COBRADA]) is True


def fechar_pelo_editor(c: Cenario) -> None:
    assert c.coletar(PRIMEIRO_UTIL, [COBRADA]) is True
    assert c.publicar() == 200


def fechar_por_arquivo(c: Cenario) -> None:
    importar_arquivo(c, 10000)


@pytest.mark.parametrize("fechar", [fechar_pela_automatica, fechar_pelo_editor, fechar_por_arquivo])
def test_sem_nenhuma_apolice_guardada_o_mes_fecha(
    novembro: Cenario, fechar: Callable[[Cenario], None]
) -> None:
    c = novembro
    sem_segredo(c)
    fechar(c)
    assert sql(c.engine, "SELECT 1 FROM justos_apolices") == []
    assert (c.nas_metas(NOV), c.aberta) == (10000, DEZ)


def test_estorno_de_mes_fechado_sem_nenhuma_guardada_desconta_uma_vez(novembro: Cenario) -> None:
    """O segredo só chega depois do fechamento: a devolução de dezembro entra uma vez."""
    c = novembro
    sem_segredo(c)
    fechar_pela_automatica(c)
    com_segredo(c)
    assert c.coletar(date(2026, 12, 5), [COBRADA]) is True
    for dia in (date(2026, 12, 10), date(2026, 12, 11), UTIL):
        assert c.coletar(dia, [COBRADA, linha("m", "-100.00", "2026-12-10")]) is True
        assert (c.nas_metas(NOV), total(c)) == (10000, 0)


def test_emitida_sem_o_segredo_e_devolvida_depois_desconta(novembro: Cenario) -> None:
    """Achado 3: a mensal vista só na volta do segredo contou em novembro, que esperou por ela."""
    c = novembro
    comecar(c, [COBRADA])
    sem_segredo(c)
    nova = linha("n", "50.00", "2026-11-28")
    for dia in (date(2026, 11, 29), PRIMEIRO_UTIL):
        assert c.coletar(dia, [COBRADA, nova]) is True
    com_segredo(c)
    assert c.coletar(date(2026, 12, 5), [COBRADA, nova]) is True
    assert (c.nas_metas(NOV), c.aberta) == (15000, DEZ)
    assert c.coletar(date(2026, 12, 10), [COBRADA, nova, linha("n", "-50.00", "2026-12-10")])
    assert (c.nas_metas(NOV), c.nas_metas(DEZ)) == (15000, -5000)


def test_estorno_na_virada_sem_o_segredo_nao_oscila(novembro: Cenario) -> None:
    """Achado 4: com apólice guardada, o desconto de dezembro não some no dia seguinte."""
    c = novembro
    comecar(c, [COBRADA])
    sem_segredo(c)
    for dia in (PRIMEIRO_UTIL, date(2026, 12, 2), date(2026, 12, 3)):
        assert c.coletar(dia, [COBRADA, linha("m", "-100.00", "2026-12-01")]) is True
        assert (c.nas_metas(NOV), c.nas_metas(DEZ)) == (10000, -10000)
