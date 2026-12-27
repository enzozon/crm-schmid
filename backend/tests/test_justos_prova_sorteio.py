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
        self,
        dia: date,
        estornos: Estornos,
        situacao: Any,
        parcelas: int = PARCELAS,
        ilegivel: bool = False,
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
            Extrato(m, x, len(x), sum((li.premio for li in x), Decimal(0)), Decimal(0), True,
                    "linhas_faltando" if ilegivel and m == DEZ else None)
            for m in meses_ate(dia)
            for x in [linhas if m == DEZ else []]
        ]  # fmt: skip
        conhecidas = {"a": VENDA.date()} if self.banco.apolice else {}
        apolices._conciliar(
            self.banco, TENANT, b"x" * 32, extratos,  # type: ignore[arg-type]
            apurar(extratos, dia, self.abertura, conhecidas), {"a": situacao}, agora,
            self.abertura, ilegivel,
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


def sortear_virada(
    semente: int, sequencias: int, parcelas: int, mudancas: list[int], falha: float
) -> Counter[str]:
    """Estornos de 20 e 50 que somem, voltam e trocam de valor em volta da virada. O cálculo erra
    alguns totais de janeiro. Conta as sequências erradas; as erradas que a conferência calou no dia
    do erro; e as certas avisadas à toa. `falha` é a chance de dezembro, já fechado, vir ilegível,
    com qualquer estorno dentro."""
    r = random.Random(semente)
    saida: Counter[str] = Counter()
    for _ in range(sequencias):
        with pytest.MonkeyPatch.context() as mp:
            p, estornos = Portal(mp), Estornos()
            p.coletar(date(2026, 12, 20), {}, "ativa", parcelas)
            vistos: list[Any] = []
            presos = dict.fromkeys(range(1, parcelas + 1), VALOR)  # o que dezembro guarda
            errada = calada = avisada = False
            for n in range(12):
                dia = date(2026, 12, 29) + timedelta(n)
                if n == 6:
                    p.abertura = JAN
                ilegivel = p.abertura == JAN and r.random() < falha
                if ilegivel:
                    lidos = {k: r.choice([0, 20, VALOR]) for k in presos}
                else:
                    for k in r.sample(range(1, parcelas + 1), r.choice(mudancas)):
                        outros = [x for x in (0, 20, VALOR) if x != estornos.get(k, 0)]
                        estornos = estornos | {k: r.choice(outros)}
                    lidos = estornos
                lidos = {k: x for k, x in lidos.items() if x}
                saiu = p.coletar(dia, lidos, "cancelada", parcelas, ilegivel)
                linhas = Counter((k, Decimal(-x)) for k, x in lidos.items())
                vistos.append((dia, linhas, ilegivel))
                if date(2026, 12, 31) <= dia < date(2027, 1, 4):
                    presos = {k: min(x, lidos.get(k, 0)) for k, x in presos.items()}
                if p.abertura == DEZ:
                    continue
                dezembro, janeiro = (
                    sum(x for d, x in saiu.items() if (d >= JAN) is lado) for lado in (False, True)
                )
                assert dezembro == sum(presos.values()) * 100
                sobras = {k: estornos.get(k, 0) - x for k, x in presos.items()}
                # Com estorno preso que sumiu, o novo pode ou não ter tomado o lugar dele.
                maximo = sum(max(0, x) for x in sobras.values()) * 100
                minimo = max(0, sum(sobras.values())) * 100
                avisou = conferencia._meses_instaveis(vistos, p.banco.dias, p.abertura) == {JAN}
                errou = not minimo <= janeiro <= maximo
                errada, avisada = errada or errou, avisada or avisou
                calada = calada or (errou and not avisou)
        saida["erradas"] += errada
        saida["caladas"] += calada
        saida["avisadas_a_toa"] += avisada and not errada
    return saida


@pytest.mark.parametrize(
    ("parcelas", "mudancas", "falha", "erradas"),
    [
        (2, [0, 1, 1, 2], 0, 3),
        (3, [0, 1, 1, 2], 0, 5),
        (2, [0, 0, 1], 0, 0),
        (3, [0, 1, 1, 2], 0.3, 1),
        (3, [0, 0, 1], 0.3, 1),
    ],
)
def test_sorteio_todo_total_errado_de_janeiro_sai_como_estorno_instavel(
    parcelas: int, mudancas: list[int], falha: float, erradas: int
) -> None:
    contagem = sortear_virada(7, 300, parcelas, mudancas, falha)
    assert contagem["caladas"] == 0 and contagem["erradas"] >= erradas


def test_estorno_que_volta_com_outro_valor_e_estorno_instavel() -> None:
    """A parcela caiu e subiu sem repetir o número. O que falta só no mês ilegível não sumiu, salvo
    se depois um estorno cai de verdade: aí o cálculo pode errar o dia dele, mesmo sem volta."""
    fim = date(2026, 12, 31)

    def instavel(*coletas: Estornos | None, ilegivel: int = -1) -> bool:
        vistos = [
            (
                fim + timedelta(4 * bool(n) + n),
                Counter((k, Decimal(-x)) for k, x in (e or {}).items()),
                n == ilegivel,
            )
            for n, e in enumerate(coletas)
        ]
        return conferencia._meses_instaveis(vistos, [fim], JAN) == {JAN}

    assert instavel({1: 20}, {2: 50}, {1: 50, 2: 20}, {1: 50})
    assert not instavel({1: 20}, {1: 50}, {1: 50, 2: 20})  # só subiu
    assert instavel({1: 50}, {1: 50, 2: 20, 3: 20}, {1: 20, 2: 20, 3: 50}, {1: 20})  # trocou
    ambos = {1: 50, 2: 50}
    assert instavel(ambos, {2: 50}, {1: 20, 2: 50})  # voltou com menos, sem troca
    assert not instavel({1: 20}, {1: 50, 2: 50}, {1: 20, 2: 50})  # só subiu e depois caiu
    assert not instavel(ambos, {2: 50}, ambos, ilegivel=1)
    assert instavel(ambos, {}, ambos, {2: 50}, ilegivel=1)
    assert instavel(ambos, ambos, {2: 50}, ilegivel=1)
    assert not instavel(ambos, ambos, {2: 50})


def test_devolvidos_na_borda_do_mes_lancado_a_mao() -> None:
    fev, mar = date(2027, 2, 1), date(2027, 3, 1)
    # O desconto zera dentro do próprio mês instável: o que veio depois ainda conta.
    dias = {date(2027, 1, 5): 50, date(2027, 1, 10): -50, date(2027, 1, 20): 50}
    dias[date(2027, 2, 10)] = -50
    assert conferencia._devolvidos(dias, {JAN}, fev) == {fev}
    # Mês já fechado não volta a ser segurado.
    assert conferencia._devolvidos(dias, {JAN}, mar) == set()


def test_reativados_so_conta_o_mes_lancado_no_mesmo_cancelamento() -> None:
    fev, mar = date(2027, 2, 1), date(2027, 3, 1)
    fim, fev_10 = date(2026, 12, 31), date(2027, 2, 10)
    assert conferencia._reativados({fim: False, fev_10: True}, {JAN}, fev) == {fev}
    assert conferencia._reativados({fim: False, fev_10: True}, {JAN}, mar) == set()  # já fechado
    assert conferencia._reativados({fim: False, fev_10: True}, {mar}, fev) == set()
    # Reativada e cancelada de novo dentro do mês lançado: o cancelamento novo também está nele.
    dias = {fim: False, date(2027, 1, 10): True, date(2027, 1, 20): False, fev_10: True}
    assert conferencia._reativados(dias, {JAN}, fev) == {fev}
    # Cancelada de novo só depois dele: a segunda reativação não devolve nada do que foi lançado.
    dias = {fim: False, date(2027, 1, 10): True, date(2027, 2, 5): False, fev_10: True}
    assert conferencia._reativados(dias, {JAN}, fev) == set()
