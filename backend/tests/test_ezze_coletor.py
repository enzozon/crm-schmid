import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.ezze.coletor import Falha, Resposta, RespostasApolice, montar_pacote

FIXTURES = Path(__file__).parent / "fixtures" / "ezze"
NUM = "10000000000000001"
VAZIO = "Não existe registro para ser apresentado pelo filtro informado!"


def ok(nome: str, *trocas: tuple[str, str]) -> Resposta:
    corpo = (FIXTURES / f"{nome}.json").read_text(encoding="utf-8")
    for antes, depois in trocas:
        assert antes in corpo
        corpo = corpo.replace(antes, depois)
    return Resposta(200, corpo)


def erro(status: int | None, mensagem: str = "") -> Resposta:
    return Resposta(status, json.dumps({"mensagemRetorno": mensagem, "codigoHttp": status}))


def apolice(**trocas: object) -> RespostasApolice:
    base = {
        "detalhe": ok("detalhe"),
        "endossos": ok("endossos"),
        "parcelas": {7001: ok("parcelas")},
        "corretoras": ok("corretores_apolice"),
    }
    return RespostasApolice(**{**base, **trocas})  # type: ignore[arg-type]


def montar(**trocas: object) -> dict[str, Any]:
    base = {
        "corretoras": ok("corretoras"),
        "listas": {"9001": [ok("lista")], "9002": [erro(400, VAZIO)]},
        "apolices": {NUM: apolice()},
    }
    return montar_pacote(**{**base, **trocas})  # type: ignore[arg-type]


def falha(**trocas: object) -> str:
    with pytest.raises(Falha) as capturada:
        montar(**trocas)
    return capturada.value.codigo


def test_pacote_completo() -> None:
    pacote = montar()
    assert pacote["corretoras"] == 2
    assert pacote["incompleta"] is False
    assert pacote["listadas"] == {
        NUM: {
            "NumeroApolice": NUM,
            "NomeProduto": "Produto Ficticio",
            "NomeRamo": "Ramo Ficticio",
            "DataEmissao": "2026-01-10",
            "listada_em": ["9001"],
        }
    }
    a = pacote["apolices"][NUM]
    assert a["valor_detalhe_informativo"] == "300.30"
    assert "ValorTotal" not in a
    assert a["valor_endossos"] == "300.30"
    assert a["DescricaoStatus"] == "Emitida"
    assert a["corretor_codigo"] == "9001"
    assert a["comissoes"] == [
        {"CodigoCorretor": "9001", "PeComissao": "20.5", "CorretorLider": True}
    ]
    [endosso] = a["endossos"]
    assert endosso["diverge"] is False  # 100.10 + 200.20 == 300.30 só em Decimal
    assert [p["ValorParcela"] for p in endosso["parcelas"]] == ["100.10", "200.20"]
    assert a["a_conferir"] == ["tipo_endosso_desconhecido"]  # "Tipo Ficticio"


def test_pacote_nao_leva_dado_pessoal() -> None:
    serializado = json.dumps(montar(), ensure_ascii=False)
    for proibido in (
        "Beltrana",
        "Fulano",
        "Corretora Modelo",
        "39053344705",
        "52998224725",
        "11222333000181",
        "exemplo.invalid",
        "11900000000",
        "555444333",
    ):
        assert proibido not in serializado


def test_corretora_pf_usa_o_codigo_da_leitura_de_corretoras() -> None:
    lider_pf = ok("corretores_apolice", ('"CodigoCorretor": 9001', '"CodigoCorretor": 9002'))
    pacote = montar(apolices={NUM: apolice(corretoras=lider_pf)})
    assert pacote["apolices"][NUM]["corretor_codigo"].startswith("pf-")


def test_apolice_em_duas_corretoras_conta_uma_vez_na_lider() -> None:
    pacote = montar(listas={"9001": [ok("lista")], "9002": [ok("lista")]})
    a = pacote["apolices"][NUM]
    assert len(pacote["apolices"]) == 1
    assert a["corretor_codigo"] == "9001"
    assert "lider" not in a["a_conferir"]


