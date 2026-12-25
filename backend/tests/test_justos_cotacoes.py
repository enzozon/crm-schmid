"""Cotações da Justos por corretora e mês (#564): página falsa, só dados fictícios."""

from datetime import date
from typing import Any

import pytest

from app.justos import cotacoes
from app.justos.cotacoes import Leitura, ler_cotacoes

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
    return ler_cotacoes(pagina, slugs, opcoes.pop("mes", MES), HOJE, **opcoes)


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
