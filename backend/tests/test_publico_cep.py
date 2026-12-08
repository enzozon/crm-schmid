"""Consulta pública de CEP com provedores simulados."""

import asyncio
from collections.abc import Callable, Coroutine

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.publico import cep, rotas
from app.publico.seguranca import Limite

URL = "/publico/cep/12345678"
VIACEP = {
    "cep": "12345-678",
    "logradouro": " Rua Fictícia ",
    "bairro": "Centro",
    "localidade": "Município Fictício",
    "uf": " sp ",
    "extra": "ignorado",
}
ENDERECO = {
    "cep": "12345678",
    "logradouro": "Rua Fictícia",
    "bairro": "Centro",
    "cidade": "Município Fictício",
    "uf": "SP",
}


Handler = (
    Callable[[httpx.Request], httpx.Response]
    | Callable[[httpx.Request], Coroutine[None, None, httpx.Response]]
)
Fonte = Callable[[Handler], None]


@pytest.fixture
def fonte(monkeypatch: pytest.MonkeyPatch) -> Fonte:
    cep._cache.clear()
    for chave in ("cep_ip", "cep_global"):
        rotas.LIMITES[chave].limpar()

    cliente = httpx.AsyncClient

    def simular(handler: Handler) -> None:
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda **kwargs: cliente(transport=httpx.MockTransport(handler), **kwargs),
        )

    return simular


@pytest.fixture
def portal() -> TestClient:
    return TestClient(app)


def test_cep_ok_e_cache(portal: TestClient, fonte: Fonte) -> None:
    chamadas: list[str] = []

    def responder(request: httpx.Request) -> httpx.Response:
        chamadas.append(str(request.url))
        assert request.method == "GET"
        return httpx.Response(200, json=VIACEP)

    fonte(responder)
    for _ in range(2):
        resposta = portal.get(URL)
        assert resposta.status_code == 200
        assert resposta.json() == ENDERECO
    assert chamadas == [cep.VIACEP.format(cep="12345678")]


@pytest.mark.parametrize("erro", [True, "true"])
def test_cep_ausente(portal: TestClient, fonte: Fonte, erro: bool | str) -> None:
    fonte(lambda _: httpx.Response(200, json={"erro": erro}))
    resposta = portal.get(URL)
    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "cep_nao_encontrado"}


def test_cep_timeout(portal: TestClient, fonte: Fonte, monkeypatch: pytest.MonkeyPatch) -> None:
    async def responder(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(60)
        pytest.fail("consulta deveria expirar")

    fonte(responder)
    monkeypatch.setattr(cep, "PRAZO_VIACEP", 0.01)
    monkeypatch.setattr(cep, "ORCAMENTO", 0.05)
    resposta = portal.get(URL)
    assert resposta.status_code == 503
    assert resposta.json() == {"detail": "ocupado"}
    assert resposta.headers["Retry-After"] == "5"


@pytest.mark.parametrize("invalido", ["12345-678", "1234567", "１２３４５６７８"])
def test_cep_formato_invalido(portal: TestClient, fonte: Fonte, invalido: str) -> None:
    fonte(lambda _: pytest.fail("CEP inválido chegou à fonte"))
    assert portal.get(f"/publico/cep/{invalido}").status_code == 422


@pytest.mark.parametrize("chave", ["cep_ip", "cep_global"])
def test_cep_limite(
    portal: TestClient, fonte: Fonte, monkeypatch: pytest.MonkeyPatch, chave: str
) -> None:
    fonte(lambda _: httpx.Response(200, json=VIACEP))
    monkeypatch.setitem(rotas.LIMITES, chave, Limite(1, 60))
    assert portal.get(URL).status_code == 200
    resposta = portal.get(URL)
    assert resposta.status_code == 429
    assert "Retry-After" in resposta.headers


@pytest.mark.parametrize("invalido", [None, {"uf": "SP1"}, {"logradouro": "x" * 121}])
def test_cep_fonte_reserva(
    portal: TestClient, fonte: Fonte, invalido: dict[str, str] | None
) -> None:
    chamadas: list[str] = []

    def responder(request: httpx.Request) -> httpx.Response:
        chamadas.append(str(request.url))
        if request.url.host == "viacep.com.br":
            if invalido is None:
                return httpx.Response(503)
            return httpx.Response(200, json=VIACEP | invalido)
        return httpx.Response(
            200,
            json={
                "cep": ENDERECO["cep"],
                "street": ENDERECO["logradouro"],
                "neighborhood": ENDERECO["bairro"],
                "city": ENDERECO["cidade"],
                "state": ENDERECO["uf"],
                "location": {},
            },
        )

    fonte(responder)
    resposta = portal.get(URL)
    assert resposta.status_code == 200
    assert resposta.json() == ENDERECO
    assert chamadas == [url.format(cep="12345678") for url in (cep.VIACEP, cep.BRASILAPI)]