def tres_endossos(**trocas: object) -> RespostasApolice:
    base = {
        "detalhe": ok("detalhe_3_endossos"),
        "endossos": ok("endossos_3"),
        "parcelas": {
            7001: ok("parcelas"),
            7002: ok("parcelas_cobranca"),
            7003: ok("parcelas_sem_movimento"),
        },
    }
    return apolice(**{**base, **trocas})


@pytest.mark.parametrize("sinal", ["", "-"])  # como o portal manda, e se passar a mandar negativo
def test_restituicao_desconta(sinal: str) -> None:
    a = montar(
        apolices={
            NUM: tres_endossos(
                endossos=ok(
                    "endossos_3",
                    ('"Cobrança"', '"Restituição"'),
                    ('"ValorTotal": 50.05', f'"ValorTotal": {sinal}50.05'),
                ),
                parcelas={
                    7001: ok("parcelas"),
                    7002: ok("parcelas_cobranca", ("50.05", f"{sinal}50.05")),
                    7003: ok("parcelas_sem_movimento"),
                },
            )
        }
    )["apolices"][NUM]
    assert a["valor_endossos"] == "250.25"
    [restituicao] = [e for e in a["endossos"] if e["NomeTipoEndosso"] == "Restituição"]
    assert restituicao["ValorTotal"] == "-50.05"
    assert [p["ValorParcela"] for p in restituicao["parcelas"]] == ["-50.05"]
    assert restituicao["diverge"] is False
    assert a["a_conferir"] == []


def test_cancelamento_continua_a_conferir() -> None:
    a = montar(
        apolices={
            NUM: tres_endossos(
                endossos=ok("endossos_3", ('"Cobrança"', '"Cancelamento"')),
            )
        }
    )["apolices"][NUM]
    [cancelamento] = [e for e in a["endossos"] if e["NomeTipoEndosso"] == "Cancelamento"]
    assert cancelamento["ValorTotal"] == "50.05"
    assert a["a_conferir"] == ["tipo_endosso_desconhecido"]


def test_varios_endossos_valor_e_a_soma() -> None:
    a = montar(apolices={NUM: tres_endossos()})["apolices"][NUM]
    assert a["valor_endossos"] == "350.35"
    assert a["valor_detalhe_informativo"] == "50.05"
    assert a["DataEmissao"] == a["DataInicioVigencia"] == "2026-01-10"
    assert [e["diverge"] for e in a["endossos"]] == [False, False, False]
    assert a["a_conferir"] == []


@pytest.mark.parametrize(
    ("antes", "depois"),
    [('"Emitida"', '"Outro"'), ('"Boleto"', '"Outra"'), ("50.05", "50.06"), (NUM, "1")],
)
def test_linhas_do_detalhe_diferentes_recusam(antes: str, depois: str) -> None:
    corpo = ok("detalhe_3_endossos").corpo.replace(antes, depois, 1)
    detalhe = Resposta(200, corpo)
    assert falha(apolices={NUM: tres_endossos(detalhe=detalhe)}) == "formato_novo"


def test_detalhe_vazio_recusa() -> None:
    vazio = Resposta(200, '{"codigoHttp": 200, "objetoRetorno": {"DetalheApolice": []}}')
    assert falha(apolices={NUM: apolice(detalhe=vazio)}) == "formato_novo"


def test_sem_endosso_recusa_em_vez_de_valer_zero() -> None:
    vazio = Resposta(200, '{"codigoHttp": 200, "objetoRetorno": {"Endossos": []}}')
    assert falha(apolices={NUM: apolice(endossos=vazio)}) == "formato_novo"


