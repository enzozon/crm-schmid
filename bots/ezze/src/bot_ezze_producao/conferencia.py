"""Conferência de um mês (design, seção 7.3): as respostas guardadas entram, o mês sai.

O total publicado é o do Mapa, no agrupamento por status; das consultas em Valores só se lê o
valor, e das em Quantidade só a quantidade. As corretoras vêm das propostas abertas uma a uma,
que têm que dar o mesmo total em cada dia e situação. Os erros trazem só um código.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from bot_ezze_producao.contrato_crm import CorretoraMes, DiaProducao, MesEzze, SemCorretora
from bot_ezze_producao.respostas import (
    Dia,
    ErroResposta,
    LinhaProposta,
    Mapa,
    ler_mapa,
    ler_propostas,
)

ARQUIVOS = frozenset(
    f"{origem}-{exibicao}"
    for origem in ("status", "tela")
    for exibicao in ("valores", "quantidade")
) | {"propostas"}
STATUS_CONTADO = "Emitida"  # só ela entra no total publicado
# emitida e depois cancelada: o portal a mostra na data de emissão, mas ela não é produção
STATUS_ESPERADOS = frozenset({STATUS_CONTADO, "Apólice Cancelada"})
TOLERANCIA = Decimal("0.01")  # nas somas de valor
TOLERANCIA_TELA = 1  # a tela mostra o valor sem centavos


@dataclass(frozen=True)
class _Numeros:
    valor: Decimal = Decimal(0)
    quantidade: int = 0

    def __add__(self, outro: "_Numeros") -> "_Numeros":
        return _Numeros(self.valor + outro.valor, self.quantidade + outro.quantidade)

    def __sub__(self, outro: "_Numeros") -> "_Numeros":
        return _Numeros(self.valor - outro.valor, self.quantidade - outro.quantidade)

    def __bool__(self) -> bool:
        return bool(self.valor or self.quantidade)

    def valor_sem_apolice(self) -> bool:
        return abs(self.valor) > TOLERANCIA and not self.quantidade

    def apolice_sem_valor(self) -> bool:
        return self.quantidade > 0 and abs(self.valor) <= TOLERANCIA

    def difere(self, outro: "_Numeros") -> bool:
        return abs(self.valor - outro.valor) > TOLERANCIA or self.quantidade != outro.quantidade


ZERO = _Numeros()
_PorDia = dict[date, _Numeros]


@dataclass
class _Serie:
    """O mês de um total ou de uma linha: o total informado pelo portal e o de cada dia."""

    total: _Numeros
    dias: _PorDia
    nome: str = ""

    def tem_producao(self) -> bool:
        return bool(self.total) or any(self.dias.values())

    def valor_sem_apolice(self) -> bool:
        """No mês ou num dia: é o que sobra quando a resposta de Quantidade se perde."""
        return any(n.valor_sem_apolice() for n in (self.total, *self.dias.values()))

    def dias_nao_somam(self) -> bool:
        return sum(self.dias.values(), ZERO).difere(self.total)


@dataclass
class _Visao:
    """Um agrupamento, já com Valores e Quantidade unidos por código e dia."""

    geral: _Serie
    linhas: dict[str, _Serie]


def _somar_dias(*series: _PorDia) -> _PorDia:
    soma: _PorDia = {}
    for dias in series:
        for data, numeros in dias.items():
            soma[data] = soma.get(data, ZERO) + numeros
    return soma


def _valores(dias: tuple[Dia, ...]) -> _PorDia:
    return {dia.data: _Numeros(valor=dia.valor) for dia in dias}


def _quantidades(dias: tuple[Dia, ...]) -> _PorDia:
    return {dia.data: _Numeros(quantidade=dia.quantidade) for dia in dias}


def _unir(valores: Mapa, quantidades: Mapa) -> _Visao:
    geral = _Serie(
        _Numeros(valores.valor, quantidades.quantidade),
        _somar_dias(_valores(valores.dias), _quantidades(quantidades.dias)),
    )
    partes = [
        (linha.codigo, linha.descricao, _Numeros(valor=linha.valor), _valores(linha.dias))
        for linha in valores.linhas
    ] + [
        (q.codigo, q.descricao, _Numeros(quantidade=q.quantidade), _quantidades(q.dias))
        for q in quantidades.linhas
    ]
    linhas: dict[str, _Serie] = {}
    for codigo, nome, total, dias in partes:  # Valores primeiro: o nome dele prevalece
        antes = linhas.get(codigo, _Serie(ZERO, {}))
        linhas[codigo] = _Serie(
            antes.total + total, _somar_dias(antes.dias, dias), antes.nome or nome
        )
    return _Visao(geral, linhas)


def _ler_tela(dados: bytes) -> tuple[int, list[int]]:
    corpo: object = None
    try:
        corpo = json.loads(dados)
    except (ValueError, RecursionError):
        pass  # o erro original guarda o conteúdo: o ErroResposta sai fora do except
    if isinstance(corpo, dict) and corpo.keys() == {"total", "dias"}:
        total, dias = corpo["total"], corpo["dias"]
        # `type` e não `isinstance`: booleano não é número aqui
        if type(total) is int and type(dias) is list and all(type(d) is int for d in dias):
            return total, dias
    raise ErroResposta("tela")


def _linhas_nao_somam(visao: _Visao) -> bool:
    """A soma das linhas tem que dar o total geral, no mês e em cada dia."""
    linhas = visao.linhas.values()
    somas = _somar_dias(*(linha.dias for linha in linhas))
    return sum((linha.total for linha in linhas), ZERO).difere(visao.geral.total) or any(
        somas.get(d, ZERO).difere(visao.geral.dias.get(d, ZERO))
        for d in somas.keys() | visao.geral.dias.keys()
    )


def _da_situacao(status: _Visao, situacao: str) -> _Serie:
    linhas = [s for s in status.linhas.values() if s.nome.strip() == situacao]
    return _Serie(sum((s.total for s in linhas), ZERO), _somar_dias(*(s.dias for s in linhas)))


def _somar_propostas(propostas: list[LinhaProposta]) -> _Serie:
    dias = _somar_dias(*({p.dia: _Numeros(p.valor, 1)} for p in propostas))
    return _Serie(sum(dias.values(), ZERO), dias, propostas[-1].nome or "" if propostas else "")


def _propostas_nao_conferem(status: _Visao, propostas: list[LinhaProposta]) -> bool:
    """Em cada dia e situação, as propostas abertas são tantas quantas o Mapa conta, e somam igual.

    A folga é de um centavo por apólice: o portal pode arredondar cada uma.
    """
    if {p.situacao for p in propostas} - STATUS_ESPERADOS:
        return True
    for situacao in STATUS_ESPERADOS:
        do_mapa = _da_situacao(status, situacao).dias
        abertas = _somar_propostas([p for p in propostas if p.situacao == situacao]).dias
        for dia in do_mapa.keys() | abertas.keys():
            esperado, lido = do_mapa.get(dia, ZERO), abertas.get(dia, ZERO)
            folga = TOLERANCIA * max(1, lido.quantidade)
            if esperado.quantidade != lido.quantidade or abs(esperado.valor - lido.valor) > folga:
                return True
    return False


def _tela_nao_confere(status: Mapa, tela: tuple[int, list[int]], campo: str, folga: int) -> bool:
    """A tela é a resposta arredondada, com as colunas na ordem dos dias dela."""
    total, dias = tela
    if len(dias) != len(status.dias):
        return True
    pares = [(total, getattr(status, campo))]
    pares += [
        (na_tela, getattr(dia, campo)) for na_tela, dia in zip(dias, status.dias, strict=True)
    ]
    return any(
        abs(na_tela - int(Decimal(na_resposta).to_integral_value(ROUND_HALF_UP))) > folga
        for na_tela, na_resposta in pares
    )


def _producao(dias: _PorDia) -> list[DiaProducao]:
    return [
        DiaProducao(data=data, valor=numeros.valor, quantidade=numeros.quantidade)
        for data, numeros in sorted(dias.items())
        if numeros
    ]


def montar_mes(inicio: date, fim: date, fechado: bool, arquivos: dict[str, bytes]) -> MesEzze:
    """Confere os arquivos da coleta e monta o mês, com ou sem falha de regra.

    Formato inválido lança `ErroResposta`: aí não há mês.
    """
    if arquivos.keys() != ARQUIVOS:
        raise ErroResposta("arquivos")
    mapas = {nome: ler_mapa(d) for nome, d in arquivos.items() if nome.startswith("status-")}
    propostas = ler_propostas(arquivos["propostas"])
    dias_lidos = [dia.data for mapa in mapas.values() for dia in mapa.dias]
    if any(not inicio <= dia <= fim for dia in [*dias_lidos, *(p.dia for p in propostas)]):
        raise ErroResposta("dia_fora_do_periodo")
    tela_valores = _ler_tela(arquivos["tela-valores"])
    tela_quantidade = _ler_tela(arquivos["tela-quantidade"])

    status = _unir(mapas["status-valores"], mapas["status-quantidade"])
    emitidas = _da_situacao(status, STATUS_CONTADO)
    por_codigo: dict[str | None, list[LinhaProposta]] = {}
    for proposta in propostas:
        if proposta.situacao == STATUS_CONTADO:
            por_codigo.setdefault(proposta.codigo, []).append(proposta)
    sem = _somar_propostas(por_codigo.pop(None, []))
    com = {codigo: _somar_propostas(p) for codigo, p in por_codigo.items() if codigo is not None}

    regras = {  # nesta ordem saem em `regras_falhas`
        "status_inesperado": any(
            linha.nome.strip() not in STATUS_ESPERADOS and linha.tem_producao()
            for linha in status.linhas.values()
        ),
        # com o mesmo código, uma cancelada entraria somada nas emitidas
        "status_repetido": any(
            len({linha.codigo for linha in mapa.linhas}) != len(mapa.linhas)
            for mapa in mapas.values()
        ),
        "dias_x_total": any(
            # também nas emitidas: uma cancelada no total esconderia o erro do que se publica
            # apólice sem valor, só no mês: um dia ou uma corretora pode ter uma de valor zero
            serie.valor_sem_apolice() or serie.total.apolice_sem_valor()
            for serie in (status.geral, emitidas)
        )
        or _linhas_nao_somam(status)
        or any(serie.dias_nao_somam() for serie in (status.geral, *status.linhas.values())),
        "propostas_x_total": _propostas_nao_conferem(status, propostas),
        "tela_x_resposta": _tela_nao_confere(
            mapas["status-valores"], tela_valores, "valor", TOLERANCIA_TELA
        )
        or _tela_nao_confere(mapas["status-quantidade"], tela_quantidade, "quantidade", 0),
    }
    falhas = [regra for regra, falhou in regras.items() if falhou]

    sem_corretora = None
    if sem.total.quantidade:
        sem_corretora = SemCorretora(
            valor=sem.total.valor, quantidade=sem.total.quantidade, dias=_producao(sem.dias)
        )

    avisos = {
        # pode ser um mês zerado ou o portal escondendo os dados: ele responde igual
        "sem_producao": not status.geral.tem_producao(),
        "sem_corretora": sem_corretora is not None,
        # fora do total e das corretoras
        "canceladas_fora": any(
            s.nome.strip() in STATUS_ESPERADOS - {STATUS_CONTADO} and s.tem_producao()
            for s in status.linhas.values()
        ),
    }
    return MesEzze(
        competencia=inicio,
        periodo_fim=fim,
        fechado=fechado,
        valor=emitidas.total.valor,
        quantidade=emitidas.total.quantidade,
        dias=_producao(emitidas.dias),
        corretoras=[
            CorretoraMes(
                codigo=codigo,
                nome=serie.nome,
                valor=serie.total.valor,
                quantidade=serie.total.quantidade,
                dias=_producao(serie.dias),
            )
            for codigo, serie in sorted(com.items())
        ],
        sem_corretora=sem_corretora,
        conferencia="nao_confere" if falhas else "ok",
        avisos=[aviso for aviso, vale in avisos.items() if vale],
        regras_falhas=falhas,
        respostas_sha256={n: hashlib.sha256(d).hexdigest() for n, d in sorted(arquivos.items())},
    )
