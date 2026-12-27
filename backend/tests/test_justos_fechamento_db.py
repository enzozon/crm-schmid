# ruff: noqa: F811, E402
"""Fechamento do mês da Justos na primeira coleta conferida do primeiro dia útil (spec 045, regra
7, #488): relógio e portal falsos, só dados fictícios, PostgreSQL com RLS."""

import os
import subprocess
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.base_corretores.dias_uteis import feriados_nacionais
from app.cadastros.listas import FalhaLista
from app.justos import apolices, coleta, configuracao
from app.justos.coletor import FUSO, extrato, meses_ate
from app.robos import avisos
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_justos_coleta_db import (
    configurar,
    outro_dia,
    portal,  # noqa: F401
)
from tests.test_justos_coletor import bruto, pagas
from tests.test_justos_coletor import linha as linha_portal
from tests.test_justos_db import ABERTA, ANTERIOR, FECHADA, importar, montar, sql
from tests.test_metas_c1 import HOJE, Time, time_a, time_b  # noqa: F401

NOV, DEZ, JAN = date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)
FERIADO, SABADO, DOMINGO, UTIL = (date(2027, 1, d) for d in (1, 2, 3, 4))
ALEMBIC = Path(__file__).resolve().parents[1]
FUNCOES = """SELECT proname,md5(prosrc),prosecdef,proacl::text FROM pg_proc
    WHERE proname LIKE 'justos%' ORDER BY 1"""

Emissoes = dict[str, tuple[date, str, int]]  # apólice: dia, valor da parcela, parcelas


def primeiro_util(mes: date) -> date:
    return next(
        d
        for d in (mes + timedelta(n) for n in range(31))
        if d.weekday() < 5 and d not in feriados_nacionais(d.year)
    )


