from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
import xlwt  # type: ignore[import-untyped]
from openpyxl import Workbook, load_workbook
from reportlab.pdfgen.canvas import Canvas  # type: ignore[import-untyped]

from app.producao.importadores import ErroImportacao, ler_arquivo

NOME = "Corretora 2000 3M " + "X" * 14


def pdf(
    *,
    produto_extra: bool = False,
    sem_resumo: bool = False,
    mes_cabecalho: str | None = None,
    quebra_em: int | None = None,
    nomes_corretores: tuple[str, str] = (NOME, NOME),
) -> bytes:
    arquivo = BytesIO()
    pagina = Canvas(arquivo, pagesize=(880, 650))

    def desenhar_cabecalho() -> None:
        pagina.setFont("Courier", 10)
        pagina.drawString(20, 620, "Mapa de Produção Comercial")
        pagina.drawString(20, 606, "Atualizado até: 27/11/2026")
        if mes_cabecalho is not None:
            mes_texto, ano_texto = mes_cabecalho.split()
            pagina.drawString(26, 592, mes_texto)
            pagina.drawRightString(290, 592, ano_texto)

    desenhar_cabecalho()
    todos = ["-1.200,00", "0", "115,4", "0", "0", "-11,1", "12345", "14000", "88", "2", "1", "2"]
    vazio = ["0", "", "", "0", "", "", "0", "", "", "0", "", ""]
    linhas = [("Grupo 42", todos, 20)]
    if not sem_resumo:
        linhas.extend([("Auto", todos, 26), ("Residencial", vazio, 26), ("Demais RE", vazio, 26)])
    primeiro, segundo = nomes_corretores
    linhas.extend(
        [
            (primeiro, todos, 20),
            ("Auto", todos, 26),
            ("Residencial", vazio, 26),
            ("Demais RE", vazio, 26),
            (segundo, vazio, 20),
            ("Auto", vazio, 26),
        ]
    )
    if produto_extra:
        linhas.append(("Produto fictício", vazio, 26))
    linha_na_pagina = 0
    for indice, (rotulo, valores, x) in enumerate(linhas):
        if quebra_em is not None and indice == quebra_em:
            pagina.showPage()
            desenhar_cabecalho()
            linha_na_pagina = 0
        y = 560 - 15 * linha_na_pagina
        pagina.drawString(x, y, rotulo)
        for coluna, valor in enumerate(valores):
            if valor:
                pagina.drawRightString(290 + 48 * coluna, y, valor)
        linha_na_pagina += 1
    pagina.save()
    return arquivo.getvalue()


def test_mapa_preserva_objetivos_nulos_zeros_e_ocorrencias() -> None:
    lote = ler_arquivo("mapa.pdf", pdf())

    assert lote.referencia == date(2026, 11, 27)
    assert lote.estrutura_completa
    assert isinstance(lote.total_confere, dict)
    assert len(lote.total_confere) == 8
    assert all(lote.total_confere.values())
    mes, ano = lote.producao[:2]
    assert mes.nome_origem == NOME
    assert mes.nome_truncado
    assert lote.producao[2].linha_origem_corretor == mes.linha_origem
    assert lote.producao[-1].linha_origem_corretor != mes.linha_origem
    assert mes.realizado == Decimal("-1200.00")
    assert mes.objetivo == mes.itens == 0
    assert ano.objetivo == 14000
    assert ano.realizado == 12345
    assert lote.producao[-2].objetivo is None
    assert lote.producao[-2].nome_origem == NOME
    assert lote.producao[-2].linha_origem != mes.linha_origem


def test_mapa_rejeita_produto_desconhecido_e_sinaliza_resumo_ausente() -> None:
    with pytest.raises(ErroImportacao, match="Produto desconhecido na linha"):
        ler_arquivo("mapa.pdf", pdf(produto_extra=True))
    assert not ler_arquivo("mapa.pdf", pdf(sem_resumo=True)).estrutura_completa


