import hashlib
from collections.abc import Mapping, Sequence
from datetime import date
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
import xlwt  # type: ignore[import-untyped]
from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill

from app.producao.importadores.modelos import ErroImportacao
from app.producao.mapfre_relatorio import RelatorioMapfre, TotalCorretorMapfre, ler, sugerir_mes

NOME_ARQUIVO = "3 - Emissão Março - 2026 - MAPFRE.xlsx"
SEGURADO_FICTICIO = "SEGURADO-SINTETICO-SIGILOSO"
CPF_FICTICIO = "000.000.000-00"
APOLICE_FICTICIA = "AP-999999-FICTICIA"
CelulaTeste = str | int | float | date | None


def _xlsx_mapfre(
    linhas: Sequence[Mapping[str, CelulaTeste]],
    *,
    colunas: list[str] | None = None,
    abas_semanais: bool = False,
    abas_extras: Mapping[str, Sequence[Sequence[CelulaTeste]]] | None = None,
    linhas_vazias_formatadas: int = 0,
    linha_total: CelulaTeste = None,
    nome_aba: str = "Produção",
    zeros_codigo: bool = False,
) -> bytes:
    padrao = [
        "Número Apólice",
        "Data Emissão",
        "$ Premio Emitido Líquido",
        "Código Corretor",
        "Nome Corretor",
        "Data Movto",
    ]
    cabecalho = colunas if colunas is not None else padrao
    livro = Workbook()
    aba = livro.active
    assert aba is not None
    aba.title = nome_aba
    aba.append(cabecalho)

    for item in linhas:
        row_idx = aba.max_row + 1
        for col_idx, titulo in enumerate(cabecalho, 1):
            celula = aba.cell(row_idx, col_idx, item.get(titulo))
            if (
                zeros_codigo
                and titulo.strip().lower().startswith("c")
                and isinstance(celula.value, int)
            ):
                celula.number_format = "000000"

    if linhas_vazias_formatadas > 0:
        preenchimento = PatternFill(start_color="EEEEEE", end_color="EEEEEE", fill_type="solid")
        inicio = aba.max_row + 1
        for offset in range(linhas_vazias_formatadas):
            aba.cell(inicio + offset, 1).fill = preenchimento

    if linha_total is not None:
        row_idx = aba.max_row + 1
        for col_idx, titulo in enumerate(cabecalho, 1):
            if "premio" in titulo.lower() or "prêmio" in titulo.lower():
                aba.cell(row_idx, col_idx, linha_total)

    if abas_semanais:
        for numero_semana in range(1, 5):
            sem = livro.create_sheet(f"SEMANA {numero_semana}")
            sem.append(padrao)
            sem.append(
                [APOLICE_FICTICIA, date(2026, 3, 5), 9999.99, "888888", "Semanal", date(2026, 3, 5)]
            )

    if abas_extras:
        for extra_nome, extra_linhas in abas_extras.items():
            extra = livro.create_sheet(extra_nome)
            for linha in extra_linhas:
                extra.append(linha)

    buf = BytesIO()
    livro.save(buf)
    return buf.getvalue()


def _xls_mapfre(
    linhas: list[tuple[object, ...]],
    *,
    cabecalho: tuple[str, ...] = (
        "Número Apólice",
        "Data Emissão",
        "$ Premio Emitido Líquido",
        "Código Corretor",
        "Nome Corretor",
        "Data Movto",
    ),
    datemode_1904: bool = False,
    abas_semanais: bool = False,
    aba_notas: bool = False,
    linha_total: object | None = None,
    linhas_vazias_formatadas: int = 0,
) -> bytes:
    livro = xlwt.Workbook()
    livro.dates_1904 = datemode_1904
    aba = livro.add_sheet("Relatório")
    estilo_data = xlwt.easyxf(num_format_str="DD/MM/YYYY")
    estilo_codigo = xlwt.easyxf(num_format_str="000000")

    for col_idx, titulo in enumerate(cabecalho):
        aba.write(0, col_idx, titulo)

    row_idx = 1
    for linha in linhas:
        for col_idx, valor in enumerate(linha):
            if isinstance(valor, date):
                aba.write(row_idx, col_idx, valor, estilo_data)
            elif col_idx == cabecalho.index("Código Corretor") and isinstance(valor, int):
                aba.write(row_idx, col_idx, valor, estilo_codigo)
            else:
                aba.write(row_idx, col_idx, valor)
        row_idx += 1

    if linhas_vazias_formatadas > 0:
        estilo_vazio = xlwt.easyxf("pattern: pattern solid, fore_colour gray25;")
        for offset in range(linhas_vazias_formatadas):
            aba.write(row_idx + offset, 0, "", estilo_vazio)
        row_idx += linhas_vazias_formatadas

    if linha_total is not None:
        aba.write(row_idx, cabecalho.index("$ Premio Emitido Líquido"), linha_total)

    if abas_semanais:
        for n in range(1, 5):
            sem = livro.add_sheet(f"SEMANA {n}")
            for col_idx, titulo in enumerate(cabecalho):
                sem.write(0, col_idx, titulo)
            sem.write(1, 0, APOLICE_FICTICIA)
            sem.write(1, 1, date(2026, 3, 1), estilo_data)
            sem.write(1, 2, 5000.0)
            sem.write(1, 3, "999")
            sem.write(1, 4, "Semanal")
            sem.write(1, 5, date(2026, 3, 1), estilo_data)

    if aba_notas:
        livro.add_sheet("Notas").write(0, 0, "Observação")

    buf = BytesIO()
    livro.save(buf)
    return buf.getvalue()


