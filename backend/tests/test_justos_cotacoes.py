"""Cotações da Justos por corretora e mês (#564): página falsa, só dados fictícios."""

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import Browser, Page, Route, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from app.cadastros.listas import FalhaLista
from app.justos import cotacoes
from app.justos.cotacoes import (
    REGRA_CONVERSAO,
    Leitura,
    _ligar,
    conversao,
    descobrir,
    ler_cotacoes,
)

MES, HOJE = date(2026, 2, 1), date(2026, 3, 10)


def ok(total: Any = 5, mensais: Any = 3, anuais: Any = 2) -> dict[str, Any]:
    return {"status": 200, "total": total, "mensais": mensais, "anuais": anuais}


class Pagina:
    """Responde por corretora e anota pedidos e pausas, na ordem."""

    def __init__(self, **respostas: Any) -> None:
        self.respostas = respostas
        self.passos: list[Any] = []

    def evaluate(self, script: str, consulta: dict[str, str]) -> Any:
        self.passos.append(consulta)
        resposta = self.respostas.get(consulta["partner"], ok())
        if isinstance(resposta, Exception):
            raise resposta
        return resposta

    def wait_for_timeout(self, ms: float) -> None:
        self.passos.append(ms)

    @property
    def lidas(self) -> list[str]:
        return [p["partner"] for p in self.passos if isinstance(p, dict)]


def ler(pagina: Any, *slugs: str, **opcoes: Any) -> list[Leitura]:
    mes = opcoes.pop("mes", MES)
    return ler_cotacoes(pagina, slugs, [mes], HOJE, {}, **opcoes)[mes]


def test_um_pedido_por_corretora_em_serie_com_pausa() -> None:
    pagina = Pagina(beta=ok(1, 1, 0))
    assert ler(pagina, "alfa", "beta", "alfa") == [
        Leitura("alfa", 5, 3, 2),
        Leitura("beta", 1, 1, 0),
    ]
    comum = {
        "created_from": "2026-02-01",
        "created_to": "2026-02-28",
        "per_page": "1",
        "with_total": "true",
    }
    assert pagina.passos == [
        {"partner": "alfa", **comum},
        cotacoes.PAUSA_MS,
        {"partner": "beta", **comum},
    ]
    assert cotacoes.PAUSA_MS >= 500


def test_mes_corrente_vai_ate_hoje() -> None:
    pagina = Pagina()
    ler(pagina, "alfa", mes=date(2026, 3, 1))
    assert (pagina.passos[0]["created_from"], pagina.passos[0]["created_to"]) == (
        "2026-03-01",
        "2026-03-10",
    )


def test_teto_por_rodada_deixa_o_resto_como_nao_lido() -> None:
    pagina = Pagina()
    leituras = ler(pagina, "alfa", "beta", "gama", teto=2)
    assert pagina.lidas == ["alfa", "beta"]
    assert leituras[2] == Leitura("gama", falha="teto_da_rodada")


def test_a_pagina_so_consulta_e_nao_devolve_as_linhas() -> None:
    script = cotacoes._LER_TOTAL
    assert "https://api.justos.com.br/consulting/cotacoes?" in script
    assert "method" not in script and ".data" not in script


@pytest.mark.parametrize("divisao", [(None, None), (3, None), ("ilegivel", 2), (3, 3), (-1, 6)])
def test_divisao_que_nao_soma_o_total_fica_vazia(divisao: tuple[Any, Any]) -> None:
    assert ler(Pagina(alfa=ok(5, *divisao)), "alfa") == [Leitura("alfa", 5)]