def test_mapa_ignora_mes_repetido_no_cabecalho_e_preserva_dona_apos_quebra() -> None:
    from app.producao.importadores import mapa_pdf

    nomes = (NOME, "Corretora Pagina 2")
    dados_sem_mes = pdf(quebra_em=6, nomes_corretores=nomes)
    dados_com_mes = pdf(mes_cabecalho="NOVEMBRO 2026", quebra_em=6, nomes_corretores=nomes)

    assert mapa_pdf.detectar("mapa.pdf", dados_com_mes)
    base = ler_arquivo("mapa.pdf", dados_sem_mes)
    lote = ler_arquivo("mapa.pdf", dados_com_mes)

    assert lote.referencia == base.referencia == date(2026, 11, 27)
    assert lote.estrutura_completa
    assert lote.total_confere == base.total_confere
    assert lote.grupo == base.grupo

    def resumo_producao(item: object) -> tuple[object, ...]:
        from app.producao.importadores.modelos import LinhaProducao

        assert isinstance(item, LinhaProducao)
        return (
            item.nome_origem,
            item.chave_origem,
            item.produto,
            item.periodo,
            item.realizado,
            item.objetivo,
            item.pct_real_obj,
            item.itens,
            item.pct_cresc_itens,
            item.pct_cresc_real,
        )

    assert [resumo_producao(p) for p in lote.producao] == [
        resumo_producao(p) for p in base.producao
    ]
    primeira = [p for p in lote.producao if p.nome_origem == NOME]
    assert [p.produto for p in primeira] == [
        "total",
        "total",
        "auto",
        "auto",
        "residencial",
        "residencial",
        "demais_re",
        "demais_re",
    ]
    assert {p.linha_origem_corretor for p in primeira} == {primeira[0].linha_origem}


def test_mapa_ignora_marco_com_cedilha_e_le_corretora_com_nome_de_mes() -> None:
    dados = pdf(
        mes_cabecalho="MARÇO 2026",
        quebra_em=6,
        nomes_corretores=("Março Seguros", "Corretora Pagina 2"),
    )
    lote = ler_arquivo("mapa.pdf", dados)

    assert lote.referencia == date(2026, 11, 27)
    assert lote.estrutura_completa
    marco = [p for p in lote.producao if p.nome_origem == "Março Seguros"]
    assert [(p.produto, p.periodo, p.realizado) for p in marco[:4]] == [
        ("total", "mes", Decimal("-1200.00")),
        ("total", "ano", Decimal("12345")),
        ("auto", "mes", Decimal("-1200.00")),
        ("auto", "ano", Decimal("12345")),
    ]
    assert len(marco) == 8
    assert any(p.nome_origem == "Corretora Pagina 2" for p in lote.producao)


def test_mapa_mantem_corretora_com_mes_e_ano_no_nome() -> None:
    nomes = ("Maio 2000 Seguros", "Corretora Maio 2000")
    lote = ler_arquivo("mapa.pdf", pdf(mes_cabecalho="NOVEMBRO 2026", nomes_corretores=nomes))

    assert {p.nome_origem for p in lote.producao} == set(nomes)


def xlsx(
    *,
    data: bool = False,
    crescimento: bool = False,
    total_duplicado: bool = False,
    totais_gerais: tuple[int, ...] = (),
    cabecalho_invalido: bool = False,
    titulos: bool = False,
    repetido: bool = False,
    nome_corretor: str = NOME,
) -> bytes:
    arquivo = BytesIO()
    livro = Workbook()
    aba = livro.create_sheet("Export")
    aba.append(
        [
            "Grupo ou  Assessoria",
            "IPSSOA",
            "DESC_SGMTO_PROD",
            "Realizado",
            "% Real Obj",
            "Itens",
            "Realizado",
            "% Real Obj",
            "Inválido" if cabecalho_invalido else "Itens",
        ]
    )
    aba.append(["Grupo", "Total", None, "-2.000,00", "90,4", 0, 100, 80, 2])
    aba.append([None, nome_corretor, "Total", -1998, 30.5, 0, 105, 30, 2])
    aba.append([None, None, "Auto", 0, None, 0, 105, 30, 2])
    aba.append([None, None, "Residencial", -1998, 30.5, 0, 0, None, 0])
    aba.append([None, None, "Demais RE", 0, None, 0, 0, None, 0])
    if total_duplicado:
        aba.append([None, "Total", None, -2000, 90.4, 0, 100, 80, 2])
    primeira_linha_geral = aba.max_row + 1
    for realizado_ano in totais_gerais:
        aba.append(["Total", None, None, -2000, 90.4, 0, realizado_ano, 80, 2])
    if crescimento:
        colunas = ("% Cresc Real Mês", "% Cresc Real Ano", "% Cresc Itens Mês", "% Cresc Itens Ano")
        for coluna, titulo in enumerate(colunas, 10):
            aba.cell(1, coluna, titulo)
        for linha in (2, 3, *range(primeira_linha_geral, aba.max_row + 1)):
            for coluna, valor in enumerate(("-5,5", "27,7", 0, 3), 10):
                aba.cell(linha, coluna, valor)
    aba.merge_cells("A2:A6")
    aba.merge_cells("B3:B6")
    if titulos:
        aba.append(["Resumo", "Residencial", None, -1998, None, 0, 0, None, 0])
        aba.insert_rows(2, 3)
        aba.cell(2, 2, "SCHMID Atualizado até:")
        aba.cell(3, 2, "DEZEMBRO")
        for coluna, celula in enumerate(aba[1], 1):
            aba.cell(4, coluna, celula.value)
    if repetido:
        aba.append(["Grupo", nome_corretor, "Total", 0, None, 0, 0, None, 0])
    if data:
        aba.append(["Filtros aplicados:\nAtualizado até: 29/02/2024"])
    livro.save(arquivo)
    return arquivo.getvalue()