def lideres(*pares: tuple[object, int]) -> Any:
    itens = [
        {"NumeroApolice": NUM, "CorretorLider": lider, "CodigoCorretor": c, "PeComissao": 10}
        for lider, c in pares
    ]
    corpo = {"codigoHttp": 200, "objetoRetorno": {"CorretoresApolice": itens}}
    corretoras = Resposta(200, json.dumps(corpo))
    return montar(apolices={NUM: tres_endossos(corretoras=corretoras)})["apolices"][NUM]


@pytest.mark.parametrize(
    "pares",
    [
        [("true", 9001), ("false", 9002)],
        [(True, 9001), (False, 8001)],
    ],
)
def test_uma_lider_e_a_corretora(pares: list[tuple[object, int]]) -> None:
    a = lideres(*pares)
    assert a["corretor_codigo"] == "9001"
    assert [c["CorretorLider"] for c in a["comissoes"]] == [True, False]
    assert a["a_conferir"] == []


@pytest.mark.parametrize(
    "pares",
    [
        [],
        [("false", 9001)],
        [("true", 9001), ("true", 9002)],
        [("true", 8001)],
        [("true", 9001), ("Fulano Corretor Inventado", 9002)],
        [(1, 9001)],
        [(None, 9001)],
    ],
)
def test_lider_a_conferir(pares: list[tuple[object, int]]) -> None:
    a = lideres(*pares)
    assert a["corretor_codigo"] is None
    assert a["a_conferir"] == ["lider"]
    assert "Fulano" not in json.dumps(a)


def test_nao_existe_registro_vale_zero() -> None:
    vazias = {"9001": [erro(400, VAZIO)], "9002": [erro(400, VAZIO)]}
    assert montar(listas=vazias, apolices={})["listadas"] == {}
    assert falha(listas=vazias, apolices={}, crm_tem_apolice=True) == "portal_vazio"


@pytest.mark.parametrize(
    ("resposta", "codigo"),
    [
        (erro(400), "erro_portal"),
        (erro(400, "Outro motivo"), "erro_portal"),
        (Resposta(400, "<html>"), "erro_portal"),
        (erro(401), "navegador_sem_login"),
        (erro(403), "navegador_sem_login"),
        (erro(429), "erro_portal"),
        (erro(503), "erro_portal"),
        (erro(None), "tempo_esgotado"),
        (Resposta(200, "<html>"), "formato_novo"),
        (Resposta(200, "[]"), "formato_novo"),
        (Resposta(200, '{"codigoHttp": 200, "objetoRetorno": {}}'), "formato_novo"),
        (ok("lista", ('"codigoHttp": 200', '"codigoHttp": 500')), "erro_portal"),
    ],
)
def test_falha_nunca_vira_zero(resposta: Resposta, codigo: str) -> None:
    assert falha(listas={"9001": [resposta], "9002": [erro(400, VAZIO)]}) == codigo


@pytest.mark.parametrize("campo", ["detalhe", "endossos", "corretoras"])
def test_400_nas_chamadas_da_apolice_e_falha(campo: str) -> None:
    for mensagem in ("", VAZIO):
        assert falha(apolices={NUM: apolice(**{campo: erro(400, mensagem)})}) == "erro_portal"


def test_parcelas_por_id_de_endosso() -> None:
    assert falha(apolices={NUM: apolice(parcelas={})}) == "resposta_faltando"
    assert falha(apolices={NUM: apolice(parcelas={7001: erro(400)})}) == "erro_portal"


def test_corretora_sem_resposta_ou_pagina_faltando() -> None:
    assert falha(listas={"9001": [ok("lista")]}) == "resposta_faltando"
    duas = ok("lista", ('"NumeroTotalPaginas": 1', '"NumeroTotalPaginas": 2'))
    assert falha(listas={"9001": [duas], "9002": [erro(400, VAZIO)]}) == "paginacao_incompleta"
    assert falha(listas={"9001": [duas, duas], "9002": [erro(400, VAZIO)]}) == "apolice_repetida"
    assert (
        falha(listas={"9001": [duas, erro(400, VAZIO)], "9002": [erro(400, VAZIO)]})
        == "erro_portal"
    )