@pytest.mark.parametrize(
    ("resposta", "falha"),
    [
        (ok(None), "total_ausente"),
        (ok("ilegivel"), "total_ilegivel"),
        (ok(-1), "total_ilegivel"),
        (ok(1.5), "total_ilegivel"),
        (ok(True), "total_ilegivel"),
        (ok(2**31), "total_ilegivel"),
        ({"status": 200, "erro": "formato_novo"}, "formato_novo"),
        ({"status": 500}, "erro_portal"),
        ({"status": 503}, "erro_portal"),
        ({"status": 404}, "erro_portal"),
        ({"erro": "tempo_esgotado"}, "tempo_esgotado"),
        ({"erro": "erro_portal"}, "erro_portal"),
        (None, "formato_novo"),
        (PlaywrightTimeout("alfa"), "tempo_esgotado"),
        (PlaywrightError("alfa"), "erro_portal"),
    ],
)
def test_falha_tem_codigo_nunca_zero_e_as_outras_seguem(resposta: Any, falha: str) -> None:
    pagina = Pagina(alfa=resposta)
    assert ler(pagina, "alfa", "beta") == [
        Leitura("alfa", falha=falha),
        Leitura("beta", 5, 3, 2),
    ]


def test_zero_so_quando_o_portal_responde_zero() -> None:
    assert ler(Pagina(alfa=ok(0, 0, 0)), "alfa") == [Leitura("alfa", 0, 0, 0)]


@pytest.mark.parametrize(
    ("status", "falha"),
    [(401, "navegador_sem_login"), (403, "navegador_sem_login"), (429, "excesso_de_consultas")],
)
def test_sessao_ou_limite_do_portal_encerra_a_rodada(status: int, falha: str) -> None:
    pagina = Pagina(beta={"status": status})
    leituras = ler(pagina, "alfa", "beta", "gama")
    assert pagina.lidas == ["alfa", "beta"]
    assert leituras == [
        Leitura("alfa", 5, 3, 2),
        Leitura("beta", falha=falha),
        Leitura("gama", falha=falha),
    ]


def test_tres_falhas_seguidas_encerram_a_rodada() -> None:
    fora = {"status": 500}
    pagina = Pagina(a=fora, b=fora, d=fora, e=fora, f=fora)
    leituras = ler(pagina, *"abcdefgh")
    assert pagina.lidas == list("abcdef")  # o acerto em "c" recomeça a conta
    assert [x.falha for x in leituras[6:]] == ["erro_portal", "erro_portal"]


JAN = date(2026, 1, 1)


@pytest.mark.parametrize(
    ("status", "pedidos", "falha"),
    [
        (401, 1, "navegador_sem_login"),
        (403, 1, "navegador_sem_login"),
        (429, 1, "excesso_de_consultas"),
        (500, 3, "erro_portal"),  # duas falhas em janeiro e a terceira em fevereiro
    ],
)
def test_encerramento_vale_para_os_meses_seguintes(status: int, pedidos: int, falha: str) -> None:
    fora = {"status": status}
    pagina: Any = Pagina(alfa=fora, beta=fora)
    lidos = ler_cotacoes(pagina, iter(["alfa", "beta"]), [JAN, MES], HOJE, {})
    assert len(pagina.lidas) == pedidos
    assert lidos == {m: [Leitura(s, falha=falha) for s in ("alfa", "beta")] for m in (JAN, MES)}


def test_teto_vale_para_a_carga_inteira() -> None:
    pagina: Any = Pagina()
    lidos = ler_cotacoes(pagina, ["alfa", "beta"], [JAN, MES], HOJE, {}, teto=3)
    assert [(p["partner"], p["created_from"]) for p in pagina.passos if isinstance(p, dict)] == [
        ("alfa", "2026-01-01"),
        ("beta", "2026-01-01"),
        ("alfa", "2026-02-01"),
    ]
    assert pagina.passos.count(cotacoes.PAUSA_MS) == 2  # a pausa vale também entre os meses
    assert lidos[MES] == [Leitura("alfa", 5, 3, 2), Leitura("beta", falha="teto_da_rodada")]


