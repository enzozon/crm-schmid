import logging
import re
from collections.abc import Iterable
from io import BytesIO
from pathlib import PurePath

from pypdf import PdfReader

from .modelos import PERIODOS, PRODUTOS, ErroImportacao, LinhaGrupo, LoteNormalizado
from .normalizacao import (
    NUMERO_PT,
    definir_corte,
    inteiro,
    linha_producao,
    normalizar,
    numero,
    validar_producao,
)

# Diagnósticos internos do leitor podem conter fragmentos do documento.
_log_pdf = logging.getLogger("pypdf")
_log_pdf.addHandler(logging.NullHandler())
_log_pdf.propagate = False


NUMERO = re.compile(rf"(?<!\S)({NUMERO_PT}%?)(?!\S)")
TITULO = re.compile(r"mapa de produ[cç][aã]o comercial", re.IGNORECASE)
CABECALHOS = ("pro rata", "atualizado", "relat", "o pr", "ordenado", "mapa de producao")
CABECALHO_MES = re.compile(
    r"(?:janeiro|fevereiro|marco|abril|maio|junho|"
    r"julho|agosto|setembro|outubro|novembro|dezembro) \d{4}"
)


def detectar(nome: str, dados: bytes) -> bool:
    if PurePath(nome).suffix.lower() != ".pdf" or not dados.startswith(b"%PDF-"):
        return False
    try:
        pdf = PdfReader(BytesIO(dados))
        return bool(pdf.pages and TITULO.search(pdf.pages[0].extract_text()))
    except Exception:
        return False


def ler(dados: bytes, *, nome: str = "") -> LoteNormalizado:
    try:
        pdf = PdfReader(BytesIO(dados))
        return _ler_paginas(pagina.extract_text(extraction_mode="layout") for pagina in pdf.pages)
    except ErroImportacao:
        raise
    except Exception:
        raise ErroImportacao("Não foi possível ler o PDF do Mapa.") from None


def _ler_paginas(paginas: Iterable[str]) -> LoteNormalizado:
    lote = LoteNormalizado(fonte="mapa_pdf")
    regua: list[int] = []
    grupo = ""
    corretor = ""
    margem_total = 0
    linha_corretor = 0
    subtotal_pendente: int | None = None
    for ordinal, linha in enumerate(
        (linha for pagina in paginas for linha in pagina.splitlines()), 1
    ):
        definir_corte(lote, linha)
        normalizada = normalizar(linha)
        if normalizada.startswith(CABECALHOS) or CABECALHO_MES.fullmatch(normalizada):
            continue
        tokens = list(NUMERO.finditer(linha))
        if len(tokens) >= 12:
            ultimos = tokens[-12:]
            candidato = linha[: ultimos[0].start()].strip()
            if candidato and (not regua or candidato == grupo):
                grupo = candidato
                margem_total = len(linha) - len(linha.lstrip())
                regua = [token.end() for token in ultimos]
        if not regua:
            continue
        limite = regua[0] - (regua[1] - regua[0]) / 2
        tokens = [token for token in tokens if token.end() > limite]
        if not tokens:
            continue
        rotulo = linha[: tokens[0].start()].strip()
        if not rotulo:
            continue
        produto = PRODUTOS.get(normalizar(rotulo), "total")
        if produto == "total" and rotulo != grupo:
            margem = len(linha) - len(linha.lstrip())
            if margem > margem_total:
                raise ErroImportacao(f"Produto desconhecido na linha {ordinal}.")
            if subtotal_pendente is not None:
                raise ErroImportacao(f"Subtotal sem produto na linha {subtotal_pendente}.")
            corretor = rotulo
            linha_corretor = ordinal
            subtotal_pendente = ordinal
        elif produto != "total" and corretor:
            subtotal_pendente = None
        colunas = {}
        for token in tokens:
            indice = min(range(12), key=lambda indice: abs(regua[indice] - token.end()))
            if indice in colunas:
                raise ErroImportacao(f"Colunas sobrepostas na linha {ordinal}.")
            colunas[indice] = numero(token.group(), ordinal, indice + 1)
        for bloco, periodo in enumerate(PERIODOS):
            inicio = bloco * 6
            valores = [colunas.get(inicio + deslocamento) for deslocamento in range(6)]
            linha_grupo = LinhaGrupo(
                produto=produto,
                periodo=periodo,
                realizado=valores[0],
                objetivo=valores[1],
                pct_real_obj=valores[2],
                itens=inteiro(valores[3], ordinal, inicio + 4),
                pct_cresc_itens=valores[4],
                pct_cresc_real=valores[5],
            )
            if rotulo == grupo or not corretor:
                if not any((r.periodo, r.produto) == (periodo, produto) for r in lote.grupo):
                    lote.grupo.append(linha_grupo)
            else:
                lote.producao.append(
                    linha_producao(
                        linha_grupo, ordinal, corretor, linha_origem_corretor=linha_corretor
                    )
                )
    if not regua:
        raise ErroImportacao("Régua de 12 colunas ausente no Mapa.")
    if subtotal_pendente is not None:
        raise ErroImportacao(f"Subtotal sem produto na linha {subtotal_pendente}.")
    validar_producao(lote)
    if lote.referencia is None:
        lote.estrutura_completa = False
        lote.avisos.append("Data de corte ausente no Mapa.")
    return lote
