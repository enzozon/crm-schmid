"""Planilha da base visível ao usuário, usando a mesma seleção da lista."""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.base_corretores.schemas import CorretoraBase, Seguradora, Situacao

TIPO_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# Paletas de frontend/src/utils/seguradoras.ts e frontend/src/api/baseCorretores.ts.
_MARCAS = {
    "bradesco": "CC092F",
    "suhai": "B0F867",
    "ezze": "002E42",
    "excelsior": "00008F",
    "justos": "E4F222",
    "mapfre": "FF002D",
    "pottencial": "F36B21",
    "darwin": "FF0080",
    "sompo": "DD0332",
    "youse": "5234AF",
    "zurich": "2B73C2",
    "axa": "00008F",
    "metlife": "239DE0",
}
_SITUACOES: dict[Situacao, tuple[str, str, str]] = {
    "em_processo": ("Em processo", "FFE5A0", "473822"),
    "cadastrado": ("Cadastrado", "11734B", "FFFFFF"),
    "nao_tem_interesse": ("Não tem interesse", "B10202", "FFFFFF"),
    "filial": ("Filial", "0A53A8", "FFFFFF"),
    "outra_assessoria": ("Outra Assessoria", "473822", "FFE5A0"),
    "sem_cadastro": ("Sem cadastro", "FFCFC9", "B10202"),
    "nao_aprovado": ("Não aprovado", "3D3D3D", "FFFFFF"),
    "produtor": ("Produtor", "5A3286", "FFFFFF"),
}


def _cnpj(valor: str | None) -> str | None:
    if valor and len(valor) == 14 and valor.isdecimal():
        return f"{valor[:2]}.{valor[2:5]}.{valor[5:8]}/{valor[8:12]}-{valor[12:]}"
    return valor


def _escrever(
    aba: Worksheet,
    linha: int,
    coluna: int,
    valor: str,
    bg: str | None = None,
    fg: str = "FFFFFF",
) -> None:
    celula = aba.cell(linha, coluna, ILLEGAL_CHARACTERS_RE.sub("", valor))
    celula.data_type = "s"  # Todos os valores são texto literal, inclusive =, +, - e @.
    if bg:
        celula.fill = PatternFill("solid", fgColor=f"FF{bg}")
        celula.font = Font(color=f"FF{fg}", bold=linha == 1)


def gerar(itens: list[CorretoraBase], seguradoras: list[Seguradora]) -> bytes:
    livro = Workbook()
    aba = livro.active
    assert aba is not None
    aba.title = "BASE DIGITAL"
    for coluna, titulo in enumerate(("CORRETORA", "CNPJ", "CIDADE", "SUSEP"), 1):
        _escrever(aba, 1, coluna, titulo, "3F4753")
    for coluna, seguradora in enumerate(seguradoras, 5):
        bg = _MARCAS.get(seguradora.codigo, "3F4753")
        fg = (
            "000000"
            if seguradora.codigo in {"suhai", "justos", "pottencial", "metlife"}
            else "FFFFFF"
        )
        _escrever(aba, 1, coluna, seguradora.nome, bg, fg)
    for linha, corretora in enumerate(itens, 2):
        valores = (
            corretora.razao_social,
            _cnpj(corretora.documento),
            corretora.cidade,
            corretora.susep,
        )
        for coluna, valor in enumerate(valores, 1):
            if valor is not None:
                _escrever(aba, linha, coluna, valor)
        for coluna, seguradora in enumerate(seguradoras, 5):
            vinculo = corretora.vinculos.get(seguradora.codigo)
            if vinculo and vinculo.situacao:
                nome, bg, fg = _SITUACOES[vinculo.situacao]
                _escrever(aba, linha, coluna, nome, bg, fg)
    aba.freeze_panes = "A2"
    aba.auto_filter.ref = aba.dimensions
    for indice, celulas in enumerate(aba.columns, 1):
        largura = max(len(str(c.value)) if c.value is not None else 0 for c in celulas)
        aba.column_dimensions[get_column_letter(indice)].width = min(60, max(10, largura + 2))
    with BytesIO() as buffer:
        livro.save(buffer)
        return buffer.getvalue()
