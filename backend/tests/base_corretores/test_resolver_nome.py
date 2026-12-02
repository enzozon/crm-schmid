"""Resolução de CNPJ pelo nome (Q29), sem rede. Nomes e CNPJs fictícios."""

from typing import Any

import httpx

from app.base_corretores.resolver_nome import buscar_susep_nome, chave, compativel, resolver

A, B, C = "11111111000191", "22222222000191", "33333333000191"


def reg(cnpj: str, nome: str, situacao: str = "Ativo") -> dict[str, Any]:
    return {"cpfCnpj": cnpj, "nome": nome, "situacao": situacao}


def test_chave_normaliza() -> None:
    assert chave("Alfa Administradora e Corretora de Seguros S/A Ltda") == [
        "ALFA", "ADMINISTRADORA", "CORRETORA", "SEGUROS",
    ]  # fmt: skip
    assert chave("BETA ADMR SEGS ME") == ["BETA", "ADMINISTRADORA", "SEGUROS"]


def test_compativel_cortado_mapfre() -> None:
    assert compativel("PQUATRO CORRETORA DE SEGUROS L", "PQUATRO CORRETORA DE SEGUROS LTDA", 30)
    assert not compativel(
        "PQUATRO CORRETORA DE SEGUROS L", "PQUATRO ADMINISTRADORA DE SEGUROS LTDA", 30
    )


def test_compativel_abreviado_fora_de_ordem() -> None:
    assert compativel(
        "ROSETTI COR E ADM DE SEGUROS L", "ROSETTI ADMINISTRADORA E CORRETORA DE SEGUROS LTDA", 30
    )
    assert compativel(
        "3I ADM E CORRETORA DE SEGUROS LTDA", "3I ADMINISTRADORA E CORRETORA DE SEGUROS LTDA", None
    )


def test_primeira_palavra_igual() -> None:
    assert not compativel("ROSETTI COR", "JL ROSETTI CORRETORA LTDA", 30)


def test_sobra_demais_sem_truncar_nao_casa() -> None:
    assert not compativel("ALFA CORRETORA", "ALFA CORRETORA DE SEGUROS DIGITAIS LTDA", None)


def test_concordam_fidelix() -> None:
    base = [("63401639000107", "FIDELIX ESSENCE CORRETORA LTDA")]

    def sus(t: str) -> list[dict[str, Any]]:
        return [reg("63401639000107", "FIDELIX ESSENCE CORRETORA LTDA")]

    r = resolver("FIDELIX ESSENCE CORRETORA LTDA", None, base, sus)
    assert (r.cnpj, r.origem) == ("63401639000107", "base+susep")  # type: ignore[union-attr]


def test_intersecao_desfaz_ambiguidade() -> None:
    nome = "ALFA CORRETORA LTDA"
    r = resolver(nome, None, [(A, nome)], lambda t: [reg(A, nome), reg(B, nome)])
    assert (r.cnpj, r.origem) == (A, "base+susep")  # type: ignore[union-attr]


def test_fonte_unica_susep() -> None:
    nome = "ALFA CORRETORA LTDA"
    r = resolver(nome, None, [], lambda t: [reg(A, nome)])
    assert (r.cnpj, r.origem) == (A, "fonte_unica_susep")  # type: ignore[union-attr]


def test_fonte_unica_base() -> None:
    nome = "ALFA CORRETORA LTDA"
    r = resolver(nome, None, [(A, nome), (A, "ALFA CORRETORA DE SEGUROS LTDA")], lambda t: [])
    assert (r.cnpj, r.origem) == (A, "fonte_unica_base")  # type: ignore[union-attr]


def test_homonimos_vao_para_fila() -> None:
    nome = "TOP CORRETORA LTDA"
    r = resolver(nome, None, [], lambda t: [reg(A, nome), reg(B, nome), reg(C, nome, "Suspenso")])
    assert r.cnpj is None and r.origem is None  # type: ignore[union-attr]
    assert len(r.candidatos_susep) == 3  # type: ignore[union-attr]
    assert (C, nome, "Suspenso") in r.candidatos_susep  # type: ignore[union-attr]