def test_carga_repetida_chega_as_ultimas_e_termina_mesmo_acima_do_teto() -> None:
    lidas: dict[tuple[date, str], datetime] = {}
    pedidos = []
    for dia in (1, 2, 3):
        pagina: Any = Pagina()
        lidos = ler_cotacoes(pagina, "abc", [JAN, MES], HOJE, lidas, teto=4)
        pedidos.append(
            [(p["created_from"][5:7], p["partner"]) for p in pagina.passos if isinstance(p, dict)]
        )
        for mes, leituras in lidos.items():
            for li in leituras:
                assert li.falha in (None, "teto_da_rodada")
                # Quem já tem leitura boa não vira falha por não caber na carga.
                assert not (li.falha and (mes, li.slug) in lidas)
                if not li.falha:
                    lidas[mes, li.slug] = datetime(2026, 3, dia, tzinfo=UTC)
    jan, fev = ([(mes, s) for s in "abc"] for mes in ("01", "02"))
    assert pedidos == [
        [*jan, fev[0]],
        [fev[1], fev[2], jan[0], jan[1]],  # primeiro as que faltam
        [jan[2], fev[0], jan[0], jan[1]],  # depois as lidas há mais tempo
    ]


@pytest.mark.parametrize("ruins", [(0, 1, 2), (3, 9, 15), (17, 18, 19)])
@pytest.mark.parametrize("teto", [15, 40])
def test_corretoras_que_sempre_falham_nao_impedem_as_outras(
    ruins: tuple[int, ...], teto: int
) -> None:
    slugs = [f"c{n:02}" for n in range(20)]
    falham = {slugs[n] for n in ruins}
    boa = next(s for s in slugs if s not in falham)
    lidas = {(MES, boa): datetime(2026, 3, 1, tzinfo=UTC)}
    vistas: set[str] = set()
    for dia in range(2, 8):
        pagina: Any = Pagina(**{s: {"status": 500} for s in falham})
        for li in ler_cotacoes(pagina, slugs, [MES], HOJE, lidas, teto=teto)[MES]:
            if li.falha:
                assert li.slug in falham or li.falha == "teto_da_rodada"
            else:
                lidas[MES, li.slug] = datetime(2026, 3, dia, tzinfo=UTC)
                vistas.add(li.slug)
    assert vistas == set(slugs) - falham


def test_sessao_vencida_marca_falha_ate_em_quem_ja_foi_lida() -> None:
    lidas = {(MES, "alfa"): datetime(2026, 3, 1, tzinfo=UTC)}
    pagina: Any = Pagina(beta={"status": 401})
    falha = "navegador_sem_login"
    assert ler_cotacoes(pagina, ["alfa", "beta"], [MES], HOJE, lidas) == {
        MES: [Leitura("beta", falha=falha), Leitura("alfa", falha=falha)]
    }


def test_a_corretora_nao_aparece_no_repr() -> None:
    assert "alfa" not in repr(ler(Pagina(alfa=PlaywrightError("alfa")), "alfa"))


@pytest.mark.parametrize(
    ("emitidas", "cotadas", "incompleto", "pontos_base"),
    [
        (1, 8, False, 1250),
        (2, 3, False, 6667),
        (0, 8, False, 0),  # cotou e não emitiu: aqui o 0% é verdadeiro
        (3, 2, False, 15000),  # a apólice pode vir de cotação de outro mês
        (0, 0, False, None),
        (4, 0, False, None),
        (4, None, False, None),
        (1, 8, True, None),
        (0, 8, True, None),
    ],
)
def test_conversao(
    emitidas: int, cotadas: int | None, incompleto: bool, pontos_base: int | None
) -> None:
    assert conversao(emitidas, cotadas, incompleto=incompleto) == pontos_base


def test_regra_diz_que_e_sobre_cotacoes_e_nao_liga_a_apolice() -> None:
    for trecho in ("sobre cotações", "repetição", "não liga"):
        assert trecho in REGRA_CONVERSAO


