"""Youse: indicadores de cada dia e do mês contra os CSVs guardados (spec 066, parte 5).

Reusa `youse_conferencia` para o cálculo e `segunda_fonte.gravar` para a persistência.
Só grava resultados de conferência: não publica nem altera a Produção.
"""

import csv
import io
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal, cast
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.producao import segunda_fonte
from app.producao import youse_conferencia as yc
from app.producao.segunda_fonte import COBERTURA, ItemSegundaFonte, Situacao

FONTE = "relatorios"
MEDIDAS = COBERTURA["youse"][1]
DINHEIRO = frozenset(yc.VENDAS) | frozenset(yc.CANCELAMENTOS)
QUANTIDADES = frozenset(MEDIDAS - DINHEIRO)
IGNORADAS = frozenset(yc.SEM_RELATORIO)
_CENTAVO = Decimal("0.01")
_INTEIRO = re.compile(r"\d+")

IndicadoresDia = Mapping[str, Decimal | int | str]
_PorDia = dict[date, list[yc.Linha]]

_SITUACOES: dict[yc.SituacaoConferencia, Situacao] = {
    "confere": "confere",
    "parcial": "explicada",
    "diverge": "sem_explicacao",
    "sem_prova": "sem_prova",
}


def _inteiro(medida: str, valor: Decimal | None) -> int | None:
    if valor is None:
        return None
    if medida in QUANTIDADES:
        return int(valor)
    return int((valor * 100).to_integral_value(ROUND_HALF_UP))


def _valor_do_banco(medida: str, valor: int) -> Decimal | int:
    if medida in QUANTIDADES:
        return int(valor)
    return Decimal(valor) / 100


def _normalizar_dia(valores: IndicadoresDia) -> dict[str, Decimal | int]:
    """Converte os 7 indicadores diários (texto, int ou Decimal) e ignora os sem segunda fonte."""
    saida: dict[str, Decimal | int] = {}
    for medida in MEDIDAS:
        if medida not in valores:
            raise ValueError(f"medida_ausente:{medida}")
        bruto = valores[medida]
        if isinstance(bruto, bool):
            raise ValueError(f"valor_invalido:{medida}")
        if medida in QUANTIDADES:
            if isinstance(bruto, int):
                if bruto < 0:
                    raise ValueError(f"valor_invalido:{medida}")
                saida[medida] = bruto
            elif isinstance(bruto, str):
                texto = bruto.strip()
                if not _INTEIRO.fullmatch(texto):
                    raise ValueError(f"valor_invalido:{medida}")
                saida[medida] = int(texto)
            else:
                if not bruto.is_finite() or bruto < 0 or bruto != bruto.to_integral_value():
                    raise ValueError(f"valor_invalido:{medida}")
                saida[medida] = int(bruto)
        else:
            try:
                dec = bruto if isinstance(bruto, Decimal) else Decimal(str(bruto).strip())
            except InvalidOperation:
                raise ValueError(f"valor_invalido:{medida}") from None
            if not dec.is_finite() or dec != dec.quantize(_CENTAVO):
                raise ValueError(f"valor_invalido:{medida}")
            saida[medida] = dec.quantize(_CENTAVO)
    return saida


def _mes_ativo(db: Session, tenant: UUID, mes: date) -> dict[str, Any] | None:
    row = (
        db.execute(
            text(
                """SELECT m.*, v.sha256 IS NOT NULL AS vendas_guardado,
                          v.conteudo AS vendas_conteudo,
                          c.sha256 IS NOT NULL AS cancelamentos_guardado,
                          c.conteudo AS cancelamentos_conteudo
                     FROM producao_youse_mensal m
                     LEFT JOIN producao_youse_relatorios v ON (v.tenant_id, v.coleta_id, v.sha256)
                            = (m.tenant_id, m.coleta_id, m.vendas_sha256)
                     LEFT JOIN producao_youse_relatorios c ON (c.tenant_id, c.coleta_id, c.sha256)
                            = (m.tenant_id, m.coleta_id, m.cancelamentos_sha256)
                    WHERE m.tenant_id = :t AND m.situacao = 'ativo' AND m.competencia = :m"""
            ),
            {"t": tenant, "m": mes},
        )
        .mappings()
        .first()
    )
    return dict(row) if row is not None else None