def test_sugerir_mes_com_e_sem_acento() -> None:
    assert sugerir_mes("1 - Emissão Janeiro - 2026 - MAPFRE.xlsx") == date(2026, 1, 1)
    assert sugerir_mes("3 - Emissao Marco - 2026 - MAPFRE.xls") == date(2026, 3, 1)
    assert sugerir_mes("12 - Emissão Dezembro - 2025 - MAPFRE (1).xlsx") == date(2025, 12, 1)
    assert sugerir_mes("relatorio_sem_mes.xlsx") is None


def test_xlsx_poucas_e_muitas_colunas_em_ordem_trocada_e_ramo_poduto() -> None:
    colunas_trocadas = [
        "Segurado",
        "CPF",
        "Ramo/Poduto",
        "  nome   corretor ",
        "CODIGO CORRETOR",
        "Data  Emissao",
        "Numero   Apolice",
        "$  Premio   Emitido Liquido",
        "Data Movto",
        "Coluna Extra Ignorada",
    ]
    linhas: list[dict[str, CelulaTeste]] = [
        {
            "Segurado": SEGURADO_FICTICIO,
            "CPF": CPF_FICTICIO,
            "Ramo/Poduto": "Auto",
            "  nome   corretor ": "Corretora Alfa",
            "CODIGO CORRETOR": "116624.0",
            "Data  Emissao": date(2026, 3, 10),
            "Numero   Apolice": APOLICE_FICTICIA,
            "$  Premio   Emitido Liquido": 1234.56,
            "Data Movto": date(2026, 3, 11),
            "Coluna Extra Ignorada": "x",
        },
        {
            "Segurado": SEGURADO_FICTICIO,
            "CPF": CPF_FICTICIO,
            "Ramo/Poduto": "Residencial",
            "  nome   corretor ": "Corretora Beta",
            "CODIGO CORRETOR": "00042",
            "Data  Emissao": "20/03/2026",
            "Numero   Apolice": "AP-0002",
            "$  Premio   Emitido Liquido": "100,00",
            "Data Movto": "21/03/2026",
            "Coluna Extra Ignorada": "y",
        },
    ]
    dados = _xlsx_mapfre(linhas, colunas=colunas_trocadas, linha_total=1334.56)
    resultado = ler(dados, nome=NOME_ARQUIVO)

    assert isinstance(resultado, RelatorioMapfre)
    assert resultado.mes == date(2026, 3, 1)
    assert resultado.lancamentos == 2
    assert resultado.total_centavos == 133456
    assert resultado.sha256 == hashlib.sha256(dados).hexdigest()
    assert resultado.avisos == ()
    assert resultado.totais_por_codigo == (
        TotalCorretorMapfre(codigo="00042", nome="Corretora Beta", lancamentos=1, centavos=10000),
        TotalCorretorMapfre(codigo="116624", nome="Corretora Alfa", lancamentos=1, centavos=123456),
    )
    assert any("Linha de total confere" in c for c in resultado.conferencias)

    texto_retorno = repr(resultado)
    assert APOLICE_FICTICIA not in texto_retorno
    assert SEGURADO_FICTICIO not in texto_retorno
    assert CPF_FICTICIO not in texto_retorno
    assert "MAPFRE" not in texto_retorno


