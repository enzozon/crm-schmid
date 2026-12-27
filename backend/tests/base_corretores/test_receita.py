"""Consulta à Receita sem rede (httpx.MockTransport). Só CNPJs fictícios."""

from pathlib import Path
from typing import Any

import httpx
import pytest

from app.base_corretores.receita import DadosReceita, cliente_http, consultar

CNPJ = "11222333000181"
BRASIL = {
    "razao_social": "ALFA LTDA", "nome_fantasia": "Alfa", "municipio": "VITORIA",
    "bairro": "CENTRO", "uf": "ES", "descricao_situacao_cadastral": "Ativa",
}  # fmt: skip
WS = {
    "nome": "ALFA LTDA", "fantasia": "Alfa", "municipio": "VITORIA", "bairro": "CENTRO",
    "uf": "ES", "situacao": "BAIXADA",
}  # fmt: skip


def cliente(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(transport=handler)


def falha(request: httpx.Request) -> httpx.Response:
    raise AssertionError("não deveria chamar a rede")


def test_usa_cache_sem_rede(tmp_path: Path) -> None:
    (tmp_path / f"{CNPJ}.json").write_text(
        '{"razao_social": "X", "descricao_situacao_cadastral": "Ativa"}'
    )
    r = consultar(CNPJ, tmp_path, cliente(httpx.MockTransport(falha)), lambda s: None)
    assert r == DadosReceita("X", None, None, None, None, "ATIVA")


def test_grava_cache_e_normaliza_situacao(tmp_path: Path) -> None:
    c = cliente(httpx.MockTransport(lambda req: httpx.Response(200, json=BRASIL)))
    r = consultar(CNPJ, tmp_path, c, lambda s: None)
    assert r and r.situacao == "ATIVA" and r.razao_social == "ALFA LTDA"
    assert (tmp_path / f"{CNPJ}.json").exists() and not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize(
    ("dados", "esperado"),
    [
        (
            {
                **BRASIL,
                "descricao_tipo_de_logradouro": "AVENIDA",
                "logradouro": "FICTICIA",
                "numero": "10",
                "cep": "29050100",
            },
            ("AVENIDA FICTICIA", "10", "29050100"),
        ),
        (
            {**WS, "logradouro": "AV FICTICIA", "numero": "10", "cep": "29.050-100"},
            ("AV FICTICIA", "10", "29050100"),
        ),
        (
            {
                **BRASIL,
                "descricao_tipo_de_logradouro": "RUA",
                "logradouro": "RUA FICTICIA",
                "numero": " ",
                "cep": 29050100,
            },
            ("RUA FICTICIA", None, "29050100"),
        ),
        (
            {**BRASIL, "descricao_tipo_de_logradouro": "RUA", "logradouro": "RUANDA"},
            ("RUA RUANDA", None, None),
        ),
        (
            {**BRASIL, "descricao_tipo_de_logradouro": "RUA", "logradouro": "", "cep": "290"},
            (None, None, None),
        ),
    ],
)
def test_endereco_das_duas_fontes(
    tmp_path: Path, dados: dict[str, Any], esperado: tuple[str | None, ...]
) -> None:
    c = cliente(httpx.MockTransport(lambda req: httpx.Response(200, json=dados)))
    r = consultar(CNPJ, tmp_path, c, lambda s: None)
    assert r and (r.logradouro, r.numero, r.cep) == esperado


def test_429_retenta_e_cai_para_receitaws(tmp_path: Path) -> None:
    urls: list[str] = []
    esperas: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        urls.append(req.url.host)
        return httpx.Response(200, json=WS) if "receitaws" in req.url.host else httpx.Response(429)

    r = consultar(CNPJ, tmp_path, cliente(httpx.MockTransport(handler)), esperas.append)
    assert urls[:3] == ["brasilapi.com.br"] * 3 and urls[3] == "receitaws.com.br"
    assert esperas[:3] == [1, 2, 4]
    assert r and r.situacao == "BAIXADA" and r.razao_social == "ALFA LTDA"


def test_falha_nao_vai_para_cache(tmp_path: Path) -> None:
    c = cliente(httpx.MockTransport(lambda req: httpx.Response(500)))
    assert consultar(CNPJ, tmp_path, c, lambda s: None) is None
    assert not list(tmp_path.iterdir())


def test_renovar_ignora_cache(tmp_path: Path) -> None:
    (tmp_path / f"{CNPJ}.json").write_text('{"razao_social": "VELHO"}')
    c = cliente(httpx.MockTransport(lambda req: httpx.Response(200, json=BRASIL)))
    r = consultar(CNPJ, tmp_path, c, lambda s: None, renovar=True)
    assert r and r.razao_social == "ALFA LTDA"


def test_retoma_pelo_cache(tmp_path: Path) -> None:
    cnpjs = ["11111111000191", "22222222000191", "33333333000191"]
    chamadas: list[str] = []
    cai = {"ligado": True}

    def handler(req: httpx.Request) -> httpx.Response:
        cnpj = req.url.path.rstrip("/").split("/")[-1]
        chamadas.append(cnpj)
        if cnpj == cnpjs[1] and cai["ligado"]:
            return httpx.Response(503)
        return httpx.Response(200, json=BRASIL)

    c = cliente(httpx.MockTransport(handler))
    # ReceitaWS também falha para o 2º (503) → None
    r1 = [consultar(x, tmp_path, c, lambda s: None) for x in cnpjs]
    assert [x is None for x in r1] == [False, True, False]
    chamadas.clear()
    cai["ligado"] = False
    r2 = [consultar(x, tmp_path, c, lambda s: None) for x in cnpjs]
    assert all(r2) and set(chamadas) == {cnpjs[1]} and len(chamadas) == 1


def test_404_brasilapi_vai_para_receitaws(tmp_path: Path) -> None:
    hosts: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        hosts.append(req.url.host)
        return httpx.Response(200, json=WS) if "receitaws" in req.url.host else httpx.Response(404)

    r = consultar(CNPJ, tmp_path, cliente(httpx.MockTransport(handler)), lambda s: None)
    assert hosts == ["brasilapi.com.br", "receitaws.com.br"] and r and r.situacao == "BAIXADA"


def test_200_json_invalido_ou_sem_nome_e_falha(tmp_path: Path) -> None:
    for resposta in (
        httpx.Response(200, content=b"<html>"),
        httpx.Response(200, json={"message": "x"}),
        httpx.Response(200, json=[1]),
    ):
        c = cliente(httpx.MockTransport(lambda req, r=resposta: r))
        assert consultar(CNPJ, tmp_path, c, lambda s: None) is None
    assert not list(tmp_path.iterdir())


def test_cache_que_nao_e_objeto_e_ignorado(tmp_path: Path) -> None:
    (tmp_path / f"{CNPJ}.json").write_text("[1, 2]")
    c = cliente(httpx.MockTransport(lambda req: httpx.Response(200, json=BRASIL)))
    r = consultar(CNPJ, tmp_path, c, lambda s: None)
    assert r and r.razao_social == "ALFA LTDA"


def test_user_agent_neutro() -> None:
    assert cliente_http().headers["User-Agent"] == "crm-corretores/1.0"