def _ler_por_dia(
    conteudo: bytes, colunas: Sequence[str], coluna_data: str, inicio: date, fim: date
) -> _PorDia:
    por_dia: _PorDia = {}
    vistos: set[str] = set()
    try:
        topo, *corpo = csv.reader(io.StringIO(conteudo.decode("utf-8-sig"), newline=""))
        nomes = [c.strip() for c in topo]
        exigidas = {yc.APOLICE, coluna_data, *colunas} | (
            {yc.TIPO} if coluna_data == yc.INICIO else set()
        )
        if len(set(nomes)) != len(nomes) or not exigidas <= set(nomes):
            raise ValueError
        for campos in corpo:
            if not "".join(campos).strip():
                continue
            linha = dict(zip(nomes, campos, strict=True))
            dia = datetime.strptime(linha[coluna_data].strip(), "%d/%m/%Y").date()
            if not inicio <= dia <= fim:
                raise yc.SemProva("relatorio_de_outro_periodo")
            apolice = linha[yc.APOLICE].strip()
            if apolice in vistos:
                raise ValueError
            vistos.add(apolice)
            valores = tuple(yc._reais(linha[c]) for c in colunas)
            por_dia.setdefault(dia, []).append(
                yc.Linha(apolice, linha.get(yc.TIPO, "").strip(), valores)
            )
    except (ValueError, KeyError, csv.Error):
        raise yc.SemProva("relatorio_ilegivel") from None
    return por_dia


def _carregar_csvs(
    mes_row: Mapping[str, Any],
) -> tuple[_PorDia | yc.SemProva, _PorDia | yc.SemProva]:
    inicio: date = mes_row["competencia"]
    fim: date = mes_row["periodo_fim"]
    vendas: _PorDia | yc.SemProva
    canc: _PorDia | yc.SemProva
    try:
        vendas = _ler_por_dia(
            yc._original(mes_row, "vendas"), [*yc.VENDAS.values()], yc.INICIO, inicio, fim
        )
    except yc.SemProva as falha:
        vendas = falha
    try:
        canc = _ler_por_dia(
            yc._original(mes_row, "cancelamentos"),
            list(yc.CANCELAMENTOS.values()),
            "Data do cancelamento",
            inicio,
            fim,
        )
    except yc.SemProva as falha:
        canc = falha
    return vendas, canc


def _conferir_dia(
    indicadores: Mapping[str, Decimal | int],
    dia: date,
    vendas: _PorDia | yc.SemProva,
    canc: _PorDia | yc.SemProva,
) -> list[yc.MedidaConferida]:
    medidas: list[yc.MedidaConferida] = []
    if isinstance(vendas, yc.SemProva):
        medidas += yc._sem_prova(
            indicadores,
            cast(Sequence[yc.MedidaYouse], [*yc.VENDAS, "vendas_realizadas", "renovacoes"]),
            vendas.motivo,
        )
    else:
        vendas_dia = vendas.get(dia, [])
        novas = [v for v in vendas_dia if v.tipo == "Venda nova"]
        podem_sair: list[yc.Linha] | yc.SemProva
        if isinstance(canc, yc.SemProva):
            podem_sair = canc
        else:
            apolices = {c.apolice for c in canc.get(dia, [])}
            podem_sair = [v for v in novas if v.apolice in apolices]
        medidas += yc._comparar(
            indicadores, "vendas_realizadas", list(yc.VENDAS), novas, podem_sair
        )
        renovadas = [v for v in vendas_dia if v.tipo == "Renovação"]
        medidas += yc._comparar(indicadores, "renovacoes", [], renovadas, [])
    if isinstance(canc, yc.SemProva):
        medidas += yc._sem_prova(
            indicadores,
            cast(Sequence[yc.MedidaYouse], [*yc.CANCELAMENTOS, "cancelamentos_qtd"]),
            canc.motivo,
        )
    else:
        canc_dia = canc.get(dia, [])
        medidas += yc._comparar(
            indicadores, "cancelamentos_qtd", list(yc.CANCELAMENTOS), canc_dia, canc_dia
        )
    return medidas


def _para_item(
    item_tipo: Literal["mes", "dia"], item: str, m: yc.MedidaConferida
) -> ItemSegundaFonte:
    return ItemSegundaFonte(
        item_tipo=item_tipo,
        item=item,
        medida=m.medida,
        valor_crm=_inteiro(m.medida, m.publicado),
        valor_fonte=_inteiro(m.medida, m.refeito),
        situacao=_SITUACOES[m.situacao],
        motivo=m.motivo,
    )


def _dias_guardados_mes(
    db: Session, tenant: UUID, mes: date
) -> tuple[set[str], dict[date, dict[str, Decimal | int]]]:
    """Bases vistas e indicadores diários completos já gravados para `mes`."""
    rows = db.execute(
        text(
            "SELECT item, medida, valor_crm, situacao, base FROM conferencia_segunda_fonte"
            " WHERE tenant_id = :t AND seguradora = 'youse' AND mes = :m AND item_tipo = 'dia'"
        ),
        {"t": tenant, "m": mes},
    ).all()
    bases = {r.base for r in rows}
    por_dia: dict[date, dict[str, Decimal | int]] = {}
    for row in rows:
        if row.valor_crm is None or row.medida not in MEDIDAS:
            continue
        dia = date.fromisoformat(row.item)
        por_dia.setdefault(dia, {})[row.medida] = _valor_do_banco(row.medida, int(row.valor_crm))
    completos = {dia: vals for dia, vals in por_dia.items() if MEDIDAS <= set(vals)}
    return bases, completos