def test_divergentes_vao_para_fila() -> None:
    nome = "ALFA CORRETORA LTDA"
    r = resolver(nome, None, [(A, nome)], lambda t: [reg(B, nome)])
    assert r.cnpj is None  # type: ignore[union-attr]
    assert r.candidatos_base == [A] and [c[0] for c in r.candidatos_susep] == [B]  # type: ignore[union-attr]


def test_nada_compativel_vai_para_fila() -> None:
    r = resolver("ALFA CORRETORA LTDA", None, [(A, "OUTRA COISA LTDA")], lambda t: [])
    assert r.cnpj is None and r.candidatos_base == []  # type: ignore[union-attr]


def test_busca_falha() -> None:
    assert resolver("ALFA CORRETORA LTDA", None, [], lambda t: None) == "falha"


def test_refina_com_duas_palavras() -> None:
    termos: list[str] = []

    def buscar(t: str) -> list[dict[str, Any]]:
        termos.append(t)
        if len(termos) == 1:
            return [reg(f"{i:014d}", f"ALFA OUTRA {i}") for i in range(50)]
        return [reg(A, "ALFA BETA CORRETORA LTDA")]

    r = resolver("ALFA BETA CORRETORA LTDA", None, [], buscar)
    assert termos == ["ALFA", "ALFA BETA"]
    assert r.cnpj == A  # type: ignore[union-attr]


def test_refinada_ainda_cheia_ou_falha_e_falha() -> None:
    cheio = [reg(f"{i:014d}", f"ALFA X{i}") for i in range(50)]
    assert resolver("ALFA BETA LTDA", None, [], lambda t: cheio) == "falha"
    ch = iter([cheio, None])
    assert resolver("ALFA BETA LTDA", None, [], lambda t: next(ch)) == "falha"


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


def test_buscar_susep_nome_erro_e_falha() -> None:
    assert buscar_susep_nome("A", _cliente(lambda r: httpx.Response(500))) is None
    assert buscar_susep_nome("A", _cliente(lambda r: httpx.Response(200, text="x"))) is None

    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("t")

    assert buscar_susep_nome("A", _cliente(boom)) is None


def _resp(total: int, regs: list[dict[str, Any]]) -> httpx.Client:
    corpo = {"retorno": {"totalRegistros": total, "registros": regs}}
    return _cliente(lambda req: httpx.Response(200, json=corpo))


def test_buscar_susep_nome_pagina_cheia_devolve_para_refinar() -> None:
    cheia = [reg(A, "X")] * 50
    assert buscar_susep_nome("ALFA", _resp(300, cheia)) == cheia
    assert buscar_susep_nome("ALFA", _resp(171000, cheia)) == cheia


def test_buscar_susep_nome_total_maior_com_pagina_parcial_e_falha() -> None:
    assert buscar_susep_nome("ALFA", _resp(120, [reg(A, "X")] * 10)) is None


def test_base_inteira_duas_vezes_e_falha() -> None:
    cli = _resp(171000, [reg(f"{i:014d}", f"ALFA X{i}") for i in range(50)])
    assert resolver("ALFA BETA LTDA", None, [], lambda t: buscar_susep_nome(t, cli)) == "falha"


def test_truncado_em_so_vale_se_nome_enche_o_limite() -> None:
    r = resolver("ALFA CORRETORA LTDA", 30, [], lambda t: [reg(A, "ALFA PARTICIPACOES E SERVICOS")])
    assert r.cnpj is None  # type: ignore[union-attr]
    assert not compativel("ALFA CORRETORA", "ALFA CORRETORA DE SEGUROS DIGITAIS LTDA", 14 + 20)
    assert compativel("ALFA CORRETORA", "ALFA CORRETORA DE SEGUROS DIGITAIS LTDA", 14)


