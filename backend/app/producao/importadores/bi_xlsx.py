import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path, PurePath
from typing import Literal
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook

from app.metas.arquivos import MIB, validar_zip

from .modelos import (
    PERIODOS,
    PRODUTOS,
    ChaveTotal,
    ErroImportacao,
    LinhaGrupo,
    LoteNormalizado,
    Periodo,
)
from .normalizacao import (
    definir_corte,
    inteiro,
    linha_producao,
    normalizar,
    numero,
    texto,
    tolerancia_total,
    validar_producao,
)

MESES = frozenset(
    (
        "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro"
    ).split()
)

CABECALHO = (
    "grupo ou assessoria",
    "ipssoa",
    "desc sgmto prod",
    "realizado",
    "real obj",
    "itens",
    "realizado",
    "real obj",
    "itens",
)

CABECALHO_COM_CRESCIMENTO = (
    *CABECALHO,
    "cresc real mes",
    "cresc real ano",
    "cresc itens mes",
    "cresc itens ano",
)
MAX_DESCOMPACTADO = 100 * MIB  # o envio aceita até 20 MB compactados
DATA_NO_NOME = re.compile(r"(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9])")


def _cabecalho(linha: tuple[object, ...]) -> tuple[str, ...]:
    campos = tuple(map(normalizar, linha))
    fim = len(campos)
    while fim and not campos[fim - 1]:
        fim -= 1
    return campos[:fim]


def conferir_tamanho(arquivo: Path | BytesIO) -> None:
    """Recusa o xlsx que cresce demais ao descompactar, antes de abrir."""
    with ZipFile(arquivo) as z:
        if sum(e.file_size for e in z.infolist()) > MAX_DESCOMPACTADO:
            raise ErroImportacao(
                f"Planilha grande demais: passa de {MAX_DESCOMPACTADO // MIB} MB descompactada."
            )


def _abrir(dados: bytes) -> Workbook:
    validar_zip(dados, MAX_DESCOMPACTADO)
    return load_workbook(BytesIO(dados), read_only=True, data_only=True)


def detectar(nome: str, dados: bytes) -> bool:
    if PurePath(nome).suffix.lower() != ".xlsx" or not dados.startswith(b"PK"):
        return False
    try:
        livro = _abrir(dados)
        try:
            linhas = livro["Export"].values
            cabecalho = _cabecalho(next(linhas, ()))
            return cabecalho in (CABECALHO, CABECALHO_COM_CRESCIMENTO)
        finally:
            livro.close()
    except Exception:
        return False


def ler(dados: bytes, *, nome: str = "") -> LoteNormalizado:
    try:
        livro = _abrir(dados)
        try:
            return _ler_linhas(livro["Export"].values, nome=nome)
        finally:
            livro.close()
    except ErroImportacao:
        raise
    except Exception:
        raise ErroImportacao("Não foi possível ler a planilha BI.") from None


def _ler_linhas(linhas: Iterator[tuple[object, ...]], *, nome: str) -> LoteNormalizado:
    cabecalho = _cabecalho(next(linhas, ()))
    com_crescimento = cabecalho == CABECALHO_COM_CRESCIMENTO
    if cabecalho != CABECALHO and not com_crescimento:
        raise ErroImportacao("Cabeçalho obrigatório ausente na aba Export.")
    lote = LoteNormalizado(fonte="bi_xlsx")
    totais: dict[ChaveTotal, LinhaGrupo] = {}
    totais_vistos: set[tuple[bool, ChaveTotal]] = set()
    grupo = corretor = ""
    linha_corretor = 0
    largura = len(CABECALHO_COM_CRESCIMENTO)
    for ordinal, linha in enumerate(linhas, 2):
        # openpyxl em read_only corta células vazias no fim da linha
        linha = (*linha, *(None,) * (largura - len(linha)))
        if not any(texto(valor) for valor in linha):
            continue
        a, b, c = (texto(valor) for valor in linha[:3])
        if normalizar(a).startswith(("filtros", "applied filters")):
            lote.filtros_bi = a
            definir_corte(lote, a)
            break
        if tuple(map(normalizar, linha[1:3])) == CABECALHO[1:3]:
            continue
        if not c and not any(texto(valor) for valor in linha[3:]):
            titulo = " ".join(filter(None, (a, b)))
            if "atualizado ate" in normalizar(titulo):
                definir_corte(lote, titulo)
                continue
            if normalizar(b or a) in MESES:
                continue
        resumo = normalizar(a) == "resumo"
        geral = normalizar(a) == "total" and not b
        if not (resumo or geral):
            if a and a != grupo:
                grupo, corretor = a, ""
            # no export de 9 colunas o nome se repete em cada linha de produto;
            # o bloco de cada corretor começa na linha "Total" (homônimos seguidos)
            if b and (b != corretor or normalizar(c) in ("", "total")):
                corretor = b
                linha_corretor = ordinal
        total_grupo = geral or resumo or normalizar(corretor) == "total"
        rotulo = normalizar(b if resumo else c) or "total"
        produto = "total" if rotulo == "total" else PRODUTOS.get(rotulo)
        if produto is None:
            raise ErroImportacao(f"Produto desconhecido na linha {ordinal}.")
        if not (total_grupo or corretor):
            raise ErroImportacao(f"Corretor ausente na linha {ordinal}.")
        for bloco, periodo in enumerate(PERIODOS):
            inicio = 3 + 3 * bloco
            realizado, pct, itens = (
                numero(linha[i], ordinal, i + 1) for i in range(inicio, inicio + 3)
            )
            cr_real = 9 + bloco
            cr_itens = 11 + bloco
            registro = LinhaGrupo(
                produto=produto,
                periodo=periodo,
                realizado=realizado,
                pct_real_obj=pct if total_grupo else None,
                itens=inteiro(itens, ordinal, inicio + 3),
                pct_cresc_real=numero(linha[cr_real], ordinal, cr_real + 1)
                if com_crescimento
                else None,
                pct_cresc_itens=numero(linha[cr_itens], ordinal, cr_itens + 1)
                if com_crescimento
                else None,
            )
            if total_grupo:
                chave = periodo, produto
                if (geral, chave) in totais_vistos:
                    tipo = "geral" if geral else "do grupo"
                    raise ErroImportacao(f"Total {tipo} duplicado na linha {ordinal}.")
                totais_vistos.add((geral, chave))
                totais.setdefault(chave, registro)
            else:
                lote.producao.append(
                    linha_producao(
                        registro,
                        ordinal,
                        corretor,
                        linha_origem_corretor=linha_corretor,
                        pct_obj_grupo_bi=pct,
                    )
                )
    if not com_crescimento and lote.referencia is None:
        data_no_nome = DATA_NO_NOME.search(PurePath(nome).stem)
        if data_no_nome:
            try:
                lote.referencia = date.fromisoformat(data_no_nome[0])
            except ValueError:
                raise ErroImportacao("Data de corte inválida no nome do arquivo.") from None
    lote.grupo = list(totais.values())
    validar_producao(lote)
    if not com_crescimento:
        _completar_segmentos(lote)
    return lote