def _dias_guardados(db: Session, tenant: UUID, mes: date) -> dict[date, dict[str, Decimal | int]]:
    """Recupera os indicadores diários completos já gravados em `conferencia_segunda_fonte`."""
    return _dias_guardados_mes(db, tenant, mes)[1]


def dias_faltantes(db: Session, tenant: UUID, limite_por_mes: Mapping[date, date]) -> list[date]:
    """Dias que precisam de leitura no portal, ontem primeiro e divergentes por último.

    Dia já conferido (`confere` ou `explicada`) nas 7 medidas e que não mudou nos CSVs da coleta
    ativa não entra na lista.
    """
    faltantes: list[date] = []
    divergentes: list[date] = []
    for mes, ate in sorted(limite_por_mes.items(), reverse=True):
        mes_row = _mes_ativo(db, tenant, mes)
        if mes_row is None:
            faltantes.extend(mes.replace(day=d) for d in range(ate.day, 0, -1))
            continue
        rows = db.execute(
            text(
                "SELECT item, medida, situacao, base FROM conferencia_segunda_fonte"
                " WHERE tenant_id = :t AND seguradora = 'youse' AND mes = :m"
                " AND item_tipo = 'dia'"
            ),
            {"t": tenant, "m": mes},
        ).all()
        base_atual = str(mes_row["coleta_id"])
        if rows and {r.base for r in rows} == {base_atual}:
            por_dia: dict[str, list[Any]] = {}
            for r in rows:
                por_dia.setdefault(r.item, []).append(r)
            for d_num in range(ate.day, 0, -1):
                dia = mes.replace(day=d_num)
                regs = por_dia.get(dia.isoformat(), [])
                if not MEDIDAS <= {r.medida for r in regs}:
                    faltantes.append(dia)
                elif all(r.situacao in ("confere", "explicada") for r in regs):
                    continue
                elif any(r.situacao == "sem_prova" for r in regs):
                    faltantes.append(dia)
                else:
                    divergentes.append(dia)
            continue

        _, guardados = _dias_guardados_mes(db, tenant, mes)
        vendas_dia, canc_dia = _carregar_csvs(mes_row)
        for d_num in range(ate.day, 0, -1):
            dia = mes.replace(day=d_num)
            if dia not in guardados:
                faltantes.append(dia)
                continue
            medidas = _conferir_dia(guardados[dia], dia, vendas_dia, canc_dia)
            if all(m.situacao in ("confere", "parcial") for m in medidas):
                continue
            if any(m.situacao == "sem_prova" for m in medidas):
                faltantes.append(dia)
            else:
                divergentes.append(dia)
    return faltantes + divergentes


def gravar_dias(
    db: Session,
    tenant: UUID,
    dias: Mapping[date, IndicadoresDia],
    *,
    meses_sem_dias: Sequence[date] = (),
    lida_em: datetime | None = None,
    ignorar_mes_inativo: bool = False,
) -> list[date]:
    """Compara os indicadores de cada dia e os totais do mês contra os CSVs guardados e grava."""
    por_mes: dict[date, dict[date, dict[str, Decimal | int]]] = {}
    for dia, valores in dias.items():
        por_mes.setdefault(dia.replace(day=1), {})[dia] = _normalizar_dia(valores)

    competencias = sorted(set(por_mes) | {m.replace(day=1) for m in meses_sem_dias})
    gravados: list[date] = []
    instante = lida_em or datetime.now(UTC)

    for mes in competencias:
        mes_row = _mes_ativo(db, tenant, mes)
        if mes_row is None:
            if mes in por_mes and not ignorar_mes_inativo:
                raise ValueError(f"mes_sem_coleta_ativa:{mes:%Y-%m}")
            continue
        corte: date = mes_row["periodo_fim"]
        novos = por_mes.get(mes, {})
        for dia in novos:
            if dia > corte:
                raise ValueError(f"dia_fora_do_corte:{dia.isoformat()}")

        combinados = {**_dias_guardados(db, tenant, mes), **novos}
        vendas_dia, canc_dia = _carregar_csvs(mes_row)
        itens = [
            _para_item("mes", mes.isoformat(), m)
            for m in yc.conferir_mes(mes_row)
            if m.medida in MEDIDAS
        ]
        for dia in sorted(combinados):
            for m in _conferir_dia(combinados[dia], dia, vendas_dia, canc_dia):
                itens.append(_para_item("dia", dia.isoformat(), m))

        segunda_fonte.gravar(
            db,
            tenant=tenant,
            seguradora="youse",
            fonte=FONTE,
            mes=mes,
            corte=corte,
            base=str(mes_row["coleta_id"]),
            lida_em=instante,
            itens=itens,
        )
        gravados.append(mes)
    return gravados
