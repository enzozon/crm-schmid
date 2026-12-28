"""Leitor da Ezze no Chrome com portal falso (spec 060, parte 3)."""

import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import date
from pathlib import Path
from typing import Any, cast

import pytest
from playwright.sync_api import Browser, BrowserContext, CDPSession, Page, Route, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from app.cadastros import listas
from app.cadastros.listas import FalhaLista
from app.ezze import leitura
from app.ezze.coletor import Falha
from tests.ezze_ficticio import (
    API,
    BASE,
    CNPJ,
    CPF,
    CPF_SEGURADO,
    SEGURADO,
    Portal,
    numero,
    rede_falsa,
)

HOJE = date(2026, 12, 26)
LISTA = "obter-apolices-por-corretor-ramo"
DETALHE = "obter-detalhe-apolice"
ENDOSSOS = "listar-endossos"
PARCELAS = "listar-todas-parcelas-endossos"
_GRAVAR = f"fetch('{API}Apolice/gravar', {{method: 'POST', body: '{{}}'}}).catch(() => 0)"
# a tela em que a aba estava faz uma chamada quando volta, e depois dela outra coisa
_NA_VOLTA = (
    "() => addEventListener('hashchange', () => {{ if (location.hash === '#/recibos')"
    " api('Conta/obter-aviso', {{}}).then(() => {}) }})"
)


@pytest.fixture(scope="module")
def rede() -> Iterator[tuple[str, list[str]]]:
    with rede_falsa() as rede:
        yield rede


@pytest.fixture
def escapou(rede: tuple[str, list[str]]) -> list[str]:
    rede[1].clear()
    return rede[1]


@pytest.fixture(scope="module")
def navegador(rede: tuple[str, list[str]]) -> Iterator[Browser]:
    with sync_playwright() as pw:
        try:
            # tudo vai ao proxy que recusa: o que escapar do portal falso não chega à rede
            nav = pw.chromium.launch(proxy={"server": rede[0]})
        except Exception:
            pytest.skip("chromium indisponível")
        yield nav
        nav.close()


@pytest.fixture
def portal() -> Portal:
    return Portal()


@pytest.fixture
def pagina(navegador: Browser, portal: Portal) -> Iterator[Page]:
    contexto = navegador.new_context()
    contexto.route("**/*", portal.responder)
    pg = contexto.new_page()
    pg.set_default_timeout(5000)
    pg.goto(f"{BASE}#/recibos")
    yield pg
    contexto.close()


class Travas:
    """Trava falsa: conta os blocos e roda `entre` quando ela é solta."""

    def __init__(self) -> None:
        self.presa = False
        self.blocos = 0
        self.entre: Callable[[], None] = lambda: None

    @contextmanager
    def __call__(self) -> Iterator[None]:
        self.presa = True
        self.blocos += 1
        try:
            yield
        finally:
            self.presa = False
            self.entre()


@pytest.fixture
def travas(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, request: pytest.FixtureRequest
) -> Travas:
    travas = Travas()

    def na_aba(seguradora: str, leitor: Callable[[Page], Any]) -> Any:
        assert seguradora == "ezze" and travas.presa
        pagina = request.getfixturevalue("pagina")
        try:
            return leitor(pagina)
        except PlaywrightError:  # como o `ler_na_aba` de verdade
            listas._sessao(pagina)
            raise FalhaLista("tela_inesperada_ou_incompleta") from None

    monkeypatch.setattr(listas, "trava_chrome", travas)
    monkeypatch.setattr(listas, "ler_na_aba", na_aba)
    monkeypatch.setattr(leitura, "PASTA", tmp_path / "ezze-coleta")
    monkeypatch.setattr(leitura, "PAUSA_S", 0)
    monkeypatch.setattr(leitura, "ENTRE_BLOCOS_S", 0)
    monkeypatch.setattr(leitura, "CORTE_S", 0.3)
    monkeypatch.setattr(leitura, "ASSENTAR_S", 1)
    monkeypatch.setattr(leitura, "_hoje", lambda: HOJE)
    return travas


@pytest.fixture
def rodar(
    travas: Travas, capsys: pytest.CaptureFixture[str]
) -> Callable[..., tuple[dict[str, Any], dict[str, Any]]]:
    def _rodar(*args: str) -> tuple[dict[str, Any], dict[str, Any]]:
        codigo = leitura.main(list(args))
        saida = capsys.readouterr()
        assert saida.err == ""
        [linha] = saida.out.splitlines()
        resumo = json.loads(linha)
        assert codigo == (0 if resumo["codigo"] in ("ok", "incompleta") else 1)
        [arquivo] = leitura.PASTA.glob("*.json")
        texto = arquivo.read_text(encoding="utf-8")
        for proibido in (SEGURADO, "Corretora", "Fulano", CNPJ, CPF, CPF_SEGURADO):
            assert proibido not in texto + linha
        assert not re.search(r"\d{9}|100\.5", linha)  # nem número de apólice, nem valor
        return resumo, json.loads(texto)

    return _rodar


Rodar = Callable[..., tuple[dict[str, Any], dict[str, Any]]]


def conhecidas(
    tmp_path: Path, apolices: dict[str, str], refazer: list[str], listada_em: str = "9001"
) -> str:
    arquivo = tmp_path / "conhecidas.json"
    feitas = {n: {"emissao": dia, "listada_em": listada_em} for n, dia in apolices.items()}
    arquivo.write_text(json.dumps({"apolices": feitas, "refazer": refazer}))
    arquivo.chmod(0o600)
    return str(arquivo)


# 1. pela tela, com todas as páginas


@pytest.mark.navegador
def test_le_corretoras_paginas_apolices_e_endossos(
    rodar: Rodar, portal: Portal, pagina: Page
) -> None:
    resumo, pacote = rodar()
    assert resumo["codigo"] == "ok"
    assert (resumo["corretoras"], resumo["listadas"], resumo["apolices"]) == (3, 4, 4)
    assert resumo["endossos"] == 8
    assert resumo["chamadas"] == len(portal.pedidos)
    assert (pacote["periodo_ini"], pacote["periodo_fim"]) == ("2026-11-01", "2026-12-26")
    assert pacote["falha"] is None and pacote["coletada_em"]
    assert set(pacote["apolices"]) == {numero(n) for n in (1, 2, 3, 4)}
    assert pacote["listadas"][numero(4)]["listada_em"] == ["9003"]
    assert pacote["apolices"][numero(1)]["corretor_codigo"] == "9001"
    assert pacote["apolices"][numero(1)]["valor_endossos"] == "201.0"
    assert sorted(portal.abertas()) == [numero(n) for n in (1, 2, 3, 4)]
    assert pagina.url == f"{BASE}#/recibos"


@pytest.mark.navegador
def test_le_todas_as_paginas_e_abre_a_que_esta_em_cada_uma(
    rodar: Rodar, portal: Portal, pagina: Page, tmp_path: Path
) -> None:
    """Cada clique só vira chamada depois de um tempo: a página anterior não vale pela seguinte."""
    portal.apolices = {9001: [(numero(n), "2026-12-01") for n in range(1, 32)]}
    pagina.evaluate(
        """() => { const original = window.fetch; window.fetch = async (url, o) => {
            if (url.endsWith('corretor-ramo')) await new Promise(ok => setTimeout(ok, 300));
            return original(url, o); } }"""
    )
    abrir = (1, 16, 31)  # uma em cada página
    feitas = {numero(n): "2026-12-01" for n in range(1, 32) if n not in abrir}
    resumo, pacote = rodar("--conhecidas", conhecidas(tmp_path, feitas, []))
    assert (resumo["codigo"], resumo["listadas"]) == ("ok", 31)
    assert sorted(pacote["apolices"]) == [numero(n) for n in abrir]
    corpos = [c for r, c in portal.pedidos if r == LISTA]
    assert all(c["NumeroLinhas"] == 15 for c in corpos)
    assert corpos[0]["DataInicio"] == "2026-11-01T03:00:00.000Z"


@pytest.mark.navegador
def test_paginas_vazias_no_fim_nao_perdem_nem_travam(
    rodar: Rodar, portal: Portal, tmp_path: Path
) -> None:
    portal.vazias = 2
    portal.apolices = {9001: [(numero(1), "2026-12-01"), (numero(5), "2026-03-10")]}
    arquivo = conhecidas(tmp_path, {numero(5): "2026-03-10"}, [numero(5)])
    resumo, pacote = rodar("--conhecidas", arquivo)
    assert (resumo["codigo"], resumo["nao_encontradas"]) == ("ok", 0)
    assert sorted(pacote["apolices"]) == [numero(1), numero(5)]
    paginas = {c.get("NumeroPagina", 1) for r, c in portal.pedidos if r == LISTA}
    assert paginas == {1, 2, 3}  # todas pedidas, inclusive as vazias


@pytest.mark.navegador
@pytest.mark.parametrize("rota", [LISTA, DETALHE, PARCELAS])
def test_sem_resposta_e_tempo_esgotado(
    rodar: Rodar, portal: Portal, monkeypatch: pytest.MonkeyPatch, rota: str
) -> None:
    monkeypatch.setattr(leitura, "PRAZO_S", 0.8)
    portal.ganchos[rota] = lambda corpo: "sem_resposta"
    resumo, pacote = rodar()
    assert resumo["codigo"] == pacote["falha"] == "tempo_esgotado"
    por_tentativa = 2 if rota == PARCELAS else 1  # a tela pede as dos dois endossos juntas
    assert (resumo["repetidas"], portal.contar()[rota]) == (2, 3 * por_tentativa)