class Cenario:
    """Tenant com a coleta ligada e um relógio que o teste adianta."""

    def __init__(
        self, engine: Engine, time: Time, portal: Any, mp: pytest.MonkeyPatch, aberta: date = DEZ
    ) -> None:
        self.engine, self.time, self.portal, self.mp = engine, time, portal, mp
        sql(
            engine,
            "INSERT INTO justos_fechamentos(tenant_id,aberta_desde) VALUES(:t,:m)",
            t=time.tenant,
            m=aberta,
        )
        assert configurar(time).status_code == 200

    def coletar(
        self,
        quando: date | datetime,
        emissoes: Emissoes | list[dict[str, Any]] | Exception,
        lista: Any = "vigentes",
    ) -> bool:
        """`emissoes` também aceita as linhas cruas do extrato (cobrança e estorno). A anual do
        dicionário tem só a parcela 1 cobrada, ou todas se `lista` a traz cancelada."""
        if not isinstance(quando, datetime):
            quando = datetime(quando.year, quando.month, quando.day, 8, tzinfo=FUSO)
        agora = quando

        class Relogio(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> Any:
                return agora.astimezone(tz)

        self.mp.setattr(coleta, "datetime", Relogio)
        outro_dia(self.engine)
        if isinstance(emissoes, Exception):
            self.portal(emissoes)
        else:
            linhas = (
                emissoes
                if isinstance(emissoes, list)
                else [
                    li
                    for a, (dia, valor, n) in emissoes.items()
                    for li in pagas(a, valor, str(dia), n, comissao="7.77")[
                        : n if isinstance(lista, dict) and lista.get(a) == "cancelada" else 1
                    ]
                ]
            )
            self.portal(
                [
                    extrato(
                        m,
                        bruto(
                            f"{m:%Y-%m}",
                            [li for li in linhas if li["movido_em"].startswith(f"{m:%Y-%m}")],
                            provisorio=m >= DEZ,
                        ),
                    )
                    for m in meses_ate(agora.astimezone(FUSO).date())
                ],
                lista,
            )
        return coleta.rodar(self.engine, self.time.tenant)

    def publicar(self) -> int:
        [(ident,)] = sql(
            self.engine,
            "SELECT id FROM justos_renda_importacoes WHERE tenant_id=:t AND ativa",
            t=self.time.tenant,
        )
        r = self.time.cliente("editor").post(f"/justos/renda/{ident}/publicar")
        return int(r.status_code)

    @property
    def aberta(self) -> date:
        [(mes,)] = sql(self.engine, "SELECT justos_abertura(:t)", t=self.time.tenant)
        assert isinstance(mes, date)
        return mes

    def nas_metas(self, mes: date) -> int | None:
        """O que a competência publicada soma nas Metas, em centavos."""
        [(valor,)] = sql(
            self.engine,
            """SELECT (SELECT (m->>'premium_cents')::bigint+(m->>'adjustment_cents')::bigint
                FROM jsonb_array_elements(i.payload->'months') m
                WHERE (m->>'month')::date=c.competencia)
            FROM (SELECT 1) u LEFT JOIN justos_renda_competencias c
                ON c.tenant_id=:t AND c.competencia=:m
            LEFT JOIN justos_renda_importacoes i ON i.id=c.importacao_id""",
            t=self.time.tenant,
            m=mes,
        )
        return None if valor is None else int(valor)


UMA: Emissoes = {"a": (date(2026, 12, 10), "10.00", 10)}
DUAS: Emissoes = UMA | {"b": (date(2026, 12, 31), "20.00", 10)}
TRES: Emissoes = DUAS | {"c": (date(2026, 12, 31), "40.00", 10)}


@pytest.fixture
def dezembro(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> Cenario:
    """Dezembro/2026 publicado pelo editor no dia 30, com a atualização automática ligada."""
    c = Cenario(owner_engine, time_a, portal, monkeypatch)
    assert c.coletar(date(2026, 12, 30), UMA) is True
    assert c.publicar() == 200
    assert (c.nas_metas(DEZ), c.aberta) == (10000, DEZ)
    return c


ANUAL_NOV = linha_portal("a", "10.00", "2026-11-10", (1, 10))
MENSAL_NOV = [linha_portal("m", "30.00", dia) for dia in ("2026-11-24", "2026-12-01")]
OUTUBRO = linha_portal("x", "5.00", "2026-10-05", (3, 10))
ILEGIVEL = [OUTUBRO, OUTUBRO]


@pytest.fixture
def novembro(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> Cenario:
    """Novembro/2026 publicado no dia 20, com a atualização automática ligada."""
    c = Cenario(owner_engine, time_a, portal, monkeypatch, aberta=NOV)
    assert c.coletar(date(2026, 11, 20), [ANUAL_NOV, OUTUBRO]) is True
    assert c.publicar() == 200
    assert (c.nas_metas(NOV), c.aberta) == (10000, NOV)
    return c


def na_tela(c: Cenario, hoje: date) -> Any:
    """A tela no dia `hoje`: o relógio da API é outro que não o da coleta."""
    with pytest.MonkeyPatch.context() as mp:
        original = configuracao._fechamento
        mp.setattr(configuracao, "_fechamento", lambda ctx, r: original(replace(ctx, hoje=hoje), r))
        return c.time.cliente("editor").get("/justos/coleta").json()


def test_mes_antigo_ilegivel_segura_o_fechamento_ate_o_portal_corrigir(novembro: Cenario) -> None:
    c = novembro
    # outubro ficou ilegível e a mensal apareceu: pode ter começado nele
    assert c.coletar(date(2026, 11, 25), [ANUAL_NOV, MENSAL_NOV[0], *ILEGIVEL]) is True
    # o mês corrente não está atrasado
    assert na_tela(c, date(2026, 11, 25))["fechamento_pendente"] is None
    # primeiro dia útil: não fecha, e os meses abertos seguem atualizando
    dezembro = linha_portal("d", "20.00", "2026-12-01", (1, 2))
    linhas = [ANUAL_NOV, *MENSAL_NOV, dezembro]
    for dia in (1, 2):
        assert c.coletar(date(2026, 12, dia), [*linhas, *ILEGIVEL]) is True
        assert (c.aberta, c.nas_metas(NOV), c.nas_metas(DEZ)) == (NOV, 10000, 4000)
    pendente = na_tela(c, date(2026, 12, 2))["fechamento_pendente"]
    assert pendente["competencias"] == [str(NOV)]
    assert "O fechamento de 11/2026 está parado" in pendente["motivo"]
    assert "10/2026 com defeito" in pendente["motivo"]
    # nem o editor fecha publicando a leitura, com a automática ligada ou suspensa
    assert (c.publicar(), c.aberta) == (200, NOV)
    sql(c.engine, "UPDATE justos_coleta_config SET publicar_automatico=false")
    motivo = na_tela(c, date(2026, 12, 2))["fechamento_pendente"]["motivo"]
    assert "suspensa" in motivo and "11/2026 está parado" in motivo
    assert (c.publicar(), c.aberta) == (200, NOV)
    # o portal corrigiu: a venda entra em novembro, que fecha
    assert c.coletar(date(2026, 12, 3), [*linhas, OUTUBRO]) is True
    assert (c.aberta, c.nas_metas(NOV), c.nas_metas(DEZ)) == (DEZ, 13000, 4000)
    r = na_tela(c, date(2026, 12, 3))
    assert (r["fechamento_pendente"], r["meses_a_conferir"]) == (None, [])
    # fechado, não muda mais, nem com outubro ilegível de novo
    assert c.coletar(date(2026, 12, 4), [*linhas, *ILEGIVEL]) is True
    assert (c.aberta, c.nas_metas(NOV), c.nas_metas(DEZ)) == (DEZ, 13000, 4000)


def test_portal_corrigido_mostra_que_a_mensal_e_antiga_e_o_mes_fecha(novembro: Cenario) -> None:
    c = novembro
    assert c.coletar(date(2026, 12, 1), [ANUAL_NOV, *MENSAL_NOV, *ILEGIVEL]) is True
    assert c.aberta == NOV
    antiga = linha_portal("m", "30.00", "2026-10-24")
    assert c.coletar(date(2026, 12, 2), [ANUAL_NOV, antiga, *MENSAL_NOV, OUTUBRO]) is True
    assert (c.aberta, c.nas_metas(NOV), c.nas_metas(DEZ)) == (DEZ, 10000, 0)


def test_leitura_repetida_solta_o_mes_que_nada_mais_segura(novembro: Cenario) -> None:
    c = novembro
    linhas = [ANUAL_NOV, OUTUBRO]
    assert c.coletar(datetime(2026, 11, 25, 8, tzinfo=FUSO), linhas) is True
    # o mesmo conteúdo volta com o mesmo id: a marca da leitura anterior não pode ficar
    sql(
        c.engine,
        "UPDATE justos_renda_importacoes SET segura_desde=:m WHERE tenant_id=:t AND ativa",
        t=c.time.tenant,
        m=NOV,
    )
    ativa = "SELECT id,segura_desde FROM justos_renda_importacoes WHERE tenant_id=:t AND ativa"
    [(antes, presa)] = sql(c.engine, ativa, t=c.time.tenant)
    assert presa == NOV
    assert c.coletar(datetime(2026, 11, 25, 14, tzinfo=FUSO), linhas) is True
    assert sql(c.engine, ativa, t=c.time.tenant) == [(antes, None)]


@pytest.mark.parametrize("caso", ["so_anual", "mensal_conhecida", "mensal_do_mes_novo"])
def test_mes_ilegivel_que_nao_esconde_venda_do_mes_nao_segura(novembro: Cenario, caso: str) -> None:
    c = novembro
    linhas, esperado = [ANUAL_NOV], 10000
    if caso == "mensal_conhecida":
        linhas, esperado = [ANUAL_NOV, *MENSAL_NOV], 13000
        assert c.coletar(date(2026, 11, 25), [*linhas[:2], OUTUBRO]) is True
    elif caso == "mensal_do_mes_novo":  # fica a conferir em dezembro, que ainda é o corrente
        linhas = [ANUAL_NOV, MENSAL_NOV[1]]
    assert c.coletar(date(2026, 12, 1), [*linhas, *ILEGIVEL]) is True
    assert (c.aberta, c.nas_metas(NOV)) == (DEZ, esperado)
    assert na_tela(c, date(2026, 12, 1))["fechamento_pendente"] is None


@pytest.mark.parametrize("dia_da_mensal", ["2026-11-24", "2026-12-15"])
def test_dois_meses_pendentes_so_fecha_o_que_nao_depende_do_ilegivel(
    novembro: Cenario, dia_da_mensal: str
) -> None:
    c = novembro
    de_dezembro = linha_portal("d", "20.00", "2026-12-10", (1, 2))
    linhas = [ANUAL_NOV, de_dezembro, linha_portal("m", "30.00", dia_da_mensal)]
    assert c.coletar(UTIL, [*linhas, *ILEGIVEL]) is True
    em_novembro = dia_da_mensal < str(DEZ)
    presos = [NOV, DEZ] if em_novembro else [DEZ]
    assert (c.aberta, c.nas_metas(NOV), c.nas_metas(DEZ)) == (presos[0], 10000, 4000)
    pendente = na_tela(c, UTIL)["fechamento_pendente"]
    assert pendente["competencias"] == [str(m) for m in presos]
    nomes = ", ".join(f"{m:%m/%Y}" for m in presos)
    assert f"O fechamento de {nomes} está parado" in pendente["motivo"]
    assert c.coletar(date(2027, 1, 5), [*linhas, OUTUBRO]) is True
    valores = (13000, 4000) if em_novembro else (10000, 7000)
    assert (c.aberta, c.nas_metas(NOV), c.nas_metas(DEZ)) == (JAN, *valores)


def test_duas_mensais_a_conferir_seguram_desde_a_mais_antiga(novembro: Cenario) -> None:
    c = novembro
    linhas = [ANUAL_NOV, MENSAL_NOV[0], linha_portal("n", "20.00", "2026-12-15")]
    assert c.coletar(UTIL, [*linhas, *ILEGIVEL]) is True
    assert (c.aberta, c.nas_metas(NOV), c.nas_metas(DEZ)) == (NOV, 10000, 0)
    assert c.coletar(date(2027, 1, 5), [*linhas, OUTUBRO]) is True
    assert (c.aberta, c.nas_metas(NOV), c.nas_metas(DEZ)) == (JAN, 13000, 2000)


def test_mensal_que_muda_de_mes_segura_desde_o_mes_em_que_contava(novembro: Cenario) -> None:
    c = novembro
    assert c.coletar(date(2026, 11, 25), [ANUAL_NOV, MENSAL_NOV[0], OUTUBRO]) is True
    assert c.nas_metas(NOV) == 13000
    # a cobrança de novembro sumiu e outubro está ilegível: fechar perderia a venda
    assert c.coletar(date(2026, 12, 1), [ANUAL_NOV, MENSAL_NOV[1], *ILEGIVEL]) is True
    assert c.aberta == NOV
    assert c.coletar(date(2026, 12, 2), [ANUAL_NOV, *MENSAL_NOV, OUTUBRO]) is True
    assert (c.aberta, c.nas_metas(NOV), c.nas_metas(DEZ)) == (DEZ, 13000, 0)


def test_emitida_do_mes_com_mensal_a_conferir_nao_confere(novembro: Cenario) -> None:
    c = novembro

    def selo(medida: str, mes: date = NOV) -> tuple[Any, ...]:
        [r] = sql(
            c.engine,
            "SELECT situacao,motivo,arquivo,banco FROM conferencias"
            " WHERE tenant_id=:t AND mes=:m AND medida=:d",
            t=c.time.tenant,
            m=mes,
            d=medida,
        )
        return tuple(r)

    assert c.coletar(date(2026, 11, 25), [ANUAL_NOV, MENSAL_NOV[0], OUTUBRO]) is True
    assert selo("emitida") == ("confere", None, 13000, 13000)
    # a cobrança de novembro sumiu e outubro está ilegível: a venda falta no arquivo e no CRM
    assert c.coletar(date(2026, 12, 1), [ANUAL_NOV, MENSAL_NOV[1], *ILEGIVEL]) is True
    assert (c.aberta, c.nas_metas(NOV)) == (NOV, 10000)
    assert selo("emitida") == ("parcial", "historico_incompleto", 10000, 10000)
    assert selo("emissoes") == ("parcial", "historico_incompleto", 1, 1)
    assert selo("liquida")[0] == "parcial"
    # o portal voltou ao normal
    assert c.coletar(date(2026, 12, 2), [ANUAL_NOV, *MENSAL_NOV, OUTUBRO]) is True
    assert (c.aberta, c.nas_metas(NOV)) == (DEZ, 13000)
    assert selo("emitida") == ("confere", None, 13000, 13000)


def fechar_como_antes(c: Cenario) -> None:
    """Até a 0111 o mês fechava sem a mensal a conferir: pode haver registro assim no banco."""
    assert c.aberta == NOV
    sql(c.engine, "UPDATE justos_fechamentos SET aberta_desde=:m", m=DEZ)


def test_mensal_a_conferir_continua_registrada_depois_da_virada(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = Cenario(owner_engine, time_a, portal, monkeypatch, aberta=NOV)
    anual = linha_portal("a", "10.00", "2026-11-10", (1, 10))
    mensal = [linha_portal("m", "30.00", dia) for dia in ("2026-11-24", "2026-12-01")]
    outubro = linha_portal("x", "5.00", "2026-10-05", (3, 10))

    def em_conferencia() -> tuple[Any, int]:
        r = time_a.cliente("editor").get("/justos/coleta").json()
        return r["meses_a_conferir"], r["pendencias"]["mensais_a_conferir"]

    novembro = ([{"competencia": "2026-11-01", "quantidade": 1}], 1)
    assert c.coletar(date(2026, 11, 20), [anual, outubro]) is True
    assert c.publicar() == 200
    assert em_conferencia() == ([], 0)
    # outubro ficou ilegível e a mensal apareceu: pode ter começado nele
    assert c.coletar(date(2026, 11, 25), [anual, mensal[0], outubro, outubro]) is True
    assert (em_conferencia(), c.nas_metas(NOV)) == (novembro, 10000)
    assert ("justos_a_conferir", "11/2026: 1") in portal.avisos
    assert c.coletar(date(2026, 12, 1), [anual, *mensal, outubro, outubro]) is True
    fechar_como_antes(c)
    assert (c.aberta, em_conferencia(), c.nas_metas(NOV)) == (DEZ, novembro, 10000)
    # o portal continua com defeito, depois corrige: o oficial segue sem a venda
    for dia, linhas in ((2, [outubro, outubro]), (3, [outubro])):
        assert c.coletar(date(2026, 12, dia), [anual, *mensal, *linhas]) is True
        assert (em_conferencia(), c.nas_metas(NOV)) == (novembro, 10000)
    assert c.publicar() == 200
    assert em_conferencia() == novembro
    [(guardado,)] = sql(owner_engine, "SELECT pendencias::text FROM justos_coleta_config")
    assert '"m"' not in guardado  # só o código irreversível
    # um mês lido inteiro mostra que ela já existia antes de novembro
    antiga = linha_portal("m", "30.00", "2026-10-24")
    assert c.coletar(date(2026, 12, 4), [anual, antiga, *mensal, outubro]) is True
    assert (em_conferencia(), c.nas_metas(NOV)) == (([], 0), 10000)


def test_mensal_a_conferir_nao_conta_em_dois_meses(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = Cenario(owner_engine, time_a, portal, monkeypatch, aberta=NOV)
    anual = linha_portal("a", "10.00", "2026-11-10", (1, 10))
    mensal = [linha_portal("m", "30.00", dia) for dia in ("2026-11-24", "2026-12-01")]
    outubro = linha_portal("x", "5.00", "2026-10-05", (3, 10))
    assert c.coletar(date(2026, 11, 20), [anual, outubro]) is True
    assert c.publicar() == 200
    assert c.coletar(date(2026, 12, 1), [anual, *mensal, outubro, outubro]) is True
    fechar_como_antes(c)
    assert (c.nas_metas(NOV), c.nas_metas(DEZ)) == (10000, 0)
    # novembro, já fechado, fica ilegível: em dezembro só se vê a segunda cobrança
    assert c.coletar(date(2026, 12, 2), [anual, *mensal, mensal[0], outubro]) is True
    r = time_a.cliente("editor").get("/justos/coleta").json()
    assert r["meses_com_defeito"][0]["competencia"] == str(NOV)
    assert r["meses_a_conferir"] == [{"competencia": str(NOV), "quantidade": 1}]
    assert r["pendencias"]["mensais_a_conferir"] == 1
    assert (c.nas_metas(NOV), c.nas_metas(DEZ)) == (10000, 0)


def test_segredo_trocado_sem_anual_recusa_e_nao_fecha(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = Cenario(owner_engine, time_a, portal, monkeypatch, aberta=NOV)
    mensal = linha_portal("m", "30.00", "2026-11-10")
    outubro = linha_portal("x", "5.00", "2026-10-05", (3, 10))
    assert c.coletar(date(2026, 11, 20), [mensal, outubro]) is True
    assert c.publicar() == 200
    assert (c.nas_metas(NOV), c.aberta) == (3000, NOV)
    gravado = "SELECT (SELECT count(*) FROM justos_renda_importacoes),pendencias,ultima_coleta_em"
    gravado += " FROM justos_coleta_config"
    ruim = [mensal, outubro, outubro]
    antigo = os.environ[apolices.SEGREDO]
    c.mp.setenv(apolices.SEGREDO, "outro-segredo-ficticio-" * 2)
    outro_dia(owner_engine)
    [antes] = sql(owner_engine, gravado)
    assert c.coletar(date(2026, 12, 1), ruim) is False
    [depois] = sql(owner_engine, gravado)
    assert depois[:2] == antes[:2] and depois[2] < antes[2]  # só o relógio que o teste atrasa
    assert (c.nas_metas(NOV), c.aberta) == (3000, NOV)
    falha = time_a.cliente("editor").get("/justos/coleta").json()["falha"]
    assert "segredo" in falha and "mudou" in falha and "seguiu" not in falha
    [(motivo, aviso)] = portal.avisos
    assert motivo == "justos_falha" and "11/2026 continua aberto" in aviso
    # o segredo antigo volta: a mensal é reconhecida e novembro fecha com ela
    c.mp.setenv(apolices.SEGREDO, antigo)
    assert c.coletar(date(2026, 12, 2), ruim) is True
    assert (c.nas_metas(NOV), c.aberta) == (3000, DEZ)


@pytest.mark.parametrize("resto", [[], [("2025-06-10", (1, 10))]], ids=["vazio", "so_2025"])
def test_guardadas_fora_do_extrato_sem_mes_ilegivel_nao_prendem_a_coleta(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch, resto: Any
) -> None:
    """Anterior a 2026 nunca é guardada: não ser reconhecida não quer dizer segredo trocado."""
    c = Cenario(owner_engine, time_a, portal, monkeypatch, aberta=NOV)
    linhas = [linha_portal("v", "5.00", dia, parcela) for dia, parcela in resto]
    assert c.coletar(date(2026, 11, 20), [linha_portal("m", "30.00", "2026-11-10"), *linhas])
    assert c.coletar(date(2026, 11, 23), linhas) is True
    assert time_a.cliente("editor").get("/justos/coleta").json()["falha"] is None


def test_primeiro_dia_util_igual_ao_do_codigo(owner_engine: Engine) -> None:
    meses = [date(a, m, 1) for a in range(2025, 2101) for m in range(1, 13)]
    do_banco = dict(
        tuple(r)
        for r in sql(
            owner_engine,
            "SELECT m,justos_primeiro_dia_util(m) FROM unnest(CAST(:m AS date[])) m",
            m=meses,
        )
    )
    assert do_banco == {m: primeiro_util(m) for m in meses}
    assert do_banco[JAN] == UTIL  # feriado na sexta e fim de semana
    assert do_banco[date(2026, 2, 1)] == date(2026, 2, 2)  # começa no domingo
    assert do_banco[date(2026, 11, 1)] == date(2026, 11, 3)  # domingo e Finados
    assert do_banco[date(2025, 3, 1)] == date(2025, 3, 5)  # fim de semana e Carnaval
    assert do_banco[date(2051, 6, 1)] == date(2051, 6, 2)  # Corpus Christi


def test_virada_com_feriado_e_fim_de_semana(dezembro: Cenario) -> None:
    c = dezembro
    for dia in (FERIADO, SABADO, DOMINGO):
        assert c.coletar(dia, DUAS) is True
        assert (c.nas_metas(DEZ), c.aberta) == (30000, DEZ)
    # na coleta que fecha, dezembro leva só o que tem data de dezembro
    janeiro: Emissoes = {"j": (date(2027, 1, 4), "1.00", 10)}
    assert c.coletar(UTIL, TRES | janeiro) is True
    assert (c.nas_metas(DEZ), c.nas_metas(JAN), c.aberta) == (70000, 1000, JAN)
    # depois de fechado, imutável
    atrasada: Emissoes = {"d": (date(2026, 12, 31), "90.00", 10)}
    assert c.coletar(date(2027, 1, 5), TRES | janeiro | atrasada) is True
    assert (c.nas_metas(DEZ), c.nas_metas(JAN), c.aberta) == (70000, 1000, JAN)
    [(antes, depois, operador)] = sql(
        c.engine,
        "SELECT antes,depois,operador FROM auditoria_metas WHERE depois ? 'justos_fechada'",
    )
    assert antes == {"justos_aberta_desde": str(DEZ)}
    assert depois["justos_fechada"]["aberta_desde"] == str(JAN)
    assert operador == "coleta-justos"


def test_notebook_desligado_na_virada(dezembro: Cenario) -> None:
    """Sem coleta entre os dias 1 e 6, a primeira conferida depois ainda completa dezembro."""
    assert dezembro.coletar(date(2027, 1, 7), TRES) is True
    assert (dezembro.nas_metas(DEZ), dezembro.aberta) == (70000, JAN)


def test_coleta_com_falha_nao_fecha_e_avisa(dezembro: Cenario) -> None:
    c = dezembro
    assert c.coletar(UTIL, FalhaLista("erro_portal")) is False
    assert (c.nas_metas(DEZ), c.aberta) == (10000, DEZ)
    [(motivo, aviso)] = c.portal.avisos
    assert motivo == "justos_falha"
    assert "12/2026 continua aberto até uma coleta conferida" in aviso
    # leitura que não bate com o resumo do portal também não fecha
    futura: Emissoes = {"x": (date(2027, 1, 20), "1.00", 1)}
    assert c.coletar(UTIL, TRES | futura) is False
    assert (c.nas_metas(DEZ), c.aberta) == (10000, DEZ)
    assert c.coletar(date(2027, 1, 5), DUAS) is True
    assert (c.nas_metas(DEZ), c.aberta) == (30000, JAN)


def test_falha_sem_mes_por_fechar_nao_fala_em_fechamento(dezembro: Cenario) -> None:
    assert dezembro.coletar(date(2026, 12, 31), FalhaLista("erro_portal")) is False
    [(_, aviso)] = dezembro.portal.avisos
    assert "continua aberto" not in aviso


def test_coleta_repetida_no_mesmo_dia(dezembro: Cenario) -> None:
    c = dezembro
    assert c.coletar(UTIL, DUAS) is True
    for emissoes in (DUAS, TRES):
        assert c.coletar(datetime(2027, 1, 4, 10, 30, tzinfo=FUSO), emissoes) is True
        assert (c.nas_metas(DEZ), c.aberta) == (30000, JAN)
    assert len(sql(c.engine, "SELECT 1 FROM auditoria_metas WHERE depois ? 'justos_fechada'")) == 1


@pytest.mark.parametrize(
    ("agora", "fecha"),
    [
        (datetime(2027, 1, 4, 2, 59, tzinfo=UTC), False),  # 23:59 do dia 3 em São Paulo
        (datetime(2027, 1, 4, 3, 0, tzinfo=UTC), True),
        (datetime(2027, 1, 5, 2, 59, tzinfo=UTC), True),
    ],
)
def test_fuso_de_sao_paulo_perto_da_meia_noite(
    dezembro: Cenario, agora: datetime, fecha: bool
) -> None:
    assert dezembro.coletar(agora, DUAS) is True
    assert (dezembro.nas_metas(DEZ), dezembro.aberta) == (30000, JAN if fecha else DEZ)


def test_mes_que_ja_estava_fechado_nao_reabre(dezembro: Cenario) -> None:
    c = dezembro
    sql(
        c.engine,
        """INSERT INTO justos_renda_competencias(tenant_id,competencia,importacao_id,publicado_por)
        SELECT tenant_id,:m,importacao_id,publicado_por FROM justos_renda_competencias""",
        m=NOV,
    )
    novembro: Emissoes = {"n": (date(2026, 11, 30), "50.00", 10)}
    for dia in (DOMINGO, UTIL):
        assert c.coletar(dia, DUAS | novembro) is True
        assert (c.nas_metas(NOV), c.nas_metas(DEZ)) == (0, 30000)


def test_cancelamento_visto_na_janela_desconta_no_mes_novo(dezembro: Cenario) -> None:
    c = dezembro
    encolhida: Emissoes = {"a": (date(2026, 12, 10), "10.00", 3)}
    for dia in (SABADO, UTIL, date(2027, 1, 5)):
        assert c.coletar(dia, encolhida, {"a": "cancelada"}) is True
        assert (c.nas_metas(DEZ), c.nas_metas(JAN)) == (10000, -7000)
    assert c.aberta == JAN


def test_sem_conferir_as_apolices_guardadas_nao_fecha(dezembro: Cenario) -> None:
    """Sem os originais, dezembro ficaria com a emissão que o portal encolheu."""
    c = dezembro
    encolhida: Emissoes = {"a": (date(2026, 12, 10), "10.00", 3)}
    c.mp.delenv(apolices.SEGREDO)
    assert c.coletar(UTIL, encolhida, {"a": "cancelada"}) is True
    assert c.aberta == DEZ
    [(motivo, aviso), (sem_prova, _)] = c.portal.avisos
    assert sem_prova == "justos_prova"
    assert motivo == "justos_apolices" and "12/2026 continua aberto" in aviso
    c.mp.setenv(apolices.SEGREDO, "segredo-ficticio-" * 2)
    assert c.coletar(date(2027, 1, 5), encolhida, {"a": "cancelada"}) is True
    assert (c.nas_metas(DEZ), c.nas_metas(JAN), c.aberta) == (10000, -7000, JAN)


def test_automatica_suspensa_espera_o_editor(dezembro: Cenario) -> None:
    c = dezembro
    configurar(c.time, ligada=False)
    configurar(c.time)
    assert c.coletar(UTIL, DUAS) is True
    assert (c.nas_metas(DEZ), c.aberta) == (10000, DEZ)
    assert c.publicar() == 200
    assert (c.nas_metas(DEZ), c.aberta) == (30000, JAN)


def test_mes_preso_com_a_coleta_concluida_avisa_uma_vez(dezembro: Cenario) -> None:
    c = dezembro
    enviados: list[str] = []

    def enviar(texto: str, _: Any = None) -> bool:
        if "sem fechar" in texto:  # fevereiro também avisa a comissão provisória de dezembro
            enviados.append(texto)
        return True

    c.mp.setattr(coleta, "avisar", avisos.avisar)
    c.mp.setattr(avisos, "configuracao", lambda: ("ficticio", "ficticio"))
    c.mp.setattr(avisos, "enviar", enviar)
    configurar(c.time, ligada=False)
    configurar(c.time)  # suspensa: a coleta conclui, mas só o editor publica
    assert c.coletar(DOMINGO, DUAS) is True
    assert enviados == []  # antes do primeiro dia útil é o normal
    for dia in (UTIL, date(2027, 1, 5), date(2027, 1, 6)):
        assert c.coletar(dia, DUAS) is True
        sql(c.engine, "UPDATE robo_avisos SET enviado_em=enviado_em-interval '2 days'")
    [aviso] = enviados
    assert "o mês 12/2026 passou do primeiro dia útil sem fechar" in aviso
    # janeiro preso é outra situação
    assert c.publicar() == 200
    assert (c.aberta, len(enviados)) == (JAN, 1)
    configurar(c.time, ligada=False)
    configurar(c.time)
    for dia in (date(2027, 2, 1), date(2027, 2, 2)):
        assert c.coletar(dia, DUAS) is True
        sql(c.engine, "UPDATE robo_avisos SET enviado_em=enviado_em-interval '2 days'")
    assert len(enviados) == 2 and "o mês 01/2027 passou" in enviados[1]


def test_coleta_que_fecha_nao_avisa(dezembro: Cenario) -> None:
    assert dezembro.coletar(UTIL, DUAS) is True
    assert (dezembro.aberta, dezembro.portal.avisos) == (JAN, [])


def test_mes_sem_publicacao_nao_fecha_na_coleta(dezembro: Cenario) -> None:
    """Titular trocado e a leitura do antigo despublicada: dezembro espera a do novo."""
    c = dezembro
    [(antiga,)] = sql(c.engine, "SELECT importacao_id FROM justos_renda_competencias")
    assert configurar(c.time, "davi").status_code == 200
    assert c.coletar(SABADO, UMA) is True
    assert c.publicar() == 200  # dezembro é do titular antigo: fica de fora
    editor = c.time.cliente("editor")
    assert editor.post(f"/justos/renda/{antiga}/despublicar").status_code == 200
    assert c.coletar(UTIL, UMA) is True
    assert (c.nas_metas(DEZ), c.aberta) == (None, DEZ)
    assert c.publicar() == 200
    assert c.coletar(date(2027, 1, 5), UMA) is True
    assert (c.nas_metas(DEZ), c.aberta) == (10000, JAN)


def test_mes_publicado_com_zero_fecha(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = Cenario(owner_engine, time_a, portal, monkeypatch)
    assert c.coletar(date(2026, 12, 30), {}) is True
    assert c.publicar() == 200
    assert c.coletar(UTIL, {}) is True
    assert (c.nas_metas(DEZ), c.aberta) == (0, JAN)


def test_mes_com_lancamento_manual_fecha_na_coleta(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = Cenario(owner_engine, time_a, portal, monkeypatch)
    sql(
        owner_engine,
        """INSERT INTO metas_vendas(tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)
        VALUES(:t,:u,'justos','ficticia',:m,1000)""",
        t=time_a.tenant,
        u=time_a.ids["davi"],
        m=DEZ,
    )
    assert c.coletar(SABADO, UMA) is True
    assert c.publicar() == 200
    assert c.coletar(UTIL, UMA) is True
    assert (c.nas_metas(DEZ), c.aberta) == (None, JAN)


def test_publicar_leitura_anterior_ao_dia_util_nao_fecha(dezembro: Cenario) -> None:
    c = dezembro
    configurar(c.time, ligada=False)
    configurar(c.time)
    assert c.coletar(DOMINGO, DUAS) is True
    assert c.publicar() == 200
    assert (c.nas_metas(DEZ), c.aberta) == (30000, DEZ)


def test_por_corretora_congela_na_coleta_que_fecha(dezembro: Cenario) -> None:
    c = dezembro

    def detalhe() -> tuple[int, bool]:
        [(premio, fechado)] = sql(
            c.engine,
            """SELECT sum(j.premio_centavos)::bigint,m.fechado FROM justos_corretoras_meses m
            JOIN justos_corretoras j USING(tenant_id,competencia)
            WHERE m.competencia=:m GROUP BY 2""",
            m=DEZ,
        )
        return premio, fechado

    # o mês com lançamento manual fecha sem total oficial: é o caso que dependia da marca
    sql(c.engine, "DELETE FROM justos_renda_competencias WHERE competencia=:m", m=DEZ)
    sql(
        c.engine,
        """INSERT INTO metas_vendas(tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)
        VALUES(:t,:u,'justos','ficticia',:m,1000)""",
        t=c.time.tenant,
        u=c.time.ids["davi"],
        m=DEZ,
    )
    assert c.coletar(DOMINGO, DUAS) is True
    assert detalhe() == (30000, False)
    assert c.coletar(UTIL, TRES) is True
    assert (detalhe(), c.aberta) == ((70000, True), JAN)
    assert c.coletar(date(2027, 1, 5), UMA) is True
    assert detalhe() == (70000, True)


def test_um_tenant_nao_fecha_o_outro(
    dezembro: Cenario, time_b: Time, app_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = dezembro, Cenario(dezembro.engine, time_b, dezembro.portal, monkeypatch)
    assert a.coletar(UTIL, DUAS) is True
    assert (a.aberta, b.aberta) == (JAN, DEZ)
    token = criar_sessao(a.engine, time_b.tenant, time_b.ids["editor"])
    with app_engine.begin() as conn:
        contexto(conn, time_b.tenant, token)
        linhas = conn.execute(text("SELECT tenant_id,aberta_desde FROM justos_fechamentos")).all()
        assert [tuple(r) for r in linhas] == [(time_b.tenant, DEZ)]
    for comando in (
        "UPDATE justos_fechamentos SET aberta_desde='2020-01-01'",
        "DELETE FROM justos_fechamentos",
        "SELECT justos_fechar(app_current_tenant(),gen_random_uuid(),'x')",
    ):
        with pytest.raises(DBAPIError, match="permission denied"), app_engine.begin() as conn:
            contexto(conn, time_b.tenant, token)
            conn.execute(text(comando))


def test_tela_mostra_o_mes_aberto_e_o_motivo(time_a: Time, owner_engine: Engine) -> None:
    editor = time_a.cliente("editor")
    configurar(time_a)

    def pendente(**config: Any) -> Any:
        for campo, valor in config.items():
            sql(owner_engine, f"UPDATE justos_coleta_config SET {campo}=:v", v=valor)
        return editor.get("/justos/coleta").json()["fechamento_pendente"]

    sql(
        owner_engine,
        "INSERT INTO justos_fechamentos(tenant_id,aberta_desde) VALUES(:t,:m)",
        t=time_a.tenant,
        m=ABERTA,
    )
    assert pendente() is None
    sql(owner_engine, "UPDATE justos_fechamentos SET aberta_desde=:m", m=FECHADA)
    r = pendente(publicar_automatico=True)
    assert f"{FECHADA:%m/%Y} não tem leitura publicada" in r["motivo"]
    for mes in (FECHADA, ANTERIOR):
        sql(
            owner_engine,
            """INSERT INTO metas_vendas(tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)
            VALUES(:t,:u,'justos',:v,:m,1000)""",
            t=time_a.tenant,
            u=time_a.ids["davi"],
            v=f"ficticia-{mes:%m}",
            m=mes,
        )
    r = pendente()
    assert r["competencias"] == [str(FECHADA), str(ANTERIOR)]
    assert "coleta conferida" in r["motivo"] and f"{primeiro_util(ABERTA):%d/%m/%Y}" in r["motivo"]
    assert "sem conferir cancelamentos" in pendente(apolices_falha="segredo_ausente")["motivo"]
    assert "suspensa" in pendente(publicar_automatico=False)["motivo"]
    assert "fora do ar" in pendente(falha="erro_portal")["motivo"]
    assert "desligada" in pendente(ligada=False)["motivo"]


def test_primeira_posicao_guarda_a_abertura_do_calendario(
    time_a: Time, owner_engine: Engine
) -> None:
    editor = time_a.cliente("editor")
    esperada = ANTERIOR if primeiro_util(ABERTA) >= HOJE else ABERTA
    [(sem_linha,)] = sql(owner_engine, "SELECT justos_abertura(:t)", t=time_a.tenant)
    assert importar(editor, time_a, montar({ABERTA: 100})).status_code == 200
    [(tenant, guardada)] = sql(
        owner_engine, "SELECT tenant_id,aberta_desde FROM justos_fechamentos"
    )
    assert (tenant, sem_linha, guardada) == (time_a.tenant, esperada, esperada)


def alembic(*args: str) -> None:
    r = subprocess.run(["alembic", *args], cwd=ALEMBIC, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_0093_preserva_mes_fechado_e_permissoes(
    dezembro: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    # a descida passa pela 0096, que recusa quando há corretora guardada
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    c = dezembro
    assert c.coletar(UTIL, UMA) is True
    assert (c.aberta, c.nas_metas(DEZ)) == (JAN, 10000)
    permissoes = """SELECT proowner, prosecdef, proacl::text, proconfig FROM pg_proc
        WHERE oid='public.justos_fechar(uuid,uuid,text)'::regprocedure"""
    antes = sql(c.engine, permissoes)
    funcoes = sql(c.engine, FUNCOES)
    sql(c.engine, "DELETE FROM justos_provas")  # senão a 0102 recusa
    try:
        alembic("downgrade", "0092")
        assert (c.aberta, c.nas_metas(DEZ)) == (JAN, 10000)
        assert sql(c.engine, permissoes) == antes
    finally:
        alembic("upgrade", "head")
    assert sql(c.engine, FUNCOES) == funcoes
    assert sql(c.engine, permissoes) == antes
    assert c.coletar(date(2027, 2, 1), UMA) is True
    assert (c.aberta, c.nas_metas(DEZ)) == (date(2027, 2, 1), 10000)


def test_0111_desce_e_sobe_sem_mexer_no_que_esta_aberto(
    novembro: Cenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    # a descida passa pela 0102 e pela 0096, que recusam quando há prova ou corretora guardada
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    c = novembro
    assert c.coletar(date(2026, 12, 1), [ANUAL_NOV, *MENSAL_NOV, *ILEGIVEL]) is True
    permissoes = "SELECT proowner,prosecdef,proacl::text,proconfig FROM pg_proc"
    permissoes += " WHERE oid='public.justos_fechar(uuid,uuid,text)'::regprocedure"
    funcoes, antes = sql(c.engine, FUNCOES), sql(c.engine, permissoes)
    try:
        alembic("downgrade", "0095")
        assert sql(c.engine, permissoes) == antes and sql(c.engine, FUNCOES) != funcoes
        assert (c.aberta, c.nas_metas(NOV)) == (NOV, 10000)
    finally:
        alembic("upgrade", "head")
    assert (sql(c.engine, FUNCOES), sql(c.engine, permissoes)) == (funcoes, antes)
    assert c.coletar(date(2026, 12, 2), [ANUAL_NOV, *MENSAL_NOV, *ILEGIVEL]) is True
    assert (c.aberta, c.nas_metas(NOV)) == (NOV, 10000)


def test_migracao_desce_sobe_e_nao_reabre(time_a: Time, owner_engine: Engine) -> None:
    assert importar(time_a.cliente("editor"), time_a, montar({ABERTA: 100})).status_code == 200
    novas = sql(owner_engine, FUNCOES)
    try:
        alembic("downgrade", "0090")
        antigas = sql(owner_engine, FUNCOES)
        assert sql(owner_engine, "SELECT to_regclass('justos_fechamentos')")[0][0] is None
        assert "justos_conferencia_antiga" in {f[0] for f in novas} - {f[0] for f in antigas}
        assert len(novas) - len(antigas) == 5
        usa = "SELECT 1 FROM pg_proc WHERE proname LIKE 'justos%' AND prosrc ~ 'justos_abertura'"
        assert sql(owner_engine, usa) == []
    finally:
        alembic("upgrade", "head")
    assert sql(owner_engine, FUNCOES) == novas
    # a subida guarda como fechado o que a regra antiga já tinha fechado
    [(aberta,)] = sql(owner_engine, "SELECT aberta_desde FROM justos_fechamentos")
    assert aberta == (HOJE - timedelta(days=1)).replace(day=1)
