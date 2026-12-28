"""Interpretação das respostas da Ezze e montagem do pacote (spec 060, parte 2).

Sem navegador, rede ou banco. O pacote é montado campo a campo (lista do que entra): o que não
está aqui não sai. A falha leva só o código, nunca conteúdo da resposta.
"""

import json
from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.cadastros.listas import FalhaLista, _linha

SEM_REGISTRO = "Não existe registro"
SEM_PARCELAS = "Não existem parcelas para serem listadas."
STATUS_CONHECIDOS = frozenset({"Emitida"})
# o portal a manda positiva; o leitor troca o sinal e ela não é mais "a conferir" (Ezze 28/12)
RESTITUICAO = "Restituição"
TIPOS_ENDOSSO_CONHECIDOS = frozenset({"Apólice", "Cobrança", "Sem Movimento", RESTITUICAO})


class Falha(Exception):
    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


@dataclass(frozen=True)
class Resposta:
    status: int | None  # None: tempo esgotado
    corpo: str = ""  # texto cru: o número da apólice não pode passar por float


Periodo = tuple[date, date]
Partes = Mapping[Periodo, Sequence[Resposta]]  # período → páginas, quando a tela corta a lista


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
    "ValorTotal": _valor,  # sai como valor_detalhe_informativo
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
MENORES = ("DataEmissao", "DataInicioVigencia")  # variam por endosso no detalhe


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


def _lista(
    lista: Sequence[Resposta] | Partes, periodo: Periodo | None = None, *, cortada: bool = False
) -> dict[str, dict[str, Any]]:
    """Apólices de uma corretora: todas as páginas, ou as partes que cobrem o período.

    Com `cortada` (o teto parou a divisão) podem faltar partes, nunca sobrar.
    """
    if not isinstance(lista, Mapping):
        return _paginas(lista)
    if periodo is None:
        raise Falha("resposta_faltando")
    seguinte, um_dia = periodo[0], timedelta(days=1)
    for ini, fim in sorted(lista):
        if not seguinte <= ini <= fim <= periodo[1] or (ini != seguinte and not cortada):
            raise Falha("resposta_faltando")
        seguinte = fim + um_dia
    if seguinte != periodo[1] + um_dia and not cortada:
        raise Falha("resposta_faltando")
    apolices: dict[str, dict[str, Any]] = {}
    for paginas in lista.values():
        for numero, linha in _paginas(paginas).items():
            if apolices.setdefault(numero, linha) != linha:
                raise Falha("apolice_repetida")
    return apolices


def _paginas(paginas: Sequence[Resposta], total: int | None = None) -> dict[str, dict[str, Any]]:
    """Apólices de uma consulta; `total` é o anunciado, se a tela não mostrou todas as páginas."""
    total = len(paginas) if total is None else total
    if not paginas:
        raise Falha("resposta_faltando")
    primeira = paginas[0]
    if primeira.status == 400 and len(paginas) == 1:
        if SEM_REGISTRO in _mensagem_400(primeira):
            return {}
    apolices: dict[str, dict[str, Any]] = {}
    anterior = True  # a página anterior tinha apólice
    for i, pagina in enumerate(paginas):
        itens, objeto = _itens(pagina, "Apolices")
        paginacao = objeto.get("Paginacao")
        if not (isinstance(paginacao, list) and len(paginacao) == 1):
            raise Falha("formato_novo")
        # o portal conta uma linha por endosso, mas mostra cada apólice uma vez: podem sobrar
        # páginas vazias no fim, nunca no começo nem no meio
        if itens and not anterior or not itens and i == 0:
            raise Falha("formato_novo")
        # a página vazia do fim repete a mensagem da primeira: outra é erro, e faltaria apólice
        mensagem = _json(pagina.corpo).get("mensagemRetorno")
        if i == 0:
            normal = mensagem
        elif not itens and mensagem != normal:
            raise Falha("erro_portal")
        anterior = bool(itens)
        visto = paginacao[0].get("NumeroTotalPaginas") if isinstance(paginacao[0], dict) else None
        if _inteiro(visto) != total:
            raise Falha("paginacao_incompleta")
        for item in itens:
            numero = _texto(item.get("NumeroApolice"))
            if not (numero.isascii() and numero.isdigit()):
                raise Falha("formato_novo")
            if numero in apolices:
                raise Falha("apolice_repetida")
            apolices[numero] = {"NumeroApolice": numero, **_so(item, LISTA)}
    return apolices


def _mensagem_400(resposta: Resposta) -> str:
    dados = _json(resposta.corpo) if resposta.status == 400 else None
    mensagem = dados.get("mensagemRetorno") if isinstance(dados, dict) else None
    return mensagem if isinstance(mensagem, str) else ""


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
    # endosso sem parcela: o portal responde 400, só nesta chamada (spec 060, regra 12)
    itens = [] if _mensagem_400(resposta) == SEM_PARCELAS else _itens(resposta, "Parcelas")[0]
    if any(i.get("NumeroEndosso") != endosso["NumeroEndosso"] for i in itens):
        raise Falha("formato_novo")
    endosso["parcelas"] = _sem_repetir([_so(i, PARCELA) for i in itens], "NumeroParcela")
    if endosso["NomeTipoEndosso"] == RESTITUICAO and Decimal(endosso["ValorTotal"]) > 0:
        endosso["ValorTotal"] = str(-Decimal(endosso["ValorTotal"]))
        for parcela in endosso["parcelas"]:
            parcela["ValorParcela"] = str(-Decimal(parcela["ValorParcela"]))
    soma = sum((Decimal(p["ValorParcela"]) for p in endosso["parcelas"]), Decimal(0))
    endosso["diverge"] = soma != Decimal(endosso["ValorTotal"])  # regra 16: não recusa
    return endosso


