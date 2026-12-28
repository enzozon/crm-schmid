"""Conferência de um mês (design, seção 7.3): as respostas guardadas entram, o mês sai.

O número publicado é o da resposta do portal. O total vem do agrupamento por status e o
detalhe do agrupamento por corretor; das consultas em Valores só se lê o valor, e das em
Quantidade só a quantidade. Os erros trazem só um código.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from bot_ezze_producao.contrato_crm import CorretoraMes, DiaProducao, MesEzze, SemCorretora
from bot_ezze_producao.respostas import Dia, ErroResposta, Mapa, ler_mapa

ARQUIVOS = frozenset(
    f"{origem}-{exibicao}"
    for origem in ("status", "corretor", "tela")
    for exibicao in ("valores", "quantidade")
)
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
    repetido: bool  # o mesmo código duas vezes numa resposta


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
    repetido = any(
        len({linha.codigo for linha in mapa.linhas}) != len(mapa.linhas)
        for mapa in (valores, quantidades)
    )
    return _Visao(geral, linhas, repetido)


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


def _visao_vazia(status: _Visao, corretor: _Visao) -> bool:
    """Julgada por consulta: o status tem valor, ou quantidade, e nenhuma corretora tem."""
    geral = [status.geral.total, *status.geral.dias.values()]
    das_linhas = [
        n for linha in corretor.linhas.values() for n in (linha.total, *linha.dias.values())
    ]
    return (any(n.valor for n in geral) and not any(n.valor for n in das_linhas)) or (
        any(n.quantidade for n in geral) and not any(n.quantidade for n in das_linhas)
    )


def _corretor_indisponivel(status: _Visao, corretor: _Visao) -> bool:
    """Há produção e a visão por corretor vem sem linha nenhuma: este acesso não a mostra."""
    return status.geral.tem_producao() and not corretor.linhas and not corretor.geral.tem_producao()


def _so_emitidas(status: _Visao) -> _Serie:
    linhas = [s for s in status.linhas.values() if s.nome.strip() == STATUS_CONTADO]
    return _Serie(sum((s.total for s in linhas), ZERO), _somar_dias(*(s.dias for s in linhas)))


def _corretoras_nao_conferem(status: _Visao, corretor: _Visao, diferencas: list[_Numeros]) -> bool:
    """A soma das linhas tem que dar o total por corretor, e este não pode passar do de status.

    O que o status tem a mais é apólice sem corretora; valor a mais sem apólice não se explica.
    """
    return (
        _linhas_nao_somam(corretor)
        or any(serie.valor_sem_apolice() for serie in (corretor.geral, *corretor.linhas.values()))
        or any(
            d.quantidade < 0 or d.valor < -TOLERANCIA or (d.valor > TOLERANCIA and not d.quantidade)
            for d in diferencas
        )
        or _visao_vazia(status, corretor)
    )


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
    """Confere os seis arquivos da coleta e monta o mês, com ou sem falha de regra.

    Formato inválido lança `ErroResposta`: aí não há mês.
    """
    if arquivos.keys() != ARQUIVOS:
        raise ErroResposta("arquivos")
    mapas = {nome: ler_mapa(d) for nome, d in arquivos.items() if not nome.startswith("tela-")}
    if any(not inicio <= dia.data <= fim for mapa in mapas.values() for dia in mapa.dias):
        raise ErroResposta("dia_fora_do_periodo")
    tela_valores = _ler_tela(arquivos["tela-valores"])
    tela_quantidade = _ler_tela(arquivos["tela-quantidade"])

    status = _unir(mapas["status-valores"], mapas["status-quantidade"])
    corretor = _unir(mapas["corretor-valores"], mapas["corretor-quantidade"])
    com_producao = {c: s for c, s in sorted(corretor.linhas.items()) if s.tem_producao()}

    # o que o total por status tem a mais que a visão por corretor, no mês e em cada dia
    a_mais = status.geral.total - sum((s.total for s in corretor.linhas.values()), ZERO)
    a_mais_dias = {
        data: status.geral.dias.get(data, ZERO) - corretor.geral.dias.get(data, ZERO)
        for data in status.geral.dias.keys() | corretor.geral.dias.keys()
    }
    indisponivel = _corretor_indisponivel(status, corretor)
    corretoras_falham = not indisponivel and _corretoras_nao_conferem(
        status, corretor, [a_mais, *a_mais_dias.values()]
    )
    emitidas = _so_emitidas(status)

    regras = {  # nesta ordem saem em `regras_falhas`
        "status_inesperado": any(
            linha.nome.strip() not in STATUS_ESPERADOS and linha.tem_producao()
            for linha in status.linhas.values()
        ),
        "dias_x_total": any(
            # também nas emitidas: uma cancelada no total esconderia o erro do que se publica
            # apólice sem valor, só no mês: um dia ou uma corretora pode ter uma de valor zero
            serie.valor_sem_apolice() or serie.total.apolice_sem_valor()
            for serie in (status.geral, emitidas)
        )
        or _linhas_nao_somam(status)
        or any(
            serie.dias_nao_somam()
            for visao in (status, corretor)
            for serie in (visao.geral, *visao.linhas.values())
        ),
        "corretoras_x_total": corretoras_falham,
        "corretora_repetida": corretor.repetido,
        "tela_x_resposta": _tela_nao_confere(
            mapas["status-valores"], tela_valores, "valor", TOLERANCIA_TELA
        )
        or _tela_nao_confere(mapas["status-quantidade"], tela_quantidade, "quantidade", 0),
    }
    falhas = [regra for regra, falhou in regras.items() if falhou]

    sem_corretora = None
    dias_a_mais = {data: n for data, n in a_mais_dias.items() if n.difere(ZERO)}
    if dias_a_mais and not corretoras_falham and not indisponivel:
        sem_corretora = SemCorretora(
            valor=a_mais.valor, quantidade=a_mais.quantidade, dias=_producao(dias_a_mais)
        )

    avisos = {
        # pode ser um mês zerado ou o portal escondendo os dados: ele responde igual
        "sem_producao": not status.geral.tem_producao(),
        "corretor_indisponivel": indisponivel,
        "sem_corretora": sem_corretora is not None,
        # as canceladas ficam fora do total, mas dentro de `corretoras`, que o portal não separa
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
            for codigo, serie in com_producao.items()
        ],
        sem_corretora=sem_corretora,
        conferencia="nao_confere" if falhas else "ok",
        avisos=[aviso for aviso, vale in avisos.items() if vale],
        regras_falhas=falhas,
        respostas_sha256={n: hashlib.sha256(d).hexdigest() for n, d in sorted(arquivos.items())},
    )