NOV, DEZ = date(2026, 11, 1), date(2026, 12, 26)
MEIO, SEGUINTE = date(2026, 11, 28), date(2026, 11, 29)


def em_partes(*partes: tuple[date, date, Resposta], **trocas: Any) -> dict[str, Any]:
    lista = {(ini, fim): [resposta] for ini, fim, resposta in partes}
    return {
        "listas": {"9001": lista, "9002": {(NOV, DEZ): [erro(400, VAZIO)]}},
        "periodo": (NOV, DEZ),
        **trocas,
    }


def test_apolice_em_duas_partes_conta_uma_vez() -> None:
    pacote = montar(**em_partes((NOV, MEIO, ok("lista")), (SEGUINTE, DEZ, ok("lista"))))
    assert pacote["listadas"] == montar()["listadas"]
    assert pacote["listadas"][NUM]["listada_em"] == ["9001"]
    outra = ok("lista", ("2026-01-10", "2026-01-11"))
    diferente = em_partes((NOV, MEIO, ok("lista")), (SEGUINTE, DEZ, outra))
    assert falha(**diferente) == "apolice_repetida"


@pytest.mark.parametrize(
    "periodos",
    [
        [],
        [(NOV, MEIO)],  # falta o fim
        [(SEGUINTE, DEZ)],  # falta o começo
        [(NOV, MEIO), (date(2026, 11, 30), DEZ)],  # buraco de um dia
        [(NOV, SEGUINTE), (SEGUINTE, DEZ)],  # sobreposição
        [(NOV, date(2026, 12, 27))],  # passa do período
    ],
)
def test_partes_que_nao_cobrem_o_periodo_recusam(periodos: list[tuple[date, date]]) -> None:
    partes = [(ini, fim, erro(400, VAZIO)) for ini, fim in periodos]
    assert falha(**em_partes(*partes, apolices={})) == "resposta_faltando"


def test_cada_parte_exige_todas_as_paginas() -> None:
    duas = ok("lista", ('"NumeroTotalPaginas": 1', '"NumeroTotalPaginas": 2'))
    partes = em_partes((NOV, MEIO, duas), (SEGUINTE, DEZ, erro(400, VAZIO)))
    assert falha(**partes) == "paginacao_incompleta"


def test_teto_no_meio_das_listas_aceita_parte_faltando_e_avisa() -> None:
    cortado = em_partes((NOV, MEIO, ok("lista")), incompleta=True, listas_cortadas=True)
    del cortado["listas"]["9002"]
    pacote = montar(**cortado)
    assert pacote["listas_cortadas"] is True and list(pacote["listadas"]) == [NUM]


def test_pagina_vazia_so_vale_no_fim() -> None:
    """O portal conta uma linha por endosso e mostra cada apólice uma vez: sobram páginas vazias."""

    def pagina(total: int, vazia: bool, mensagem: str = "Consulta feita") -> Resposta:
        dados = json.loads(ok("lista").corpo)
        dados["mensagemRetorno"] = mensagem
        dados["objetoRetorno"]["Paginacao"][0]["NumeroTotalPaginas"] = total
        if vazia:
            dados["objetoRetorno"]["Apolices"] = []
        return Resposta(200, json.dumps(dados))

    def com(*vazias: bool) -> dict[str, Any]:
        paginas = [pagina(len(vazias), v) for v in vazias]
        return {"9001": paginas, "9002": [erro(400, VAZIO)]}

    assert list(montar(listas=com(False, True, True))["listadas"]) == [NUM]
    for recusada in ((True,), (True, False), (False, True, False)):
        assert falha(listas=com(*recusada)) == "formato_novo"
    for ultima, codigo in (
        (pagina(2, True, "Erro interno ao consultar"), "erro_portal"),
        (pagina(3, True), "paginacao_incompleta"),
    ):
        listas = {"9001": [pagina(2, False), ultima], "9002": [erro(400, VAZIO)]}
        assert falha(listas=listas) == codigo


