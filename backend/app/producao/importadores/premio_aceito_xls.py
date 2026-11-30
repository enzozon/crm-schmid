import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import PurePath

import xlrd  # type: ignore[import-untyped]

from .modelos import ErroImportacao, LoteNormalizado, Parcela
from .normalizacao import inteiro, normalizar, numero, texto

ASSINATURA = bytes.fromhex("d0cf11e0a1b11ae1")
COMPETENCIA = re.compile(r"(?<!\d)(20\d{2})[-_. ]?(0[1-9]|1[0-2])(?!\d)")
CAMPOS = {
    "bp": "bp",
    "cpf cnpj": "documento",
    "razao social": "nome",
    "sucursal": "sucursal",
    "bp corretor": "bp_corretor",
    "cpf cnpj corretor": "documento_corretor",
    "razao social corretor": "nome_corretor",
    "ramo": "ramo",
    "ramo interno": "ramo_interno",
    "n apolice": "apolice",
    "item": "item",
    "sub fatura": "sub_fatura",
    "endosso": "endosso",
    "endosso certificado": "endosso_certificado",
    "proposta": "proposta",
    "n form venda": "form_venda",
    "bandeira": "bandeira",
    "tipo cartao": "tipo_cartao",
    "nome segurado": "segurado_nome",
    "parcela": "parcela",
    "premio": "premio",
}
ALIASES = {
    "ramo inteno": "ramo interno",
    "apolice": "n apolice",
    "no apolice": "n apolice",
    "no form venda": "n form venda",
}


@contextmanager
def _abrir(dados: bytes) -> Iterator[xlrd.sheet.Sheet]:
    livro = xlrd.open_workbook(
        file_contents=dados, on_demand=True, formatting_info=True, logfile=StringIO()
    )
    try:
        yield livro.sheet_by_name("Prêmio Aceito")
    finally:
        livro.release_resources()


def detectar(nome: str, dados: bytes) -> bool:
    if PurePath(nome).suffix.lower() != ".xls" or not dados.startswith(ASSINATURA):
        return False
    try:
        with _abrir(dados) as aba:
            cabecalho = {normalizar(valor) for valor in aba.row_values(0)}
            return {"razao social corretor", "premio"} <= cabecalho
    except Exception:
        return False


def ler(dados: bytes, *, nome: str = "") -> LoteNormalizado:
    try:
        with _abrir(dados) as aba:
            return _ler_aba(aba, nome)
    except ErroImportacao:
        raise
    except Exception:
        raise ErroImportacao("Não foi possível ler a planilha de Prêmio Aceito.") from None


def _ler_aba(aba: xlrd.sheet.Sheet, nome: str) -> LoteNormalizado:
    indices: dict[str, int] = {}
    for indice, valor in enumerate(aba.row_values(0)):
        rotulo = normalizar(valor)
        campo = CAMPOS.get(ALIASES.get(rotulo, rotulo))
        if campo is None:
            continue
        if campo in indices:
            raise ErroImportacao(f"Cabeçalho duplicado na coluna {indice + 1}.")
        indices[campo] = indice
    if set(indices) != set(CAMPOS.values()):
        raise ErroImportacao("Cabeçalho obrigatório ausente na aba Prêmio Aceito.")

    competencias = set(COMPETENCIA.findall(PurePath(nome.replace("\\", "/")).stem))
    if len(competencias) > 1:
        raise ErroImportacao("O nome do arquivo indica mais de uma competência.")
    referencia = next((date(int(ano), int(mes), 1) for ano, mes in competencias), None)
    lote = LoteNormalizado(fonte="premio_aceito_xls", referencia=referencia)
    identidades: set[tuple[str | int | None, ...]] = set()
    for indice_linha in range(1, aba.nrows):
        valores = aba.row_values(indice_linha)
        if not any(texto(valor) for valor in valores):
            continue
        ordinal = indice_linha + 1

        parcela = _ler_parcela(aba, indice_linha, valores, indices)
        if parcela.apolice is None or parcela.parcela is None:
            lote.avisos.append(f"Apólice ou parcela ausente na linha {ordinal}.")
        if parcela.identidade in identidades:
            lote.duplicatas += 1
            lote.avisos.append(f"Identidade de parcela repetida na linha {ordinal}.")
        identidades.add(parcela.identidade)
        lote.parcelas.append(parcela)
    if not lote.parcelas:
        lote.estrutura_completa = False
        lote.avisos.append("Nenhuma parcela encontrada.")
    return lote


def _ler_parcela(
    aba: xlrd.sheet.Sheet, indice_linha: int, valores: list[object], indices: dict[str, int]
) -> Parcela:
    ordinal = indice_linha + 1

    def codigo(campo: str) -> str | None:
        coluna = indices[campo]
        valor = valores[coluna]
        if isinstance(valor, float) and valor.is_integer():
            xf = aba.book.xf_list[aba.cell_xf_index(indice_linha, coluna)]
            formato = aba.book.format_map[xf.format_key].format_str
            return (
                str(int(valor)).zfill(len(formato))
                if re.fullmatch("0+", formato)
                else str(int(valor))
            )
        return re.sub(r"(?<=\d)\.0+$", "", texto(valor)) or None

    def decimal(campo: str) -> Decimal | None:
        coluna = indices[campo]
        if aba.cell_type(indice_linha, coluna) == xlrd.XL_CELL_ERROR:
            raise ErroImportacao(f"Número inválido na linha {ordinal}, coluna {coluna + 1}.")
        valor = codigo(campo) if campo == "parcela" else valores[coluna]
        return numero(valor, ordinal, coluna + 1)

    premio = decimal("premio")
    if premio is None:
        raise ErroImportacao(f"Prêmio ausente na linha {ordinal}.")
    documento = re.sub(r"[^0-9]", "", codigo("documento_corretor") or "")
    return Parcela(
        linha_origem=ordinal,
        documento_corretor=documento or None,
        bp_corretor=codigo("bp_corretor"),
        nome_corretor=texto(valores[indices["nome_corretor"]]) or None,
        sucursal=codigo("sucursal"),
        ramo=texto(valores[indices["ramo"]]).upper() or None,
        ramo_interno=codigo("ramo_interno"),
        apolice=codigo("apolice"),
        item=codigo("item"),
        sub_fatura=codigo("sub_fatura"),
        endosso=codigo("endosso"),
        endosso_certificado=codigo("endosso_certificado"),
        proposta=codigo("proposta"),
        parcela=inteiro(decimal("parcela"), ordinal, indices["parcela"] + 1),
        premio=premio,
        segurado_nome=texto(valores[indices["segurado_nome"]]) or None,
    )
