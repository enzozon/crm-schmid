import json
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
    assert a["ValorTotal"] == "300.30"
    assert a["DescricaoStatus"] == "Emitida"
    assert a["corretor_codigo"] == "9001"
    assert a["comissoes"] == [{"CodigoCorretor": 8001, "PeComissao": "20.5"}]
    [endosso] = a["endossos"]
    assert endosso["diverge"] is False  # 100.10 + 200.20 == 300.30 só em Decimal
    assert [p["ValorParcela"] for p in endosso["parcelas"]] == ["100.10", "200.20"]
    # nenhum tipo de endosso é conhecido ainda
    assert a["a_conferir"] == ["tipo_endosso_desconhecido"]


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
    pacote = montar(listas={"9001": [erro(400, VAZIO)], "9002": [ok("lista")]})
    assert pacote["apolices"][NUM]["corretor_codigo"].startswith("pf-")


def test_apolice_em_duas_corretoras_conta_uma_vez_sem_supor_a_lider() -> None:
    pacote = montar(listas={"9001": [ok("lista")], "9002": [ok("lista")]})
    a = pacote["apolices"][NUM]
    assert len(pacote["apolices"]) == 1
    assert a["corretor_codigo"] is None
    assert "lider" in a["a_conferir"]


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
    assert a["ValorTotal"] == "300.30"
    assert a["endossos"][0]["diverge"] is True
