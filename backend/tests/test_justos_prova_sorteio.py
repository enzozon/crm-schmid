"""Sorteio do desconto da Justos (spec 052, #557) contra a conta simples escrita aqui. Banco e
arquivos em memória, só dados fictícios."""

import random
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import accumulate
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from app.justos import apolices, conferencia, prova
from app.justos.coletor import FUSO, Extrato, Linha, apurar, meses_ate

DEZ, JAN = date(2026, 12, 1), date(2027, 1, 1)
VENDA = datetime(2026, 12, 10, 12, tzinfo=FUSO)
PARCELAS, VALOR, TENANT = 3, 50, UUID(int=1)
Estornos = dict[int, int]  # parcela e valor


class Banco:
    """Só as consultas de `_conciliar`."""

    def __init__(self) -> None:
        self.apolice: dict[str, Any] = {}
        self.dias: dict[date, int] = defaultdict(int)
        self.provas: list[Any] = []

    def execute(self, comando: Any, p: Any) -> Any:
        sql = " ".join(str(comando).split())
        if sql.startswith("SELECT a.codigo"):
            dias = {str(d): x for d, x in self.dias.items()}
            return [SimpleNamespace(**self.apolice, dias=dias)] if self.apolice else []
        if sql.startswith("SELECT lida_em"):
            return self.provas
        if sql.startswith("INSERT INTO justos_apolices AS a"):
            [li] = p
            self.apolice = {
                "codigo": li["c"],
                "emissao": li["d"],
                "parcelas_originais": li["p"],
                "emitido_centavos": li["e"],
                "a_conferir": li["a"],
                "diferenca_regra": li["dr"],
                "conferida_em": li["f"],
            }
        elif sql.startswith("INSERT INTO justos_apolices_movimentos"):
            for li in p:
                self.dias[li["d"]] += li["v"]
        else:
            assert sql.startswith("UPDATE justos_apolices SET a_conferir='fora_do_extrato'")
        return None


class Portal:
    def __init__(self, mp: pytest.MonkeyPatch) -> None:
        self.banco, self.arquivos, self.abertura = Banco(), {}, DEZ  # type: ignore[var-annotated]
        mp.setattr(prova, "ler", lambda _, sha256: self.arquivos.get(sha256))

    def coletar(
        self, dia: date, estornos: Estornos, situacao: Any, parcelas: int = PARCELAS
    ) -> dict[date, int]:
        agora = datetime(dia.year, dia.month, dia.day, 8, tzinfo=FUSO)
        linhas = [
            Linha("annual", "a", Decimal(x), None, VENDA.date(), VENDA, (n, parcelas), None)
            for n, x in [
                *((n + 1, VALOR) for n in range(parcelas)),
                *((n, -x) for n, x in estornos.items()),
            ]
        ]
        extratos = [
            Extrato(m, x, len(x), sum((li.premio for li in x), Decimal(0)), Decimal(0), True)
            for m in meses_ate(dia)
            for x in [linhas if m == DEZ else []]
        ]
        conhecidas = {"a": VENDA.date()} if self.banco.apolice else {}
        apolices._conciliar(
            self.banco, TENANT, b"x" * 32, extratos,  # type: ignore[arg-type]
            apurar(extratos, dia, self.abertura, conhecidas), {"a": situacao}, agora,
            self.abertura, False,
        )  # fmt: skip
        for e in extratos:
            nome = f"{agora}:{e.mes}"
            self.arquivos[nome] = prova.conteudo(e, None, b"x" * 32, TENANT, {})
            self.banco.provas.append(SimpleNamespace(lida_em=agora, mes=e.mes, sha256=nome))
        return {d: x for d, x in self.banco.dias.items() if x}