@dataclass(frozen=True, kw_only=True)
class SegmentosPeriodo:
    periodo: Periodo
    total_grupo: Decimal
    soma_segmentos: Decimal
    tolerancia: Decimal
    derivados: tuple[LinhaGrupo, ...]
    motivo_pulado: str | None = None


def completar_segmentos(
    grupo: Sequence[LinhaGrupo],
    producao: Sequence[LinhaGrupo],
    *,
    total_confere: dict[ChaveTotal, bool] | Literal["nao_aplicavel"] = "nao_aplicavel",
) -> tuple[list[LinhaGrupo], list[SegmentosPeriodo]]:
    """Deriva segmentos ausentes do grupo pela soma das corretoras quando bate com o total."""
    oficiais = {(g.periodo, g.produto) for g in grupo if g.realizado is not None}
    totais_grupo = {
        g.periodo: g.realizado for g in grupo if g.produto == "total" and g.realizado is not None
    }
    novos: list[LinhaGrupo] = []
    periodos: list[SegmentosPeriodo] = []
    for periodo in PERIODOS:
        total_grupo = totais_grupo.get(periodo)
        if total_grupo is None:
            continue
        tolerancia = tolerancia_total(total_grupo)
        candidatos: list[LinhaGrupo] = []
        soma_segmentos = Decimal(0)
        tem_segmento = False
        for produto in PRODUTOS.values():
            linhas = [x for x in producao if (x.periodo, x.produto) == (periodo, produto)]
            realizados = [x.realizado for x in linhas if x.realizado is not None]
            if not realizados:
                continue
            tem_segmento = True
            soma_produto = sum(realizados, Decimal(0))
            soma_segmentos += soma_produto
            if (periodo, produto) in oficiais:
                continue
            itens = [x.itens for x in linhas if x.itens is not None]
            candidatos.append(
                LinhaGrupo(
                    produto=produto,
                    periodo=periodo,
                    realizado=soma_produto,
                    itens=sum(itens) if itens else None,
                )
            )
        motivo_pulado: str | None = None
        if not tem_segmento:
            motivo_pulado = "sem_segmentos_corretoras"
        elif total_confere != "nao_aplicavel" and total_confere.get((periodo, "total")) is not True:
            motivo_pulado = "total_divergente"
        elif abs(soma_segmentos - total_grupo) > tolerancia:
            motivo_pulado = "soma_divergente"
        derivados = () if motivo_pulado else tuple(candidatos)
        novos.extend(derivados)
        periodos.append(
            SegmentosPeriodo(
                periodo=periodo,
                total_grupo=total_grupo,
                soma_segmentos=soma_segmentos,
                tolerancia=tolerancia,
                derivados=derivados,
                motivo_pulado=motivo_pulado,
            )
        )
    return novos, periodos


def _completar_segmentos(lote: LoteNormalizado) -> None:
    """Completa segmentos ausentes com a soma das corretoras após conferir o total."""
    if lote.total_confere == "nao_aplicavel":
        return
    novos, _ = completar_segmentos(lote.grupo, lote.producao, total_confere=lote.total_confere)
    chaves = {(g.periodo, g.produto) for g in novos}
    lote.grupo = [g for g in lote.grupo if (g.periodo, g.produto) not in chaves]
    lote.grupo.extend(novos)