class ApiCotacoes:
    def __init__(self) -> None:
        self.cotacoes: list[dict[str, Any]] = []
        self.brokerages: list[dict[str, Any]] = []
        self.pedidos: list[tuple[str, dict[str, str]]] = []
        self.status_cotacoes: dict[int, int] = {}
        self.status_brokerages: dict[int, int] = {}
        self.total_cotacoes_pagina_2: int | None = None
        self.cortar_cotacoes_pagina_2 = False
        self.cortar_has_more_pagina_1 = False
        self.cortar_brokerages_pagina_2 = False
        self.formato_errado_cotacoes = False
        self.formato_errado_brokerages = False
        self.meta_divisao = (99, 99)
        self.summary_divisao = (3, 2)

    def responder(self, rota: Route) -> None:
        url = urlsplit(rota.request.url)
        if url.hostname == "assessorias.justos.com.br":
            rota.fulfill(content_type="text/html", body="<p>Cotações</p>")
            return
        if url.hostname != "api.justos.com.br":
            rota.abort()
            return
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.pedidos.append((url.path, q))
        pagina = int(q.get("page", "1"))
        per_page = int(q.get("per_page", "100"))
        if url.path == "/consulting/cotacoes":
            if status := self.status_cotacoes.get(pagina):
                rota.fulfill(status=status, headers={"access-control-allow-origin": "*"}, body="{}")
                return
            if self.formato_errado_cotacoes:
                rota.fulfill(
                    headers={"access-control-allow-origin": "*"},
                    content_type="application/json",
                    body=json.dumps({"data": [{"partner": {"slug": "a"}}], "meta": {"total": 1}}),
                )
                return
            if "partner" in q:
                itens = [i for i in self.cotacoes if i["partner"]["slug"] == q["partner"]]
                total = len(itens)
                corpo: dict[str, Any] = {
                    "data": itens[:per_page],
                    "meta": {
                        "page": pagina,
                        "per_page": per_page,
                        "has_more": total > per_page,
                        "total": total,
                        "monthly": self.meta_divisao[0],
                        "annual": self.meta_divisao[1],
                    },
                    "summary": {
                        "by_policy_type": {
                            "monthly": self.summary_divisao[0],
                            "annual": self.summary_divisao[1],
                        }
                    },
                }
            else:
                dados = self.cotacoes[(pagina - 1) * per_page : pagina * per_page]
                if self.cortar_cotacoes_pagina_2 and pagina == 2:
                    dados = []
                total = (
                    self.total_cotacoes_pagina_2
                    if pagina == 2 and self.total_cotacoes_pagina_2 is not None
                    else len(self.cotacoes)
                )
                has_more = (
                    False
                    if self.cortar_has_more_pagina_1 and pagina == 1
                    else pagina * per_page < total
                )
                corpo = {
                    "data": dados,
                    "meta": {
                        "page": pagina,
                        "per_page": per_page,
                        "has_more": has_more,
                        "total": total,
                    },
                    "summary": {
                        "by_policy_type": {
                            "monthly": self.summary_divisao[0],
                            "annual": self.summary_divisao[1],
                        }
                    },
                }
            rota.fulfill(
                headers={"access-control-allow-origin": "*"},
                content_type="application/json",
                body=json.dumps(corpo),
            )
            return
        if url.path == "/consulting/brokerages":
            if status := self.status_brokerages.get(pagina):
                rota.fulfill(status=status, headers={"access-control-allow-origin": "*"}, body="{}")
                return
            if self.formato_errado_brokerages:
                rota.fulfill(
                    headers={"access-control-allow-origin": "*"},
                    content_type="application/json",
                    body=json.dumps({"data": [{"legal_name": "Alfa"}], "meta": {"total": 1}}),
                )
                return
            dados = self.brokerages[(pagina - 1) * per_page : pagina * per_page]
            if self.cortar_brokerages_pagina_2 and pagina == 2:
                dados = []
            corpo = {
                "data": dados,
                "meta": {"page": pagina, "per_page": per_page, "total": len(self.brokerages)},
            }
            rota.fulfill(
                headers={"access-control-allow-origin": "*"},
                content_type="application/json",
                body=json.dumps(corpo),
            )