def conta_simples(historia: list[tuple[date, Estornos | None]]) -> dict[date, int]:
    """O desconto de cada dia com tudo aberto. De cada estorno vale o menor valor daquele dia até
    hoje ou até a reativação (None), que devolve no dia dela o que estava descontado."""
    saida: dict[date, int] = {}
    trechos: list[list[tuple[date, Estornos | None]]] = [[]]
    for coleta in historia:
        trechos[-1].append(coleta)
        if coleta[1] is None:
            trechos.append([])
    for trecho in trechos:
        antes = 0
        vistos = [e for _, e in trecho if e is not None]
        for i, (dia, estornos) in enumerate(trecho):
            total = 0
            if estornos is not None:
                total = sum(min(e.get(n, 0) for e in vistos[i:]) for n in estornos) * 100
            saida[dia] = total - antes
            antes = total
    return {d: x for d, x in saida.items() if x}


def sortear(r: random.Random, estornos: Estornos, dia: date) -> tuple[Estornos, Any]:
    """Some, volta, cresce ou diminui; às vezes a apólice é reativada."""
    novos = dict(estornos)
    for _ in range(r.choice([0, 1, 1, 2])):
        parcela = r.randint(1, PARCELAS)
        if valor := r.choice([0, 0, 20, VALOR, VALOR]):
            novos[parcela] = valor
        else:
            novos.pop(parcela, None)
    return novos, "ativa" if r.random() < 0.15 else "cancelada"


def test_sorteio_com_o_mes_aberto_e_igual_a_conta_simples() -> None:
    r = random.Random(557)
    viu: set[str] = set()
    for _ in range(400):
        with pytest.MonkeyPatch.context() as mp:
            p, historia, estornos = Portal(mp), [], {}  # type: ignore[var-annotated]
            p.coletar(date(2026, 12, 20), {}, "ativa")
            for n in range(9):
                dia = date(2026, 12, 27) + timedelta(n)
                antes, (estornos, situacao) = estornos, sortear(r, estornos, dia)
                historia.append((dia, estornos if situacao == "cancelada" else None))
                assert p.coletar(dia, estornos, situacao) == conta_simples(historia), historia
                sumidos = {k for _, e in historia[:-1] if e for k in e} - antes.keys()
                viu |= {situacao}
                viu |= {"voltou"} if sumidos & estornos.keys() else set()
                viu |= {"cresceu"} if any(x > antes.get(k, x) for k, x in estornos.items()) else viu
    assert viu == {"ativa", "cancelada", "voltou", "cresceu"}


def test_sorteio_com_a_virada_nunca_muda_mes_fechado() -> None:
    r = random.Random(558)
    for _ in range(400):
        with pytest.MonkeyPatch.context() as mp:
            p, estornos, antes = Portal(mp), {}, {}  # type: ignore[var-annotated]
            p.coletar(date(2026, 12, 20), {}, "ativa")
            reativada = False  # com dezembro fechado: nada dele segue descontado
            for n in range(12):
                dia = date(2026, 12, 29) + timedelta(n)
                estornos, situacao = sortear(r, estornos, dia)
                if n == 6:
                    p.abertura = JAN
                dias = p.coletar(dia, estornos, situacao)
                if p.abertura == JAN:
                    assert {d: x for d, x in dias.items() if d < JAN} == {
                        d: x for d, x in antes.items() if d < JAN
                    }
                total, provado = sum(dias.values()), sum(estornos.values()) * 100
                saldos = list(accumulate(x for _, x in sorted(dias.items())))
                assert all(0 <= x <= PARCELAS * VALOR * 100 for x in saldos)
                if situacao == "ativa":
                    assert total == 0
                    reativada = p.abertura == JAN
                else:  # só o que ficou preso em mês fechado passa do provado
                    preso = sum(x for d, x in dias.items() if d < p.abertura)
                    assert provado <= total <= provado + (0 if reativada else preso)
                antes = dias