def sem_resposta(
    quando: Callable[[dict[str, Any]], bool] = lambda corpo: True, vezes: int = 1
) -> Callable[[dict[str, Any]], str | None]:
    """Gancho: as primeiras `vezes` chamadas que `quando` aceita ficam sem resposta."""
    feitas: list[int] = []

    def gancho(corpo: dict[str, Any]) -> str | None:
        if len(feitas) < vezes and quando(corpo):
            feitas.append(1)
            return "sem_resposta"
        return None

    return gancho


def de_novo(rodar: Rodar, *args: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Outra rodada no mesmo teste; o pacote sai sem a hora, para comparar."""
    for arquivo in leitura.PASTA.glob("*.json"):
        arquivo.unlink()
    resumo, pacote = rodar(*args)
    del pacote["coletada_em"]
    return resumo, pacote


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("rota", "quando", "cortada"),
    [
        (LISTA, lambda c: True, False),
        (LISTA, lambda c: c.get("NumeroPagina") == 2, False),
        (LISTA, lambda c: c["DataInicio"][:10] > "2026-11-01", True),  # metade da divisão
        (DETALHE, lambda c: c["NumeroApolice"] == numero(2), False),
        (ENDOSSOS, lambda c: c["NumeroApolice"] == numero(2), False),
        (PARCELAS, lambda c: c["IdEndosso"] == 21, False),  # o segundo endosso da apólice
    ],
    ids=["lista", "pagina_seguinte", "divisao", "apolice", "endossos", "parcelas"],
)
def test_sem_resposta_uma_vez_repete_o_passo_e_o_pacote_e_o_mesmo(
    rodar: Rodar,
    portal: Portal,
    pagina: Page,
    monkeypatch: pytest.MonkeyPatch,
    rota: str,
    quando: Callable[[dict[str, Any]], bool],
    cortada: bool,
) -> None:
    monkeypatch.setattr(leitura, "PRAZO_S", 1.5)
    portal.por_pagina = 2
    if cortada:
        pagina.evaluate("() => { visiveis = 1 }")
    _, inteiro = de_novo(rodar)
    if cortada:  # a volta à tela não recarrega a página: o corte continua
        portal.pedidos.clear()
    portal.ganchos[rota] = sem_resposta(quando)
    resumo, pacote = de_novo(rodar)
    assert (resumo["codigo"], resumo["repetidas"]) == ("ok", 1)
    assert len(portal.presas) == 1
    assert pacote == inteiro


@pytest.mark.navegador
def test_repeticao_remonta_a_tela(
    rodar: Rodar, portal: Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tela da tentativa perdida não é reaproveitada: a lista de corretoras é pedida de novo."""
    monkeypatch.setattr(leitura, "PRAZO_S", 1.5)
    de_novo(rodar)
    sem_falha = portal.contar()["obter-corretores-assessoria"]
    portal.pedidos.clear()
    portal.ganchos[LISTA] = sem_resposta()
    resumo, _ = de_novo(rodar)
    assert (resumo["codigo"], resumo["repetidas"]) == ("ok", 1)
    assert portal.contar()["obter-corretores-assessoria"] == sem_falha + 1


@pytest.mark.navegador
def test_tela_que_nao_aparece_uma_vez_tambem_repete(
    rodar: Rodar, portal: Portal, pagina: Page
) -> None:
    pagina.set_default_timeout(1000)
    vezes: list[int] = []

    def sem_aba(corpo: dict[str, Any]) -> None:
        if not vezes:
            pagina.evaluate("() => document.querySelector('#aba').remove()")
        vezes.append(1)

    portal.ganchos[DETALHE] = sem_aba
    resumo, _ = rodar()
    assert (resumo["codigo"], resumo["apolices"], resumo["repetidas"]) == ("ok", 4, 1)


@pytest.mark.navegador
def test_limite_de_repeticoes_na_rodada(
    rodar: Rodar, portal: Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Onze apólices, cada uma respondendo só na terceira vez: a 21ª repetição não sai."""
    monkeypatch.setattr(leitura, "PRAZO_S", 0.8)
    portal.apolices = {9001: [(numero(n), "2026-12-01") for n in range(1, 12)]}
    vezes: Counter[str] = Counter()

    def na_terceira(corpo: dict[str, Any]) -> str | None:
        vezes[corpo["NumeroApolice"]] += 1
        return "sem_resposta" if vezes[corpo["NumeroApolice"]] < 3 else None

    portal.ganchos[DETALHE] = na_terceira
    resumo, pacote = rodar()
    assert resumo["codigo"] == pacote["falha"] == "tempo_esgotado"
    assert resumo["repetidas"] == 20
    assert sum(vezes.values()) == 10 * 3 + 1


@pytest.mark.navegador
def test_consulta_perdida_conta_no_teto(
    rodar: Rodar, portal: Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "PRAZO_S", 0.8)
    portal.ganchos[DETALHE] = sem_resposta()
    resumo, _ = rodar("--teto", "7")
    assert (resumo["codigo"], resumo["apolices"]) == ("incompleta", 0)
    assert portal.contar()[DETALHE] == 1


@pytest.mark.navegador
def test_tentativas_do_mesmo_passo_contam_entre_blocos(
    rodar: Rodar, portal: Portal, travas: Travas, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "PRAZO_S", 2)
    monkeypatch.setattr(leitura, "ULTIMO_PASSO_S", 0)  # um passo por bloco
    monkeypatch.setattr(leitura, "FIM_DO_BLOCO_S", 3)  # a repetição não cabe no mesmo bloco
    portal.apolices = {9001: [(numero(1), "2026-12-01")]}
    portal.ganchos[DETALHE] = lambda corpo: "sem_resposta"
    resumo, _ = rodar()
    assert (resumo["codigo"], resumo["repetidas"]) == ("tempo_esgotado", 2)
    assert travas.blocos == 3 + 3  # as três listas e um bloco por tentativa


@pytest.mark.navegador
@pytest.mark.parametrize("quando_chega", ["na_repeticao", "em_outra_apolice"])
@pytest.mark.parametrize("rota", [LISTA, DETALHE])
def test_resposta_atrasada_nao_entra(
    rodar: Rodar,
    portal: Portal,
    monkeypatch: pytest.MonkeyPatch,
    rota: str,
    quando_chega: str,
) -> None:
    """A resposta da tentativa perdida chega, com outro conteúdo, antes da que vale."""
    monkeypatch.setattr(leitura, "PRAZO_S", 1.5)
    _, inteiro = de_novo(rodar)
    portal.pedidos.clear()
    errada = {"NumeroApolice": numero(99), "NomeProduto": "Outro", "NomeRamo": "Outro"}
    errada |= {"DataEmissao": "2026-12-25", "NomeSegurado": SEGURADO}
    objeto = {"Apolices": [errada], "Paginacao": [{"NumeroTotalPaginas": 1}]}
    objeto |= {"DetalheApolice": [errada]}
    chegou: list[int] = []

    def chegar() -> None:
        if not chegou:
            chegou.append(1)
            portal.presas[0].fulfill(
                headers={"access-control-allow-origin": "*"},
                content_type="application/json",
                body=json.dumps({"codigoHttp": 200, "objetoRetorno": objeto}),
            )

    def perder_e_entregar(corpo: dict[str, Any]) -> str | None:
        if not portal.presas:
            return "sem_resposta"
        if quando_chega == "na_repeticao":
            chegar()
        return None

    def em_outra(corpo: dict[str, Any]) -> str | None:
        # a apólice seguinte à primeira pedida; a lista perdida chega já com as apólices abertas
        if portal.presas and corpo["NumeroApolice"] != portal.abertas()[0]:
            chegar()
        return None

    portal.ganchos[rota] = perder_e_entregar
    if quando_chega == "em_outra_apolice":
        portal.ganchos[DETALHE] = em_outra
        if rota == DETALHE:
            portal.ganchos[DETALHE] = lambda c: perder_e_entregar(c) or em_outra(c)
    resumo, pacote = de_novo(rodar)
    assert chegou and (resumo["codigo"], resumo["repetidas"]) == ("ok", 1)
    assert pacote == inteiro


def test_prazo_da_resposta_e_30_segundos() -> None:
    assert (leitura.PRAZO_S, leitura.PAUSA_S, leitura.TETO) == (30, 2, 1500)


# 1b. a tela mostra menos páginas do que a resposta anuncia


def cortar(portal: Portal, pagina: Page, dias: dict[int, str], visiveis: int = 1) -> None:
    """Duas apólices por página; o paginador para em `visiveis`."""
    portal.por_pagina = 2
    portal.apolices = {9001: [(numero(n), dia) for n, dia in dias.items()]}
    pagina.evaluate(f"() => {{ visiveis = {visiveis} }}")


def periodos(portal: Portal, pessoa: int = 9001) -> list[tuple[str, str]]:
    """Os consultados na corretora, sem repetir, na ordem."""
    return list(
        dict.fromkeys(
            (c["DataInicio"][:10], c["DataFim"][:10])
            for r, c in portal.pedidos
            if r == LISTA and c["CodigoPessoaCorretor"] == pessoa
        )
    )


@pytest.mark.navegador
def test_corte_com_pagina_cheia_le_a_escondida(rodar: Rodar, portal: Portal, pagina: Page) -> None:
    """Três páginas anunciadas, duas na tela: a quinta apólice só aparece dividindo."""
    dias = {1: "2026-11-03", 2: "2026-11-05", 3: "2026-12-01", 4: "2026-12-02", 5: "2026-12-26"}
    cortar(portal, pagina, dias, visiveis=2)
    resumo, pacote = rodar()
    assert (resumo["codigo"], resumo["listadas"]) == ("ok", 5)
    assert set(pacote["apolices"]) == {numero(n) for n in dias}
    assert pacote["listas_cortadas"] is False
    assert periodos(portal) == [
        ("2026-11-01", "2026-12-26"),
        ("2026-11-01", "2026-11-28"),
        ("2026-11-29", "2026-12-26"),
    ]
    assert sorted(portal.abertas()) == [numero(n) for n in dias]  # cada uma aberta uma vez


@pytest.mark.navegador
def test_corte_com_ultima_pagina_vazia_tambem_divide(
    rodar: Rodar, portal: Portal, pagina: Page
) -> None:
    cortar(portal, pagina, {1: "2026-11-03", 2: "2026-12-01", 3: "2026-12-26"}, visiveis=2)
    portal.por_pagina = portal.linhas = 4  # três páginas, e só a primeira tem apólice
    resumo, _ = rodar()
    assert (resumo["codigo"], resumo["listadas"]) == ("ok", 3)
    assert len(periodos(portal)) == 3


SEIS = {
    1: "2026-11-02",
    2: "2026-11-03",
    3: "2026-11-20",
    4: "2026-11-21",
    5: "2026-12-10",
    6: "2026-12-26",
}


@pytest.mark.navegador
def test_divisao_em_duas_voltas(rodar: Rodar, portal: Portal, pagina: Page) -> None:
    cortar(portal, pagina, SEIS)
    resumo, pacote = rodar()
    assert (resumo["codigo"], set(pacote["listadas"])) == ("ok", {numero(n) for n in SEIS})
    assert periodos(portal) == [
        ("2026-11-01", "2026-12-26"),
        ("2026-11-01", "2026-11-28"),
        ("2026-11-01", "2026-11-14"),
        ("2026-11-15", "2026-11-28"),
        ("2026-11-29", "2026-12-26"),
    ]


@pytest.mark.navegador
def test_corte_num_dia_so_e_falha(rodar: Rodar, portal: Portal, pagina: Page) -> None:
    cortar(portal, pagina, {n: "2026-12-01" for n in (1, 2, 3)})
    resumo, pacote = rodar()
    assert resumo["codigo"] == pacote["falha"] == "paginacao_incompleta"
    assert resumo["repetidas"] == 0
    assert periodos(portal)[-1] == ("2026-12-01", "2026-12-01")


@pytest.mark.navegador
def test_metades_que_perdem_apolice_sao_falha(rodar: Rodar, portal: Portal, pagina: Page) -> None:
    cortar(portal, pagina, {1: "2026-11-03", 2: "2026-12-01", 3: "2026-12-26"})

    def some(corpo: dict[str, Any]) -> None:
        if corpo["DataFim"].startswith("2026-11-28"):
            portal.apolices[9001] = portal.apolices[9001][1:]

    portal.ganchos[LISTA] = some
    assert rodar()[0]["codigo"] == "paginacao_incompleta"


@pytest.mark.navegador
def test_apolice_nas_duas_metades_nao_soma_duas_vezes(
    rodar: Rodar, portal: Portal, pagina: Page
) -> None:
    """O portal pode mostrar a mesma apólice, com os mesmos dados, nas duas partes."""
    cortar(portal, pagina, {1: "2026-11-03", 2: "2026-12-01", 3: "2026-12-26"})

    def repetir(corpo: dict[str, Any]) -> tuple[int, dict[str, Any]] | None:
        if not corpo["DataFim"].startswith("2026-11-28"):
            return None
        inteiro = {**corpo, "DataFim": "2026-12-01T03:00:00.000Z"}  # traz também a 2
        return portal._normal(LISTA, inteiro)

    portal.ganchos[LISTA] = repetir
    resumo, pacote = rodar()
    assert (resumo["codigo"], resumo["listadas"], resumo["apolices"]) == ("ok", 3, 3)
    assert pacote["listadas"][numero(2)]["listada_em"] == ["9001"]
    assert sorted(portal.abertas()) == [numero(n) for n in (1, 2, 3)]


@pytest.mark.navegador
def test_divisao_atravessa_os_blocos_sem_reler(
    rodar: Rodar, portal: Portal, pagina: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "ULTIMO_PASSO_S", 0)  # um passo por bloco
    cortar(portal, pagina, SEIS)
    resumo, _ = rodar()
    assert (resumo["codigo"], resumo["listadas"]) == ("ok", 6)
    assert resumo["blocos"] == 5 + 2 + 6  # as partes, as outras corretoras e as apólices
    # cada parte uma vez, e a reabertura da lista para cada apólice
    assert portal.contar()[LISTA] == 5 + 2 + 6


@pytest.mark.navegador
def test_teto_no_meio_da_divisao_guarda_o_que_foi_lido(
    rodar: Rodar, portal: Portal, pagina: Page
) -> None:
    cortar(portal, pagina, SEIS)
    portal.apolices = {9003: portal.apolices[9001]}  # a primeira opção da tela
    # três consultas (a inteira, a metade e o primeiro quarto), cada uma com ramo e corretoras
    resumo, pacote = rodar("--teto", "9")
    assert resumo["codigo"] == "incompleta" and pacote["listas_cortadas"] is True
    assert set(pacote["listadas"]) == {numero(1), numero(2)}
    assert portal.contar()[LISTA] == 3 and portal.abertas() == []


@pytest.mark.navegador
def test_procura_das_antigas_tambem_divide(
    rodar: Rodar, portal: Portal, pagina: Page, tmp_path: Path
) -> None:
    antigas = {1: "2026-02-10", 2: "2026-03-11", 3: "2026-04-12"}
    cortar(portal, pagina, antigas)
    feitas = {numero(n): dia for n, dia in antigas.items()}
    resumo, pacote = rodar("--conhecidas", conhecidas(tmp_path, feitas, list(feitas)))
    assert (resumo["codigo"], resumo["nao_encontradas"]) == ("ok", 0)
    assert set(pacote["apolices"]) == set(feitas)


@pytest.mark.navegador
@pytest.mark.parametrize("teto", [8, 11])  # depois do corte e depois da primeira metade
def test_teto_no_meio_da_procura_das_antigas_nao_conclui_nada(
    rodar: Rodar,
    portal: Portal,
    pagina: Page,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    teto: int,
) -> None:
    """As listas do período estão inteiras; da procura cortada, só vale depois de ler tudo."""
    antigas = {1: "2026-02-10", 2: "2026-03-11", 3: "2026-04-12", 4: "2026-05-13"}
    cortar(portal, pagina, antigas)
    feitas = {numero(n): dia for n, dia in antigas.items()}
    rodadas: list[leitura.Rodada] = []
    original = leitura.Rodada.pacote

    def pacote_de(rodada: leitura.Rodada) -> dict[str, Any]:
        rodadas.append(rodada)
        return original(rodada)

    monkeypatch.setattr(leitura.Rodada, "pacote", pacote_de)
    arquivo = conhecidas(tmp_path, feitas, list(feitas))
    resumo, pacote = rodar("--conhecidas", arquivo, "--teto", str(teto))
    assert resumo["codigo"] == "incompleta" and pacote["apolices"] == {}
    [rodada] = rodadas
    assert rodada.consulta is not None and rodada.consulta.faltam  # parou no meio da divisão
    assert pacote["listas_cortadas"] is False
    assert rodada.procuradas == set() and pacote["refazer_nao_encontradas"] == []


# 1c. a resposta chega antes de a tela se redesenhar

DUAS = {numero(n): f"2026-12-0{n}" for n in (4, 5, 6)}  # duas páginas de duas


def tela_lenta(portal: Portal, pagina: Page, tmp_path: Path, js: str) -> str:
    """A 9003 vem antes, com duas páginas; a 9001 também anuncia duas. Nada para abrir."""
    portal.por_pagina = 2
    anterior = {numero(n): f"2026-12-0{n}" for n in (1, 2, 3)}
    portal.apolices = {9003: list(anterior.items()), 9001: list(DUAS.items())}
    pagina.evaluate(f"() => {{ {js} }}")
    return conhecidas(tmp_path, anterior | DUAS, [])


@pytest.mark.navegador
@pytest.mark.parametrize("cortada", [True, False])
@pytest.mark.parametrize(
    ("reinicia", "pausa", "redesenho"),
    [
        ("", 0.6, 200),  # o velho fica na última página da anterior e some durante a pausa
        ("", 0, 600),
        ("", 1, 1500),  # ainda na última página depois da pausa: o botão não vale
        ("livre", 0.6, 200),  # o velho volta à página 1 já no Consultar
        ("livre", 0, 600),  # ainda na tela no clique: pede a página da corretora certa
        ("presa", 0, 600),  # some com o clique já em curso
        ("morta", 0, 600),  # o clique entra, mas nenhuma chamada sai
    ],
)
def test_paginador_da_corretora_anterior_nao_derruba_a_rodada(
    rodar: Rodar,
    portal: Portal,
    pagina: Page,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reinicia: str,
    pausa: float,
    redesenho: int,
    cortada: bool,
) -> None:
    monkeypatch.setattr(leitura, "PAUSA_S", pausa)
    monkeypatch.setattr(leitura, "PRAZO_S", 10)
    pagina.set_default_timeout(15000)  # como no navegador de verdade, maior que o do clique
    # com a pausa o botão já sumiu: tentar o clique nele gastaria o prazo todo
    monkeypatch.setattr(leitura, "CLIQUE_S", 12 if pausa else 1)
    monkeypatch.setattr(leitura, "CORTE_S", 1)
    visiveis = 1 if cortada else 2
    js = f"redesenho = {redesenho}; reinicia = '{reinicia}'; cortes = {{9001: {visiveis}}}"
    resumo, _ = rodar("--conhecidas", tela_lenta(portal, pagina, tmp_path, js))
    assert (resumo["codigo"], resumo["listadas"]) == ("ok", 6)
    if not cortada:
        assert len(periodos(portal)) == 1
        paginas = [
            c.get("NumeroPagina", 1)
            for r, c in portal.pedidos
            if r == LISTA and c["CodigoPessoaCorretor"] == 9001
        ]
        assert paginas == [1, 2]


@pytest.mark.navegador
def test_paginador_de_uma_pagina_ainda_na_tela_nao_e_corte(
    rodar: Rodar, portal: Portal, pagina: Page, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """O velho mostra só a página 1, com o avançar desligado: igual ao corte, até o redesenho."""
    monkeypatch.setattr(leitura, "CORTE_S", 3)
    arquivo = tela_lenta(portal, pagina, tmp_path, "redesenho = 800")
    portal.apolices[9003] = portal.apolices[9003][:2]
    resumo, _ = rodar("--conhecidas", arquivo)
    assert (resumo["codigo"], resumo["listadas"]) == ("ok", 5)
    assert len(periodos(portal)) == 1


@pytest.mark.navegador
@pytest.mark.parametrize("reinicia", ["", "vazia", "presa"])
def test_paginador_velho_por_mais_tempo_que_o_do_corte_nao_e_corte(
    rodar: Rodar,
    portal: Portal,
    pagina: Page,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reinicia: str,
) -> None:
    """Avançar desligado, mas em outra página, em nenhuma, ou com a seguinte ali e presa."""
    monkeypatch.setattr(leitura, "CLIQUE_S", 0.2)
    js = f"redesenho = 1500; reinicia = '{reinicia}'"
    arquivo = tela_lenta(portal, pagina, tmp_path, js)
    resumo, _ = rodar("--conhecidas", arquivo)
    assert (resumo["codigo"], resumo["listadas"]) == ("ok", 6)
    assert len(periodos(portal)) == 1


@pytest.mark.navegador
def test_sem_a_pagina_seguinte_mas_com_o_avancar_ligado_nao_e_corte(
    rodar: Rodar, portal: Portal, pagina: Page, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "PRAZO_S", 2)
    resumo, _ = rodar("--conhecidas", tela_lenta(portal, pagina, tmp_path, "soLidas = true"))
    assert resumo["codigo"] == "tempo_esgotado"
    assert len(periodos(portal, 9003)) == 1


# 2. a resposta é a do que foi pedido


@pytest.mark.navegador
def test_resposta_de_outra_apolice_nao_entra(
    rodar: Rodar, portal: Portal, pagina: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Junto com cada chamada da apólice, a página refaz a mesma para outra, que chega antes."""
    monkeypatch.setattr(leitura, "PRAZO_S", 3)
    pagina.evaluate(
        """n => { const original = window.fetch; window.fetch = async (url, o) => {
            const corpo = JSON.parse(o.body);
            if (corpo.NumeroApolice && corpo.NumeroApolice !== n)
                await original(url, {...o, body: JSON.stringify({...corpo, NumeroApolice: n})});
            if (corpo.IdEndosso)
                await original(url, {...o, body: JSON.stringify({IdEndosso: 99990})});
            return original(url, o); } }""",
        numero(4),
    )
    resumo, pacote = rodar()
    assert resumo["codigo"] == "ok"
    assert len([n for n in portal.abertas() if n == numero(4)]) == 4  # as três trocadas e a dela
    assert pacote["apolices"][numero(1)]["DataEmissao"] == "2026-12-01"
    assert pacote["apolices"][numero(4)]["DataEmissao"] == "2026-11-20"


@pytest.mark.navegador
def test_so_a_resposta_de_outra_corretora_e_tempo_esgotado(
    rodar: Rodar, portal: Portal, pagina: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "PRAZO_S", 0.8)
    pagina.evaluate(
        """() => { const original = window.fetch; window.fetch = (url, o) =>
            original(url, {...o, body: o.body.replace(/("CodigoPessoaCorretor":)\\d+/, '$19001')})
        }"""
    )
    resumo, _ = rodar()
    assert resumo["codigo"] == "tempo_esgotado"
    assert portal.abertas() == []


@pytest.mark.navegador
def test_detalhe_pedido_para_outra_corretora_nao_vale(
    rodar: Rodar, portal: Portal, pagina: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "PRAZO_S", 0.8)
    pagina.evaluate(
        """() => { const original = window.fetch; window.fetch = (url, o) =>
            original(url, url.endsWith('obter-detalhe-apolice')
                ? {...o, body: o.body.replace(/("CodigoPessoaCorretor":)\\d+/, '$19002')} : o) }"""
    )
    assert rodar()[0]["codigo"] == "tempo_esgotado"
    assert len(portal.abertas()) == 3 and len(set(portal.abertas())) == 1


@pytest.mark.navegador
@pytest.mark.parametrize("rota", [LISTA, ENDOSSOS])
def test_400_sem_mensagem_e_erro_nunca_zero(rodar: Rodar, portal: Portal, rota: str) -> None:
    portal.ganchos[rota] = lambda corpo: (400, {"mensagemRetorno": "", "codigoHttp": 400})
    resumo, pacote = rodar()
    assert resumo["codigo"] == pacote["falha"] == "erro_portal"
    assert (resumo["repetidas"], portal.contar()[rota]) == (0, 1)
    assert "listadas" not in pacote


@pytest.mark.navegador
def test_periodo_diferente_do_pedido_e_formato_novo(rodar: Rodar, pagina: Page) -> None:
    pagina.evaluate(
        """() => { const original = window.fetch; window.fetch = (url, o) =>
            original(url, {...o, body: o.body.replace('2026-11-01', '2026-10-01')}) }"""
    )
    assert rodar()[0]["codigo"] == "formato_novo"


# 3. guarda de leitura


@pytest.mark.navegador
def test_guarda_barra_escrita_e_sai_no_fim_mesmo_com_erro(
    rodar: Rodar, portal: Portal, pagina: Page
) -> None:
    feito: list[int] = []

    def gravar(corpo: dict[str, Any]) -> None:
        if not feito:
            feito.append(1)
            pagina.evaluate(f"() => {{ {_GRAVAR} }}")

    portal.ganchos[LISTA] = gravar
    resumo, _ = rodar()
    assert resumo["codigo"] == "formato_novo"
    assert portal.outros == []  # não chegou ao portal
    assert pagina.url == f"{BASE}#/recibos"
    pagina.evaluate(f"() => {_GRAVAR}")
    assert portal.outros == [("POST", "gravar")]  # sem a guarda, passa
    assert all(not pagina._impl_obj.listeners(e) for e in ("request", "response"))


def na_primeira_lista(portal: Portal, pagina: Page, js: str) -> None:
    """Roda `js` na página uma vez, durante a primeira consulta de lista."""
    feito: list[int] = []

    def rodar_js(corpo: dict[str, Any]) -> None:
        if not feito:
            feito.append(1)
            pagina.evaluate(f"() => {{ {js} }}")

    portal.ganchos[LISTA] = rodar_js


@pytest.mark.navegador
@pytest.mark.parametrize("opcoes", ["", ", '_blank', 'noopener'"])
def test_janela_aberta_pela_aba_e_barrada_e_fechada(
    rodar: Rodar, portal: Portal, pagina: Page, opcoes: str
) -> None:
    na_primeira_lista(
        portal,
        pagina,
        f"const j = window.open('{BASE}?janela'{opcoes}); if (j) j.{_GRAVAR}",
    )
    pagina.context.add_init_script(f"if (location.search === '?janela') {_GRAVAR}")
    assert rodar()[0]["codigo"] == "formato_novo"
    pagina.wait_for_timeout(300)
    assert portal.outros == []
    assert pagina.context.pages == [pagina]


@pytest.mark.navegador
def test_guarda_espera_as_chamadas_da_volta(
    rodar: Rodar, portal: Portal, pagina: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tela de volta grava depois de uma chamada demorada: a guarda ainda tem de estar lá."""
    monkeypatch.setattr(leitura, "ASSENTAR_S", 5)
    portal.apolices = {}

    def demorar(corpo: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        pagina.wait_for_timeout(700)
        return 200, {}

    portal.ganchos["obter-aviso"] = demorar
    pagina.evaluate(_NA_VOLTA.format(_GRAVAR))
    assert rodar()[0]["codigo"] == "formato_novo"
    pagina.wait_for_timeout(1000)
    assert portal.outros == []


@pytest.mark.navegador
def test_janela_que_nao_grava_tambem_encerra(rodar: Rodar, portal: Portal, pagina: Page) -> None:
    na_primeira_lista(portal, pagina, "window.open('https://outro.exemplo.test/')")
    assert rodar()[0]["codigo"] == "formato_novo"
    assert pagina.context.pages == [pagina]


def alvos(sessao: CDPSession) -> set[str]:
    return {t["targetId"] for t in sessao.send("Target.getTargets")["targetInfos"]}


@pytest.mark.navegador
@pytest.mark.parametrize("opcoes", ["", ", '_blank', 'noopener'"])
def test_janela_lenta_do_fim_do_bloco_e_fechada_ainda_com_a_guarda(
    rodar: Rodar,
    portal: Portal,
    pagina: Page,
    monkeypatch: pytest.MonkeyPatch,
    opcoes: str,
) -> None:
    """O `popup` só chega com a primeira resposta da janela, quando a guarda já teria saído."""
    portal.apolices = {}
    contexto = pagina.context
    assert contexto.browser
    sessao = contexto.browser.new_browser_cdp_session()

    def demorar(route: Route) -> None:
        pagina.wait_for_timeout(2000)
        with suppress(PlaywrightError):  # a janela já foi fechada
            route.fallback()

    contexto.route("**/?janela", demorar)
    contexto.add_init_script(f"if (location.search === '?janela') {_GRAVAR}")
    pagina.evaluate(
        "url => addEventListener('hashchange', () => {"
        f" if (location.hash === '#/recibos') window.open(url{opcoes}) }})",
        f"{BASE}?janela",
    )
    antes = alvos(sessao)
    ao_sair: list[set[str]] = []
    tirar = BrowserContext.unroute

    def espiar(self: BrowserContext, *args: Any) -> None:
        ao_sair.append(alvos(sessao))
        tirar(self, *args)

    monkeypatch.setattr(BrowserContext, "unroute", espiar)
    codigo = rodar()[0]["codigo"]
    pagina.wait_for_timeout(2500)
    assert portal.outros == []
    assert codigo == "formato_novo"
    assert ao_sair == [antes]  # fechada antes de a guarda sair
    assert contexto.pages == [pagina]
    sessao.detach()


_AO_FECHAR = {
    "beacon": f"navigator.sendBeacon('{API}Apolice/gravar', '{{}}')",
    "keepalive": _GRAVAR.replace("{method", "{keepalive: true, method"),
}


def abrir_janela_que_grava_ao_fechar(
    portal: Portal, pagina: Page, grava: str, opcoes: str = "", trava_ms: int = 0
) -> None:
    """Com `trava_ms`, o script da janela prende a janela logo depois de ela carregar."""
    # no HTML, e não em `add_init_script`: com `opener` aquele ouvinte some quando a janela carrega
    html = (
        f"<script>addEventListener('pagehide', () => {grava});"
        f" if ({trava_ms}) addEventListener('load', () => {{ const ate = Date.now() + {trava_ms};"
        " while (Date.now() < ate); })</script>"
    )
    pagina.context.route(
        "**/?janela", lambda route: route.fulfill(content_type="text/html", body=html)
    )
    abertas: list[Page] = []

    def abrir(corpo: dict[str, Any]) -> None:
        if not abertas:
            with pagina.context.expect_page() as janela:
                pagina.evaluate(f"() => {{ window.open('{BASE}?janela'{opcoes}) }}")
            abertas.append(janela.value)
            if not trava_ms:
                janela.value.wait_for_load_state()

    portal.ganchos[LISTA] = abrir


@pytest.mark.navegador
@pytest.mark.parametrize("opcoes", ["", ", '_blank', 'noopener'"])
@pytest.mark.parametrize("grava", _AO_FECHAR.values(), ids=_AO_FECHAR.keys())
def test_janela_que_grava_ao_ser_fechada_nao_chega_ao_portal(
    rodar: Rodar, portal: Portal, pagina: Page, escapou: list[str], grava: str, opcoes: str
) -> None:
    abrir_janela_que_grava_ao_fechar(portal, pagina, grava, opcoes)
    assert rodar()[0]["codigo"] == "formato_novo"
    pagina.wait_for_timeout(2000)
    assert (portal.outros, escapou) == ([], [])
    assert pagina.context.pages == [pagina]


@pytest.mark.navegador
@pytest.mark.parametrize("grava", _AO_FECHAR.values(), ids=_AO_FECHAR.keys())
@pytest.mark.parametrize("cabe_no_prazo", [True, False])
def test_janela_travada_so_e_fechada_depois_de_bloqueada(
    rodar: Rodar,
    portal: Portal,
    pagina: Page,
    escapou: list[str],
    monkeypatch: pytest.MonkeyPatch,
    grava: str,
    cabe_no_prazo: bool,
) -> None:
    """A que não solta no prazo fica aberta: fechá-la sem o bloqueio é que faria gravar."""
    if not cabe_no_prazo:
        monkeypatch.setattr(leitura, "FECHAR_S", 1)
    abrir_janela_que_grava_ao_fechar(portal, pagina, grava, ", '_blank', 'noopener'", 3000)
    assert rodar()[0]["codigo"] == "formato_novo"
    pagina.wait_for_timeout(3500)
    assert (portal.outros, escapou) == ([], [])
    assert len(pagina.context.pages) == (1 if cabe_no_prazo else 2)


def test_janela_que_some_ou_aparece_no_laco_nao_atrapalha_as_outras() -> None:
    tela = leitura._Tela(cast(Page, None), 0)
    tela.janelas = {"some", "fica"}
    vivas = {"aba", "some", "fica"}
    feito: list[tuple[str, str]] = []

    class Falso:
        def on(self, _: str, ouvinte: Callable[[dict[str, Any]], None]) -> None:
            self.avisar = ouvinte

        def send(self, metodo: str, p: dict[str, Any] | None = None) -> dict[str, Any]:
            p = p or {}
            if metodo == "Target.getTargets":
                return {"targetInfos": [{"targetId": v} for v in vivas]}
            if metodo == "Target.attachToTarget":
                if p["targetId"] == "some":
                    vivas.discard("some")
                    raise PlaywrightError("No target with given id found")
                return {"sessionId": p["targetId"]}
            if metodo == "Target.sendMessageToTarget":
                pedido = json.loads(p["message"])
                feito.append((pedido["method"], p["sessionId"]))
                resposta = json.dumps({"id": pedido["id"], "result": {}})
                self.avisar({"sessionId": p["sessionId"], "message": resposta})
                return {}
            assert metodo == "Target.closeTarget"
            feito.append(("fechar", p["targetId"]))
            vivas.discard(p["targetId"])
            if p["targetId"] == "fica":
                vivas.add("nova")
                tela.janelas.add("nova")
            return {}

    tela._fechar_janelas(cast(CDPSession, Falso()))
    passos = ("Network.enable", "Network.setBlockedURLs", "fechar")
    assert feito == [(passo, janela) for janela in ("fica", "nova") for passo in passos]
    assert vivas == {"aba"}


@pytest.mark.navegador
def test_janela_aberta_por_outra_janela_tambem_e_fechada(
    rodar: Rodar, portal: Portal, pagina: Page
) -> None:
    abertas: list[Page] = []

    def abrir(corpo: dict[str, Any]) -> None:
        if not abertas:
            for de in (pagina, None):
                with pagina.context.expect_page() as nova:
                    (de or abertas[0]).evaluate(
                        "() => { window.open('https://outro.exemplo.test/') }"
                    )
                abertas.append(nova.value)

    portal.ganchos[LISTA] = abrir
    assert rodar()[0]["codigo"] == "formato_novo"
    assert len(abertas) == 2
    assert pagina.context.pages == [pagina]


@pytest.mark.navegador
def test_sessao_cdp_que_cai_no_fechamento_nao_deixa_a_guarda(
    rodar: Rodar, portal: Portal, pagina: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    portal.apolices = {}
    fechar = leitura._Tela._fechar_janelas

    def cair(tela: leitura._Tela, sessao: CDPSession) -> None:
        sessao.detach()
        fechar(tela, sessao)

    monkeypatch.setattr(leitura._Tela, "_fechar_janelas", cair)
    assert rodar()[0]["codigo"] == "tela_inesperada_ou_incompleta"
    pagina.evaluate(f"() => {_GRAVAR}")
    assert portal.outros == [("POST", "gravar")]  # a guarda saiu
    assert all(not pagina._impl_obj.listeners(e) for e in ("request", "response"))


@pytest.mark.navegador
def test_janela_que_a_aba_ja_tinha_aberto_antes_fica(rodar: Rodar, pagina: Page) -> None:
    with pagina.expect_popup() as aberta:
        pagina.evaluate("() => { window.open('https://outro.exemplo.test/antiga') }")
    assert rodar()[0]["codigo"] == "ok"
    assert pagina.context.pages == [pagina, aberta.value]


@pytest.mark.navegador
def test_sessoes_cdp_sao_soltas_no_fim(
    rodar: Rodar, portal: Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    abertas: list[CDPSession] = []

    def anotar(classe: Any, nome: str) -> None:
        original = getattr(classe, nome)

        def abrir(*args: Any) -> CDPSession:
            abertas.append(original(*args))
            return abertas[-1]

        monkeypatch.setattr(classe, nome, abrir)

    anotar(Browser, "new_browser_cdp_session")
    anotar(BrowserContext, "new_cdp_session")
    portal.ganchos[LISTA] = lambda corpo: (500, {})
    assert rodar()[0]["codigo"] == "erro_portal"
    assert abertas
    for sessao in abertas:
        with pytest.raises(PlaywrightError):
            sessao.send("Target.getTargets")


@pytest.mark.navegador
def test_iframe_e_barrado(rodar: Rodar, portal: Portal, pagina: Page) -> None:
    na_primeira_lista(
        portal,
        pagina,
        "const f = document.createElement('iframe'); document.body.append(f);"
        f"f.contentWindow.{_GRAVAR}",
    )
    assert rodar()[0]["codigo"] == "formato_novo"
    assert portal.outros == []


@pytest.mark.navegador
def test_aba_de_outro_portal_nao_muda(rodar: Rodar, portal: Portal, pagina: Page) -> None:
    outra = pagina.context.new_page()
    outra.goto("https://outro.exemplo.test/tela")
    portal.outros.clear()

    def usar(corpo: dict[str, Any]) -> None:
        if not portal.outros:
            outra.evaluate(
                "() => { window.open('/janela');"
                " return fetch('/gravar', {method: 'POST', body: '{}'}).then(r => r.text()) }"
            )

    portal.ganchos[LISTA] = usar
    assert rodar()[0]["codigo"] == "ok"
    assert sorted(portal.outros) == [("GET", "janela"), ("POST", "gravar")]
    assert outra.url == "https://outro.exemplo.test/tela"
    assert len(pagina.context.pages) == 3


@pytest.mark.navegador
@pytest.mark.parametrize("no_meio", [False, True])
def test_service_worker_e_recusado(
    rodar: Rodar, portal: Portal, pagina: Page, no_meio: bool
) -> None:
    js = "Object.defineProperty(navigator.serviceWorker, 'controller', {value: {}})"
    if no_meio:
        na_primeira_lista(portal, pagina, js)
    else:
        pagina.goto(BASE)  # sem `#`, a volta recarregaria a página
        pagina.evaluate(f"() => {{ window.marca = 1; {js} }}")
    assert rodar()[0]["codigo"] == "formato_novo"
    assert portal.contar()[LISTA] == (1 if no_meio else 0)
    if not no_meio:
        assert portal.pedidos == []
        assert pagina.evaluate("window.marca") == 1  # nem recarrega: sairia sem a guarda


@pytest.mark.parametrize(
    ("metodo", "url", "passa"),
    [
        ("GET", f"{BASE}app.js", True),
        ("POST", f"{API}Apolice/obter-detalhe-apolice", True),
        ("POST", f"{API}Endosso/listar-endossos?x=1", True),
        ("POST", f"{API}Ramo/consultar-ramo", True),
        ("POST", f"{API}Ramo/consultar-ramo-x", False),
        ("POST", f"{API}Ramo/consultar-x", False),
        ("PUT", f"{API}Ramo/consultar-ramo", False),
        ("POST", f"{API}Apolice/gravar", False),
        ("POST", f"{API}obter-x/gravar", False),
        ("POST", f"{API}Apolice/gravar?x=/obter-x", False),
        ("PUT", f"{API}Apolice/obter-detalhe-apolice", False),
        ("DELETE", f"{API}Apolice/listar-x", False),
        ("POST", f"{BASE}obter-token", True),
    ],
)
def test_o_que_a_guarda_deixa_passar(metodo: str, url: str, passa: bool) -> None:
    assert leitura.so_leitura(metodo, url) is passa


# 4. ritmo


@pytest.mark.navegador
def test_uma_consulta_por_vez_com_pausa(
    rodar: Rodar, portal: Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "PAUSA_S", 0.3)
    portal.apolices = {9001: [(numero(1), "2026-12-01")]}
    horas: list[float] = []
    portal.ganchos[LISTA] = lambda corpo: horas.append(time.monotonic())
    assert rodar()[0]["codigo"] == "ok"
    assert len(horas) == 4
    assert all(b - a >= 0.3 for a, b in zip(horas, horas[1:], strict=False))


@pytest.mark.navegador
@pytest.mark.parametrize("status", [429, 500, 503])
def test_429_e_5xx_param_na_hora(rodar: Rodar, portal: Portal, status: int) -> None:
    portal.ganchos[LISTA] = lambda corpo: (status, {})
    resumo, pacote = rodar()
    assert (resumo["codigo"], resumo["repetidas"]) == ("erro_portal", 0)
    assert portal.contar()[LISTA] == 1
    assert set(pacote) == {"versao", "falha", "coletada_em", "periodo_ini", "periodo_fim"}


@pytest.mark.navegador
def test_5xx_no_detalhe_para_antes_dos_endossos(rodar: Rodar, portal: Portal) -> None:
    portal.ganchos[DETALHE] = lambda corpo: (503, {})
    assert rodar()[0]["codigo"] == "erro_portal"
    assert portal.contar()[ENDOSSOS] == 0


@pytest.mark.navegador
def test_pausa_antes_da_aba_de_endossos(
    rodar: Rodar, portal: Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "PAUSA_S", 0.4)
    portal.apolices = {9001: [(numero(1), "2026-12-01")]}
    horas: dict[str, float] = {}
    portal.ganchos[DETALHE] = lambda corpo: horas.update(detalhe=time.monotonic())
    portal.ganchos[ENDOSSOS] = lambda corpo: horas.update(endossos=time.monotonic())
    assert rodar()[0]["codigo"] == "ok"
    assert horas["endossos"] - horas["detalhe"] >= 0.4


@pytest.mark.navegador
def test_teto_vale_para_a_procura_das_antigas(rodar: Rodar, portal: Portal, tmp_path: Path) -> None:
    """Cortada pelo teto, a antiga não foi procurada: não sai como não encontrada."""
    portal.apolices = {}
    arquivo = conhecidas(tmp_path, {numero(7): "2026-03-12"}, [numero(7)])
    resumo, pacote = rodar("--conhecidas", arquivo, "--teto", "1")
    assert resumo["codigo"] == "incompleta"
    assert portal.contar()[LISTA] == 3  # só as listas do período
    assert pacote["refazer_nao_encontradas"] == []


@pytest.mark.navegador
def test_teto_corta_so_entre_apolices(rodar: Rodar, portal: Portal) -> None:
    resumo, pacote = rodar("--teto", "8")
    assert resumo["codigo"] == "incompleta" and pacote["incompleta"] is True
    assert (resumo["listadas"], resumo["apolices"]) == (4, 1)  # as listas vêm inteiras
    [apolice] = pacote["apolices"].values()
    assert len(apolice["endossos"]) == 2  # a apólice começada terminou
    assert len(portal.abertas()) == 1


# 5. blocos


@pytest.mark.navegador
def test_blocos_retomam_sem_repetir_nem_pular(
    rodar: Rodar, portal: Portal, pagina: Page, travas: Travas, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "ULTIMO_PASSO_S", 0)  # um passo por bloco
    telas = []

    def outra_leitura() -> None:
        telas.append(pagina.url)
        pagina.goto(f"{BASE}#/{'apolices' if len(telas) % 2 else 'home'}")

    travas.entre = outra_leitura
    resumo, _ = rodar()
    assert resumo["codigo"] == "ok"
    assert resumo["blocos"] == travas.blocos == 3 + 4  # três listas e quatro apólices
    assert telas[:3] == [f"{BASE}#/{t}" for t in ("recibos", "apolices", "home")]
    assert sorted(portal.abertas()) == [numero(n) for n in (1, 2, 3, 4)]


@pytest.mark.navegador
def test_passo_que_estoura_o_bloco_e_refeito_no_seguinte(
    rodar: Rodar, portal: Portal, travas: Travas, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "FIM_DO_BLOCO_S", 3)
    monkeypatch.setattr(leitura, "ULTIMO_PASSO_S", 3)
    portal.apolices = {9001: [(numero(1), "2026-12-01")]}
    vezes: list[int] = []

    def so_na_segunda(corpo: dict[str, Any]) -> str | None:
        vezes.append(1)
        return "sem_resposta" if len(vezes) == 1 else None

    portal.ganchos[DETALHE] = so_na_segunda
    resumo, _ = rodar()
    assert (resumo["codigo"], resumo["apolices"], travas.blocos) == ("ok", 1, 2)


@pytest.mark.navegador
def test_bloco_sem_avanco_encerra(
    rodar: Rodar, portal: Portal, travas: Travas, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "FIM_DO_BLOCO_S", 0.5)
    portal.ganchos["obter-corretores-assessoria"] = lambda corpo: "sem_resposta"
    assert rodar()[0]["codigo"] == "tempo_esgotado"
    assert travas.blocos == 1


def test_bloco_cabe_em_5_minutos_e_da_a_vez() -> None:
    # sobra para a última ação do Playwright (15 s) e para a volta à tela (15 s e as chamadas)
    volta = 15 + 15 + leitura.ASSENTAR_S + leitura.FECHAR_S
    assert leitura.ULTIMO_PASSO_S < leitura.FIM_DO_BLOCO_S <= 300 - volta
    assert leitura.ENTRE_BLOCOS_S > 5  # quem espera a trava tenta a cada 5 s


@pytest.mark.navegador
def test_sessao_caida_entre_blocos_encerra(
    rodar: Rodar, pagina: Page, travas: Travas, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(leitura, "ULTIMO_PASSO_S", 0)
    travas.entre = lambda: pagina.evaluate("document.body.innerHTML = '<input type=password>'")
    assert rodar()[0]["codigo"] == "navegador_sem_login"
    assert travas.blocos == 2


def test_trava_ocupada_gera_pacote_de_falha(rodar: Rodar, monkeypatch: pytest.MonkeyPatch) -> None:
    @contextmanager
    def ocupada() -> Iterator[None]:
        raise FalhaLista("chrome_ocupado")
        yield

    monkeypatch.setattr(listas, "trava_chrome", ocupada)
    assert rodar()[1]["falha"] == "chrome_ocupado"


# 6. apólices conhecidas


@pytest.mark.navegador
def test_conhecida_so_abre_quando_e_para_refazer(
    rodar: Rodar, portal: Portal, tmp_path: Path
) -> None:
    portal.apolices[9002] = [(numero(5), "2026-03-10"), (numero(6), "2026-03-11")]
    arquivo = conhecidas(
        tmp_path,
        {
            numero(1): "2026-12-01",
            numero(2): "2026-12-02",
            numero(5): "2026-03-10",  # emitida antes do período: procurada pela data
            numero(6): "2026-03-11",
            numero(7): "2026-03-12",  # não está mais no portal
        },
        [numero(2), numero(5), numero(7)],
    )
    resumo, pacote = rodar("--conhecidas", arquivo)
    assert resumo["codigo"] == "ok"
    assert set(pacote["apolices"]) == {numero(n) for n in (2, 3, 4, 5)}
    assert sorted(portal.abertas()) == [numero(n) for n in (2, 3, 4, 5)]
    assert numero(5) not in pacote["listadas"]
    assert pacote["refazer_nao_encontradas"] == [numero(7)]
    assert resumo["nao_encontradas"] == 1


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("listada_em", "consultadas"),
    [
        ("pf-" + hashlib.sha256(CPF.encode()).hexdigest()[:12], [9002]),
        ("9001", [9001, 9003, 9002]),  # não está mais nela: procura nas outras, sem repetir
        ("77", [9003, 9001, 9002]),  # saiu da assessoria
    ],
)
def test_antiga_e_procurada_primeiro_na_corretora_que_a_listou(
    rodar: Rodar, portal: Portal, tmp_path: Path, listada_em: str, consultadas: list[int]
) -> None:
    portal.apolices = {9002: [(numero(5), "2026-03-10")]}
    arquivo = conhecidas(tmp_path, {numero(5): "2026-03-10"}, [numero(5)], listada_em)
    resumo, pacote = rodar("--conhecidas", arquivo)
    assert (resumo["codigo"], resumo["nao_encontradas"]) == ("ok", 0)
    assert list(pacote["apolices"]) == [numero(5)]
    antigas = [
        c["CodigoPessoaCorretor"]
        for r, c in portal.pedidos
        if r == LISTA and c["DataInicio"].startswith("2026-03-10")
    ]
    assert antigas == [*consultadas, 9002]  # a última abre a apólice


@pytest.mark.navegador
def test_antigas_da_mesma_corretora_sao_procuradas_de_uma_ponta_a_outra(
    rodar: Rodar, portal: Portal, tmp_path: Path
) -> None:
    antigas = {numero(5): "2026-04-10", numero(6): "2026-02-11", numero(7): "2026-06-12"}
    portal.apolices = {9001: list(antigas.items())}
    resumo, pacote = rodar("--conhecidas", conhecidas(tmp_path, antigas, list(antigas)))
    assert (resumo["codigo"], resumo["nao_encontradas"]) == ("ok", 0)
    assert set(pacote["apolices"]) == set(antigas)
    # três listas do período, uma procura e a reabertura da lista para cada apólice
    assert portal.contar()[LISTA] == 3 + 1 + 3


@pytest.mark.navegador
@pytest.mark.parametrize("teto", [1500, 10])
def test_antiga_achada_leva_a_corretora_onde_foi_achada(
    rodar: Rodar, portal: Portal, tmp_path: Path, teto: int
) -> None:
    """Também quando o teto corta antes de abri-la: a procura já foi feita."""
    portal.apolices[9002] = [(numero(5), "2026-03-10")]
    arquivo = conhecidas(
        tmp_path,
        {numero(n): "2026-12-01" for n in (1, 2, 3, 4)}
        | {numero(5): "2026-03-10", numero(7): "2026-03-10"},
        [numero(5), numero(7)],
        "77",
    )
    resumo, pacote = rodar("--conhecidas", arquivo, "--teto", str(teto))
    assert resumo["codigo"] == ("ok" if teto == 1500 else "incompleta")
    assert set(pacote["apolices"]) == ({numero(5)} if teto == 1500 else set())
    pf = "pf-" + hashlib.sha256(CPF.encode()).hexdigest()[:12]
    assert pacote["refazer_encontradas"] == {numero(5): pf}  # nem a do período, nem a que sumiu


@pytest.mark.navegador
def test_antiga_em_duas_corretoras_fica_com_a_primeira_em_que_foi_achada(
    rodar: Rodar, portal: Portal, tmp_path: Path
) -> None:
    """A procura da que sumiu passa pela outra corretora, no mesmo dia, e vê a achada de novo."""
    achada, sumida = numero(5), numero(7)
    portal.apolices = {9001: [(achada, "2026-03-10")], 9002: [(achada, "2026-03-10")]}
    antigas = {achada: "2026-03-10", sumida: "2026-03-10"}
    resumo, pacote = rodar("--conhecidas", conhecidas(tmp_path, antigas, list(antigas)))
    assert (resumo["codigo"], resumo["nao_encontradas"]) == ("ok", 1)
    assert pacote["refazer_encontradas"] == {achada: "9001"}


@pytest.mark.navegador
def test_portal_vazio_com_apolice_conhecida_no_periodo(
    rodar: Rodar, portal: Portal, tmp_path: Path
) -> None:
    portal.apolices = {}
    arquivo = conhecidas(tmp_path, {numero(1): "2026-12-01"}, [])
    assert rodar("--conhecidas", arquivo)[0]["codigo"] == "portal_vazio"


_UMA = '{"apolices": {"1": {"emissao": "2026-12-01", "listada_em": "9001"}}, "refazer": []}'


def test_arquivo_de_conhecidas_ausente_e_primeira_carga(tmp_path: Path) -> None:
    assert leitura.ler_conhecidas(tmp_path / "nada.json") == leitura.Conhecidas()


@pytest.mark.parametrize(
    ("texto", "modo", "codigo"),
    [
        ('{"apolices": {}, "refazer": []}', 0o644, "arquivo_inseguro"),
        ("{", 0o600, "arquivo_formato"),
        (_UMA.replace('"1"', '"x"'), 0o600, "arquivo_formato"),
        (_UMA.replace("2026-12-01", "ontem"), 0o600, "arquivo_formato"),
        (_UMA.replace('"9001"', '""'), 0o600, "arquivo_formato"),
        ('{"apolices": {"1": "2026-12-01"}, "refazer": []}', 0o600, "arquivo_formato"),
        ('{"apolices": {}, "refazer": ["1"]}', 0o600, "arquivo_formato"),
        ('{"apolices": {}, "refazer": [], "nome": 1}', 0o600, "arquivo_formato"),
    ],
)
def test_arquivo_de_conhecidas_ruim_gera_falha(
    rodar: Rodar, tmp_path: Path, texto: str, modo: int, codigo: str
) -> None:
    arquivo = tmp_path / "conhecidas.json"
    arquivo.write_text(texto)
    arquivo.chmod(modo)
    assert rodar("--conhecidas", str(arquivo))[0]["codigo"] == codigo


# 7. sem login


@pytest.mark.navegador
@pytest.mark.parametrize(
    ("html", "codigo"),
    [
        ("<form><input type=text><input type=password></form>", "navegador_sem_login"),
        ("<input name=captcha>", "captcha_no_portal"),
    ],
)
def test_sessao_caida_no_meio_encerra_sem_login(
    rodar: Rodar, portal: Portal, pagina: Page, html: str, codigo: str
) -> None:
    def cair(corpo: dict[str, Any]) -> str:
        pagina.evaluate("h => { document.body.innerHTML = h }", html)
        return "sem_resposta"

    portal.ganchos[DETALHE] = cair
    resumo, _ = rodar()
    assert (resumo["codigo"], resumo["repetidas"]) == (codigo, 0)
    assert portal.outros == []


@pytest.mark.navegador
def test_401_e_sessao_caida(rodar: Rodar, portal: Portal) -> None:
    portal.ganchos[LISTA] = lambda corpo: (401, {})
    resumo, _ = rodar()
    assert (resumo["codigo"], resumo["repetidas"]) == ("navegador_sem_login", 0)


@pytest.mark.navegador
def test_tela_que_some_por_causa_da_guarda_diz_formato_novo(
    rodar: Rodar, portal: Portal, pagina: Page
) -> None:
    """A guarda barra a renovação e a página vai ao login: a causa é a guarda, não a sessão."""
    pagina.set_default_timeout(1000)

    def cair(corpo: dict[str, Any]) -> None:
        pagina.evaluate(
            "url => addEventListener('click', e => { e.stopPropagation();"
            " fetch(url, {method: 'POST', body: '{}'}).catch(() => {"
            " document.body.innerHTML = '<input type=password>' }) }, true)",
            f"{API}Conta/renovar",
        )

    portal.ganchos["obter-corretores-assessoria"] = cair
    resumo, _ = rodar()
    assert (resumo["codigo"], resumo["repetidas"]) == ("formato_novo", 0)
    assert portal.outros == []


@pytest.mark.navegador
def test_sessao_que_cai_por_causa_da_guarda_diz_formato_novo(
    rodar: Rodar, portal: Portal, pagina: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A gravação é barrada no meio da própria conferência da sessão."""
    conferir = listas._sessao
    vezes: list[int] = []

    def cair(pg: Page) -> None:
        vezes.append(1)
        if len(vezes) == 3:
            pg.evaluate(
                f"async () => {{ await {_GRAVAR};"
                " document.body.innerHTML = '<input type=password>' }"
            )
        conferir(pg)

    monkeypatch.setattr(listas, "_sessao", cair)
    assert rodar()[0]["codigo"] == "formato_novo"
    assert portal.outros == []


# 7b. sinal


@pytest.mark.navegador
@pytest.mark.parametrize("sinal", [signal.SIGTERM, signal.SIGINT])
@pytest.mark.parametrize("vezes", [1, 2])
def test_sinal_no_bloco_devolve_a_aba_e_gera_pacote(
    rodar: Rodar, portal: Portal, pagina: Page, sinal: signal.Signals, vezes: int
) -> None:
    antes = signal.getsignal(sinal)

    def parar(corpo: dict[str, Any]) -> None:
        for _ in range(vezes):
            os.kill(os.getpid(), sinal)

    portal.ganchos[DETALHE] = parar
    resumo, pacote = rodar()
    assert resumo["codigo"] == pacote["falha"] == "interrompida"
    assert resumo["repetidas"] == 0
    assert set(pacote) == {"versao", "falha", "coletada_em", "periodo_ini", "periodo_fim"}
    assert len(portal.abertas()) == 1
    assert pagina.url == f"{BASE}#/recibos"
    pagina.evaluate(f"() => {_GRAVAR}")
    assert portal.outros == [("POST", "gravar")]  # a guarda saiu
    assert signal.getsignal(sinal) == antes


@pytest.mark.navegador
@pytest.mark.parametrize("onde", ["no_passo", "ao_soltar_a_aba"])
def test_sinal_que_mata_o_driver_sai_como_interrompida(
    rodar: Rodar, monkeypatch: pytest.MonkeyPatch, onde: str
) -> None:
    """Sinal no grupo inteiro: o driver morre junto e o erro dele é `Exception` comum."""

    def morrer(*_: object) -> None:
        os.kill(os.getpid(), signal.SIGTERM)
        raise Exception("Connection closed while reading from the driver")

    if onde == "no_passo":
        monkeypatch.setattr(leitura._Tela, "_esperar", morrer)
    else:
        na_aba = listas.ler_na_aba

        def soltar(*args: Any) -> None:
            with suppress(Falha):
                na_aba(*args)
            raise Exception("Connection closed while reading from the driver")

        monkeypatch.setattr(leitura._Tela, "_esperar", morrer)
        monkeypatch.setattr(listas, "ler_na_aba", soltar)
    resumo, pacote = rodar()
    assert resumo["codigo"] == pacote["falha"] == "interrompida"
    assert resumo["repetidas"] == 0


@pytest.mark.navegador
def test_sinal_nao_encobre_gravacao_ja_barrada(rodar: Rodar, portal: Portal, pagina: Page) -> None:
    portal.apolices = {}

    def parar(corpo: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        os.kill(os.getpid(), signal.SIGTERM)
        return 200, {}

    portal.ganchos["obter-aviso"] = parar
    pagina.evaluate(
        "() => addEventListener('hashchange', async () => { if (location.hash === '#/recibos')"
        f" {{ await {_GRAVAR}; api('Conta/obter-aviso', {{}}) }} }})"
    )
    assert rodar()[0]["codigo"] == "formato_novo"
    assert portal.contar()["obter-aviso"] == 1


def test_sinal_fora_do_bloco_vale_mesmo_se_soltar_o_chrome_falhar(
    rodar: Rodar, monkeypatch: pytest.MonkeyPatch
) -> None:
    def soltar(*_: object) -> None:
        with suppress(Falha):
            os.kill(os.getpid(), signal.SIGTERM)
        raise Exception("Connection closed while reading from the driver")

    monkeypatch.setattr(listas, "ler_na_aba", soltar)
    assert rodar()[1]["falha"] == "interrompida"


def test_segundo_sinal_na_espera_nao_interrompe_o_pacote() -> None:
    rodada = leitura.Rodada((HOJE, HOJE), leitura.Conhecidas())
    with pytest.raises(Falha, match="interrompida"):
        rodada.interromper()
    rodada.interromper()  # o pacote da falha ainda está por gravar


def test_sinal_ao_gravar_nao_perde_o_pacote(rodar: Rodar, monkeypatch: pytest.MonkeyPatch) -> None:
    gravar = os.fsync

    def com_sinal(descritor: int) -> None:
        os.kill(os.getpid(), signal.SIGTERM)
        gravar(descritor)

    monkeypatch.setattr(listas, "ler_na_aba", lambda *_: 1 / 0)
    monkeypatch.setattr(os, "fsync", com_sinal)
    assert rodar()[1]["falha"] == "falha_na_coleta"


@pytest.fixture
def sigterm_daqui_a_pouco() -> Iterator[Callable[[], None]]:
    """O sinal cai no meio de uma espera, como o do systemd."""
    antes = signal.signal(signal.SIGALRM, lambda *_: os.kill(os.getpid(), signal.SIGTERM))

    def agendar() -> None:
        signal.setitimer(signal.ITIMER_REAL, 0.4)

    yield agendar
    signal.setitimer(signal.ITIMER_REAL, 0)
    signal.signal(signal.SIGALRM, antes)


@pytest.mark.navegador
def test_sinal_na_volta_da_aba_nao_tira_a_guarda_antes(
    rodar: Rodar,
    portal: Portal,
    pagina: Page,
    monkeypatch: pytest.MonkeyPatch,
    sigterm_daqui_a_pouco: Callable[[], None],
) -> None:
    monkeypatch.setattr(leitura, "ASSENTAR_S", 5)
    portal.apolices = {}

    def demorar(corpo: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        sigterm_daqui_a_pouco()
        pagina.wait_for_timeout(900)
        return 200, {}

    portal.ganchos["obter-aviso"] = demorar
    pagina.evaluate(_NA_VOLTA.format(_GRAVAR))
    assert rodar()[0]["codigo"] == "formato_novo"  # a gravação barrada diz mais que o sinal
    assert pagina.url == f"{BASE}#/recibos"
    pagina.wait_for_timeout(1000)
    assert portal.outros == []


@pytest.mark.parametrize("onde", ["trava", "entre_blocos"])
def test_sinal_na_espera_para_na_hora(
    rodar: Rodar,
    travas: Travas,
    monkeypatch: pytest.MonkeyPatch,
    sigterm_daqui_a_pouco: Callable[[], None],
    onde: str,
) -> None:
    acabou = iter([False, True])

    def na_aba(*_: object) -> bool:
        sigterm_daqui_a_pouco()
        if onde == "trava":
            time.sleep(4)
        return next(acabou)

    monkeypatch.setattr(leitura, "ENTRE_BLOCOS_S", 4)
    monkeypatch.setattr(listas, "ler_na_aba", na_aba)
    inicio = time.monotonic()
    assert rodar()[0]["codigo"] == "interrompida"
    assert time.monotonic() - inicio < 3


# 8. pacote


def test_pacote_atomico_fechado_e_expurgo(rodar: Rodar, monkeypatch: pytest.MonkeyPatch) -> None:
    leitura.PASTA.mkdir(mode=0o755)
    velhos = [leitura.PASTA / n for n in ("ezze_20261101T000000000000.json", "ezze_x.json.tmp")]
    alheio = leitura.PASTA / "outro.txt"
    for arquivo in (*velhos, alheio):
        arquivo.write_text("{}")
        os.utime(arquivo, (time.time() - 31 * 86400,) * 2)

    def cair(*_: object) -> None:
        raise KeyError(SEGURADO)  # erro de programação também vira só um código

    monkeypatch.setattr(listas, "ler_na_aba", cair)
    resumo, pacote = rodar()
    assert resumo["codigo"] == pacote["falha"] == "falha_na_coleta"
    [arquivo] = leitura.PASTA.glob("*.json")
    assert arquivo.stat().st_mode & 0o777 == 0o600
    assert leitura.PASTA.stat().st_mode & 0o777 == 0o700
    assert set(leitura.PASTA.iterdir()) == {arquivo, alheio}


def test_queda_no_meio_da_escrita_nao_deixa_pacote(
    travas: Travas, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def sem_disco(_: int) -> None:
        assert not list(leitura.PASTA.glob("*.json"))  # ainda é rascunho
        raise OSError

    monkeypatch.setattr(listas, "ler_na_aba", lambda *_: 1 / 0)
    monkeypatch.setattr(os, "fsync", sem_disco)
    assert leitura.main([]) == 1
    assert json.loads(capsys.readouterr().out)["codigo"] == "falha_no_arquivo"
    assert list(leitura.PASTA.iterdir()) == []


def test_sem_disco_avisa_so_o_codigo(
    travas: Travas, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(listas, "ler_na_aba", lambda *_: 1 / 0)
    leitura.PASTA.write_text("")  # um arquivo no lugar da pasta
    assert leitura.main([]) == 1
    assert json.loads(capsys.readouterr().out)["codigo"] == "falha_no_arquivo"


# 9. sem banco


def test_roda_sem_credencial_de_banco() -> None:
    env = {k: v for k, v in os.environ.items() if not k.endswith("DATABASE_URL")}
    saida = subprocess.run(
        [sys.executable, "-m", "app.ezze.leitura", "--help"],
        cwd=Path(__file__).resolve().parent.parent,
        env=env,
        capture_output=True,
        text=True,
    )
    assert saida.returncode == 0, saida.stderr
    assert "--conhecidas" in saida.stdout


@pytest.mark.navegador
def test_endosso_sem_parcela_no_meio_nao_derruba_a_rodada(rodar: Rodar, portal: Portal) -> None:
    sem = 21  # endosso 1 da apólice 2
    corpo_400 = {"mensagemRetorno": "Não existem parcelas para serem listadas.", "codigoHttp": 400}
    portal.ganchos[PARCELAS] = lambda c: (400, corpo_400) if c["IdEndosso"] == sem else None
    resumo, pacote = rodar()
    assert (resumo["codigo"], resumo["apolices"], resumo["endossos"]) == ("ok", 4, 8)
    endossos = pacote["apolices"][numero(2)]["endossos"]
    assert [(len(e["parcelas"]), e["diverge"]) for e in endossos] == [(1, False), (0, True)]