@pytest.fixture(scope="module")
def navegador() -> Iterator[Browser]:
    with sync_playwright() as pw:
        try:
            nav = pw.chromium.launch(headless=True)
        except Exception:
            pytest.skip("chromium indisponível")
        yield nav
        nav.close()


@pytest.fixture
def api_cotacoes() -> ApiCotacoes:
    return ApiCotacoes()


@pytest.fixture
def pagina_cotacoes(navegador: Browser, api_cotacoes: ApiCotacoes) -> Iterator[Page]:
    contexto = navegador.new_context()
    contexto.route("**/*", api_cotacoes.responder)
    pg = contexto.new_page()
    pg.goto("https://assessorias.justos.com.br/relatorios")
    pg.evaluate("localStorage.setItem('token', 'token-ficticio')")
    yield pg
    contexto.close()


def _cotacao(slug: str, razao: str | None) -> dict[str, Any]:
    return {
        "id": f"id-{slug}",
        "partner": {"slug": slug, "legal_name": razao},
        "customer": {"name": "Segurado Sigiloso", "cpf": "12345678909"},
        "vehicle": {"plate": "ABC1D23"},
        "broker": {"email": "sigilo@exemplo.test"},
    }


def test_divisao_vem_do_summary_nao_do_meta(
    pagina_cotacoes: Page, api_cotacoes: ApiCotacoes
) -> None:
    assert "shortcut" not in cotacoes._LER_TOTAL
    api_cotacoes.cotacoes = [_cotacao("alfa", "Alfa Ltda") for _ in range(5)]
    api_cotacoes.meta_divisao = (99, 99)
    api_cotacoes.summary_divisao = (3, 2)
    assert ler_cotacoes(pagina_cotacoes, ["alfa"], [MES], HOJE, {})[MES] == [
        Leitura("alfa", 5, 3, 2)
    ]


def test_descobrir_percorre_duas_paginas_com_pausa_e_sem_dado_pessoal(
    pagina_cotacoes: Page, api_cotacoes: ApiCotacoes
) -> None:
    cnpj_1 = "11222333000181"
    cpf_pf = "12345678909"
    api_cotacoes.cotacoes = [_cotacao("alfa", "Alfa Seguros Ltda") for _ in range(104)] + [
        _cotacao("pf-1", "Corretora PF")
    ]
    api_cotacoes.brokerages = [
        {"legal_name": f"Outra {n} Ltda", "cpf_cnpj": f"{n:014d}"} for n in range(103)
    ] + [
        {"legal_name": "Alfa Seguros Ltda", "cpf_cnpj": cnpj_1},
        {"legal_name": "Corretora PF", "cpf_cnpj": cpf_pf},
    ]
    pares = descobrir(pagina_cotacoes, date(2026, 2, 1), date(2026, 2, 28), pausa_ms=10)
    assert pares == [("alfa", cnpj_1), ("pf-1", "pf")]
    texto = json.dumps(pares, ensure_ascii=False)
    for proibido in ("Segurado", "12345678909", "ABC1D23", "sigilo@", "Alfa Seguros"):
        assert proibido not in texto
    assert api_cotacoes.pedidos == [
        (
            "/consulting/cotacoes",
            {
                "created_from": "2026-02-01",
                "created_to": "2026-02-28",
                "page": "1",
                "per_page": "100",
                "with_total": "true",
            },
        ),
        (
            "/consulting/cotacoes",
            {
                "created_from": "2026-02-01",
                "created_to": "2026-02-28",
                "page": "2",
                "per_page": "100",
                "with_total": "true",
            },
        ),
        ("/consulting/brokerages", {"page": "1", "per_page": "100"}),
        ("/consulting/brokerages", {"page": "2", "per_page": "100"}),
    ]


