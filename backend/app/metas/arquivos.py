"""Adaptador de vendas. Mapeamento de coluna por título de origem."""

import csv
import zlib
from collections.abc import Iterable, Sequence
from datetime import datetime
from io import BytesIO, StringIO
from xml.etree.ElementTree import ParseError
from xml.parsers import expat
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook

MIB = 1024**2
CAMPOS = ("data", "seguradora", "comercial", "id_venda", "valor")
MODELO = ";".join((*CAMPOS, "produto")) + "\n2026-01-01;AXA;exemplo;00001;1,00;Auto\n"


def _coletar(
    linhas: Iterable[Sequence[object]], cabecalho: int, colunas: dict[str, str]
) -> list[dict[str, str]]:
    it = iter(linhas)
    for _ in range(cabecalho - 1):
        next(it, None)
    titulos = [str(v).strip() for v in next(it, ())]
    campos = list(CAMPOS)
    if colunas.get("produto", "produto") in titulos or "produto" in colunas:
        campos.append("produto")
    indices = {}
    for campo in campos:
        nome = colunas.get(campo, campo)
        if titulos.count(nome) != 1:
            raise HTTPException(422, f"Coluna ausente ou ambígua: {campo}")
        indices[campo] = titulos.index(nome)
    saida: list[dict[str, str]] = []
    for numero, linha in enumerate(it, cabecalho + 1):
        if not any(v is not None and str(v).strip() for v in linha):
            continue
        if len(saida) >= 5000:
            raise HTTPException(422, "Limite de 5.000 vendas")
        dados = {}
        for campo, i in indices.items():
            v = linha[i] if i < len(linha) else None
            if isinstance(v, datetime):
                v = v.date()
            if campo == "id_venda" and not isinstance(v, str):
                raise HTTPException(422, f"Linha {numero}: id_venda deve ser textual")
            dados[campo] = str(v).strip() if v is not None else ""
            if "\0" in dados[campo]:
                raise HTTPException(422, f"Linha {numero}: {campo} inválido")
        saida.append(dados)
    if not saida:
        raise HTTPException(422, "Arquivo sem vendas")
    return saida


def _recusar(*args: object) -> None:
    raise HTTPException(422, "Declaração XML não permitida")


def validar_zip(dados: bytes, maximo: int = 25 * MIB) -> None:
    with ZipFile(BytesIO(dados)) as z:
        entradas = z.infolist()
        if len(entradas) > 64 or sum(e.file_size for e in entradas) > maximo:
            raise HTTPException(422, "Planilha excede limites internos")
        for e in entradas:
            if e.flag_bits & 1:
                raise HTTPException(422, "Planilha criptografada")
            if e.filename.lower().endswith((".xml", ".rels")):
                parser = expat.ParserCreate()
                parser.StartDoctypeDeclHandler = _recusar
                with z.open(e) as xml:
                    parser.ParseFile(xml)


def ler_arquivo(
    nome: str,
    dados: bytes,
    aba: str | None = None,
    cabecalho: int = 1,
    colunas: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    excel = nome.lower().endswith(".xlsx")
    if not excel and not nome.lower().endswith(".csv"):
        raise HTTPException(422, "Use CSV ou XLSX")
    if len(dados) > (5 if excel else 1) * MIB:
        raise HTTPException(413, "Arquivo acima do limite")
    if not 1 <= cabecalho <= 5000:
        raise HTTPException(422, "Linha de cabeçalho inválida")
    try:
        if not excel:
            return _coletar(
                csv.reader(StringIO(dados.decode("utf-8-sig")), delimiter=";", strict=True),
                cabecalho,
                colunas or {},
            )
        validar_zip(dados)
        livro = load_workbook(BytesIO(dados), read_only=True, data_only=True)
        try:
            folha = livro[aba or livro.sheetnames[0]]
            # A dimensão declarada pode ser menor que a região real.
            folha.reset_dimensions()
            return _coletar(folha.values, cabecalho, colunas or {})
        finally:
            livro.close()
    except HTTPException:
        raise
    except (
        BadZipFile,
        ValueError,
        OSError,
        zlib.error,
        EOFError,
        ParseError,
        KeyError,
        IndexError,
        TypeError,
        expat.ExpatError,
        csv.Error,
        SyntaxError,
        NotImplementedError,
        OverflowError,
    ):
        raise HTTPException(422, "Arquivo ou seleção de aba inválidos") from None
