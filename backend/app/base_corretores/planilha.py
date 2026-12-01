"""Leitura do xlsx exportado da planilha "BASE DE CORRETORES" (abas OFICIAL e CONTATOS).

Só lê e normaliza; nada é decidido aqui. Status por seguradora fica em texto bruto
(mapear_status converte) para o importador poder mandar o valor desconhecido à revisão.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from app.base_corretores.normalizacao import (
    Documento,
    normalizar_documento,
    normalizar_nome,
    separar_grupo,
)

SEGURADORAS = (
    "Bradesco", "Suhai", "Ezze", "Excelsior", "Justos", "Mapfre", "Pottencial",
    "Darwin", "Sompo", "Youse", "Zurich", "Axa", "MetLife",
)  # fmt: skip

_STATUS = {
    "CADASTRADO": "cadastrado",
    "FILIAL": "filial",
    "EM PROCESSO": "em_processo",
    "OUTRA ASSESSORIA": "outra_assessoria",
    "NAO TEM INTERESSE": "nao_tem_interesse",
    "SEM CADASTRO": "sem_cadastro",
    "NAO APROVADO": "nao_aprovado",
    "PRODUTOR": "produtor",
    "": "nao_verificado",
}

# campo -> título normalizado da coluna (linha 2 da aba OFICIAL)
_COLUNAS = {
    "nome": "CORRETORAS",
    "cnpj": "CNPJ",
    "cidade": "CIDADE",
    "susep": "SUSEP",
    "bairro": "BAIRRO",
    "multicalculo": "MULTICALCULO",
    "contato": "CONTATO",
    "observacoes": "OBSERVACOES",
    "ultima_visita": "ULTIMA VISITA",
    "intervalo_dias": "DIAS",
    **{s: normalizar_nome(s) for s in SEGURADORAS},
}


class ErroPlanilha(ValueError):
    """Estrutura inesperada; a mensagem nunca traz valores das células."""


@dataclass(frozen=True)
class LinhaPlanilha:
    linha: int
    nome: str
    grupo: str | None
    documento: Documento
    cidade: str | None
    bairro: str | None
    susep: str | None
    status: dict[str, str]  # seguradora -> texto bruto da célula ("" se vazia)
    multicalculo: str | None
    contato: str | None
    observacoes: str | None
    ultima_visita: date | None
    intervalo_dias: int | None
    cnpj_bruto: str | None = None


def mapear_status(texto: str | None) -> str | None:
    """Texto da planilha -> status_vinculo; None se desconhecido."""
    return _STATUS.get(normalizar_nome(texto or ""))


def _texto(valor: Any) -> str | None:
    if isinstance(valor, float) and valor.is_integer():  # número do Excel: sem ".0"
        valor = int(valor)
    texto = "" if valor is None else str(valor).strip()
    return texto or None


def _susep(valor: Any) -> str | None:
    return re.sub(r"\D", "", _texto(valor) or "") or None


def _data(valor: Any) -> date | None:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    try:
        return datetime.strptime(_texto(valor) or "", "%d/%m/%Y").date()
    except ValueError:
        return None


def _dias(valor: Any) -> int | None:
    if isinstance(valor, int | float) and not isinstance(valor, bool) and valor >= 1:
        return int(valor)
    return None


def _oficial(ws: Any) -> list[LinhaPlanilha]:
    linhas = ws.iter_rows(min_row=2, values_only=True)
    cabecalho = [normalizar_nome(str(c)) if c is not None else "" for c in next(linhas, ())]
    faltando = [t for t in _COLUNAS.values() if t not in cabecalho]
    if faltando:
        raise ErroPlanilha(f"aba OFICIAL sem as colunas: {', '.join(faltando)}")
    idx = {campo: cabecalho.index(titulo) for campo, titulo in _COLUNAS.items()}
    saida: list[LinhaPlanilha] = []
    for numero, valores in enumerate(linhas, start=3):
        celula = {c: valores[i] if i < len(valores) else None for c, i in idx.items()}
        nome_bruto, cnpj_bruto = _texto(celula["nome"]), _texto(celula["cnpj"])
        if nome_bruto is None and cnpj_bruto is None:
            continue  # linhas vazias (inclusive as do fim da aba)
        nome, grupo = separar_grupo(nome_bruto or "")
        saida.append(
            LinhaPlanilha(
                linha=numero,
                nome=nome,
                grupo=grupo,
                documento=normalizar_documento(celula["cnpj"]),
                cidade=_texto(celula["cidade"]),
                bairro=_texto(celula["bairro"]),
                susep=_susep(celula["susep"]),
                status={s: _texto(celula[s]) or "" for s in SEGURADORAS},
                multicalculo=_texto(celula["multicalculo"]),
                contato=_texto(celula["contato"]),
                observacoes=_texto(celula["observacoes"]),
                ultima_visita=_data(celula["ultima_visita"]),
                intervalo_dias=_dias(celula["intervalo_dias"]),
                cnpj_bruto=cnpj_bruto,
            )
        )
    return saida


def _contatos(ws: Any) -> list[tuple[str, str | None, str | None]]:
    # shortcut: colunas por posição (corretora, telefone, contato) e cabeçalho na linha 1;
    # conferir na primeira carga real
    saida: list[tuple[str, str | None, str | None]] = []
    for valores in ws.iter_rows(min_row=2, values_only=True):
        corretora, telefone, contato = (_texto(v) for v in (*valores, None, None, None)[:3])
        if corretora or telefone or contato:
            saida.append((corretora or "", telefone, contato))
    return saida


def ler_planilha(
    caminho: Path,
) -> tuple[list[LinhaPlanilha], list[tuple[str, str | None, str | None]]]:
    wb = load_workbook(caminho, read_only=True, data_only=True)
    try:
        if not {"OFICIAL", "CONTATOS"} <= set(wb.sheetnames):
            raise ErroPlanilha("planilha sem as abas OFICIAL e CONTATOS")
        return _oficial(wb["OFICIAL"]), _contatos(wb["CONTATOS"])
    finally:
        wb.close()