def test_xlsx_poucas_colunas_sem_data_movto_gera_aviso() -> None:
    colunas = [
        "Número Apólice",
        "Data Emissão",
        "$ Premio Emitido Líquido",
        "Código Corretor",
        "Nome Corretor",
    ]
    dados = _xlsx_mapfre(
        [
            {
                "Número Apólice": APOLICE_FICTICIA,
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": 500,
                "Código Corretor": 42,
                "Nome Corretor": "Corretora Alfa",
            }
        ],
        colunas=colunas,
        zeros_codigo=True,
    )
    resultado = ler(dados, nome="relatorio.xlsx", mes=date(2026, 3, 15))
    assert resultado.mes == date(2026, 3, 1)
    assert resultado.totais_por_codigo == (
        TotalCorretorMapfre(codigo="000042", nome="Corretora Alfa", lancamentos=1, centavos=50000),
    )
    assert resultado.avisos == ("Coluna Data Movto ausente.",)

    with pytest.raises(ErroImportacao, match=r"informe o mês"):
        ler(dados, nome="relatorio.xlsx")


def test_sem_numero_apolice_avisa_e_ainda_separa_linha_de_total() -> None:
    colunas = [
        "Data Emissão",
        "$ Premio Emitido Líquido",
        "Código Corretor",
        "Nome Corretor",
        "Data Movto",
    ]
    venda: dict[str, CelulaTeste] = {
        "Data Emissão": date(2026, 6, 1),
        "$ Premio Emitido Líquido": 500,
        "Código Corretor": 42,
        "Nome Corretor": "Corretora Alfa",
        "Data Movto": 202606,
    }
    total: dict[str, CelulaTeste] = {"$ Premio Emitido Líquido": 500}
    resultado = ler(
        _xlsx_mapfre([venda, total], colunas=colunas), nome="r.xlsx", mes=date(2026, 6, 1)
    )
    assert (resultado.lancamentos, resultado.total_centavos) == (1, 50000)
    assert resultado.avisos == ("Coluna Número Apólice ausente.",)

    incompleta = {k: v for k, v in venda.items() if k != "Código Corretor"}
    with pytest.raises(ErroImportacao, match=r"Linha 3 com campos incompletos"):
        ler(_xlsx_mapfre([venda, incompleta], colunas=colunas), nome="r.xlsx", mes=date(2026, 6, 1))


@pytest.mark.parametrize("datemode_1904", [False, True])
def test_xls_com_datemode_zeros_e_abas_semanais(datemode_1904: bool) -> None:
    dados = _xls_mapfre(
        [
            (APOLICE_FICTICIA, date(2026, 3, 5), 1000.5, 42, "Corretora Alfa", date(2026, 3, 6)),
            ("AP-2", "15/03/2026", "-250,25", "116624.0", "Corretora Beta", "16/03/2026"),
        ],
        datemode_1904=datemode_1904,
        abas_semanais=True,
        linha_total=750.25,
    )
    resultado = ler(dados, nome="3 - Emissao Marco - 2026 - MAPFRE.xls")
    assert resultado.mes == date(2026, 3, 1)
    assert resultado.lancamentos == 2
    assert resultado.total_centavos == 75025
    assert resultado.totais_por_codigo == (
        TotalCorretorMapfre(codigo="000042", nome="Corretora Alfa", lancamentos=1, centavos=100050),
        TotalCorretorMapfre(codigo="116624", nome="Corretora Beta", lancamentos=1, centavos=-25025),
    )
    assert any("abas semanais ignoradas" in c for c in resultado.conferencias)


def test_xls_com_aba_de_notas_no_fim_le_o_relatorio() -> None:
    venda = (APOLICE_FICTICIA, date(2026, 3, 5), 10.0, 42, "Corretora Alfa", date(2026, 3, 6))
    dados = _xls_mapfre([venda], aba_notas=True)
    assert ler(dados, nome="3 - Emissao Marco - 2026 - MAPFRE.xls").total_centavos == 1000