def test_apolice_nova_sem_detalhe() -> None:
    assert falha(apolices={}) == "resposta_faltando"
    assert montar(apolices={}, conhecidas={NUM})["apolices"] == {}
    cortada = montar(apolices={}, incompleta=True)
    assert cortada["incompleta"] is True
    assert list(cortada["listadas"]) == [NUM]


@pytest.mark.parametrize(
    ("campo", "nome", "antes", "depois", "codigo"),
    [
        ("detalhe", "detalhe", "300.30", '"300,30"', "valor_ilegivel"),
        ("detalhe", "detalhe", "300.30", "NaN", "formato_novo"),
        ("detalhe", "detalhe", '"2027-01-10"', '"10/01/2027"', "data_ilegivel"),
        ("detalhe", "detalhe", '"Emitida"', "null", "formato_novo"),
        ("corretoras", "corretores_apolice", "20.5", "null", "valor_ilegivel"),
        ("corretoras", "corretores_apolice", "001.0", "002.0", "formato_novo"),
        ("endossos", "endossos", "10000000000000001", "10000000000000002", "formato_novo"),
    ],
)
def test_campo_ilegivel_recusa(campo: str, nome: str, antes: str, depois: str, codigo: str) -> None:
    assert falha(apolices={NUM: apolice(**{campo: ok(nome, (antes, depois))})}) == codigo


def test_status_desconhecido_e_soma_diferente_nao_recusam() -> None:
    pacote = montar(
        apolices={
            NUM: apolice(
                detalhe=ok("detalhe", ('"Emitida"', '"Outro"')),
                parcelas={7001: ok("parcelas", ("200.20", "200.21"))},
            )
        }
    )
    a = pacote["apolices"][NUM]
    assert "status_desconhecido" in a["a_conferir"]
    assert a["valor_endossos"] == "300.30"
    assert a["endossos"][0]["diverge"] is True


SEM_PARCELAS = "Não existem parcelas para serem listadas."


@pytest.mark.parametrize("valor, diverge", [("300.30", True), ("0", False)])
def test_endosso_sem_parcela_tem_lista_vazia_e_mantem_o_valor(valor: str, diverge: bool) -> None:
    lidas = apolice(
        endossos=ok("endossos", ('"ValorTotal": 300.30', f'"ValorTotal": {valor}')),
        parcelas={7001: erro(400, SEM_PARCELAS)},
    )
    [endosso] = montar(apolices={NUM: lidas})["apolices"][NUM]["endossos"]
    assert (endosso["parcelas"], endosso["ValorTotal"], endosso["diverge"]) == ([], valor, diverge)


@pytest.mark.parametrize(
    "resposta",
    [
        erro(400),
        erro(400, VAZIO),
        erro(400, "Outro motivo"),
        Resposta(400, "<html>Não existem parcelas para serem listadas.</html>"),
        erro(500, SEM_PARCELAS),
    ],
)
def test_outro_erro_nas_parcelas_continua_falha(resposta: Resposta) -> None:
    assert falha(apolices={NUM: apolice(parcelas={7001: resposta})}) == "erro_portal"


@pytest.mark.parametrize("campo", ["detalhe", "endossos", "corretoras"])
def test_mensagem_das_parcelas_nas_outras_chamadas_e_falha(campo: str) -> None:
    lidas = apolice(**{campo: erro(400, SEM_PARCELAS)})
    assert falha(apolices={NUM: lidas}) == "erro_portal"


def test_mensagem_das_parcelas_na_lista_e_falha() -> None:
    listas = {"9001": [erro(400, SEM_PARCELAS)], "9002": [erro(400, VAZIO)]}
    assert falha(listas=listas) == "erro_portal"
