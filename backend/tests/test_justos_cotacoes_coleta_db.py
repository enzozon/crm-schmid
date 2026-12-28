# ruff: noqa: F811, E402
"""Coleta diária de cotações da Justos (#564): portal falso, PostgreSQL com RLS."""

import os
import time
from collections import Counter
from contextlib import nullcontext
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import Engine

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.cadastros import leitura_portais as lt
from app.cadastros import listas
from app.cadastros.listas import FalhaLista
from app.justos import coleta, cotacoes, cotacoes_coleta
from app.justos.coletor import FUSO
from app.justos.cotacoes import Leitura
from tests.test_carteira_db import gerar_cnpj
from tests.test_justos_coleta_db import configurar, extratos, posicoes
from tests.test_justos_db import sql
from tests.test_metas_c1 import Time, time_a  # noqa: F401

A = gerar_cnpj("100000000001")
B = gerar_cnpj("200000000002")
JAN = date(2026, 1, 1)
FEV = date(2026, 2, 1)
MAR = date(2026, 3, 1)
HOJE = datetime(2026, 3, 10, 14, 0, tzinfo=UTC)  # 11:00 em São Paulo


def _fixar_agora(monkeypatch: pytest.MonkeyPatch, quando: datetime = HOJE) -> None:
    class Agora:
        @staticmethod
        def now(tz: Any = None) -> datetime:
            return quando if tz is None else quando.astimezone(tz)

    monkeypatch.setattr(cotacoes_coleta, "datetime", Agora)


def _sem_pausa(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cotacoes_coleta, "PAUSA_MS", 0)
    monkeypatch.setattr(cotacoes, "PAUSA_MS", 0)


class PaginaFalsa:
    def wait_for_timeout(self, _ms: float) -> None:
        pass