def test_bi_usa_blocos_posicionais_e_mantem_percentual_separado() -> None:
    lote = ler_arquivo("bi_2026-11-24.xlsx", xlsx(data=True, crescimento=True))
    assert lote.referencia == date(2024, 2, 29)
    assert lote.filtros_bi == "Filtros aplicados:\nAtualizado até: 29/02/2024"
    assert lote.estrutura_completa
    assert lote.total_confere == {("mes", "total"): True, ("ano", "total"): False}
    assert len(lote.grupo) == 2
    assert lote.producao[2].nome_origem == NOME
    assert lote.producao[2].produto == "auto"
    assert lote.producao[2].linha_origem_corretor == lote.producao[0].linha_origem
    assert lote.producao[2].realizado == 0
    assert lote.producao[0].pct_real_obj is None
    assert lote.producao[0].pct_obj_grupo_bi == Decimal("30.5")
    assert lote.grupo[0].pct_real_obj == Decimal("90.4")
    for mes, ano in (lote.grupo[:2], lote.producao[:2]):
        assert (mes.pct_cresc_real, ano.pct_cresc_real) == (Decimal("-5.5"), Decimal("27.7"))
        assert (mes.pct_cresc_itens, ano.pct_cresc_itens) == (Decimal(0), Decimal(3))


@pytest.mark.parametrize(
    ("nome", "referencia"),
    [("bi.xlsx", None), ("bi_2026-11.xlsx", None), ("bi_2026-11-24.xlsx", date(2026, 11, 24))],
)
def test_bi_nove_colunas_sem_rodape(nome: str, referencia: date | None) -> None:
    lote = ler_arquivo(nome, xlsx())
    assert lote.referencia == referencia
    assert lote.estrutura_completa
    assert {(g.periodo, g.produto) for g in lote.grupo} == {
        ("mes", "total"),
        ("ano", "total"),
        ("mes", "auto"),
        ("mes", "residencial"),
        ("mes", "demais_re"),
    }
    assert {linha.nome_origem for linha in lote.producao} == {NOME}
    assert lote.total_confere == {("mes", "total"): True, ("ano", "total"): False}
    assert all(
        linha.pct_cresc_real is None and linha.pct_cresc_itens is None
        for linha in [*lote.grupo, *lote.producao]
    )


def test_bi_nove_colunas_prioriza_data_no_conteudo() -> None:
    lote = ler_arquivo("bi_2026-11-24.xlsx", xlsx(data=True))
    assert lote.referencia == date(2024, 2, 29)


def test_bi_nove_colunas_rejeita_data_invalida_no_nome() -> None:
    with pytest.raises(ErroImportacao, match="Data de corte inválida no nome do arquivo"):
        ler_arquivo("bi_2026-02-29.xlsx", xlsx())


@pytest.mark.parametrize("crescimento", [False, True])
def test_bi_rejeita_total_do_grupo_duplicado(crescimento: bool) -> None:
    with pytest.raises(ErroImportacao, match="Total do grupo duplicado na linha 7"):
        ler_arquivo("bi.xlsx", xlsx(crescimento=crescimento, total_duplicado=True))


@pytest.mark.parametrize("crescimento", [False, True])
@pytest.mark.parametrize("realizado_ano", [100, 105])
def test_bi_confere_pelo_total_de_abertura_com_total_geral(
    crescimento: bool, realizado_ano: int
) -> None:
    lote = ler_arquivo("bi.xlsx", xlsx(crescimento=crescimento, totais_gerais=(realizado_ano,)))
    assert len(lote.grupo) == (2 if crescimento else 5)
    assert lote.total_confere == {("mes", "total"): True, ("ano", "total"): False}
    assert lote.grupo[1].realizado == 100