def _detalhe(resposta: Resposta, numero: str) -> dict[str, Any]:
    """Uma linha por endosso: só as datas de `MENORES` podem variar."""
    itens, _ = _itens(resposta, "DetalheApolice")
    for item in itens:
        _conferir_numero(item, numero)
    linhas = [_so(i, DETALHE) for i in itens]
    fixos = [{k: v for k, v in linha.items() if k not in MENORES} for linha in linhas]
    if not linhas or any(f != fixos[0] for f in fixos):
        raise Falha("formato_novo")
    detalhe = fixos[0]
    detalhe["valor_detalhe_informativo"] = detalhe.pop("ValorTotal")  # não é o valor da apólice
    return {**detalhe, **{k: min(linha[k] for linha in linhas) for k in MENORES}}


_LIDER: dict[object, bool] = {"true": True, "false": False}


def _comissao(item: Mapping[str, Any], codigos: Mapping[str, str]) -> dict[str, Any]:
    lider = item.get("CorretorLider")
    if type(lider) is not bool:  # valor estranho vira None: o texto não é guardado
        lider = _LIDER.get(lider) if isinstance(lider, str) else None
    return {
        "CodigoCorretor": codigos.get(str(_inteiro(item.get("CodigoCorretor")))),
        "PeComissao": _valor(item.get("PeComissao")),
        "CorretorLider": lider,
    }


def _apolice(
    numero: str, respostas: RespostasApolice, codigos: Mapping[str, str]
) -> dict[str, Any]:
    apolice = {"NumeroApolice": numero, **_detalhe(respostas.detalhe, numero)}

    itens, _ = _itens(respostas.endossos, "Endossos")
    if not itens:  # o valor é a soma deles: sem endosso, sairia um zero falso
        raise Falha("formato_novo")
    apolice["endossos"] = _sem_repetir(
        [_endosso(i, numero, respostas.parcelas) for i in itens], "NumeroEndosso"
    )

    soma = sum((Decimal(e["ValorTotal"]) for e in apolice["endossos"]), Decimal(0))
    apolice["valor_endossos"] = str(soma)

    comissoes, _ = _itens(respostas.corretoras, "CorretoresApolice")
    for item in comissoes:
        _conferir_numero(item, numero)
    apolice["comissoes"] = [_comissao(i, codigos) for i in comissoes]

    lideres = [c["CodigoCorretor"] for c in apolice["comissoes"] if c["CorretorLider"]]
    if any(c["CorretorLider"] is None for c in apolice["comissoes"]) or len(lideres) != 1:
        lideres = [None]
    apolice["corretor_codigo"] = lideres[0]
    a_conferir = []
    if apolice["DescricaoStatus"] not in STATUS_CONHECIDOS:
        a_conferir.append("status_desconhecido")
    if any(e["NomeTipoEndosso"] not in TIPOS_ENDOSSO_CONHECIDOS for e in apolice["endossos"]):
        a_conferir.append("tipo_endosso_desconhecido")
    if apolice["corretor_codigo"] is None:
        a_conferir.append("lider")
    apolice["a_conferir"] = a_conferir
    return apolice


def montar_pacote(
    corretoras: Resposta,
    # CodigoPessoa → páginas, na ordem, ou partes do `periodo`
    listas: Mapping[str, Sequence[Resposta] | Partes],
    apolices: Mapping[str, RespostasApolice],  # NumeroApolice → as quatro chamadas
    *,
    conhecidas: Set[str] = frozenset(),
    crm_tem_apolice: bool = False,  # o CRM já tem apólice no período (regra 13)
    incompleta: bool = False,  # o teto cortou (regra 7)
    periodo: Periodo | None = None,
    listas_cortadas: bool = False,  # o teto cortou antes do fim das listas: faltam apólices
) -> dict[str, Any]:
    """Pacote serializável em JSON; `Falha` recusa a rodada inteira (regra 15)."""
    codigos = _corretoras(corretoras)
    listadas: dict[str, dict[str, Any]] = {}
    for pessoa, codigo in codigos.items():
        lista = listas.get(pessoa, {} if listas_cortadas else ())
        for numero, linha in _lista(lista, periodo, cortada=listas_cortadas).items():
            listadas.setdefault(numero, {**linha, "listada_em": []})["listada_em"].append(codigo)
    if not listadas and crm_tem_apolice and not listas_cortadas:
        raise Falha("portal_vazio")
    if not incompleta and listadas.keys() - apolices.keys() - conhecidas:
        raise Falha("resposta_faltando")
    return {
        "corretoras": len(codigos),
        "incompleta": incompleta,
        "listas_cortadas": listas_cortadas,
        "listadas": listadas,
        "apolices": {numero: _apolice(numero, r, codigos) for numero, r in apolices.items()},
    }
