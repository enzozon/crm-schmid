"""Issue #93 (revisão do PR #95): âncora da última % oficial, base por produto, itens e mês."""

from datetime import date

import pytest
from sqlalchemy import Engine

from app.producao.indicadores import BaseUltimaOficial, dias_uteis
from tests.conftest import novo_cliente
from tests.test_producao_api import ANTIGA, BASE, NOVA, entrar, snapshot_bi
from tests.test_producao_db import Pessoa
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import equipe as equipe

TERCEIRA = "Corretora Terceira Ficticia"
FECHAMENTO = date(2025, 12, 30)


def test_ancora_so_bi_valido_e_mapa_nao_conta(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(
        app_engine,
        gestor,
        "2025-12-30",
        {"ano": (10e6, None), "mes": (1_050_000, None)},
        [(ANTIGA, 9e6)],
    )
    snapshot_bi(app_engine, gestor, "2026-11-10", {"ano": (9e6, 20.0)}, [(ANTIGA, 8e6)])
    # BI mais recente com taxa inválida e Mapa da mesma data com taxa: nenhum é âncora
    snapshot_bi(app_engine, gestor, "2026-11-24", {"ano": (10e6, -100)}, [(ANTIGA, 9e6)])
    snapshot_bi(
        app_engine,
        gestor,
        "2026-11-24",
        {"ano": (10e6, 25.0)},
        [(ANTIGA, 9e6)],
        "mapa_pdf",
        pct_corretoras=25.0,
    )
    snapshot_bi(app_engine, gestor, "2026-12-04", {"ano": (11e6, None)}, [(ANTIGA, 10e6)])
    est = BaseUltimaOficial(date(2026, 11, 10), date(2026, 12, 4), FECHAMENTO)
    base = 9e6 / 1.2 + est.incremento(10e6, 1_050_000)
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        resposta = cliente.get(f"{BASE}/comparativo", params={"referencia": "2026-12-04"})
        assert resposta.status_code == 200, resposta.text
        dados = resposta.json()
        assert dados["base_fonte"] == "ultima_oficial"
        assert dados["base_referencia"] == "2026-11-10"
        assert dados["kpis"]["realizado_base"] == pytest.approx(base)


def test_itens_com_taxa_propria_da_corretora_sao_ancora_de_itens(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(
        app_engine, gestor, "2025-12-30", {"ano": (10e6, None)}, [(ANTIGA, 9e6)],
        itens={ANTIGA: (900, None)},
    )  # fmt: skip
    snapshot_bi(
        app_engine, gestor, "2026-11-24", {"ano": (10e6, None)}, [(ANTIGA, 9.5e6)],
        itens={ANTIGA: (1000, 25.0)},
    )  # fmt: skip
    snapshot_bi(
        app_engine, gestor, "2026-12-04", {"ano": (11e6, None)}, [(ANTIGA, 10e6)],
        itens={ANTIGA: (1100, None)},
    )  # fmt: skip
    base = 1000 / 1.25 + BaseUltimaOficial(
        date(2026, 11, 24), date(2026, 12, 4), FECHAMENTO
    ).incremento(900, None)
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        dados = cliente.get(f"{BASE}/comparativo").json()
        # realizado sem % no ano: segue a estimativa; itens usam a âncora própria
        assert dados["base_fonte"] == "estimativa"
        kpis = dados["kpis"]
        assert kpis["itens_atual"] == 1100
        assert kpis["itens_base"] == round(base)
        assert kpis["variacao_itens_pct"] == pytest.approx(100 * (1100 - base) / base)


def test_base_por_produto_sem_base_do_total(equipe: dict[str, Pessoa], app_engine: Engine) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(
        app_engine,
        gestor,
        "2026-11-24",
        {"ano": (11e6, None)},
        [(ANTIGA, 125.0)],
        pct_corretoras=25,
        produtos={"auto": (8e6, 30.0)},
    )
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        for params in ({}, {"produto": "auto"}):
            dados = cliente.get(f"{BASE}/comparativo", params=params).json()
            auto = {i["produto"]: i for i in dados["por_produto"]}["auto"]
            assert auto["fonte"] == "grupo"
            assert auto["valor_base"] == pytest.approx(8e6 / 1.3)
            assert auto["variacao_pct"] == pytest.approx(30.0)
        busca = cliente.get(f"{BASE}/comparativo", params={"busca": "Antiga"}).json()
        assert all(i["fonte"] == "comparaveis" for i in busca["por_produto"])


def test_itens_atual_base_e_variacao_no_mesmo_conjunto(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(
        app_engine,
        gestor,
        "2026-11-24",
        {"ano": (1000, None)},
        [(ANTIGA, 125.0), (NOVA, 100.0), (TERCEIRA, 10.0)],
        taxas={ANTIGA: 25.0},
        itens={ANTIGA: (12, 20.0), NOVA: (50, None), TERCEIRA: (11, 10.0)},
    )
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        kpis = cliente.get(f"{BASE}/comparativo").json()["kpis"]
        # TERCEIRA tem base de itens sem base de realizado; NOVA não tem base de itens
        assert kpis["itens_atual"] == 23
        assert kpis["itens_base"] == 20
        assert kpis["variacao_itens_pct"] == pytest.approx(15.0)


@pytest.mark.parametrize("com_novembro", [True, False])
def test_mes_so_pelo_mesmo_mes_do_ano_anterior(
    equipe: dict[str, Pessoa], app_engine: Engine, com_novembro: bool
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(
        app_engine, gestor, "2025-12-30", {"mes": (90, None)}, [(ANTIGA, 400)],
        mensais=((ANTIGA, 80),),
    )  # fmt: skip
    if com_novembro:
        snapshot_bi(app_engine, gestor, "2025-11-15", {"mes": (70, None)}, [(ANTIGA, 300)])
    snapshot_bi(
        app_engine, gestor, "2026-11-24", {"ano": (500, 25), "mes": (100, None)},
        [(ANTIGA, 500)], mensais=((ANTIGA, 100),),
    )  # fmt: skip
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        kpis = cliente.get(f"{BASE}/comparativo").json()["kpis"]
        if not com_novembro:
            # nunca dezembro escalado: sem snapshot de nov/2025, sem variação mensal
            assert kpis["variacao_mes_pct"] is None
            return
        base = (
            70
            * dias_uteis(date(2026, 11, 1), date(2026, 11, 24))
            / dias_uteis(date(2026, 11, 1), date(2026, 11, 30))
        )
        assert kpis["variacao_mes_pct"] == pytest.approx(100 * (100 - base) / base)