@pytest.mark.parametrize("crescimento", [False, True])
def test_bi_rejeita_total_geral_duplicado(crescimento: bool) -> None:
    with pytest.raises(ErroImportacao, match="Total geral duplicado na linha 8"):
        ler_arquivo("bi.xlsx", xlsx(crescimento=crescimento, totais_gerais=(100, 100)))


def test_bi_ignora_titulos_e_cabecalho_repetido() -> None:
    lote = ler_arquivo("bi.xlsx", xlsx(titulos=True, data=True))
    assert lote.referencia == date(2024, 2, 29)
    assert lote.estrutura_completa
    assert len(lote.producao) == 8
    assert {linha.nome_origem for linha in lote.producao} == {NOME}
    assert (
        sum(
            linha.realizado or 0
            for linha in lote.producao
            if linha.produto == "residencial" and linha.periodo == "mes"
        )
        == -1998
    )


def test_bi_preserva_total_de_corretor_com_texto_de_titulo() -> None:
    nome = "Corretora Atualizado Até"
    livro = load_workbook(BytesIO(xlsx(nome_corretor=nome)))
    livro["Export"]["C3"] = None  # O rótulo vazio também representa total.
    arquivo = BytesIO()
    livro.save(arquivo)

    lote = ler_arquivo("bi.xlsx", arquivo.getvalue())
    assert any(
        linha.nome_origem == nome and linha.produto == "total" and linha.realizado == -1998
        for linha in lote.producao
    )


def test_bi_rejeita_coluna_obrigatoria_ausente() -> None:
    with pytest.raises(ErroImportacao, match="Fonte de produção não reconhecida"):
        ler_arquivo("bi.xlsx", xlsx(cabecalho_invalido=True))


def xls(
    *,
    premio: object = "1.234,56",
    ramo: str = "Ramo Inteno",
    documento: str = "00.000.000/0000-00",
    segurado: str = "SEGURADO-SINTETICO",
    nome_corretor: str = "Corretora Fictícia",
) -> bytes:
    arquivo = BytesIO()
    livro = xlwt.Workbook()
    aba = livro.add_sheet("Prêmio Aceito")
    cabecalhos = (
        "BP",
        "CPF/CNPJ",
        "Razão Social",
        "Sucursal",
        "BP Corretor",
        "CPF/CNPJ Corretor",
        "Razão Social Corretor",
        "Ramo",
        ramo,
        "Nº Apólice",
        "Item",
        "Sub Fatura",
        "Endosso",
        "Endosso/Certificado",
        "Proposta",
        "Nº form. venda",
        "Bandeira",
        "Tipo Cartão",
        "Nome Segurado",
        "Parcela",
        "Prêmio",
    )
    for i, cabecalho in enumerate(cabecalhos):
        aba.write(0, i, cabecalho)
    for linha in range(1, 5):
        valores = (
            "",
            "",
            "",
            2,
            "001",
            documento,
            nome_corretor,
            "RE",
            12 if linha < 3 else 13,
            "00002" if linha < 4 else "",
            "03.0",
            "00",
            0,
            "000",
            "01",
            "",
            "",
            "",
            segurado,
            1,
            premio,
        )
        for i, valor in enumerate(valores):
            estilo = xlwt.easyxf(num_format_str="0000") if i == 3 else xlwt.Style.default_style
            aba.write(linha, i, valor, estilo)
    livro.save(arquivo)
    return arquivo.getvalue()


def test_premio_aceito_preserva_parcelas_identidade_e_zeros() -> None:
    lote = ler_arquivo("PremioAceito_2026-11.xls", xls())
    assert lote.referencia == date(2026, 11, 1)
    assert lote.total_confere == "nao_aplicavel"
    assert lote.estrutura_completa
    assert lote.duplicatas == 1
    assert len(lote.parcelas) == 4
    primeira, segunda, terceira, ultima = lote.parcelas
    assert primeira.identidade == segunda.identidade != terceira.identidade
    assert segunda.linha_origem == 3
    assert primeira.documento_corretor == "0" * 14
    assert primeira.bp_corretor == "001"
    assert primeira.sucursal == "0002"
    assert primeira.apolice == "00002"
    assert primeira.item == "03"
    assert primeira.premio == Decimal("1234.56")
    assert primeira.segurado_nome == "SEGURADO-SINTETICO"
    assert ultima.apolice is None
    assert len(lote.avisos) == 2
    assert ler_arquivo("PremioAceito.xls", xls(ramo="Ramo Interno")).referencia is None