def test_valores_negativos_e_residuo_excel_vs_mais_de_duas_casas() -> None:
    dados = _xlsx_mapfre(
        [
            {
                "Número Apólice": "AP-1",
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": 100.10000000000001,
                "Código Corretor": "001",
                "Nome Corretor": "Alfa",
                "Data Movto": date(2026, 3, 2),
            },
            {
                "Número Apólice": "AP-2",
                "Data Emissão": date(2026, 3, 2),
                "$ Premio Emitido Líquido": "-R$ 150,25",
                "Código Corretor": "001",
                "Nome Corretor": "Alfa",
                "Data Movto": date(2026, 3, 3),
            },
        ],
        linha_total=-50.15,
    )
    resultado = ler(dados, nome=NOME_ARQUIVO)
    assert resultado.total_centavos == -5015
    assert resultado.lancamentos == 2

    dados_tres_casas = _xlsx_mapfre(
        [
            {
                "Número Apólice": "AP-1",
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": 100.123,
                "Código Corretor": "001",
                "Nome Corretor": "Alfa",
                "Data Movto": date(2026, 3, 2),
            }
        ]
    )
    with pytest.raises(ErroImportacao, match=r"linha 2.*\$ Premio Emitido Líquido"):
        ler(dados_tres_casas, nome=NOME_ARQUIVO)

    # Limite exato de 0,0001 é aceito; 0,0002 é recusado.
    dados_no_limite = _xlsx_mapfre(
        [
            {
                "Número Apólice": "AP-1",
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": 100.1001,
                "Código Corretor": 116624.0,
                "Nome Corretor": "Alfa",
                "Data Movto": date(2026, 3, 2),
            }
        ]
    )
    ok = ler(dados_no_limite, nome=NOME_ARQUIVO)
    assert ok.total_centavos == 10010
    assert ok.totais_por_codigo[0].codigo == "116624"

    dados_acima_limite = _xlsx_mapfre(
        [
            {
                "Número Apólice": "AP-1",
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": 100.1002,
                "Código Corretor": "1",
                "Nome Corretor": "Alfa",
                "Data Movto": date(2026, 3, 2),
            }
        ]
    )
    with pytest.raises(ErroImportacao, match=r"linha 2.*\$ Premio Emitido Líquido"):
        ler(dados_acima_limite, nome=NOME_ARQUIVO)


def test_codigo_com_dois_nomes_gera_aviso_e_soma_por_codigo() -> None:
    dados = _xlsx_mapfre(
        [
            {
                "Número Apólice": "AP-1",
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": 100.00,
                "Código Corretor": "007",
                "Nome Corretor": "Corretora Nome Um",
                "Data Movto": date(2026, 3, 2),
            },
            {
                "Número Apólice": "AP-2",
                "Data Emissão": date(2026, 3, 2),
                "$ Premio Emitido Líquido": 200.00,
                "Código Corretor": "007",
                "Nome Corretor": "Corretora Nome Dois",
                "Data Movto": date(2026, 3, 3),
            },
        ]
    )
    resultado = ler(dados, nome=NOME_ARQUIVO)
    assert resultado.total_centavos == 30000
    assert resultado.lancamentos == 2
    assert resultado.totais_por_codigo == (
        TotalCorretorMapfre(codigo="007", nome="Corretora Nome Um", lancamentos=2, centavos=30000),
    )
    assert resultado.avisos == (
        "Linha 3: coluna Nome Corretor traz nome diferente para o mesmo código.",
    )
    assert "Corretora Nome" not in resultado.avisos[0]


def test_milhares_de_linhas_vazias_formatadas_xlsx_e_xls() -> None:
    dados_xlsx = _xlsx_mapfre(
        [
            {
                "Número Apólice": "AP-1",
                "Data Emissão": date(2026, 3, 10),
                "$ Premio Emitido Líquido": 10.0,
                "Código Corretor": "1",
                "Nome Corretor": "Alfa",
                "Data Movto": date(2026, 3, 11),
            }
        ],
        linhas_vazias_formatadas=2500,
    )
    assert ler(dados_xlsx, nome=NOME_ARQUIVO).total_centavos == 1000

    dados_xls = _xls_mapfre(
        [("AP-1", date(2026, 3, 10), 10.0, "1", "Alfa", date(2026, 3, 11))],
        linhas_vazias_formatadas=2500,
    )
    assert ler(dados_xls, nome="3 - Emissao Marco - 2026 - MAPFRE.xls").total_centavos == 1000


def test_linha_de_total_errada_recusa() -> None:
    dados = _xlsx_mapfre(
        [
            {
                "Número Apólice": "AP-1",
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": 100.0,
                "Código Corretor": "1",
                "Nome Corretor": "Alfa",
                "Data Movto": date(2026, 3, 2),
            }
        ],
        linha_total=200.0,
    )
    with pytest.raises(ErroImportacao, match=r"Linha de total \(linha 3\) diverge"):
        ler(dados, nome=NOME_ARQUIVO)


