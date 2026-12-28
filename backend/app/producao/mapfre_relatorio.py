"""Leitor puro do relatório mensal da MAPFRE (spec 064, parte 1).

Lê planilhas `.xlsx` e `.xls` em memória, aplica as regras de estrutura, conferência de mês,
totais e código de corretor, sem persistência nem conteúdo de célula em erros/avisos.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO, StringIO
from pathlib import PurePath
from xml.parsers import expat
from zipfile import ZipFile

import xlrd  # type: ignore[import-untyped]
from openpyxl import load_workbook

from .importadores.modelos import ErroImportacao
from .importadores.normalizacao import normalizar, numero, texto

MIB = 1024**2
MAX_ARQUIVO = 20 * MIB
MAX_DESCOMPACTADO = 100 * MIB
MAX_ENTRADAS_ZIP = 256
MAX_VAZIAS_SEGUIDAS = 200
MAX_LINHAS_CABECALHO = 20
TOLERANCIA_CENTAVO = Decimal("0.0001")
ASSINATURA_XLS = bytes.fromhex("d0cf11e0a1b11ae1")

CHAVE_APOLICE = "numero apolice"
CHAVE_DATA = "data emissao"
CHAVE_VALOR = "premio emitido liquido"
CHAVE_CODIGO = "codigo corretor"
CHAVE_NOME = "nome corretor"
CHAVE_DATA_MOVTO = "data movto"

ORDEM_OBRIGATORIAS: tuple[str, ...] = (
    CHAVE_DATA,
    CHAVE_VALOR,
    CHAVE_CODIGO,
    CHAVE_NOME,
)
OBRIGATORIAS: dict[str, str] = {
    CHAVE_DATA: "Data Emissão",
    CHAVE_VALOR: "$ Premio Emitido Líquido",
    CHAVE_CODIGO: "Código Corretor",
    CHAVE_NOME: "Nome Corretor",
}
# A apólice só ajuda a reconhecer linha incompleta: há mês real em que a coluna não vem.
RECONHECIDAS = {CHAVE_APOLICE: "Número Apólice", **OBRIGATORIAS}
SEMANA_RE = re.compile(r"^semana \d+$")
MES_ARQUIVO_RE = re.compile(r"\bemissao\s+([a-z]+)\s+(20\d{2})\s+mapfre\b")
DATA_BR_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?$")
DATA_ISO_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T\s]\d{1,2}:\d{2}(?::\d{2})?)?$")
ZERO_PAD_RE = re.compile(r"0+")

NOMES_MESES: tuple[str, ...] = (
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)
MESES_POR_CHAVE: dict[str, int] = {
    normalizar(nome): indice for indice, nome in enumerate(NOMES_MESES, 1)
}


@dataclass(frozen=True, kw_only=True)
class TotalCorretorMapfre:
    codigo: str
    nome: str
    lancamentos: int
    centavos: int


@dataclass(frozen=True, kw_only=True)
class RelatorioMapfre:
    mes: date
    lancamentos: int
    total_centavos: int
    sha256: str
    totais_por_codigo: tuple[TotalCorretorMapfre, ...]
    conferencias: tuple[str, ...]
    avisos: tuple[str, ...]


@dataclass(kw_only=True)
class _AcumuladorCorretor:
    nome: str
    lancamentos: int
    centavos: int


@dataclass(frozen=True, kw_only=True)
class _Celula:
    valor: object
    erro: bool = False
    formato: str = ""
    xls_date: bool = False
    datemode: int = 0

    @property
    def vazia(self) -> bool:
        return not self.erro and not texto(self.valor)


@dataclass(frozen=True, kw_only=True)
class _AnaliseAba:
    indice_aba: int
    linha_cabecalho: int
    indices: dict[str, int]
    repetidas: tuple[str, ...]
    tem_data_movto: bool


def sugerir_mes(nome: str) -> date | None:
    """Extrai o mês sugerido de nomes no padrão `N - Emissão <Mês> - <Ano> - MAPFRE`."""
    if not nome:
        return None
    stem = PurePath(nome.replace("\\", "/")).stem
    match = MES_ARQUIVO_RE.search(normalizar(stem))
    if match is None:
        return None
    mes_num = MESES_POR_CHAVE.get(match.group(1))
    if mes_num is None:
        return None
    return date(int(match.group(2)), mes_num, 1)


def _formatar_mes(mes: date) -> str:
    return f"{NOMES_MESES[mes.month - 1]}/{mes.year}"


def _recusar_doctype(*_args: object) -> None:
    raise ErroImportacao("Declaração XML não permitida.")


def _validar_zip(dados: bytes) -> None:
    with ZipFile(BytesIO(dados)) as z:
        entradas = z.infolist()
        if (
            len(entradas) > MAX_ENTRADAS_ZIP
            or sum(e.file_size for e in entradas) > MAX_DESCOMPACTADO
        ):
            raise ErroImportacao("Planilha excede limites internos.")
        for entrada in entradas:
            if entrada.flag_bits & 1:
                raise ErroImportacao("Planilha criptografada.")
            if entrada.filename.lower().endswith((".xml", ".rels")):
                parser = expat.ParserCreate()
                parser.StartDoctypeDeclHandler = _recusar_doctype
                with z.open(entrada) as xml:
                    parser.ParseFile(xml)


def _detectar_formato(dados: bytes, nome: str) -> str:
    sufixo = PurePath(nome.replace("\\", "/")).suffix.lower() if nome else ""
    if sufixo and sufixo not in (".xlsx", ".xls"):
        raise ErroImportacao("Formato inválido: envie um arquivo .xlsx ou .xls.")
    if dados.startswith(ASSINATURA_XLS):
        if sufixo == ".xlsx":
            raise ErroImportacao("O arquivo não é uma planilha Excel (.xlsx ou .xls) válida.")
        return "xls"
    if dados.startswith(b"PK"):
        if sufixo == ".xls":
            raise ErroImportacao("O arquivo não é uma planilha Excel (.xlsx ou .xls) válida.")
        return "xlsx"
    raise ErroImportacao("O arquivo não é uma planilha Excel (.xlsx ou .xls) válida.")


def _eh_aba_semanal(nome_aba: str) -> bool:
    return SEMANA_RE.fullmatch(normalizar(nome_aba)) is not None


def _analisar_cabecalho(valores: Sequence[object]) -> tuple[dict[str, int], tuple[str, ...], bool]:
    indices: dict[str, int] = {}
    repetidas: list[str] = []
    tem_data_movto = False
    for coluna, valor in enumerate(valores):
        chave = normalizar(valor)
        if chave == CHAVE_DATA_MOVTO:
            tem_data_movto = True
        if chave not in RECONHECIDAS:
            continue
        if chave in indices:
            if chave not in repetidas:
                repetidas.append(chave)
            continue
        indices[chave] = coluna
    return indices, tuple(repetidas), tem_data_movto


def _escolher_aba(
    abas: Sequence[tuple[int, str, Iterable[tuple[int, Sequence[object]]]]],
) -> tuple[_AnaliseAba, int]:
    candidatas: list[_AnaliseAba] = []
    parciais: list[_AnaliseAba] = []
    semanais_ignoradas = 0

    for indice_aba, nome_aba, linhas_iniciais in abas:
        if _eh_aba_semanal(nome_aba):
            semanais_ignoradas += 1
            continue
        melhor: _AnaliseAba | None = None
        nao_vazias = vazias_seguidas = 0
        for linha_num, valores in linhas_iniciais:
            if not any(texto(v) for v in valores):
                vazias_seguidas += 1
                if vazias_seguidas >= MAX_VAZIAS_SEGUIDAS:
                    break
                continue
            vazias_seguidas = 0
            nao_vazias += 1
            indices, repetidas, tem_data_movto = _analisar_cabecalho(valores)
            atual = _AnaliseAba(
                indice_aba=indice_aba,
                linha_cabecalho=linha_num,
                indices=indices,
                repetidas=repetidas,
                tem_data_movto=tem_data_movto,
            )
            if melhor is None or len(atual.indices) > len(melhor.indices):
                melhor = atual
            if OBRIGATORIAS.keys() <= atual.indices.keys() or nao_vazias >= MAX_LINHAS_CABECALHO:
                break
        if melhor is None:
            continue
        if OBRIGATORIAS.keys() <= melhor.indices.keys():
            candidatas.append(melhor)
        elif melhor.indices:
            parciais.append(melhor)

    if len(candidatas) > 1:
        raise ErroImportacao("Mais de uma aba candidata encontrada na planilha.")
    if len(candidatas) == 1:
        escolhida = candidatas[0]
        if escolhida.repetidas:
            nome_col = RECONHECIDAS[escolhida.repetidas[0]]
            raise ErroImportacao(f"Coluna obrigatória repetida: {nome_col}.")
        return escolhida, semanais_ignoradas

    if parciais:
        melhor_parcial = max(parciais, key=lambda item: len(item.indices))
        faltantes = [
            OBRIGATORIAS[chave]
            for chave in ORDEM_OBRIGATORIAS
            if chave not in melhor_parcial.indices
        ]
        raise ErroImportacao(f"Coluna obrigatória ausente: {', '.join(faltantes)}.")

    raise ErroImportacao("Nenhuma aba candidata com as colunas obrigatórias foi encontrada.")


def _ler_codigo(celula: _Celula, ordinal: int) -> str:
    nome_col = OBRIGATORIAS[CHAVE_CODIGO]
    if celula.erro:
        raise ErroImportacao(f"Valor inválido na linha {ordinal}, coluna {nome_col}.")
    valor = celula.valor
    if isinstance(valor, bool):
        raise ErroImportacao(f"Valor inválido na linha {ordinal}, coluna {nome_col}.")
    if isinstance(valor, int):
        if ZERO_PAD_RE.fullmatch(celula.formato):
            return str(valor).zfill(len(celula.formato))
        return str(valor)
    if isinstance(valor, float):
        if not math.isfinite(valor):
            raise ErroImportacao(f"Valor inválido na linha {ordinal}, coluna {nome_col}.")
        if valor.is_integer():
            if ZERO_PAD_RE.fullmatch(celula.formato):
                return str(int(valor)).zfill(len(celula.formato))
            return str(int(valor))
        return re.sub(r"(?<=\d)\.0+$", "", texto(valor))
    return re.sub(r"(?<=\d)\.0+$", "", texto(valor))


def _ler_centavos(celula: _Celula, ordinal: int) -> int:
    nome_col = OBRIGATORIAS[CHAVE_VALOR]
    if celula.erro:
        raise ErroImportacao(f"Valor inválido na linha {ordinal}, coluna {nome_col}.")
    valor = celula.valor
    if isinstance(valor, bool):
        raise ErroImportacao(f"Valor inválido na linha {ordinal}, coluna {nome_col}.")
    if isinstance(valor, (int, float)):
        try:
            dec = Decimal(str(valor))
        except Exception:
            raise ErroImportacao(f"Valor inválido na linha {ordinal}, coluna {nome_col}.") from None
        if not dec.is_finite():
            raise ErroImportacao(f"Valor inválido na linha {ordinal}, coluna {nome_col}.")
    else:
        bruto = texto(valor)
        if "%" in bruto:  # `numero` aceita e tira o sinal: serve para percentual, não para dinheiro
            raise ErroImportacao(f"Valor inválido na linha {ordinal}, coluna {nome_col}.")
        bruto = re.sub(r"^\s*([+-])\s*R\$\s*", r"\1", bruto, flags=re.IGNORECASE)
        bruto = re.sub(r"^\s*R\$\s*", "", bruto, flags=re.IGNORECASE).strip()
        try:
            dec_texto = numero(bruto, ordinal, 1)
        except ErroImportacao:
            raise ErroImportacao(f"Valor inválido na linha {ordinal}, coluna {nome_col}.") from None
        if dec_texto is None:
            raise ErroImportacao(f"Valor inválido na linha {ordinal}, coluna {nome_col}.")
        dec = dec_texto

    centavos_dec = (dec * 100).to_integral_value(rounding=ROUND_HALF_UP)
    if abs(dec - centavos_dec / Decimal(100)) > TOLERANCIA_CENTAVO:
        raise ErroImportacao(
            f"Valor com mais de duas casas decimais na linha {ordinal}, coluna {nome_col}."
        )
    return int(centavos_dec)


def _ler_data(celula: _Celula, ordinal: int) -> date:
    nome_col = OBRIGATORIAS[CHAVE_DATA]
    if celula.erro:
        raise ErroImportacao(f"Data ilegível na linha {ordinal}, coluna {nome_col}.")
    valor = celula.valor
    if isinstance(valor, bool):
        raise ErroImportacao(f"Data ilegível na linha {ordinal}, coluna {nome_col}.")
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    if celula.xls_date:
        if not isinstance(valor, (int, float)):
            raise ErroImportacao(f"Data ilegível na linha {ordinal}, coluna {nome_col}.")
        try:
            dt: datetime = xlrd.xldate_as_datetime(float(valor), celula.datemode)
            return dt.date()
        except (xlrd.XLDateError, ValueError, OverflowError):
            raise ErroImportacao(f"Data ilegível na linha {ordinal}, coluna {nome_col}.") from None
    if isinstance(valor, str):
        bruto = texto(valor)
        match_br = DATA_BR_RE.fullmatch(bruto)
        if match_br:
            dia, mes_num, ano = map(int, match_br.groups())
            try:
                return date(ano, mes_num, dia)
            except ValueError:
                raise ErroImportacao(
                    f"Data ilegível na linha {ordinal}, coluna {nome_col}."
                ) from None
        match_iso = DATA_ISO_RE.fullmatch(bruto)
        if match_iso:
            ano, mes_num, dia = map(int, match_iso.groups())
            try:
                return date(ano, mes_num, dia)
            except ValueError:
                raise ErroImportacao(
                    f"Data ilegível na linha {ordinal}, coluna {nome_col}."
                ) from None
    raise ErroImportacao(f"Data ilegível na linha {ordinal}, coluna {nome_col}.")


def _processar_linhas(
    linhas: Iterator[tuple[int, dict[str, _Celula] | None]],
    *,
    mes_escolhido: date,
    sha256: str,
    tem_apolice: bool,
    tem_data_movto: bool,
    semanais_ignoradas: int,
) -> RelatorioMapfre:
    avisos: list[str] = []
    if not tem_apolice:
        avisos.append("Coluna Número Apólice ausente.")
    if not tem_data_movto:
        avisos.append("Coluna Data Movto ausente.")

    vazias_seguidas = 0
    lancamentos = 0
    soma_centavos = 0
    total_linha: tuple[int, int] | None = None
    meses_fora: set[tuple[int, int]] = set()
    primeira_linha_mes_fora: int | None = None

    acumulado: dict[str, _AcumuladorCorretor] = {}
    nomes_vistos: dict[str, str] = {}
    codigos_avisados: set[str] = set()

    for ordinal, campos in linhas:
        if campos is None:
            vazias_seguidas += 1
            if vazias_seguidas >= MAX_VAZIAS_SEGUIDAS:
                break
            continue
        vazias_seguidas = 0

        cel_apolice = campos.get(CHAVE_APOLICE)
        cel_data = campos[CHAVE_DATA]
        cel_valor = campos[CHAVE_VALOR]
        cel_codigo = campos[CHAVE_CODIGO]
        cel_nome = campos[CHAVE_NOME]

        apolice_presente = cel_apolice is not None and not cel_apolice.vazia
        presentes = (
            not cel_data.vazia,
            not cel_valor.vazia,
            not cel_codigo.vazia,
            not cel_nome.vazia,
        )
        if not apolice_presente and not any(presentes):
            continue

        # Linha de total: só valor preenchido (regra 5).
        if not apolice_presente and presentes == (False, True, False, False):
            if total_linha is not None:
                raise ErroImportacao(f"Mais de uma linha de total encontrada na linha {ordinal}.")
            total_linha = (ordinal, _ler_centavos(cel_valor, ordinal))
            continue

        if not all(presentes) or (cel_apolice is not None and not apolice_presente):
            raise ErroImportacao(f"Linha {ordinal} com campos incompletos.")

        if (cel_apolice is not None and cel_apolice.erro) or cel_nome.erro:
            raise ErroImportacao(f"Linha {ordinal} com célula inválida.")

        data_emissao = _ler_data(cel_data, ordinal)
        if (data_emissao.year, data_emissao.month) != (mes_escolhido.year, mes_escolhido.month):
            meses_fora.add((data_emissao.year, data_emissao.month))
            if primeira_linha_mes_fora is None:
                primeira_linha_mes_fora = ordinal

        centavos = _ler_centavos(cel_valor, ordinal)
        codigo = _ler_codigo(cel_codigo, ordinal)
        nome_corretor = " ".join(texto(cel_nome.valor).split())
        if not codigo or not nome_corretor:
            raise ErroImportacao(f"Linha {ordinal} com campos incompletos.")

        lancamentos += 1
        soma_centavos += centavos

        chave_nome = normalizar(nome_corretor)
        if codigo not in acumulado:
            acumulado[codigo] = _AcumuladorCorretor(
                nome=nome_corretor, lancamentos=1, centavos=centavos
            )
            nomes_vistos[codigo] = chave_nome
        else:
            registro = acumulado[codigo]
            registro.lancamentos += 1
            registro.centavos += centavos
            if chave_nome != nomes_vistos[codigo] and codigo not in codigos_avisados:
                codigos_avisados.add(codigo)
                avisos.append(
                    f"Linha {ordinal}: coluna {OBRIGATORIAS[CHAVE_NOME]} traz nome diferente para"
                    " o mesmo código."
                )

    if meses_fora:
        mes_esperado = _formatar_mes(mes_escolhido)
        if len(meses_fora) == 1:
            ano, mes_num = next(iter(meses_fora))
            mes_encontrado = _formatar_mes(date(ano, mes_num, 1))
            raise ErroImportacao(
                f"As datas da coluna {OBRIGATORIAS[CHAVE_DATA]} são de {mes_encontrado},"
                f" mas o mês escolhido é {mes_esperado}."
            )
        meses_txt = ", ".join(_formatar_mes(date(a, m, 1)) for a, m in sorted(meses_fora))
        raise ErroImportacao(
            f"Há datas da coluna {OBRIGATORIAS[CHAVE_DATA]} fora do mês escolhido"
            f" ({mes_esperado}): {meses_txt} (linha {primeira_linha_mes_fora})."
        )

    if lancamentos == 0:
        raise ErroImportacao("Planilha sem lançamentos.")

    if total_linha is not None:
        linha_tot, total_linha_centavos = total_linha
        if total_linha_centavos != soma_centavos:
            raise ErroImportacao(
                f"Linha de total (linha {linha_tot}) diverge da soma dos lançamentos."
            )

    totais = tuple(
        TotalCorretorMapfre(
            codigo=cod,
            nome=reg.nome,
            lancamentos=reg.lancamentos,
            centavos=reg.centavos,
        )
        for cod, reg in sorted(acumulado.items(), key=lambda par: par[0])
    )

    conferencias = [
        "Aba única com colunas obrigatórias selecionada"
        + (" (abas semanais ignoradas)." if semanais_ignoradas else "."),
        "Colunas obrigatórias conferidas pelo nome.",
        f"Todas as datas da coluna {OBRIGATORIAS[CHAVE_DATA]} conferidas para"
        f" {_formatar_mes(mes_escolhido)}.",
    ]
    if total_linha is not None:
        conferencias.append("Linha de total confere com a soma dos lançamentos.")

    return RelatorioMapfre(
        mes=mes_escolhido,
        lancamentos=lancamentos,
        total_centavos=soma_centavos,
        sha256=sha256,
        totais_por_codigo=totais,
        conferencias=tuple(conferencias),
        avisos=tuple(avisos),
    )


def _ler_xlsx(dados: bytes, *, mes_escolhido: date, sha256: str) -> RelatorioMapfre:
    _validar_zip(dados)
    livro = load_workbook(BytesIO(dados), read_only=True, data_only=True)
    try:
        folhas = [livro[nome_aba] for nome_aba in livro.sheetnames]
        for folha in folhas:
            folha.reset_dimensions()

        analises = [
            (
                indice,
                nome_aba,
                enumerate(folha.iter_rows(values_only=True), 1),
            )
            for indice, (nome_aba, folha) in enumerate(zip(livro.sheetnames, folhas, strict=True))
        ]
        escolhida, semanais_ignoradas = _escolher_aba(analises)
        folha_escolhida = folhas[escolhida.indice_aba]

        def iter_linhas() -> Iterator[tuple[int, dict[str, _Celula] | None]]:
            for ordinal, row in enumerate(
                folha_escolhida.iter_rows(min_row=escolhida.linha_cabecalho + 1, values_only=False),
                escolhida.linha_cabecalho + 1,
            ):
                if not any(texto(c.value) or c.data_type == "e" for c in row):
                    yield ordinal, None
                    continue
                campos: dict[str, _Celula] = {}
                for chave, col_idx in escolhida.indices.items():
                    if col_idx < len(row):
                        cel = row[col_idx]
                        campos[chave] = _Celula(
                            valor=cel.value,
                            erro=cel.data_type == "e",
                            formato=texto(cel.number_format),
                        )
                    else:
                        campos[chave] = _Celula(valor=None)
                yield ordinal, campos

        return _processar_linhas(
            iter_linhas(),
            mes_escolhido=mes_escolhido,
            sha256=sha256,
            tem_apolice=CHAVE_APOLICE in escolhida.indices,
            tem_data_movto=escolhida.tem_data_movto,
            semanais_ignoradas=semanais_ignoradas,
        )
    finally:
        livro.close()


def _ler_xls(dados: bytes, *, mes_escolhido: date, sha256: str) -> RelatorioMapfre:
    livro = xlrd.open_workbook(
        file_contents=dados, on_demand=True, formatting_info=True, logfile=StringIO()
    )
    try:
        analises = [
            (indice, folha.name, enumerate(map(folha.row_values, range(folha.nrows)), 1))
            for indice, folha in enumerate(livro.sheets())
        ]
        escolhida, semanais_ignoradas = _escolher_aba(analises)
        aba = livro.sheet_by_index(escolhida.indice_aba)
        datemode = livro.datemode

        def iter_linhas() -> Iterator[tuple[int, dict[str, _Celula] | None]]:
            for row_idx in range(escolhida.linha_cabecalho, aba.nrows):
                ordinal = row_idx + 1
                valores = aba.row_values(row_idx)
                tipos = aba.row_types(row_idx)
                if not any(
                    texto(v) or t == xlrd.XL_CELL_ERROR for v, t in zip(valores, tipos, strict=True)
                ):
                    yield ordinal, None
                    continue
                campos: dict[str, _Celula] = {}
                for chave, col_idx in escolhida.indices.items():
                    if col_idx < len(valores):
                        tipo = tipos[col_idx]
                        formato = ""
                        if tipo == xlrd.XL_CELL_NUMBER:
                            xf = livro.xf_list[aba.cell_xf_index(row_idx, col_idx)]
                            formato = livro.format_map[xf.format_key].format_str
                        campos[chave] = _Celula(
                            # o xlrd entrega VERDADEIRO e FALSO como 1 e 0
                            valor=bool(valores[col_idx])
                            if tipo == xlrd.XL_CELL_BOOLEAN
                            else valores[col_idx],
                            erro=tipo == xlrd.XL_CELL_ERROR,
                            formato=formato,
                            xls_date=tipo == xlrd.XL_CELL_DATE,
                            datemode=datemode,
                        )
                    else:
                        campos[chave] = _Celula(valor=None)
                yield ordinal, campos

        return _processar_linhas(
            iter_linhas(),
            mes_escolhido=mes_escolhido,
            sha256=sha256,
            tem_apolice=CHAVE_APOLICE in escolhida.indices,
            tem_data_movto=escolhida.tem_data_movto,
            semanais_ignoradas=semanais_ignoradas,
        )
    finally:
        livro.release_resources()


def ler(dados: bytes, nome: str = "", mes: date | None = None) -> RelatorioMapfre:
    """Lê um relatório mensal MAPFRE (`.xlsx` ou `.xls`) e devolve os totais validados."""
    if not dados:
        raise ErroImportacao("Arquivo vazio.")
    if len(dados) > MAX_ARQUIVO:
        raise ErroImportacao("Arquivo acima do limite de 20 MB.")

    formato = _detectar_formato(dados, nome)
    mes_base = mes if mes is not None else sugerir_mes(nome)
    if mes_base is None:
        raise ErroImportacao(
            "Não foi possível identificar o mês pelo nome do arquivo; informe o mês."
        )
    mes_escolhido = date(mes_base.year, mes_base.month, 1)
    sha256 = hashlib.sha256(dados).hexdigest()

    try:
        if formato == "xlsx":
            return _ler_xlsx(dados, mes_escolhido=mes_escolhido, sha256=sha256)
        return _ler_xls(dados, mes_escolhido=mes_escolhido, sha256=sha256)
    except ErroImportacao:
        raise
    except Exception:  # noqa: BLE001 — arquivo corrompido faz as bibliotecas levantarem de tudo
        raise ErroImportacao(f"Não foi possível ler a planilha .{formato}.") from None
