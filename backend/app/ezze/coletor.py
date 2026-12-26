"""Interpretação das respostas da Ezze e montagem do pacote (spec 060, parte 2).

Sem navegador, rede ou banco. O pacote é montado campo a campo (lista do que entra): o que não
está aqui não sai. A falha leva só o código, nunca conteúdo da resposta.
"""

import json
from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.cadastros.listas import FalhaLista, _linha

SEM_REGISTRO = "Não existe registro"
STATUS_CONHECIDOS = frozenset({"Emitida"})
TIPOS_ENDOSSO_CONHECIDOS: frozenset[str] = frozenset()  # nenhum valor foi visto ainda


class Falha(Exception):
    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


@dataclass(frozen=True)
class Resposta:
    status: int | None  # None: tempo esgotado
    corpo: str = ""  # texto cru: o número da apólice não pode passar por float


@dataclass(frozen=True)
class RespostasApolice:
    detalhe: Resposta
    endossos: Resposta
    parcelas: Mapping[int, Resposta]  # por IdEndosso
    corretoras: Resposta


def _constante_invalida(_: str) -> None:
    raise ValueError


def _json(corpo: str) -> Any:
    try:
        return json.loads(corpo, parse_float=Decimal, parse_constant=_constante_invalida)
    except ValueError:
        return None