def test_datas_de_outro_mes_recusa_dizendo_o_mes() -> None:
    dados = _xlsx_mapfre(
        [
            {
                "Número Apólice": "AP-1",
                "Data Emissão": date(2026, 2, 15),
                "$ Premio Emitido Líquido": 100.0,
                "Código Corretor": "1",
                "Nome Corretor": "Alfa",
                "Data Movto": date(2026, 2, 16),
            }
        ]
    )
    with pytest.raises(ErroImportacao, match=r"fevereiro/2026.*março/2026"):
        ler(dados, nome=NOME_ARQUIVO)

    # Gestor trocou o mês para fevereiro: aí aceita.
    assert ler(dados, nome=NOME_ARQUIVO, mes=date(2026, 2, 1)).mes == date(2026, 2, 1)


def test_sem_codigo_corretor_recusa_e_diz_qual() -> None:
    dados = _xlsx_mapfre(
        [
            {
                "Número Apólice": "AP-1",
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": 100.0,
                "Nome Corretor": "Alfa",
                "Data Movto": date(2026, 3, 2),
            }
        ],
        colunas=[
            "Número Apólice",
            "Data Emissão",
            "$ Premio Emitido Líquido",
            "Nome Corretor",
            "Data Movto",
        ],
    )
    with pytest.raises(ErroImportacao, match=r"Coluna obrigatória ausente: Código Corretor"):
        ler(dados, nome=NOME_ARQUIVO)


def test_coluna_obrigatoria_repetida_recusa() -> None:
    dados = _xlsx_mapfre(
        [
            {
                "Número Apólice": "AP-1",
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": 100.0,
                "Código Corretor": "1",
                "Nome Corretor": "Alfa",
            }
        ],
        colunas=[
            "Número Apólice",
            "Data Emissão",
            "$ Premio Emitido Líquido",
            "Código Corretor",
            "Codigo Corretor",
            "Nome Corretor",
        ],
    )
    with pytest.raises(ErroImportacao, match=r"Coluna obrigatória repetida: Código Corretor"):
        ler(dados, nome=NOME_ARQUIVO)


def test_duas_abas_candidatas_recusa() -> None:
    outra: list[list[CelulaTeste]] = [
        [
            "Número Apólice",
            "Data Emissão",
            "$ Premio Emitido Líquido",
            "Código Corretor",
            "Nome Corretor",
        ],
        ["AP-2", date(2026, 3, 1), 50.0, "2", "Beta"],
    ]
    dados = _xlsx_mapfre(
        [
            {
                "Número Apólice": "AP-1",
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": 100.0,
                "Código Corretor": "1",
                "Nome Corretor": "Alfa",
            }
        ],
        abas_extras={"Outra Aba": outra},
    )
    with pytest.raises(ErroImportacao, match=r"Mais de uma aba candidata"):
        ler(dados, nome=NOME_ARQUIVO)


def test_somente_abas_semanais_recusa() -> None:
    livro = Workbook()
    aba = livro.active
    assert aba is not None
    aba.title = "SEMANA 1"
    aba.append(
        [
            "Número Apólice",
            "Data Emissão",
            "$ Premio Emitido Líquido",
            "Código Corretor",
            "Nome Corretor",
        ]
    )
    aba.append(["AP-1", date(2026, 3, 1), 100.0, "1", "Alfa"])
    buf = BytesIO()
    livro.save(buf)

    with pytest.raises(ErroImportacao, match=r"Nenhuma aba candidata"):
        ler(buf.getvalue(), nome=NOME_ARQUIVO)


def test_linha_com_parte_dos_campos_e_data_ilegivel_recusam_com_linha() -> None:
    dados_parcial = _xlsx_mapfre(
        [
            {
                "Número Apólice": APOLICE_FICTICIA,
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": 100.0,
                "Código Corretor": None,
                "Nome Corretor": SEGURADO_FICTICIO,
            }
        ]
    )
    with pytest.raises(ErroImportacao, match=r"Linha 2 com campos incompletos"):
        ler(dados_parcial, nome=NOME_ARQUIVO)

    dados_data_ruim = _xlsx_mapfre(
        [
            {
                "Número Apólice": APOLICE_FICTICIA,
                "Data Emissão": "31/02/2026-SEGURADO-SIGILOSO",
                "$ Premio Emitido Líquido": 100.0,
                "Código Corretor": "1",
                "Nome Corretor": "Alfa",
            }
        ]
    )
    with pytest.raises(ErroImportacao, match=r"Data ilegível na linha 2, coluna Data Emissão"):
        ler(dados_data_ruim, nome=NOME_ARQUIVO)