def test_premio_aceito_rejeita_competencia_ambigua_e_premio_invalido_sem_expor_valor() -> None:
    with pytest.raises(ErroImportacao, match="mais de uma competência"):
        ler_arquivo("PremioAceito_2026-11_2026-12.xls", xls())
    with pytest.raises(ErroImportacao, match=r"^Número inválido na linha 2, coluna 21\.$"):
        ler_arquivo("PremioAceito.xls", xls(premio="SEGURADO-SINTETICO"))


@pytest.mark.parametrize("extensao", ["pdf", "xlsx", "xls"])
def test_rejeita_arquivo_ilegivel(extensao: str) -> None:
    with pytest.raises(ErroImportacao, match="Fonte de produção não reconhecida"):
        ler_arquivo(f"arquivo.{extensao}", b"conteudo invalido")


def test_bi_linhas_curtas_e_rodape_em_ingles() -> None:
    from app.producao.importadores.bi_xlsx import _ler_linhas

    livro = load_workbook(BytesIO(xlsx()), read_only=True, data_only=True)
    linhas: list[tuple[object, ...]] = [tuple(linha) for linha in livro["Export"].values]
    livro.close()

    def cortar(linha: tuple[object, ...]) -> tuple[object, ...]:
        fim = len(linha)
        while fim and linha[fim - 1] is None:
            fim -= 1
        return linha[:fim]

    # export real: openpyxl em read_only devolve linhas sem as células vazias do fim
    linhas = [linhas[0], *map(cortar, linhas[1:]), (), ("Applied filters:\nIPSSOA is not (Blank)",)]
    # A última linha de produto também pode vir sem os itens do acumulado.
    linhas[5] = cortar((*linhas[5][:-1], None))
    lote = _ler_linhas(iter(linhas), nome="bi_2026-11-24.xlsx")
    assert lote.referencia == date(2026, 11, 24)
    assert lote.producao[-1].itens is None
    assert lote.estrutura_completa
    assert {linha.nome_origem for linha in lote.producao} == {NOME}


def test_bi_nome_repetido_em_cada_linha_de_produto_e_um_corretor() -> None:
    from openpyxl import load_workbook

    from app.producao.importadores.bi_xlsx import _ler_linhas

    livro = load_workbook(BytesIO(xlsx()), read_only=True, data_only=True)
    linhas: list[tuple[object, ...]] = [tuple(linha) for linha in livro["Export"].values]
    livro.close()
    # export real de 9 colunas: sem células mescladas, o nome se repete nas linhas de produto
    linhas = [
        linha
        if linha[2] not in ("Auto", "Residencial", "Demais RE")
        else (linha[0], NOME, *linha[2:])
        for linha in linhas
    ]
    lote = _ler_linhas(iter(linhas), nome="bi.xlsx")
    assert {linha.linha_origem_corretor for linha in lote.producao} == {3}
    assert {linha.produto for linha in lote.producao} == {
        "total",
        "auto",
        "residencial",
        "demais_re",
    }


def test_bi_homonimos_seguidos_sao_corretores_distintos() -> None:
    from openpyxl import load_workbook

    from app.producao.importadores.bi_xlsx import _ler_linhas

    for repetir_nome in (False, True):
        livro = load_workbook(BytesIO(xlsx(repetido=True)), read_only=True, data_only=True)
        linhas: list[tuple[object, ...]] = [tuple(linha) for linha in livro["Export"].values]
        livro.close()
        if repetir_nome:
            linhas = [
                (linha[0], NOME, *linha[2:])
                if linha[2] in ("Auto", "Residencial", "Demais RE")
                else linha
                for linha in linhas
            ]
        lote = _ler_linhas(iter(linhas), nome="bi.xlsx")
        assert len({linha.linha_origem_corretor for linha in lote.producao}) == 2