def test_sorteio_com_a_virada_estornos_que_somem_e_voltam_sao_iguais_a_conta_simples() -> None:
    """Até a virada só entra estorno. Depois os de dezembro somem e voltam juntos, e os de janeiro
    vêm e vão. Fora daqui: os de dezembro sumindo em parte, ou estorno que já sumia antes."""
    r = random.Random(559)
    viu: set[str] = set()
    for _ in range(200):
        with pytest.MonkeyPatch.context() as mp:
            p, estornos = Portal(mp), Estornos()
            historia: list[tuple[date, Estornos | None]] = []
            de_dezembro: set[int] = set()
            fechado: dict[date, int] = {}
            p.coletar(date(2026, 12, 20), {}, "ativa")
            for n in range(12):
                dia, antes = date(2026, 12, 29) + timedelta(n), estornos
                if dia == date(2027, 1, 4):
                    p.abertura = JAN
                    fechado = {d: x for d, x in conta_simples(historia).items() if d < JAN}
                    de_dezembro = {k for d, e in historia if d < JAN for k in e or ()}
                chance = 0.12 if p.abertura == DEZ else 0.6
                ficam = antes.keys() if p.abertura == DEZ else de_dezembro
                sorteados = [k for k in range(1, PARCELAS + 1) if k in ficam or r.random() < chance]
                somem = p.abertura == JAN and r.random() < 0.3
                estornos = {} if somem else dict.fromkeys(sorteados, VALOR)
                historia.append((dia, estornos))
                de_janeiro: list[tuple[date, Estornos | None]] = [
                    (d, {k: x for k, x in (e or {}).items() if k not in de_dezembro})
                    for d, e in historia
                ]
                certo = fechado | conta_simples(de_janeiro)
                assert p.coletar(dia, estornos, "cancelada") == certo, historia
                if de_dezembro and antes and not estornos:
                    viu.add("sumiram")
                if de_dezembro and estornos and not antes:
                    viu.add("voltaram")
    assert viu == {"sumiram", "voltaram"}


@pytest.mark.parametrize(("parcelas", "minimo"), [(2, 3), (3, 10)])
def test_sorteio_todo_total_errado_de_janeiro_sai_como_estorno_instavel(
    parcelas: int, minimo: int
) -> None:
    """Estornos que somem e voltam à vontade em volta da virada: o cálculo erra alguns totais, e a
    conferência tem de avisar em todos eles, no dia do erro. A conta simples não julga a coleta em
    que some estorno preso em dezembro e entra outro: a sequência para ali."""
    r = random.Random(7)
    erradas = 0
    for _ in range(300):
        estornos, sequencia = Estornos(), []
        for _ in range(12):
            estornos = dict(estornos)
            for k in r.sample(range(1, parcelas + 1), r.choice([0, 1, 1, 2])):
                if not estornos.pop(k, 0):
                    estornos[k] = VALOR
            sequencia.append(estornos)
        with pytest.MonkeyPatch.context() as mp:
            p = Portal(mp)
            p.coletar(date(2026, 12, 20), {}, "ativa", parcelas)
            historia: list[tuple[date, Estornos | None]] = []
            fechado: dict[date, int] = {}
            presos: set[int] = set()
            antes, errada = Estornos(), False
            for n, estornos in enumerate(sequencia):
                dia = date(2026, 12, 29) + timedelta(n)
                if n == 6:
                    p.abertura = JAN
                    fechado = {d: x for d, x in conta_simples(historia).items() if d < JAN}
                    desde = [e or {} for d, e in historia if d >= date(2026, 12, 31)]
                    presos = set.intersection(*(set(e) for e in desde))
                if presos - estornos.keys() and estornos.keys() - antes.keys() - presos:
                    break
                historia.append((dia, estornos))
                antes = estornos
                de_janeiro: list[tuple[date, Estornos | None]] = [
                    (d, {k: x for k, x in (e or {}).items() if k not in presos})
                    for d, e in historia
                ]
                certo = fechado | conta_simples(de_janeiro)
                saiu = p.coletar(dia, estornos, "cancelada", parcelas)
                dezembro, janeiro = (
                    [sum(x for d, x in y.items() if (d >= JAN) is lado) for y in (saiu, certo)]
                    for lado in (False, True)
                )
                assert dezembro[0] == dezembro[1]
                if janeiro[0] != janeiro[1]:
                    errada = True
                    vistos = [
                        (d, Counter((k, Decimal(-x)) for k, x in (e or {}).items()))
                        for d, e in historia
                    ]
                    assert conferencia._meses_instaveis(vistos, p.banco.dias, p.abertura) == {JAN}
            erradas += errada
    assert erradas >= minimo
