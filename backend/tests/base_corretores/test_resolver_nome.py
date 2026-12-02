"""Resolução de CNPJ pelo nome (Q29), sem rede. Nomes e CNPJs fictícios."""

from typing import Any

import httpx

from app.base_corretores.resolver_nome import buscar_susep_nome, chave, compativel, resolver

A, B, C = "11111111000111", "22222222000122", "33333333000133"


def reg(cnpj: str, nome: str, situacao: str = "Ativo") -> dict[str, Any]:
    return {"cpfCnpj": cnpj, "nome": nome, "situacao": situacao}


def test_chave_normaliza() -> None:
    assert chave("Alfa Administradora e Corretora de Seguros S/A Ltda") == [
        "ALFA", "ADM", "CORRETORA", "SEG",
    ]  # fmt: skip
    assert chave("BETA ADMR SEGS ME") == ["BETA", "ADM", "SEG"]


def test_compativel_cortado_mapfre() -> None:
    assert compativel("PQUATRO CORRETORA DE SEGUROS L", "PQUATRO CORRETORA DE SEGUROS LTDA", True)
    assert not compativel(
        "PQUATRO CORRETORA DE SEGUROS L", "PQUATRO ADMINISTRADORA DE SEGUROS LTDA", True
    )


def test_compativel_abreviado_fora_de_ordem() -> None:
    assert compativel(
        "ROSETTI COR E ADM DE SEGUROS L", "ROSETTI ADMINISTRADORA E CORRETORA DE SEGUROS LTDA", True
    )
    assert compativel(
        "3I ADM E CORRETORA DE SEGUROS LTDA", "3I ADMINISTRADORA E CORRETORA DE SEGUROS LTDA", False
    )


def test_primeira_palavra_igual() -> None:
    assert not compativel("ROSETTI COR", "JL ROSETTI CORRETORA LTDA", True)


def test_sobra_demais_sem_truncar_nao_casa() -> None:
    assert not compativel("ALFA CORRETORA", "ALFA CORRETORA DE SEGUROS DIGITAIS LTDA", False)


def test_concordam_fidelix() -> None:
    base = [("63401639000107", "FIDELIX ESSENCE CORRETORA LTDA")]

    def sus(t: str) -> list[dict[str, Any]]:
        return [reg("63401639000107", "FIDELIX ESSENCE CORRETORA LTDA")]

    r = resolver("FIDELIX ESSENCE CORRETORA LTDA", False, base, sus)
    assert (r.cnpj, r.origem) == ("63401639000107", "base+susep")  # type: ignore[union-attr]


def test_intersecao_desfaz_ambiguidade() -> None:
    nome = "ALFA CORRETORA LTDA"
    r = resolver(nome, False, [(A, nome)], lambda t: [reg(A, nome), reg(B, nome)])
    assert (r.cnpj, r.origem) == (A, "base+susep")  # type: ignore[union-attr]


def test_fonte_unica_susep() -> None:
    nome = "ALFA CORRETORA LTDA"
    r = resolver(nome, False, [], lambda t: [reg(A, nome)])
    assert (r.cnpj, r.origem) == (A, "fonte_unica_susep")  # type: ignore[union-attr]


def test_fonte_unica_base() -> None:
    nome = "ALFA CORRETORA LTDA"
    r = resolver(nome, False, [(A, nome), (A, "ALFA CORRETORA DE SEGUROS LTDA")], lambda t: [])
    assert (r.cnpj, r.origem) == (A, "fonte_unica_base")  # type: ignore[union-attr]


def test_homonimos_vao_para_fila() -> None:
    nome = "TOP CORRETORA LTDA"
    r = resolver(nome, False, [], lambda t: [reg(A, nome), reg(B, nome), reg(C, nome, "Suspenso")])
    assert r.cnpj is None and r.origem is None  # type: ignore[union-attr]
    assert len(r.candidatos_susep) == 3  # type: ignore[union-attr]
    assert (C, nome, "Suspenso") in r.candidatos_susep  # type: ignore[union-attr]


def test_divergentes_vao_para_fila() -> None:
    nome = "ALFA CORRETORA LTDA"
    r = resolver(nome, False, [(A, nome)], lambda t: [reg(B, nome)])
    assert r.cnpj is None  # type: ignore[union-attr]
    assert r.candidatos_base == [A] and [c[0] for c in r.candidatos_susep] == [B]  # type: ignore[union-attr]


def test_nada_compativel_vai_para_fila() -> None:
    r = resolver("ALFA CORRETORA LTDA", False, [(A, "OUTRA COISA LTDA")], lambda t: [])
    assert r.cnpj is None and r.candidatos_base == []  # type: ignore[union-attr]


def test_busca_falha() -> None:
    assert resolver("ALFA CORRETORA LTDA", False, [], lambda t: None) == "falha"


def test_refina_com_duas_palavras() -> None:
    termos: list[str] = []

    def buscar(t: str) -> list[dict[str, Any]]:
        termos.append(t)
        if len(termos) == 1:
            return [reg(f"{i:014d}", f"ALFA OUTRA {i}") for i in range(50)]
        return [reg(A, "ALFA BETA CORRETORA LTDA")]

    r = resolver("ALFA BETA CORRETORA LTDA", False, [], buscar)
    assert termos == ["ALFA", "ALFA BETA"]
    assert r.cnpj == A  # type: ignore[union-attr]


def test_refinada_ainda_cheia_ou_falha_e_falha() -> None:
    cheio = [reg(f"{i:014d}", f"ALFA X{i}") for i in range(50)]
    assert resolver("ALFA BETA LTDA", False, [], lambda t: cheio) == "falha"
    ch = iter([cheio, None])
    assert resolver("ALFA BETA LTDA", False, [], lambda t: next(ch)) == "falha"


def _cliente(handler: Any) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_buscar_susep_nome_ok() -> None:
    vistos: list[dict[str, str]] = []

    def h(req: httpx.Request) -> httpx.Response:
        vistos.append(dict(req.url.params))
        return httpx.Response(
            200, json={"retorno": {"totalRegistros": 1, "registros": [reg(A, "ALFA LTDA")]}}
        )

    assert buscar_susep_nome("ALFA", _cliente(h)) == [reg(A, "ALFA LTDA")]
    assert vistos == [{"nome": "ALFA", "page": "1", "tamanhoPagina": "50"}]


def test_buscar_susep_nome_total_maior_que_pagina_e_falha() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"retorno": {"totalRegistros": 171000, "registros": [reg(A, "X")] * 50}}
        )

    assert buscar_susep_nome("ALFA", _cliente(h)) is None


def test_buscar_susep_nome_erro_e_falha() -> None:
    assert buscar_susep_nome("A", _cliente(lambda r: httpx.Response(500))) is None
    assert buscar_susep_nome("A", _cliente(lambda r: httpx.Response(200, text="x"))) is None

    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("t")

    assert buscar_susep_nome("A", _cliente(boom)) is None