def bi_nove_colunas(*, segmentos_do_grupo: bool, total_grupo: float = 175.3) -> bytes:
    """Export "com layout atual": nome repetido em cada produto e, no grupo, só a linha Total."""
    livro = load_workbook(BytesIO(xlsx()))
    aba = livro["Export"]
    for faixa in list(aba.merged_cells.ranges):
        aba.unmerge_cells(str(faixa))
    aba.delete_rows(2, aba.max_row)
    aba.append(["Grupo", "Total", None, total_grupo, 90, 6, round(total_grupo * 10, 2), 80, 60])
    if segmentos_do_grupo:
        aba.append([None, "Total", "Auto", 111.1, 91, 7, 1111, 81, 70])
    for nome, total, auto, residencial, demais in (
        ("Corretora Ficticia Alfa", 100.1, 60.05, 30.05, 10),
        ("Corretora Ficticia Beta", 75.2, 80.2, None, -5),
    ):
        for rotulo, valor in (
            ("Total", total),
            ("Auto", auto),
            ("Residencial", residencial),
            ("Demais RE", demais),
        ):
            ano = None if valor is None else round(valor * 10, 2)
            itens = None if valor is None else 1
            aba.append(["Grupo", nome, rotulo, valor, 50, itens, ano, 50, itens])
    arquivo = BytesIO()
    livro.save(arquivo)
    return arquivo.getvalue()


def test_bi_nove_colunas_soma_segmentos_do_grupo_pelas_corretoras() -> None:
    lote = ler_arquivo("bi_2026-12-02.xlsx", bi_nove_colunas(segmentos_do_grupo=False))

    grupo = {(g.periodo, g.produto): g for g in lote.grupo}
    assert len(grupo) == len(lote.grupo) == 8
    assert {
        p: grupo["mes", p].realizado for p in ("total", "auto", "residencial", "demais_re")
    } == {
        "total": Decimal("175.3"),
        "auto": Decimal("140.25"),
        "residencial": Decimal("30.05"),
        "demais_re": Decimal("5"),
    }
    assert grupo["ano", "auto"].realizado == Decimal("1402.5")
    assert (grupo["mes", "auto"].itens, grupo["mes", "residencial"].itens) == (2, 1)
    assert grupo["mes", "auto"].pct_real_obj is None
    # Só o total veio do arquivo: a conferência não ganha "confere" de valor derivado.
    assert lote.total_confere == {("mes", "total"): True, ("ano", "total"): True}


def test_bi_nove_colunas_nao_deriva_segmentos_com_total_divergente() -> None:
    lote = ler_arquivo(
        "bi_2026-12-02.xlsx", bi_nove_colunas(segmentos_do_grupo=False, total_grupo=180)
    )

    assert lote.estrutura_completa
    assert lote.total_confere == {("mes", "total"): False, ("ano", "total"): False}
    assert [(g.periodo, g.produto) for g in lote.grupo] == [("mes", "total"), ("ano", "total")]


def test_bi_segmento_oficial_do_grupo_prevalece_sobre_a_soma() -> None:
    lote = ler_arquivo("bi_2026-12-02.xlsx", bi_nove_colunas(segmentos_do_grupo=True))

    [auto] = [g for g in lote.grupo if (g.periodo, g.produto) == ("mes", "auto")]
    assert (auto.realizado, auto.pct_real_obj) == (Decimal("111.1"), Decimal(91))
    assert len(lote.grupo) == 8


def _alfa(
    produto: str | None, mes: float | None, ano: float | None, nome: str = "Ficticia Alfa"
) -> tuple[object, ...]:
    return ("Grupo", nome, produto, mes, 50, 1, ano, 50, 1)


CABECALHO_BI = (
    "Grupo ou Assessoria", "IPSSOA", "DESC_SGMTO_PROD",
    "Realizado", "% Real Obj", "Itens", "Realizado", "% Real Obj", "Itens",
)  # fmt: skip
GRUPO_BI = ("Grupo", "Total", None, 100, 90, 1, 1000, 80, 1)
BLOCO_BI = [
    _alfa("Total", 100, 1000),
    _alfa("Auto", 60, 600),
    _alfa("Residencial", 30, 300),
    _alfa("Demais RE", 10, 100),
]
# corretora zerada: sem ela, o segmento vazio da Alfa deixaria a estrutura incompleta
GAMA_BI = [_alfa(p, 0, 0, "Ficticia Gama") for p in ("Total", "Auto", "Residencial", "Demais RE")]