def test_falha_no_meio_da_descoberta_nao_grava(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    _fixar_agora(monkeypatch)
    _sem_pausa(monkeypatch)
    monkeypatch.setattr(listas, "_sessao", lambda _p: None)
    monkeypatch.setattr(listas, "ler_na_aba", lambda _s, leitor, **_: leitor(PaginaFalsa()))

    def descobrir_falho(
        _p: Any, inicio: date, _fim: date, **_k: Any
    ) -> list[tuple[str, str | None]]:
        if inicio == MAR:
            raise FalhaLista("paginacao_incompleta")
        return [("beta", B)]

    monkeypatch.setattr(cotacoes_coleta, "descobrir", descobrir_falho)
    monkeypatch.setattr(
        cotacoes_coleta,
        "ler_cotacoes",
        lambda _p, slugs, meses, *_: {m: [Leitura(s, 3, 2, 1) for s in slugs[m]] for m in meses},
    )
    monkeypatch.setattr(
        cotacoes_coleta, "consultar_total_mes", lambda _p, _m, _h: Leitura("", 3, 2, 1)
    )
    assert cotacoes_coleta.rodar(owner_engine, time_a.tenant, time.monotonic() + 60) is False
    assert "justos_cotacoes: paginacao_incompleta" in capsys.readouterr().out
    # Março (descoberta falhou) não foi gravado; fevereiro (descoberta ok) gravou.
    meses = sql(
        owner_engine,
        "SELECT competencia FROM justos_cotacoes_meses WHERE tenant_id=:t ORDER BY competencia",
        t=time_a.tenant,
    )
    assert [r.competencia for r in meses] == [FEV]


def test_mes_fechado_pronto_nao_e_relido_e_um_mes_passado_por_rodada(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fixar_agora(monkeypatch)
    _sem_pausa(monkeypatch)
    monkeypatch.setattr(listas, "_sessao", lambda _p: None)
    monkeypatch.setattr(listas, "ler_na_aba", lambda _s, leitor, **_: leitor(PaginaFalsa()))
    # Fevereiro já fechado e completo (lido depois do fim, sem falha). Janeiro e março pendentes.
    sql(
        owner_engine,
        "INSERT INTO justos_cotacoes_meses(tenant_id,competencia,lida_em,incompleto,"
        "tem_sem_ligacao) VALUES(:t,:m,:em,false,false)",
        t=time_a.tenant, m=FEV, em=datetime(2026, 3, 2, 12, 0, tzinfo=FUSO),
    )  # fmt: skip
    sql(
        owner_engine,
        "INSERT INTO justos_cotacoes(tenant_id,competencia,slug,documento,total,lida_em)"
        " VALUES(:t,:m,'fev-ok',:d,4,:em)",
        t=time_a.tenant, m=FEV, d=A, em=datetime(2026, 3, 2, 12, 0, tzinfo=FUSO),
    )  # fmt: skip
    # Março teve leitura anterior no dia 5 com slug 'mar-antigo'.
    sql(
        owner_engine,
        "INSERT INTO justos_cotacoes_meses(tenant_id,competencia,lida_em,incompleto,"
        "tem_sem_ligacao) VALUES(:t,:m,:em,true,false)",
        t=time_a.tenant, m=MAR, em=datetime(2026, 3, 5, 10, 0, tzinfo=FUSO),
    )  # fmt: skip
    sql(
        owner_engine,
        "INSERT INTO justos_cotacoes(tenant_id,competencia,slug,documento,total,lida_em)"
        " VALUES(:t,:m,'mar-antigo',:d,2,:em)",
        t=time_a.tenant, m=MAR, d=A, em=datetime(2026, 3, 5, 10, 0, tzinfo=FUSO),
    )  # fmt: skip

    descobertas_chamadas: list[tuple[date, date]] = []
    leituras_chamadas: dict[date, list[str]] = {}

    def fake_descobrir(_p: Any, inicio: date, fim: date, **_k: Any) -> list[tuple[str, str | None]]:
        descobertas_chamadas.append((inicio, fim))
        if inicio.month == 3:
            return [("mar-novo", B)]
        return [("jan-1", A)]

    def fake_ler(_p: Any, slugs: Any, meses: Any, *_args: Any) -> dict[date, list[Leitura]]:
        for m in meses:
            leituras_chamadas[m] = list(slugs[m])
        return {m: [Leitura(s, 5, 3, 2) for s in slugs[m]] for m in meses}

    monkeypatch.setattr(cotacoes_coleta, "descobrir", fake_descobrir)
    monkeypatch.setattr(cotacoes_coleta, "ler_cotacoes", fake_ler)
    monkeypatch.setattr(
        cotacoes_coleta, "consultar_total_mes", lambda _p, _m, _h: Leitura("", 5, 3, 2)
    )

    assert cotacoes_coleta.rodar(owner_engine, time_a.tenant, time.monotonic() + 60) is True
    # Fevereiro pronto nunca foi descoberto nem lido; março, do dia 5 até ontem; janeiro, inteiro.
    assert descobertas_chamadas == [
        (date(2026, 3, 5), date(2026, 3, 9)),
        (date(2026, 1, 1), date(2026, 1, 31)),
    ]
    assert leituras_chamadas == {MAR: ["mar-antigo", "mar-novo"], JAN: ["jan-1"]}


def test_maximo_um_mes_passado_por_rodada(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fixar_agora(monkeypatch)
    _sem_pausa(monkeypatch)
    monkeypatch.setattr(listas, "_sessao", lambda _p: None)
    monkeypatch.setattr(listas, "ler_na_aba", lambda _s, leitor, **_: leitor(PaginaFalsa()))
    chamados: list[date] = []

    def fake_descobrir(
        _p: Any, inicio: date, _fim: date, **_k: Any
    ) -> list[tuple[str, str | None]]:
        chamados.append(inicio)
        return [("alfa", A)]

    monkeypatch.setattr(cotacoes_coleta, "descobrir", fake_descobrir)
    monkeypatch.setattr(
        cotacoes_coleta,
        "ler_cotacoes",
        lambda _p, slugs, meses, *_: {m: [Leitura(s, 3, 2, 1) for s in slugs[m]] for m in meses},
    )
    monkeypatch.setattr(
        cotacoes_coleta, "consultar_total_mes", lambda _p, _m, _h: Leitura("", 3, 2, 1)
    )

    assert cotacoes_coleta.rodar(owner_engine, time_a.tenant, time.monotonic() + 60) is True
    assert chamados == [MAR, FEV]  # janeiro fica para a próxima rodada
    chamados.clear()
    assert cotacoes_coleta.rodar(owner_engine, time_a.tenant, time.monotonic() + 60) is True
    # Fevereiro completo foi pulado; março já foi descoberto até ontem; agora lê janeiro.
    assert chamados == [JAN]


def test_mes_que_sempre_falha_nao_segura_os_mais_antigos(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sem_pausa(monkeypatch)
    monkeypatch.setattr(listas, "_sessao", lambda _p: None)
    monkeypatch.setattr(listas, "ler_na_aba", lambda _s, leitor, **_: leitor(PaginaFalsa()))
    tentados: list[date] = []

    def fake_descobrir(
        _p: Any, inicio: date, _fim: date, **_k: Any
    ) -> list[tuple[str, str | None]]:
        if inicio.month == 3:
            return [("alfa", A)]
        tentados.append(inicio)
        raise FalhaLista("paginacao_incompleta")

    monkeypatch.setattr(cotacoes_coleta, "descobrir", fake_descobrir)
    monkeypatch.setattr(
        cotacoes_coleta,
        "ler_cotacoes",
        lambda _p, slugs, meses, *_: {m: [Leitura(s, 3, 2, 1) for s in slugs[m]] for m in meses},
    )
    for dia in (
        12,
        13,
        16,
        17,
    ):  # quinta, sexta, segunda e terça: o timer não roda no fim de semana
        _fixar_agora(monkeypatch, datetime(2026, 3, dia, 14, 0, tzinfo=UTC))
        assert cotacoes_coleta.rodar(owner_engine, time_a.tenant, time.monotonic() + 60) is False
    assert sorted(tentados) == [JAN, JAN, FEV, FEV]


def test_segunda_rodada_do_dia_rele_as_corretoras_sem_descobrir_de_novo(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fixar_agora(monkeypatch)
    _sem_pausa(monkeypatch)
    monkeypatch.setattr(listas, "_sessao", lambda _p: None)
    monkeypatch.setattr(listas, "ler_na_aba", lambda _s, leitor, **_: leitor(PaginaFalsa()))
    monkeypatch.setattr(cotacoes_coleta, "METAS_DESDE", MAR)
    descobertas: list[tuple[date, date]] = []
    lidos: list[list[str]] = []

    def fake_descobrir(_p: Any, inicio: date, fim: date, **_k: Any) -> list[tuple[str, str | None]]:
        descobertas.append((inicio, fim))
        return [("alfa", A)]

    def fake_ler(_p: Any, slugs: Any, meses: Any, *_args: Any) -> dict[date, list[Leitura]]:
        lidos.append(list(slugs[MAR]))
        return {m: [Leitura(s, 3, 2, 1) for s in slugs[m]] for m in meses}

    monkeypatch.setattr(cotacoes_coleta, "descobrir", fake_descobrir)
    monkeypatch.setattr(cotacoes_coleta, "ler_cotacoes", fake_ler)
    for _ in range(2):
        assert cotacoes_coleta.rodar(owner_engine, time_a.tenant, time.monotonic() + 60) is True
    assert descobertas == [(MAR, date(2026, 3, 9))]
    assert lidos == [["alfa"], ["alfa"]]


def test_soma_diferente_no_mes_fechado_deixa_incompleto_e_relido_na_proxima(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    _fixar_agora(monkeypatch)
    _sem_pausa(monkeypatch)
    monkeypatch.setattr(listas, "_sessao", lambda _p: None)
    monkeypatch.setattr(listas, "ler_na_aba", lambda _s, leitor, **_: leitor(PaginaFalsa()))
    monkeypatch.setattr(
        cotacoes_coleta,
        "descobrir",
        lambda _p, inicio, _fim, **_: (
            [("alfa", A)] if inicio == MAR else [("alfa", A), ("beta", B)]
        ),
    )
    monkeypatch.setattr(
        cotacoes_coleta,
        "ler_cotacoes",
        lambda _p, slugs, meses, *_: {
            m: [Leitura(s, 3 if s == "alfa" else 4) for s in slugs[m]] for m in meses
        },
    )
    totais = iter([10, 7])  # na 1a rodada diverge (7 != 10), na 2a bate (7 == 7)
    monkeypatch.setattr(
        cotacoes_coleta,
        "consultar_total_mes",
        lambda _p, _m, _h: Leitura("", next(totais)),
    )

    assert cotacoes_coleta.rodar(owner_engine, time_a.tenant, time.monotonic() + 60) is False
    assert "justos_cotacoes: soma_divergente" in capsys.readouterr().out
    [fev] = sql(
        owner_engine,
        "SELECT incompleto FROM justos_cotacoes_meses WHERE tenant_id=:t AND competencia=:m",
        t=time_a.tenant, m=FEV,
    )  # fmt: skip
    assert fev.incompleto is True

    # Na próxima rodada, fevereiro (incompleto=True) é relido e fecha quando a soma bate.
    assert cotacoes_coleta.rodar(owner_engine, time_a.tenant, time.monotonic() + 60) is True
    [fev] = sql(
        owner_engine,
        "SELECT incompleto FROM justos_cotacoes_meses WHERE tenant_id=:t AND competencia=:m",
        t=time_a.tenant, m=FEV,
    )  # fmt: skip
    assert fev.incompleto is False


def test_falha_das_cotacoes_nao_altera_a_renda_nem_as_listas(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    from app.justos import cotacoes_coleta as cc
    from app.robos import batimento

    configurar(time_a)
    monkeypatch.setenv(lt.CHAVE, "ezze")
    monkeypatch.setattr(listas, "trava_chrome", lambda _espera=600: nullcontext())
    monkeypatch.setattr(lt, "Consultas", lambda _http, **_: None)
    batidas: list[str] = []
    monkeypatch.setattr(batimento, "bater", lambda _e, _r, sit, _p: batidas.append(sit))

    def fake_ler_uma(
        engine: Engine, tenant: Any, seg: str, _c: Any, leitura: int | None, _p: float
    ) -> Any:
        res = ("concluida", None, 1, Counter[str]())
        if leitura is not None:
            lt._concluir(engine, tenant, leitura, *res)
        return res

    monkeypatch.setattr(lt, "ler_uma", fake_ler_uma)
    extratos_ok = extratos()
    monkeypatch.setattr(
        listas,
        "ler_na_aba",
        lambda _s, _l, **k: (
            extratos_ok,
            {li.apolice: "vigente" for e in extratos_ok for li in e.linhas},
            None,
        ),
    )
    monkeypatch.setattr(coleta, "avisar", lambda *_, **__: True)

    chamadas: list[float] = []

    def falha_cotacoes(_e: Engine, _t: Any, prazo: float) -> bool:
        chamadas.append(prazo)
        raise RuntimeError(f"Corretora Secreta {A}")

    monkeypatch.setattr(cc, "rodar", falha_cotacoes)

    codigo = lt.leitura_portais_cli(
        os.environ["MIGRATION_DATABASE_URL"], str(time_a.tenant), None, dry_run=False
    )
    saida = capsys.readouterr().out
    assert codigo == 0
    assert batidas == ["ok"]
    assert len(chamadas) == 1
    assert len(posicoes(owner_engine, time_a.tenant)) == 1
    [leitura] = sql(owner_engine, "SELECT seguradora,situacao FROM leituras_portal")
    assert tuple(leitura) == ("ezze", "concluida")
    assert "justos_cotacoes: erro_inesperado" in saida
    assert "Corretora Secreta" not in saida and A not in saida


def test_cotacoes_respeita_prazo_nao_faz_login_e_so_roda_se_renda_terminar_bem(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    from app.justos import cotacoes_coleta as cc
    from app.robos import batimento

    configurar(time_a)
    monkeypatch.delenv(lt.CHAVE, raising=False)
    monkeypatch.setattr(listas, "trava_chrome", lambda _espera=600: nullcontext())
    monkeypatch.setattr(lt, "Consultas", lambda _http, **_: None)
    monkeypatch.setattr(batimento, "bater", lambda *_: None)
    monkeypatch.setattr(coleta, "avisar", lambda *_, **__: True)

    chamadas: list[str] = []

    def fake_rodar(*_: Any) -> bool:
        chamadas.append("rodar")
        return True

    monkeypatch.setattr(cc, "rodar", fake_rodar)

    # 1) Renda falhou -> não chama cotações
    monkeypatch.setattr(lt, "_renda_justos", lambda *_: False)
    assert (
        lt.leitura_portais_cli(
            os.environ["MIGRATION_DATABASE_URL"], str(time_a.tenant), None, dry_run=False
        )
        == 1
    )
    assert chamadas == []

    # 2) Renda ok, mas sem tempo (_cabe False) -> pula cotações sem mudar resultado
    monkeypatch.setattr(lt, "_renda_justos", lambda *_: True)
    monkeypatch.setattr(lt, "_cabe", lambda _p: False)
    assert (
        lt.leitura_portais_cli(
            os.environ["MIGRATION_DATABASE_URL"], str(time_a.tenant), None, dry_run=False
        )
        == 0
    )
    assert chamadas == []
    assert "justos_cotacoes: pulada sem_tempo" in capsys.readouterr().out


def test_cotacoes_usa_aba_ja_logada_sem_login(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fixar_agora(monkeypatch)
    _sem_pausa(monkeypatch)
    reservas: list[Any] = []

    def fake_ler_na_aba(seg: str, _leitor: Any, *, reservar_login: Any = None) -> Any:
        assert seg == "justos"
        reservas.append(reservar_login)
        return {}, {}, {}, []

    monkeypatch.setattr(listas, "ler_na_aba", fake_ler_na_aba)
    assert cotacoes_coleta.rodar(owner_engine, time_a.tenant, time.monotonic() + 60) is True
    assert reservas == [None]
