import re
import unicodedata
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from .modelos import (
    PERIODOS,
    PRODUTOS,
    ChaveTotal,
    ErroImportacao,
    LinhaGrupo,
    LinhaProducao,
    LoteNormalizado,
)

NUMERO_PT = r"[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?"
CORTE = re.compile(r"Atualizado at[eé]:\s*(\d{2})/(\d{2})/(\d{4})", re.IGNORECASE)


def texto(valor: object) -> str:
    return "" if valor is None else str(valor).strip()


def normalizar(valor: object) -> str:
    texto_ascii = unicodedata.normalize("NFKD", texto(valor))
    sem_acentos = "".join(char for char in texto_ascii if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", sem_acentos.casefold()))


def nome_normalizado(nome: str) -> str:
    return normalizar(nome[:32]).upper()


def numero(valor: object, linha: int, coluna: int) -> Decimal | None:
    bruto = texto(valor)
    if not bruto:
        return None
    if isinstance(valor, str):
        bruto = bruto.removesuffix("%").strip()
        if not re.fullmatch(NUMERO_PT, bruto):
            raise ErroImportacao(f"Número inválido na linha {linha}, coluna {coluna}.")
        bruto = bruto.replace(".", "").replace(",", ".")
    try:
        result = Decimal(bruto)
    except InvalidOperation:
        result = None
    if result is None or not result.is_finite():
        raise ErroImportacao(f"Número inválido na linha {linha}, coluna {coluna}.")
    return result


def inteiro(valor: Decimal | None, linha: int, coluna: int) -> int | None:
    if valor is None:
        return None
    if valor != valor.to_integral_value():
        raise ErroImportacao(f"Inteiro inválido na linha {linha}, coluna {coluna}.")
    return int(valor)


def data_corte(valor: str) -> date | None:
    match = CORTE.search(valor)
    if match is None:
        return None
    dia, mes, ano = map(int, match.groups())
    try:
        return date(ano, mes, dia)
    except ValueError:
        raise ErroImportacao("Data de corte inválida.") from None


def definir_corte(lote: LoteNormalizado, linha: str) -> None:
    corte = data_corte(linha)
    if corte is None:
        return
    if lote.referencia is not None and lote.referencia != corte:
        raise ErroImportacao("O arquivo contém datas de corte diferentes.")
    lote.referencia = corte


def tolerancia_total(total: Decimal) -> Decimal:
    return max(Decimal(1), abs(total) * Decimal("0.001"))


def validar_producao(lote: LoteNormalizado) -> LoteNormalizado:
    somas: dict[ChaveTotal, Decimal] = defaultdict(Decimal)
    for linha in lote.producao:
        if linha.realizado is not None:
            somas[linha.periodo, linha.produto] += linha.realizado
    confere: dict[ChaveTotal, bool] = {}
    for total in lote.grupo:
        if total.realizado is None:
            continue
        chave = total.periodo, total.produto
        confere[chave] = abs(somas[chave] - total.realizado) <= tolerancia_total(total.realizado)
        if not confere[chave]:
            lote.avisos.append(f"Total divergente para {total.periodo}/{total.produto}.")
    obrigatorios = {(periodo, "total") for periodo in PERIODOS}
    if lote.fonte == "mapa_pdf":
        obrigatorios.update(
            (periodo, produto) for periodo in PERIODOS for produto in PRODUTOS.values()
        )
    produtos = {linha.produto for linha in lote.producao if linha.realizado is not None}
    lote.estrutura_completa = (
        obrigatorios <= confere.keys()
        and {"total", *PRODUTOS.values()} <= produtos
        and all((periodo, produto) in somas for periodo in PERIODOS for produto in produtos)
    )
    if not lote.estrutura_completa:
        lote.avisos.append("Estrutura de produção incompleta.")
    lote.total_confere = confere
    return lote


def linha_producao(
    grupo: LinhaGrupo,
    linha: int,
    nome: str,
    *,
    linha_origem_corretor: int,
    pct_obj_grupo_bi: Decimal | None = None,
) -> LinhaProducao:
    return LinhaProducao(
        produto=grupo.produto,
        periodo=grupo.periodo,
        realizado=grupo.realizado,
        objetivo=grupo.objetivo,
        pct_real_obj=grupo.pct_real_obj,
        itens=grupo.itens,
        pct_cresc_itens=grupo.pct_cresc_itens,
        pct_cresc_real=grupo.pct_cresc_real,
        linha_origem=linha,
        linha_origem_corretor=linha_origem_corretor,
        nome_origem=nome,
        chave_origem=nome_normalizado(nome),
        nome_truncado=len(nome) == 32,
        pct_obj_grupo_bi=pct_obj_grupo_bi,
    )