def _itens(resposta: Resposta, chave: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Lista `objetoRetorno[chave]` e o próprio `objetoRetorno` de uma resposta boa."""
    if resposta.status is None:
        raise Falha("tempo_esgotado")
    if resposta.status in (401, 403):
        raise Falha("navegador_sem_login")
    if resposta.status != 200:
        raise Falha("erro_portal")
    dados = _json(resposta.corpo)
    if not isinstance(dados, dict):
        raise Falha("formato_novo")
    if dados.get("codigoHttp") != 200:
        raise Falha("erro_portal")
    objeto = dados.get("objetoRetorno")
    itens = objeto.get(chave) if isinstance(objeto, dict) else None
    if (
        not isinstance(objeto, dict)
        or not isinstance(itens, list)
        or not all(isinstance(i, dict) for i in itens)
    ):
        raise Falha("formato_novo")
    return itens, objeto


def _texto(valor: object) -> str:
    if not isinstance(valor, str):
        raise Falha("formato_novo")
    return valor


def _texto_ou_nulo(valor: object) -> str | None:
    return None if valor is None else _texto(valor)


def _inteiro(valor: object) -> int:
    if type(valor) is not int:
        raise Falha("formato_novo")
    return valor


def _valor(valor: object) -> str:
    if type(valor) not in (int, Decimal):
        raise Falha("valor_ilegivel")
    return str(valor)


def _data(valor: object) -> str:
    if not isinstance(valor, str) or len(valor) != 10:
        raise Falha("data_ilegivel")
    try:
        return date.fromisoformat(valor).isoformat()
    except ValueError:
        raise Falha("data_ilegivel") from None


Campos = dict[str, Callable[[object], Any]]
LISTA: Campos = {"NomeProduto": _texto, "NomeRamo": _texto, "DataEmissao": _data}
DETALHE: Campos = {
    **LISTA,
    "ValorTotal": _valor,
    "DescricaoStatus": _texto,
    "DataInicioVigencia": _data,
    "DataFimVigencia": _data,
    "FormaPagamento": _texto,
}
ENDOSSO: Campos = {
    "NumeroEndosso": _inteiro,
    "NomeTipoEndosso": _texto,
    "DataEmissao": _data,
    "ValorTotal": _valor,
    "SituacaoParcela": _texto_ou_nulo,
}
PARCELA: Campos = {
    "NumeroParcela": _inteiro,
    "DataVencimento": _data,
    "ValorParcela": _valor,
    "NomeStatusParcela": _texto,
}
COMISSAO: Campos = {"CodigoCorretor": _inteiro, "PeComissao": _valor}


def _so(item: Mapping[str, Any], campos: Campos) -> dict[str, Any]:
    return {nome: converter(item.get(nome)) for nome, converter in campos.items()}


def _conferir_numero(item: Mapping[str, Any], numero: str) -> None:
    visto = item.get("NumeroApolice")
    # em corretoras vem como número: Decimal compara sem perder dígito
    if isinstance(visto, str):
        igual = visto == numero
    else:
        igual = type(visto) in (int, Decimal) and visto == Decimal(numero)
    if not igual:
        raise Falha("formato_novo")


def _corretoras(resposta: Resposta) -> dict[str, str]:
    """CodigoPessoa do portal → código do vínculo (o mesmo da leitura de corretoras)."""
    itens, _ = _itens(resposta, "ConsultaCorretoresAssessoria")
    codigos = {}
    for item in itens:
        pessoa = str(_inteiro(item.get("CodigoPessoa")))
        try:
            codigos[pessoa] = _linha(
                pessoa, _texto(item.get("NomePessoa")), item.get("NumeroCpfCnpj"), ""
            )[0]
        except FalhaLista as e:
            raise Falha(str(e)) from None
    if not codigos:
        raise Falha("formato_novo")
    return codigos


def _lista(paginas: Sequence[Resposta]) -> dict[str, dict[str, Any]]:
    """Apólices de uma corretora, com todas as páginas."""
    if not paginas:
        raise Falha("resposta_faltando")
    primeira = paginas[0]
    if primeira.status == 400 and len(paginas) == 1:
        dados = _json(primeira.corpo)
        mensagem = dados.get("mensagemRetorno") if isinstance(dados, dict) else None
        if isinstance(mensagem, str) and SEM_REGISTRO in mensagem:
            return {}
    apolices: dict[str, dict[str, Any]] = {}
    for pagina in paginas:
        itens, objeto = _itens(pagina, "Apolices")
        paginacao = objeto.get("Paginacao")
        if not (isinstance(paginacao, list) and len(paginacao) == 1 and itens):
            raise Falha("formato_novo")
        total = paginacao[0].get("NumeroTotalPaginas") if isinstance(paginacao[0], dict) else None
        if _inteiro(total) != len(paginas):
            raise Falha("paginacao_incompleta")
        for item in itens:
            numero = _texto(item.get("NumeroApolice"))
            if not (numero.isascii() and numero.isdigit()):
                raise Falha("formato_novo")
            if numero in apolices:
                raise Falha("apolice_repetida")
            apolices[numero] = {"NumeroApolice": numero, **_so(item, LISTA)}
    return apolices


def _sem_repetir(itens: list[dict[str, Any]], chave: str) -> list[dict[str, Any]]:
    if len({i[chave] for i in itens}) != len(itens):
        raise Falha("formato_novo")
    return itens


def _endosso(
    item: Mapping[str, Any], numero: str, parcelas: Mapping[int, Resposta]
) -> dict[str, Any]:
    _conferir_numero(item, numero)
    endosso = _so(item, ENDOSSO)
    resposta = parcelas.get(_inteiro(item.get("IdEndosso")))
    if resposta is None:
        raise Falha("resposta_faltando")
    itens, _ = _itens(resposta, "Parcelas")
    if any(i.get("NumeroEndosso") != endosso["NumeroEndosso"] for i in itens):
        raise Falha("formato_novo")
    endosso["parcelas"] = _sem_repetir([_so(i, PARCELA) for i in itens], "NumeroParcela")
    soma = sum((Decimal(p["ValorParcela"]) for p in endosso["parcelas"]), Decimal(0))
    endosso["diverge"] = soma != Decimal(endosso["ValorTotal"])  # regra 16: não recusa
    return endosso


def _apolice(numero: str, respostas: RespostasApolice, listada_em: list[str]) -> dict[str, Any]:
    detalhes, _ = _itens(respostas.detalhe, "DetalheApolice")
    if len(detalhes) != 1:
        raise Falha("formato_novo")
    _conferir_numero(detalhes[0], numero)
    apolice = {"NumeroApolice": numero, **_so(detalhes[0], DETALHE)}

    itens, _ = _itens(respostas.endossos, "Endossos")
    apolice["endossos"] = _sem_repetir(
        [_endosso(i, numero, respostas.parcelas) for i in itens], "NumeroEndosso"
    )

    comissoes, _ = _itens(respostas.corretoras, "CorretoresApolice")
    for item in comissoes:
        _conferir_numero(item, numero)
    apolice["comissoes"] = [_so(i, COMISSAO) for i in comissoes]

    # Não provado: valores de CorretorLider nem se CodigoCorretor é o CodigoPessoa. Com mais de
    # uma corretora, a líder fica a conferir.
    apolice["corretor_codigo"] = listada_em[0] if len(listada_em) == 1 else None
    a_conferir = []
    if apolice["DescricaoStatus"] not in STATUS_CONHECIDOS:
        a_conferir.append("status_desconhecido")
    if any(e["NomeTipoEndosso"] not in TIPOS_ENDOSSO_CONHECIDOS for e in apolice["endossos"]):
        a_conferir.append("tipo_endosso_desconhecido")
    if len(listada_em) > 1 or len(comissoes) > 1:
        a_conferir.append("lider")
    apolice["a_conferir"] = a_conferir
    return apolice


def montar_pacote(
    corretoras: Resposta,
    listas: Mapping[str, Sequence[Resposta]],  # CodigoPessoa → páginas, na ordem
    apolices: Mapping[str, RespostasApolice],  # NumeroApolice → as quatro chamadas
    *,
    conhecidas: Set[str] = frozenset(),
    crm_tem_apolice: bool = False,  # o CRM já tem apólice no período (regra 13)
    incompleta: bool = False,  # o teto cortou (regra 7)
) -> dict[str, Any]:
    """Pacote serializável em JSON; `Falha` recusa a rodada inteira (regra 15)."""
    codigos = _corretoras(corretoras)
    listadas: dict[str, dict[str, Any]] = {}
    for pessoa, codigo in codigos.items():
        for numero, linha in _lista(listas.get(pessoa, ())).items():
            listadas.setdefault(numero, {**linha, "listada_em": []})["listada_em"].append(codigo)
    if not listadas and crm_tem_apolice:
        raise Falha("portal_vazio")
    if not incompleta and listadas.keys() - apolices.keys() - conhecidas:
        raise Falha("resposta_faltando")
    return {
        "corretoras": len(codigos),
        "incompleta": incompleta,
        "listadas": listadas,
        "apolices": {
            numero: _apolice(numero, r, listadas.get(numero, {}).get("listada_em", []))
            for numero, r in apolices.items()
        },
    }
