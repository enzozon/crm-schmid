"""Leitura do xlsx exportado da planilha "BASE DE CORRETORES" (abas OFICIAL e CONTATOS).

Só lê e normaliza; nada é decidido aqui. Status por seguradora fica em texto bruto
(mapear_status converte) para o importador poder mandar o valor desconhecido à revisão.
"""

import re
from dataclasses import dataclass, field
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
from app.producao.importadores.bi_xlsx import conferir_tamanho

SEGURADORAS = (
    "Bradesco", "Suhai", "Ezze", "Excelsior", "Justos", "Mapfre", "Pottencial",
    "Darwin", "Sompo", "Youse", "Zurich", "Axa", "MetLife",
)  # fmt: skip
# título da coluna -> seguradoras.codigo (catálogo global da 0007, ordem semeada pela 0008)
CODIGOS = {s: s.lower() for s in SEGURADORAS}

_STATUS = {
    "CADASTRADO": "cadastrado",
    "FILIAL": "filial",
    "FILIAL DIGITAL": "filial",  # Q40
    "PAUSADO": "sem_cadastro",  # Q40
    "EM TRANSFERENCIA": "sem_cadastro",  # Q40: não existe estado em transferência
    "EM PROCESSO": "em_processo",
    "OUTRA ASSESSORIA": "outra_assessoria",
    "NAO TEM INTERESSE": "nao_tem_interesse",
    "SEM CADASTRO": "sem_cadastro",
    "NAO APROVADO": "nao_aprovado",
    "PRODUTOR": "produtor",
    "": "nao_verificado",
}

# Status dos CSVs de portal (Youse, Suhai, Ezze); a planilha não os aceita.
_STATUS_PORTAL = {
    "ATIVO": "cadastrado",
    "VINCULADO": "cadastrado",  # Bradesco
    "AGUARDANDO DE ACORDO": "em_processo",
    "INATIVO": "sem_cadastro",  # Ezze, Youse (Q36)
    "CANCELADO": "sem_cadastro",  # Youse (Q36)
    "VIABILIDADE EM ANALISE": "em_processo",  # Youse (Q36)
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
    ilegiveis: dict[str, str] = field(default_factory=dict)  # campo -> célula não interpretada


def mapear_status(texto: str | None) -> str | None:
    """Texto da planilha -> status_vinculo; None se desconhecido."""
    return _STATUS.get(normalizar_nome(texto or ""))


def mapear_status_portal(texto: str | None) -> str | None:
    """Status bruto de portal -> status_vinculo; None (vazio ou desconhecido) vai à revisão."""
    chave = normalizar_nome(texto or "")
    return (_STATUS_PORTAL.get(chave) or _STATUS.get(chave)) if chave else None


def _texto(valor: Any) -> str | None:
    if isinstance(valor, float) and valor.is_integer():  # número do Excel: sem ".0"
        valor = int(valor)
    texto = "" if valor is None else str(valor).strip()
    return texto or None


def _susep(valor: Any) -> str | None:
    return re.sub(r"\D", "", _texto(valor) or "") or None


def _data(valor: Any) -> date | None:
    """ValueError se a célula tem algo que não é data."""
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = _texto(valor)
    return None if texto is None else datetime.strptime(texto, "%d/%m/%Y").date()


def _dias(valor: Any) -> int | None:
    """ValueError se a célula tem algo que não é inteiro >= 1."""
    texto = _texto(valor)
    if texto is None:
        return None
    numero = float(texto)  # ValueError em texto
    if isinstance(valor, bool) or numero < 1 or not numero.is_integer():
        raise ValueError
    return int(numero)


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
        ilegiveis: dict[str, str] = {}
        convertidos: dict[str, Any] = {}
        for campo, converter in (("ultima_visita", _data), ("intervalo_dias", _dias)):
            try:
                convertidos[campo] = converter(celula[campo])
            except ValueError:
                convertidos[campo], ilegiveis[campo] = None, _texto(celula[campo]) or ""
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
                ultima_visita=convertidos["ultima_visita"],
                intervalo_dias=convertidos["intervalo_dias"],
                cnpj_bruto=cnpj_bruto,
                ilegiveis=ilegiveis,
            )
        )
    return saida


def _contatos(ws: Any) -> list[tuple[str, str | None, str | None]]:
    """Sem cabeçalho: a linha 1 já é dado; colunas por posição (corretora, telefone, contato),
    linhas com 1 a 3 colunas."""
    saida: list[tuple[str, str | None, str | None]] = []
    for valores in ws.iter_rows(min_row=1, values_only=True):
        corretora, telefone, contato = (_texto(v) for v in (*valores, None, None, None)[:3])
        if corretora or telefone or contato:
            saida.append((corretora or "", telefone, contato))
    return saida


def _conferir_inativar(ws: Any) -> None:
    """Modelo vazio na planilha; linha com Corretor ou Cnpj exigiria carga que não existe."""
    linhas = ws.iter_rows(min_row=1, values_only=True)
    cabecalho = [normalizar_nome(str(c)) if c is not None else "" for c in next(linhas, ())]
    if not {"CORRETOR", "CNPJ"} <= set(cabecalho):
        raise ErroPlanilha("aba CORRETORES PARA INATIVAR sem as colunas Corretor e Cnpj")
    colunas = [cabecalho.index("CORRETOR"), cabecalho.index("CNPJ")]
    for valores in linhas:
        if any(i < len(valores) and _texto(valores[i]) for i in colunas):
            raise ErroPlanilha(
                "aba CORRETORES PARA INATIVAR tem linhas preenchidas; carga não suportada"
            )


def ler_planilha(
    caminho: Path,
) -> tuple[list[LinhaPlanilha], list[tuple[str, str | None, str | None]]]:
    conferir_tamanho(caminho)
    wb = load_workbook(caminho, read_only=True, data_only=True)
    try:
        abas = ("OFICIAL", "CONTATOS", "CORRETORES PARA INATIVAR")
        if not set(abas) <= set(wb.sheetnames):
            raise ErroPlanilha(f"planilha sem as abas {', '.join(abas)}")
        _conferir_inativar(wb["CORRETORES PARA INATIVAR"])
        return _oficial(wb["OFICIAL"]), _contatos(wb["CONTATOS"])
    finally:
        wb.close()
