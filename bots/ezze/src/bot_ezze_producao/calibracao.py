"""Calibração com o portal real: mede o que as regras ainda não provaram.

A saída tem só nomes de filtros, nomes de situação da proposta e respostas de sim ou não.
Do Mapa e das propostas saem só contagens de corretoras e nomes de campos: nenhum valor nem nome
de corretora ou cliente. Nada é gravado em disco.
"""

import calendar
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import cast

from playwright.sync_api import Page

from bot_ezze_producao.coleta import coletar_mes
from bot_ezze_producao.conferencia import TOLERANCIA, montar_mes
from bot_ezze_producao.config import Config
from bot_ezze_producao.painel import (
    Agrupamento,
    ErroPortal,
    Filtro,
    consultar,
    escolhido,
    fechar_lista,
    opcoes,
)
from bot_ezze_producao.propostas import Caderno
from bot_ezze_producao.respostas import Dia, ErroResposta, Mapa, ler_mapa
from bot_ezze_producao.sessao import reabrir_mapa

Mes = tuple[date, date]  # primeiro e último dia pedidos
_FILTROS = ("Agrupamento", "Exibição", "Data Referência", "Documento")
_REFERENCIA = "Data Referência"


class ErroMeses(ValueError):
    """`motivo` é só um código: "meses_invalidos", "mes_futuro" ou "meses_demais"."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


def mes_pedido(texto: str, hoje: date) -> Mes:
    """`2026-10` do primeiro ao último dia; o mês corrente vai até `hoje`."""
    achado = re.fullmatch(r"([1-9]\d{3})-(0[1-9]|1[0-2])", texto.strip())
    if achado is None:
        raise ErroMeses("meses_invalidos")
    ano, mes = int(achado[1]), int(achado[2])
    inicio = date(ano, mes, 1)
    if inicio > hoje:
        raise ErroMeses("mes_futuro")
    return inicio, min(hoje, date(ano, mes, calendar.monthrange(ano, mes)[1]))


def meses_pedidos(texto: str, hoje: date) -> list[Mes]:
    """`2026-10,2026-11` em ordem e sem repetição."""
    return sorted({mes_pedido(parte, hoje) for parte in texto.split(",")})


def _situacoes(mapa: Mapa) -> list[str]:
    return [linha.descricao for linha in mapa.linhas if linha.quantidade or linha.valor]


def _ponta(mapa: Mapa, dia: date) -> tuple[Dia, ...]:
    return tuple(d for d in mapa.dias if d.data == dia and (d.quantidade or d.valor))


def _por_status(page: Page, inicio: date, fim: date, referencia: str | None = None) -> Mapa:
    filtro = Filtro(inicio, fim, Agrupamento.STATUS)
    if referencia is not None:
        exata = re.compile(rf"^\s*{re.escape(referencia)}\s*$")
        filtro = Filtro(inicio, fim, Agrupamento.STATUS, exata)
    return ler_mapa(consultar(page, filtro))


def _filtros(page: Page) -> dict[str, dict[str, object]]:
    """O que cada filtro mostra ao abrir a tela e o que ele oferece."""
    vistos: dict[str, dict[str, object]] = {}
    for rotulo in _FILTROS:
        inicial = escolhido(page, rotulo)
        vistos[rotulo] = {"inicial": inicial, "opcoes": opcoes(page, rotulo)}
        fechar_lista(page)
    return vistos


def _pontas_inteiras(page: Page, inicio: date, fim: date, mes: Mapa) -> dict[str, bool]:
    """O primeiro e o último dia do mês, iguais aos lidos no meio de uma janela curta."""
    um = timedelta(days=1)
    inteiras = {}
    for nome, dia in (("primeiro_dia_inteiro", inicio), ("ultimo_dia_inteiro", fim)):
        janela = _por_status(page, dia - um, dia + um)
        inteiras[nome] = _ponta(janela, dia) == _ponta(mes, dia)
    return inteiras


def _agrupamentos(page: Page, inicio: date, fim: date, total: Mapa) -> dict[str, object]:
    """Por agrupamento, só contagens de linhas e se a soma delas dá o total por status."""
    medidos: dict[str, object] = {}
    for agrupamento in Agrupamento:
        nome = agrupamento.name.lower()
        try:
            mapa = ler_mapa(consultar(page, Filtro(inicio, fim, agrupamento)))
        except ErroPortal as erro:
            medidos[nome] = erro.codigo if erro.http is None else f"{erro.codigo}:{erro.http}"
            continue
        except ErroResposta as erro:
            medidos[nome] = f"resposta:{erro.motivo}"
            continue
        medidos[nome] = {
            "linhas": len(mapa.linhas),
            "com_producao": len(_situacoes(mapa)),
            "soma_o_total": (
                sum(linha.quantidade for linha in mapa.linhas) == total.quantidade
                and abs(sum(linha.valor for linha in mapa.linhas) - total.valor) <= TOLERANCIA
            ),
        }
    return medidos


def _medir(page: Page, inicio: date, fim: date, referencias: list[str]) -> dict[str, object]:
    por_referencia = {
        referencia: _situacoes(_por_status(page, inicio, fim, referencia))
        for referencia in referencias
    }
    medida: dict[str, object] = {"situacoes_por_data": por_referencia}
    mapa = _por_status(page, inicio, fim)
    medida |= _pontas_inteiras(page, inicio, fim, mapa)
    medida["agrupamentos"] = _agrupamentos(page, inicio, fim, mapa)
    caderno = Caderno()
    coleta = coletar_mes(page, inicio, fim, caderno)
    mes = montar_mes(inicio, fim, True, coleta.arquivos)
    partes = [(c.valor, c.quantidade) for c in mes.corretoras]
    if mes.sem_corretora is not None:
        partes.append((mes.sem_corretora.valor, mes.sem_corretora.quantidade))
    return medida | {
        "tem_producao": bool(mes.quantidade),
        "corretoras": len(mes.corretoras),
        "sem_corretora": mes.sem_corretora.quantidade if mes.sem_corretora else 0,
        "campos_da_remuneracao": list(coleta.campos),
        "propostas_quantidade_confere": sum(q for _, q in partes) == mes.quantidade,
        "propostas_valor_confere": abs(sum((v for v, _ in partes), Decimal(0)) - mes.valor)
        <= TOLERANCIA * max(1, mes.quantidade),
        "endossos_na_lista": sum(r.proposta.endosso for r in caderno.registros.values()),
        "conferencia": mes.conferencia,
        "regras_falhas": mes.regras_falhas,
        "avisos": mes.avisos,
    }


def calibrar(
    page: Page,
    config: Config,
    meses: list[Mes],
    saida: dict[str, object],
    resultado: list[dict[str, object]],
) -> None:
    """Preenche `saida` e `resultado` aos poucos: o que já foi medido fica se algo falhar."""
    reabrir_mapa(page, config)  # os filtros como a tela os abre
    filtros = _filtros(page)
    saida["filtros"] = filtros
    referencias = [str(o) for o in cast(list[str], filtros[_REFERENCIA]["opcoes"])]
    for inicio, fim in meses:
        medida: dict[str, object] = {"mes": f"{inicio:%Y-%m}"}
        resultado.append(medida)
        try:
            medida |= _medir(page, inicio, fim, referencias)
        except ErroPortal as erro:
            medida["erro"] = erro.codigo
            if erro.http is not None:
                medida["http"] = erro.http
        except ErroResposta as erro:
            medida["erro"] = f"resposta:{erro.motivo}"
        if "erro" in medida:
            reabrir_mapa(page, config)