def test_nome_de_uma_palavra_so_casa_com_base_e_susep() -> None:
    sus = [reg(A, "ALFA LTDA")]
    r = resolver("ALFA", None, [], lambda t: sus)
    assert r.cnpj is None and [c[0] for c in r.candidatos_susep] == [A]  # type: ignore[union-attr]
    r = resolver("ALFA", None, [(A, "ALFA LTDA")], lambda t: [])
    assert r.cnpj is None and r.candidatos_base == [A]  # type: ignore[union-attr]
    r = resolver("ALFA", None, [(A, "ALFA LTDA")], lambda t: sus)
    assert (r.cnpj, r.origem) == (A, "base+susep")  # type: ignore[union-attr]


def test_susep_cpf_e_registro_incompleto_sao_ignorados() -> None:
    nome = "ALFA CORRETORA LTDA"
    regs = [
        reg("52998224725", nome),  # CPF
        reg("12345678000100", nome),  # DV inválido
        {"nome": nome},  # sem cpfCnpj
        {"cpfCnpj": B},  # sem nome
        reg("22.222.222/0001-91", nome),  # máscara: vira B
    ]
    r = resolver(nome, None, [], lambda t: regs)
    assert (r.cnpj, r.origem) == (B, "fonte_unica_susep")  # type: ignore[union-attr]


def test_fonte_unica_base_com_susep_sem_nome_compativel() -> None:
    nome = "ALFA CORRETORA LTDA"
    r = resolver(nome, None, [(A, nome)], lambda t: [reg(B, "OUTRA EMPRESA LTDA")])
    assert (r.cnpj, r.origem) == (A, "fonte_unica_base")  # type: ignore[union-attr]


def test_susep_falha_com_base_compativel_e_falha() -> None:
    nome = "ALFA CORRETORA LTDA"
    assert resolver(nome, None, [(A, nome)], lambda t: None) == "falha"


def test_termo_de_busca_nao_manda_palavra_cortada() -> None:
    termos: list[str] = []

    def buscar(t: str) -> list[dict[str, Any]]:
        termos.append(t)
        return []

    resolver("PQUATRO CORRETORA DE SEGUROS L", 30, [], buscar)
    assert termos == ["PQUATRO"]
    termos.clear()
    resolver("3I CORRETORA LTDA", None, [], buscar)
    assert termos == ["3I CORRETORA"]


def test_timeout_explicito() -> None:
    vistos: list[Any] = []

    def h(req: httpx.Request) -> httpx.Response:
        vistos.append(req.extensions["timeout"])
        return httpx.Response(200, json={"retorno": {"totalRegistros": 0, "registros": []}})

    buscar_susep_nome("ALFA", _cliente(h))
    assert vistos[0]["read"] == 30


def test_primeira_palavra_nunca_e_canonizada() -> None:
    cortado = "SEGURALLY CORRETORA E ADMINIST"
    assert len(cortado) == 30
    assert not compativel(cortado, "SEGUROS UNIDOS CORRETORA E ADMINISTRADORA LTDA", 30)
    assert compativel(cortado, "SEGURALLY CORRETORA E ADMINISTRADORA DE SEGUROS LTDA", 30)
    assert compativel(
        "BRUMATTI ADMR E CORRETORA DE S", "BRUMATTI ADMINISTRADORA E CORRETORA DE SEGUROS LTDA", 30
    )


def test_termo_susep_usa_palavra_original_e_gate_apos_corte() -> None:
    termos: list[str] = []

    def sus(t: str) -> list[dict[str, Any]]:
        termos.append(t)
        return [reg(A, "SEGURALLY CORRETORA LTDA")]

    resolver("SEGURALLY CORRETORA E ADMINIST", 30, [], sus)
    assert termos == ["SEGURALLY"]
    nome = "BETA" + " " + "X" * 25
    r = resolver(nome, 30, [], lambda t: [reg(A, "BETA " + "X" * 25)])
    assert r.cnpj is None  # type: ignore[union-attr]  # uma palavra após o corte: sem fonte única


def test_buscar_susep_nome_erro_de_rede_vira_falha() -> None:
    def erro(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rede")

    cliente = httpx.Client(transport=httpx.MockTransport(erro))
    assert buscar_susep_nome("ALFA", cliente) is None
    lixo = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html>")))
    assert buscar_susep_nome("ALFA", lixo) is None