def test_descobrir_razao_social_repetida_devolve_um_par_por_documento(
    pagina_cotacoes: Page, api_cotacoes: ApiCotacoes
) -> None:
    cnpj_a, cnpj_b = "11222333000181", "00000000000191"
    api_cotacoes.cotacoes = [_cotacao("repetida", "Mesma Razao Ltda")]
    api_cotacoes.brokerages = [
        {"legal_name": "Mesma Razao Ltda", "cpf_cnpj": cnpj_a},
        {"legal_name": "Mesma Razao Ltda", "cpf_cnpj": cnpj_b},
    ]
    pares = descobrir(pagina_cotacoes, date(2026, 2, 1), date(2026, 2, 28), pausa_ms=0)
    assert set(pares) == {("repetida", cnpj_a), ("repetida", cnpj_b)}
    assert _ligar(pares) == {"repetida": (None, "mais_de_um_documento")}


def test_descobrir_sem_correspondencia_devolve_documento_nulo(
    pagina_cotacoes: Page, api_cotacoes: ApiCotacoes
) -> None:
    api_cotacoes.cotacoes = [_cotacao("perdida", "Sem Correspondencia Ltda")]
    api_cotacoes.brokerages = [{"legal_name": "Outra Ltda", "cpf_cnpj": "11222333000181"}]
    pares = descobrir(pagina_cotacoes, date(2026, 2, 1), date(2026, 2, 28), pausa_ms=0)
    assert pares == [("perdida", None)]
    assert _ligar(pares) == {}


def test_descobrir_pagina_faltando_ou_formato_novo_falha_sem_lista_parcial(
    pagina_cotacoes: Page, api_cotacoes: ApiCotacoes
) -> None:
    api_cotacoes.cotacoes = [_cotacao("alfa", "Alfa Ltda") for _ in range(101)]
    api_cotacoes.brokerages = [{"legal_name": "Alfa Ltda", "cpf_cnpj": "11222333000181"}]

    api_cotacoes.cortar_cotacoes_pagina_2 = True
    with pytest.raises(FalhaLista, match="^paginacao_incompleta$"):
        descobrir(pagina_cotacoes, date(2026, 2, 1), date(2026, 2, 28), pausa_ms=0)

    api_cotacoes.cortar_cotacoes_pagina_2 = False
    api_cotacoes.cortar_has_more_pagina_1 = True
    with pytest.raises(FalhaLista, match="^paginacao_incompleta$"):
        descobrir(pagina_cotacoes, date(2026, 2, 1), date(2026, 2, 28), pausa_ms=0)

    api_cotacoes.cortar_has_more_pagina_1 = False
    api_cotacoes.formato_errado_cotacoes = True
    with pytest.raises(FalhaLista, match="^formato_novo$"):
        descobrir(pagina_cotacoes, date(2026, 2, 1), date(2026, 2, 28), pausa_ms=0)

    api_cotacoes.formato_errado_cotacoes = False
    api_cotacoes.cotacoes = [_cotacao("alfa", "Alfa Ltda")]
    api_cotacoes.brokerages = [
        {"legal_name": f"B {n}", "cpf_cnpj": "11222333000181"} for n in range(101)
    ]
    api_cotacoes.cortar_brokerages_pagina_2 = True
    with pytest.raises(FalhaLista, match="^paginacao_incompleta$"):
        descobrir(pagina_cotacoes, date(2026, 2, 1), date(2026, 2, 28), pausa_ms=0)

    api_cotacoes.cortar_brokerages_pagina_2 = False
    api_cotacoes.status_brokerages = {1: 429}
    with pytest.raises(FalhaLista, match="^excesso_de_consultas$"):
        descobrir(pagina_cotacoes, date(2026, 2, 1), date(2026, 2, 28), pausa_ms=0)
