"""Interpreta listas JSON já extraídas pelo leitor (spec 061, parte 3).

A origem identifica o mês, o documento e o agrupamento de cada painel e o tipo J/F
das páginas. Números fracionários devem chegar como Decimal (parse_float=Decimal).
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from decimal import Context, Decimal, DecimalException, Inexact, localcontext
from typing import Any

from app.base_corretores.leitura_portal import pf_codigo
from app.corretores.schemas import cnpj_valido, cpf_valido, so_digitos
from app.suhai_producao.gravar import FALHAS_DO_LEITOR, Documento

Par = tuple[str, Documento]


class Falha(Exception):
    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


def _cabecalho(coletada_em: datetime, meses: Sequence[str], canario: bool) -> dict[str, Any]:
    return {
        "versao": 1,
        "tipo": "canario" if canario else "coleta",
        "coletada_em": coletada_em.isoformat(),
        "meses": sorted(meses),
    }


def pacote_falha(
    motivo: str, *, coletada_em: datetime, meses: Sequence[str], canario: bool = False
) -> dict[str, Any]:
    return {
        **_cabecalho(coletada_em, meses, canario),
        "falha": motivo if motivo in FALHAS_DO_LEITOR else "falha_na_coleta",
    }


def _linhas(resposta: object) -> list[dict[str, Any]]:
    if not isinstance(resposta, list) or not all(isinstance(i, dict) for i in resposta):
        raise Falha("formato_novo")
    return resposta


def _codigo(valor: object) -> str:
    if type(valor) is int and 0 <= valor < 10**40:
        return str(valor)
    if isinstance(valor, str) and re.fullmatch(r"[0-9]{1,40}", valor):
        return valor
    raise Falha("formato_novo")


def _unicos(valores: Iterable[str]) -> set[str]:
    vistos: set[str] = set()
    for valor in valores:
        if valor in vistos:
            raise Falha("codigo_repetido")
        vistos.add(valor)
    return vistos


def _centavos(valor: object) -> int:
    if not isinstance(valor, (str, int, Decimal)) or isinstance(valor, bool):
        raise Falha("formato_novo")
    if isinstance(valor, str) and not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", valor):
        raise Falha("valor_ilegivel")
    try:
        with localcontext(Context(prec=21)) as contexto:
            contexto.traps[Inexact] = True
            decimal = Decimal(valor)
            if decimal.is_finite():
                centavos = decimal.quantize(Decimal("0.01")).scaleb(2)
                if -(2**63) <= centavos < 2**63:
                    return int(centavos)
    except DecimalException:
        pass
    raise Falha("valor_ilegivel")


def _painel(par: Par, resposta: object, *, status: bool, canario: bool) -> list[dict[str, Any]]:
    mes, documento = par
    linhas = _linhas(resposta)
    codigos = [_codigo(item.get("id")) for item in linhas]
    if not canario:
        _unicos(codigos)
    saida: list[dict[str, Any]] = []
    for codigo, item in zip(codigos, linhas, strict=True):
        descricao = item.get("ds_Descricao")
        quantidade = item.get("nr_Total")
        if (
            not isinstance(descricao, str)
            or type(quantidade) is not int
            or not -(2**31) <= quantidade < 2**31
        ):
            raise Falha("formato_novo")
        linha = {
            "mes": mes,
            "documento": documento,
            "quantidade": quantidade,
            "valor_centavos": _centavos(item.get("vl_Total")),
        }
        if status:
            if not re.fullmatch(r"[^\d]{1,40}", descricao):
                raise Falha("formato_novo")
            linha["nome"] = descricao
        else:
            linha["codigo"] = codigo
        saida.append(linha)
    if status and not canario:
        _unicos(linha["nome"] for linha in saida)
    return saida


_CNPJ = re.compile(r"(?:[0-9]{14}|[0-9]{2}\.[0-9]{3}\.[0-9]{3}/[0-9]{4}-[0-9]{2})")
_CPF = re.compile(r"(?:[0-9]{11}|[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2})")


def _documento(item: Mapping[str, object], tipo: str) -> dict[str, str]:
    if "cd_Cnpj" not in item and "cd_Cpf" not in item:
        raise Falha("formato_novo")
    cnpj, cpf = item.get("cd_Cnpj"), item.get("cd_Cpf")
    if tipo == "J" and cpf in (None, "") and isinstance(cnpj, str) and _CNPJ.fullmatch(cnpj):
        digitos = so_digitos(cnpj)
        if cnpj_valido(digitos):
            return {"cnpj": digitos}
    if tipo == "F" and cnpj in (None, "") and isinstance(cpf, str) and _CPF.fullmatch(cpf):
        digitos = so_digitos(cpf)
        if cpf_valido(digitos):
            return {"pf": pf_codigo(digitos)}
    return {}


def _corretores(tipo: str, paginas: Sequence[object], *, canario: bool) -> list[dict[str, str]]:
    if not paginas:
        raise Falha("formato_novo")
    lidos: list[dict[str, str]] = []
    vistos: set[str] = set()
    total = 0
    for indice, pagina in enumerate(paginas):
        itens = _linhas(pagina)
        if indice == 0 and itens:
            total = int(_codigo(itens[0].get("count")))
        codigos = [_codigo(item.get("id_Corretor")) for item in itens]
        ids = set(codigos) if canario else _unicos(codigos)
        if not canario and ids <= vistos:
            # O portal pode devolver de novo uma página já lida para sinalizar o fim.
            if indice != len(paginas) - 1:
                raise Falha("lista_incompleta")
            break
        if not canario and ids & vistos:
            raise Falha("codigo_repetido")
        vistos.update(ids)
        lidos.extend(
            {"codigo": codigo, **_documento(item, tipo)}
            for codigo, item in zip(codigos, itens, strict=True)
        )
    if not canario and len(lidos) != total:
        raise Falha("lista_incompleta")
    return lidos


def montar_pacote(
    por_corretor: Mapping[Par, object],
    por_status: Mapping[Par, object],
    paginas: Mapping[str, Sequence[object]],
    *,
    coletada_em: datetime,
    meses: Sequence[str],
    canario: bool = False,
) -> dict[str, Any]:
    """Monta o JSON com data com fuso e meses contíguos informados pelo leitor."""
    cabecalho = {**_cabecalho(coletada_em, meses, canario), "falha": None}
    totais: list[dict[str, Any]] = []
    status: list[dict[str, Any]] = []
    corretores: list[dict[str, str]] = []
    try:
        pedidos = {(mes, doc) for mes in meses for doc in ("apolice", "endosso")}
        pares = por_corretor.keys()
        if pares != por_status.keys() or not pares or not pares <= pedidos:
            raise Falha("formato_novo")
        if not canario and (pares != pedidos or paginas.keys() != {"J", "F"}):
            raise Falha("formato_novo")
        if canario and (not paginas.keys() <= {"J", "F"} or sum(map(len, paginas.values())) != 1):
            raise Falha("formato_novo")

        for mes, doc in sorted(pares):
            par = (mes, doc)
            totais.extend(_painel(par, por_corretor[par], status=False, canario=canario))
            linhas = _painel(par, por_status[par], status=True, canario=canario)
            if canario or linhas:
                status.extend(linhas)
            else:
                status.append(
                    {
                        "mes": mes,
                        "documento": doc,
                        "nome": None,
                        "quantidade": 0,
                        "valor_centavos": 0,
                    }
                )
        for tipo, do_tipo in paginas.items():
            corretores.extend(_corretores(tipo, do_tipo, canario=canario))
        if canario:
            return {
                **cabecalho,
                "contagens": {
                    "totais": len(totais),
                    "status": len(status),
                    "corretores": len(corretores),
                },
            }
        _unicos(c["codigo"] for c in corretores)
        if not corretores and (
            totais or any(s["quantidade"] or s["valor_centavos"] for s in status)
        ):
            raise Falha("lista_incompleta")
    except Falha as erro:
        return pacote_falha(erro.codigo, coletada_em=coletada_em, meses=meses, canario=canario)
    return {**cabecalho, "totais": totais, "status": status, "corretores": corretores}