@pytest.mark.parametrize(
    ("linhas", "avisos"),
    [
        ([*BLOCO_BI, ("Total", None, None, 100, 90, 1, 1000, 80, 1)], []),
        (
            [*BLOCO_BI, _alfa(None, 7, None, "Ficticia Beta")],
            ["Linha 11: produto vazio com valor, lido como Total."],
        ),
        ([*BLOCO_BI, _alfa(None, 0, None, "Ficticia Beta")], []),
        (
            [*BLOCO_BI[:2], _alfa("Residencial", None, 300), BLOCO_BI[3]],
            [
                "Linha 9: segmento vazio, e os produtos da corretora não somam"
                " o Total dela (mês)."
            ],
        ),
        # vazio que fecha a menos de R$ 1,00 do Total é só ausência de produção
        ([BLOCO_BI[0], _alfa("Auto", 90, 600), _alfa("Residencial", None, 300),
          BLOCO_BI[3]], []),
        (
            [*BLOCO_BI, ("Filtros aplicados:\nx",), (), _alfa("Total", 5, 5)],
            ["Linha 13: valor depois do rodapé não foi lido."],
        ),
        (
            [*BLOCO_BI, ("Filtros Ficticia", "Beta", "Total", 5, 1, 1, 5, 1, 1)],
            ["Linha 11: valor depois do rodapé não foi lido."],
        ),
        (
            [*BLOCO_BI, ("Total", None, None, 100, 90, 1, 1020, 80, 1)],
            ["Linha 11: o total geral e o total do grupo são diferentes (ano)."],
        ),
    ],
)  # fmt: skip
def test_bi_avisa_o_que_nao_fecha_com_a_linha_e_nao_muda_valor(
    linhas: list[tuple[object, ...]], avisos: list[str]
) -> None:
    from app.producao.importadores.bi_xlsx import _ler_linhas

    lote = _ler_linhas(iter([CABECALHO_BI, GRUPO_BI, *GAMA_BI, *linhas]), nome="bi_2026-12-02.xlsx")
    assert [a for a in lote.avisos if a.startswith("Linha ")] == avisos
    # aviso não bloqueia: a publicação automática olha só estas duas respostas
    assert lote.estrutura_completa
    assert isinstance(lote.total_confere, dict)
    assert lote.total_confere["ano", "total"]
    lidos = [r for r in linhas if len(r) == 9 and r[1] == "Ficticia Alfa"]
    if any(r and str(r[0]).startswith("Filtros") for r in linhas):
        lidos = BLOCO_BI  # nada depois do rodapé entra
    assert [x.realizado for x in lote.producao if x.nome_origem == "Ficticia Alfa"] == [
        None if v is None else Decimal(str(v)) for r in lidos for v in (r[3], r[6])
    ]
    assert {g.realizado for g in lote.grupo if g.produto == "total"} == {100, 1000}


def test_bi_recusa_xlsx_que_cresce_demais_antes_de_abrir(monkeypatch: pytest.MonkeyPatch) -> None:
    from zipfile import ZIP_DEFLATED, ZipFile

    from app.producao.importadores import bi_xlsx

    dados = BytesIO(xlsx())
    with ZipFile(dados, "a", ZIP_DEFLATED) as z, z.open("xl/enchimento.bin", "w") as parte:
        for _ in range(bi_xlsx.MAX_DESCOMPACTADO // 1024**2 + 1):
            parte.write(bytes(1024**2))
    assert len(dados.getvalue()) < 1024**2  # cabe com folga no limite de 20 MB do envio

    aberturas: list[object] = []  # o importador engole exceções: conta em vez de falhar aqui
    monkeypatch.setattr(bi_xlsx, "load_workbook", lambda *a, **_: aberturas.append(a))
    with pytest.raises(ErroImportacao, match="Fonte de produção não reconhecida"):
        ler_arquivo("bi.xlsx", dados.getvalue())
    with pytest.raises(ErroImportacao, match="Não foi possível ler a planilha BI"):
        bi_xlsx.ler(dados.getvalue())
    assert aberturas == []


def test_bi_aceita_acima_do_limite_de_metas() -> None:
    """O limite das metas (25 MB) é menor: o BI pode vir em arquivo de até 20 MB."""
    from zipfile import ZIP_DEFLATED, ZipFile

    dados = BytesIO(xlsx())
    with ZipFile(dados, "a", ZIP_DEFLATED) as z:
        z.writestr("xl/enchimento.bin", bytes(26 * 1024**2))
    assert ler_arquivo("bi.xlsx", dados.getvalue()).fonte == "bi_xlsx"
