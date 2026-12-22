"""Exporta o retrato da consulta, sem fórmulas nem vínculos externos."""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.producao import schemas as s

BRL = '"R$" #,##0.00'
PCT = "0.0%"


def fracao(pct: float | None) -> float | None:
    return round(pct / 100, 6) if pct is not None else None


def formatar(aba: Worksheet, moeda: str, percentual: str) -> None:
    aba.freeze_panes = "A2"
    aba.auto_filter.ref = aba.dimensions
    for n, coluna in enumerate(aba.columns, 1):
        letra = get_column_letter(n)
        largura = 16
        for celula in coluna:
            if isinstance(celula.value, str):
                # Inclusive nomes que começam com "=".
                celula.data_type = "s"
                largura = max(largura, len(celula.value) + 5)
            titulo = celula.row == 1
            celula.font = Font(name="Arial", bold=titulo, color="E8B734" if titulo else "1A1A19")
            if titulo:
                celula.fill = PatternFill("solid", fgColor="3F4753")
            elif letra in moeda:
                celula.number_format = BRL
            elif letra in percentual:
                celula.number_format = PCT
        aba.column_dimensions[letra].width = min(largura, 55)
        if letra in percentual and aba.max_row > 1:
            aba.conditional_formatting.add(
                f"{letra}2:{letra}{aba.max_row}",
                DataBarRule(start_type="num", start_value=0, end_type="max", color="E8B734"),  # type: ignore[no-untyped-call]
            )


def planilha_regioes(dados: s.RegioesProducao) -> bytes:
    w = Workbook()
    resumo = w.active
    assert isinstance(resumo, Worksheet)
    resumo.title = "Resumo"
    resumo.append(["Indicador ou filtro", "Valor"])
    k = dados.kpis
    f = dados.faixas
    resp = next(
        (r.nome for r in dados.responsaveis if r.id == dados.responsavel_id),
        "Sem resultados" if dados.responsavel_id else "Todos",
    )
    for chave, valor in [
        ("Referência", dados.referencia),
        ("Período", dados.periodo),
        ("Produto", dados.produto or "Total"),
        ("Divisão", dados.divisao),
        ("Responsável", resp),
        ("Escopo", dados.escopo),
        ("Total", k.total.valor if k.total else None),
        ("Variação mensal", fracao(k.variacao_mes_anterior)),
        ("Crescimento anual", fracao(k.cresc_total)),
        ("Corretores ativos", k.corretores_ativos),
        ("Região líder", k.regiao_lider),
        ("Fora do ES", f.fora_es.realizado),
        ("Sem município", f.sem_localizacao.sem_municipio),
        ("Não vinculada", f.sem_localizacao.nao_vinculado),
        ("Diferença não discriminada", f.diferenca_nao_discriminada),
    ]:
        resumo.append([chave, valor])
    formatar(resumo, "", "")
    for n in (8, 13, 14, 15, 16):
        resumo[f"B{n}"].number_format = BRL
    for n in (9, 10):
        resumo[f"B{n}"].number_format = PCT
    regioes = w.create_sheet("Regiões")
    regioes.append(
        [
            "Região",
            "Realizado",
            "Objetivo",
            "Real/obj.",
            "Cobertura objetivo",
            "Crescimento",
            "Com base",
            "Corretores",
        ]
    )
    ranking = w.create_sheet("Corretores")
    sem = w.create_sheet("Sem localização")
    for aba in (ranking, sem):
        aba.append(
            [
                "Região",
                "Corretor",
                "Município",
                "Responsável",
                "Realizado",
                "Objetivo",
                "Real/obj.",
                "Crescimento",
                "Alerta",
            ]
        )

    def incluir(aba: Worksheet, nome: str, c: s.CorretorRegiao) -> None:
        aba.append(
            [
                nome,
                c.nome,
                c.municipio,
                c.responsavel_nome,
                c.realizado,
                c.objetivo,
                fracao(c.pct_real_obj),
                fracao(c.cresc),
                c.alerta,
            ]
        )

    for r in dados.regioes:
        regioes.append(
            [
                r.nome,
                r.realizado,
                r.objetivo,
                fracao(r.pct_real_obj),
                r.objetivo_cobertura,
                fracao(r.cresc),
                r.cobertura_cresc.com_base,
                r.n_corretores,
            ]
        )
        for c in dados.corretores:
            if (c.microrregiao if dados.divisao == "micro" else c.intermediaria) == r.nome:
                incluir(ranking, r.nome, c)
    for c in dados.corretores:
        if c.fora_es:
            incluir(ranking, "Fora do ES", c)
        elif c.codigo_ibge is None:
            incluir(sem, "Sem município" if c.id else "Não vinculada", c)
    formatar(regioes, "BC", "DEF")
    formatar(ranking, "EF", "GH")
    formatar(sem, "EF", "GH")
    buffer = BytesIO()
    w.save(buffer)
    return buffer.getvalue()
