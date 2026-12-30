"""Gravador da Consulta Expressa do Bradesco (spec 067, parte 2). Só dado fictício."""

import json
import os
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app import cli
from app.producao import bradesco_consulta as gravador
from tests.conftest import criar_inquilino
from tests.producao.test_consulta_expressa_html import SEGURADO, bloco, linha, pagina
from tests.test_suhai_producao_rls import linhas

NOV = ("2026-11-01", "2026-11-30")
Saida = tuple[int, dict[str, Any]]


@pytest.fixture(autouse=True)
def relogio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gravador, "_agora", lambda: datetime(2026, 12, 29, 12, tzinfo=UTC))


def nov(apolice: str = "100", liquido: str = "R$ 1.000,00", **mudar: str) -> list[str]:
    return linha(apolice, liquido=liquido, **({"Data de Emissão": "15/11/2026"} | mudar))


def html(*itens: list[str], codigo: str = "111") -> str:
    return pagina(bloco(*(itens or (nov(),)), codigo=codigo))


@pytest.fixture
def gravar(
    tenant: uuid.UUID, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> Callable[..., Saida]:
    def gravar(
        conteudo: str, *opcoes: str, periodo: tuple[str, str] = NOV, de_quem: Any = None
    ) -> Saida:
        arquivo = tmp_path / "pagina-reservada.html"
        arquivo.write_text(conteudo, encoding="utf-8")
        capsys.readouterr()
        codigo = cli.main(
            ["bradesco-consulta-gravar", str(arquivo), "--tenant", str(de_quem or tenant)]
            + ["--de", periodo[0], "--ate", periodo[1], *opcoes]
        )
        saida = capsys.readouterr()
        for reservado in (SEGURADO, "Corretora Teste", "7654321", "pagina-reservada"):
            assert reservado not in saida.out + saida.err
        return codigo, json.loads(saida.out)

    return gravar


def leituras(engine: Engine) -> list[tuple[Any, ...]]:
    """Vigente por último: (mês, parcial, substituída, produção)."""
    achadas = linhas(
        engine,
        "SELECT to_char(mes, 'YYYY-MM'), parcial, substituida_em IS NOT NULL, resumo->>'producao'"
        " FROM bradesco_consulta_leituras ORDER BY mes, substituida_em NULLS LAST",
    )
    return [tuple(x) for x in achadas]


def total_linhas(engine: Engine) -> int:
    n: int = linhas(engine, "SELECT count(*) FROM bradesco_consulta_linhas")[0][0]
    return n


def recusada(saida: Saida, motivo: str) -> None:
    assert (saida[0], saida[1]["motivo"]) == (1, motivo)


def test_grava_e_substitui_mantendo_o_historico(gravar: Any, owner_engine: Engine) -> None:
    primeira = html(nov("7654321"), nov("2", "R$ 5,00", Endosso="1"), codigo="0111")
    codigo, saida = gravar(primeira)
    assert (codigo, saida["resultado"], saida["linhas"]) == (0, "gravada", 2)
    assert (saida["producao"], saida["endosso"], saida["substitui"]) == ("1000.00", "5.00", False)
    assert gravar(html(nov("7654321", "R$ 800,00")))[1]["substitui"] is True
    assert leituras(owner_engine) == [
        ("2026-11", False, True, "1000.00"),
        ("2026-11", False, False, "800.00"),
    ]
    guardadas = linhas(
        owner_engine,
        "SELECT corretor_codigo, liquido::text, fora FROM bradesco_consulta_linhas ORDER BY 2",
    )
    assert [tuple(x) for x in guardadas] == [
        ("111", "1000.00", None),
        ("111", "5.00", "endosso"),
        ("111", "800.00", None),
    ]


def test_codigo_fora_e_mes_sem_emissao(gravar: Any, owner_engine: Engine) -> None:
    saida = gravar(html(codigo="0333"), "--fora", "333")[1]
    assert (saida["producao"], saida["corretoras"]) == ("0.00", "1000.00")
    vazia = pagina(bloco(["Não existem registros"] + [""] * 12))
    assert gravar(vazia, periodo=("2026-10-01", "2026-10-31"))[1]["linhas"] == 0
    assert [x[0] for x in leituras(owner_engine)] == ["2026-10", "2026-11"]


def test_releitura_vazia_nao_apaga_producao(gravar: Any, owner_engine: Engine) -> None:
    vazia = pagina(bloco(["Não existem registros"] + [""] * 12))
    assert gravar(vazia)[0] == 0
    assert gravar(vazia)[1]["substitui"] is True  # vazia sobre vazia continua valendo
    assert gravar(html())[0] == 0
    antes = leituras(owner_engine)
    recusada(gravar(vazia, "--dry-run"), "vazia_nao_substitui")
    recusada(gravar(vazia), "vazia_nao_substitui")
    assert leituras(owner_engine) == antes
    assert total_linhas(owner_engine) == 1


def test_parcial_so_entra_em_mes_vazio(gravar: Any, owner_engine: Engine) -> None:
    meio = ("2026-11-10", "2026-11-30")
    assert gravar(html(), periodo=meio)[1]["parcial"] is True
    recusada(gravar(html(), periodo=meio), "parcial_nao_substitui")
    assert gravar(html(), periodo=NOV)[1]["substitui"] is True  # a inteira substitui a parcial
    recusada(gravar(html(), periodo=meio), "parcial_nao_substitui")
    assert [x[1:3] for x in leituras(owner_engine)] == [(True, True), (False, False)]


def test_janela_de_180_dias(gravar: Any, owner_engine: Engine) -> None:
    # hoje é 29/12/2026: o limite é 02/07; agosto cabe, junho não
    for mes, fim, dia, cabe in (
        ("08", "31", "15/08/2026", True),
        ("06", "30", "15/06/2026", False),
    ):
        periodo = (f"2026-{mes}-01", f"2026-{mes}-{fim}")
        conteudo = html(nov(**{"Data de Emissão": dia}))
        assert gravar(conteudo, periodo=periodo)[0] == 0  # mês vazio aceita
        saida = gravar(conteudo, periodo=periodo)
        if cabe:
            assert saida[0] == 0
        else:
            recusada(saida, "fora_da_janela")


def test_leitura_mais_curta_nao_substitui(gravar: Any, owner_engine: Engine) -> None:
    assert gravar(html())[0] == 0
    recusada(gravar(html(), periodo=("2026-11-01", "2026-11-20")), "leitura_antiga")
    assert len(leituras(owner_engine)) == 1


@pytest.mark.parametrize(
    ("conteudo", "periodo", "motivo"),
    [
        (html(), ("2026-11-16", "2026-11-30"), "emissao_fora_do_periodo"),
        (html(), ("2026-11-01", "2026-11-14"), "emissao_fora_do_periodo"),
        # linha que não conta na produção também é conferida
        (
            html(nov("2", Endosso="1", **{"Data de Emissão": "01/12/2026"})),
            NOV,
            "emissao_fora_do_periodo",
        ),
        (html(), ("2026-10-01", "2026-11-30"), "periodo_invalido"),
        (html(), ("2026-11-30", "2026-11-01"), "periodo_invalido"),
        (html(), ("2026-12-01", "2026-12-31"), "periodo_invalido"),  # fim no futuro
        ("<html>7654321</html>", NOV, "pagina_recusada"),
    ],
)
def test_recusas_nao_gravam(
    gravar: Any, owner_engine: Engine, conteudo: str, periodo: tuple[str, str], motivo: str
) -> None:
    recusada(gravar(conteudo, periodo=periodo), motivo)
    assert leituras(owner_engine) == []


def test_erro_no_meio_desfaz_tudo(gravar: Any, owner_engine: Engine) -> None:
    assert gravar(html())[0] == 0
    # o item não cabe em integer: falha no INSERT das linhas, com a vigente já marcada
    recusada(gravar(html(nov(), nov("7654321", Item="9999999999"))), "falha_banco")
    assert leituras(owner_engine) == [("2026-11", False, False, "1000.00")]
    assert total_linhas(owner_engine) == 1


def test_ensaio_confere_e_nao_grava(gravar: Any, owner_engine: Engine) -> None:
    codigo, saida = gravar(html(), "--dry-run")
    assert (codigo, saida["resultado"], saida["producao"]) == (0, "ensaio", "1000.00")
    assert leituras(owner_engine) == []
    assert gravar(html())[0] == 0
    antes = leituras(owner_engine)
    assert gravar(html(), "--dry-run")[1]["substitui"] is True
    assert leituras(owner_engine) == antes


def test_dois_tenants_nao_se_misturam(gravar: Any, owner_engine: Engine) -> None:
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    assert gravar(html(), de_quem=outro)[0] == 0
    assert gravar(html(), periodo=("2026-11-10", "2026-11-30"))[0] == 0  # mês vazio para este
    assert [x[2] for x in leituras(owner_engine)] == [False, False]


def test_duas_gravacoes_ao_mesmo_tempo(owner_engine: Engine, tenant: uuid.UUID) -> None:
    """A segunda espera a trava e enxerga a primeira como vigente."""
    saidas: list[dict[str, Any]] = []

    def gravar_uma() -> None:
        with owner_engine.begin() as conn:
            saidas.append(
                gravador.gravar(conn, tenant, html(), date(2026, 11, 1), date(2026, 11, 30))
            )

    outra = threading.Thread(target=gravar_uma)
    with owner_engine.begin() as conn:
        gravador.gravar(conn, tenant, html(), date(2026, 11, 1), date(2026, 11, 30))
        outra.start()
        outra.join(0.5)
        assert outra.is_alive()  # parada na trava
    outra.join(10)
    assert [x["substitui"] for x in saidas] == [True]
    assert [x[2] for x in leituras(owner_engine)] == [True, False]


Q1 = ("2026-11-01", "2026-11-15")
Q2 = ("2026-11-16", "2026-11-30")


def outra(tmp_path: Path, conteudo: str, periodo: tuple[str, str], nome: str = "2") -> list[str]:
    arquivo = tmp_path / f"pagina-reservada-{nome}.html"
    arquivo.write_text(conteudo, encoding="utf-8")
    return ["--mais", str(arquivo), *periodo]


def dia(numero: int, apolice: str, **mudar: str) -> list[str]:
    return nov(apolice, **({"Data de Emissão": f"{numero:02d}/11/2026"} | mudar))


def test_duas_metades_viram_um_mes(gravar: Any, tmp_path: Path, owner_engine: Engine) -> None:
    segunda = outra(tmp_path, html(dia(16, "2")), Q2)
    for _ in range(2):  # a releitura em metades substitui o mês inteiro
        saida = gravar(html(dia(15, "1")), *segunda, periodo=Q1)[1]
        assert (saida["producao"], saida["linhas"], saida["parcial"]) == ("2000.00", 2, False)
    assert leituras(owner_engine)[-1] == ("2026-11", False, False, "2000.00")
    periodos = linhas(owner_engine, "SELECT lida_de, lida_ate FROM bradesco_consulta_leituras")
    assert {tuple(x) for x in periodos} == {(date(2026, 11, 1), date(2026, 11, 30))}


def test_metade_vazia_nao_apaga_a_metade_com_producao(
    gravar: Any, tmp_path: Path, owner_engine: Engine
) -> None:
    vazia = pagina(bloco(["Não existem registros"] + [""] * 12))
    cheia = html(dia(15, "1"))
    assert gravar(cheia, *outra(tmp_path, vazia, Q2), periodo=Q1)[0] == 0
    segunda = outra(tmp_path, html(dia(16, "2")), Q2)
    assert gravar(cheia, *segunda, periodo=Q1)[1]["linhas"] == 2  # vazia que encheu entra
    recusada(gravar(vazia, *segunda, periodo=Q1), "vazia_nao_substitui")
    recusada(gravar(cheia, *outra(tmp_path, vazia, Q2), periodo=Q1), "vazia_nao_substitui")
    assert leituras(owner_engine)[-1] == ("2026-11", False, False, "2000.00")


def test_frota_dividida_entre_metades_conta_uma_vez(gravar: Any, tmp_path: Path) -> None:
    itens = html(dia(16, "7", Item="1"), dia(16, "7", Item="2"))
    total = html(dia(2, "7", liquido="R$ 2.000,00"))
    saida = gravar(total, *outra(tmp_path, itens, Q2), periodo=Q1)[1]
    assert (saida["producao"], saida["frota"]) == ("2000.00", "2000.00")


@pytest.mark.parametrize(
    ("segunda", "periodo", "motivo"),
    [
        (html(dia(20, "2")), ("2026-11-17", "2026-11-30"), "periodo_invalido"),  # buraco
        (html(dia(20, "2")), ("2026-11-15", "2026-11-30"), "periodo_invalido"),  # sobreposição
        (html(dia(20, "2")), ("2026-12-01", "2026-12-15"), "periodo_invalido"),  # outro mês
        (html(dia(20, "2")), ("2026-11-16", "x"), "periodo_invalido"),
        (html(dia(10, "2")), Q2, "emissao_fora_do_periodo"),  # dia é da outra página
        (html(dia(20, "1")), Q2, "pagina_recusada"),  # linha repetida entre páginas
        ("<html>", Q2, "pagina_recusada"),
    ],
)
def test_paginas_recusadas_nao_gravam(
    gravar: Any,
    tmp_path: Path,
    owner_engine: Engine,
    segunda: str,
    periodo: tuple[str, str],
    motivo: str,
) -> None:
    recusada(gravar(html(dia(2, "1")), *outra(tmp_path, segunda, periodo), periodo=Q1), motivo)
    assert leituras(owner_engine) == []


def test_comando_sem_banco_tenant_ou_arquivo(
    tenant: uuid.UUID, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    falta = tmp_path / "nao-existe.html"
    opcoes = ["--de", NOV[0], "--ate", NOV[1]]
    assert cli.main(["bradesco-consulta-gravar", str(falta), "--tenant", "Nada", *opcoes]) == 2
    assert "tenant_inexistente" in capsys.readouterr().err
    comando = ["bradesco-consulta-gravar", str(falta), "--tenant", str(tenant), *opcoes]
    assert cli.main(comando) == 1
    assert json.loads(capsys.readouterr().out)["motivo"] == "pagina_ilegivel"
    fora: list[str] = []
    assert (
        gravador.bradesco_consulta_gravar_cli(
            None, falta, str(tenant), date(2026, 11, 1), date(2026, 11, 30), fora, False
        )
        == 2
    )