def test_arquivo_acima_de_20mb_e_arquivo_que_nao_e_planilha() -> None:
    acima = b"PK" + b"\x00" * (20 * 1024 * 1024)
    with pytest.raises(ErroImportacao, match=r"20 MB"):
        ler(acima, nome=NOME_ARQUIVO)

    for nome, conteudo in (
        (NOME_ARQUIVO, b"texto comum nao e planilha"),
        ("relatorio.pdf", b"%PDF-1.4\n..."),
        ("relatorio.xls", b"nao-ole2"),
    ):
        with pytest.raises(ErroImportacao, match=r"planilha|Formato inválido"):
            ler(conteudo, nome=nome)


def test_recusa_zip_bomb_antes_de_abrir_xlsx() -> None:
    dados = BytesIO(
        _xlsx_mapfre(
            [
                {
                    "Número Apólice": "AP-1",
                    "Data Emissão": date(2026, 3, 1),
                    "$ Premio Emitido Líquido": 100.0,
                    "Código Corretor": "1",
                    "Nome Corretor": "Alfa",
                }
            ]
        )
    )
    with ZipFile(dados, "a", ZIP_DEFLATED) as z, z.open("xl/enchimento.bin", "w") as parte:
        for _ in range(101):
            parte.write(bytes(1024**2))

    with pytest.raises(ErroImportacao, match=r"limites internos"):
        ler(dados.getvalue(), nome=NOME_ARQUIVO)


def test_mensagem_de_erro_nao_expoe_conteudo_de_celula() -> None:
    segredo = "CPF-12345678900-SEGURADO-SIGILOSO"
    dados = _xlsx_mapfre(
        [
            {
                "Número Apólice": APOLICE_FICTICIA,
                "Data Emissão": date(2026, 3, 1),
                "$ Premio Emitido Líquido": segredo,
                "Código Corretor": "1",
                "Nome Corretor": "Alfa",
            }
        ]
    )
    with pytest.raises(ErroImportacao) as exc_info:
        ler(dados, nome=NOME_ARQUIVO)

    mensagem = str(exc_info.value)
    assert "linha 2" in mensagem
    assert "$ Premio Emitido Líquido" in mensagem
    assert segredo not in mensagem
    assert APOLICE_FICTICIA not in mensagem
    assert "Alfa" not in mensagem


def _linha(valor: CelulaTeste) -> dict[str, CelulaTeste]:
    return {
        "Número Apólice": "AP-1",
        "Data Emissão": date(2026, 3, 1),
        "$ Premio Emitido Líquido": valor,
        "Código Corretor": "1",
        "Nome Corretor": "Alfa",
        "Data Movto": date(2026, 3, 2),
    }


@pytest.mark.parametrize("valor", ["25%", "R$ 25%"])
def test_percentual_na_coluna_de_dinheiro_recusa(valor: str) -> None:
    with pytest.raises(ErroImportacao, match=r"linha 2.*\$ Premio Emitido Líquido"):
        ler(_xlsx_mapfre([_linha(valor)]), nome=NOME_ARQUIVO)


@pytest.mark.parametrize("valor", [True, False])
def test_booleano_do_xls_na_coluna_de_dinheiro_recusa(valor: bool) -> None:
    dados = _xls_mapfre([tuple(_linha(valor).values())])
    with pytest.raises(ErroImportacao, match=r"linha 2.*\$ Premio Emitido Líquido"):
        ler(dados, nome="3 - Emissão Março - 2026 - MAPFRE.xls")


def test_busca_do_cabecalho_para_depois_de_muitas_linhas_vazias() -> None:
    livro = load_workbook(BytesIO(_xlsx_mapfre([_linha(100.0)])))
    livro.worksheets[0].insert_rows(1, 300)
    saida = BytesIO()
    livro.save(saida)
    with pytest.raises(ErroImportacao, match="Nenhuma aba candidata"):
        ler(saida.getvalue(), nome=NOME_ARQUIVO)


@pytest.mark.parametrize("posicao", [28, 30, 51, 534])  # cada um levanta um erro diferente do xlrd
def test_xls_corrompido_vira_erro_de_importacao(posicao: int) -> None:
    dados = bytearray(_xls_mapfre([tuple(_linha(100.0).values())]))
    dados[posicao] = 0 if posicao == 30 else 255
    with pytest.raises(ErroImportacao, match="Não foi possível ler a planilha"):
        ler(bytes(dados), nome="3 - Emissao Marco - 2026 - MAPFRE.xls")
