import logging
from collections import OrderedDict

import httpx
import pytest
from fastapi.testclient import TestClient

from app.base_corretores import receita, rotas
from tests.base_corretores.test_api import clientes as clientes
from tests.fixtures.base_corretores.gerar_planilha import ALFA


@pytest.mark.parametrize(
    ("principal", "reserva", "status"),
    [(200, 500, 200), (404, 404, 404), (429, 503, 503), (503, 200, 200)],
)
def test_receita(
    clientes: dict[str, TestClient],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    principal: int,
    reserva: int,
    status: int,
) -> None:
    chamadas: list[str] = []
    relogio = [100.0]

    def responder(req: httpx.Request) -> httpx.Response:
        assert req.url.path.endswith(f"/{ALFA}")
        host = req.url.host
        chamadas.append(host)
        if host == "brasilapi.com.br":
            return httpx.Response(
                principal,
                json={
                    "razao_social": "Alfa Fictícia",
                    "qsa": [{"nome_socio": "Sócio Fictício"}],
                    "municipio": "Sorocaba",
                    "descricao_situacao_cadastral": "Ativa",
                },
            )
        assert host == "receitaws.com.br"
        return httpx.Response(
            reserva,
            json={
                "nome": "Alfa Fictícia",
                "qsa": [{"nome_socio": "Sócio Fictício"}],
                "municipio": "Sorocaba",
                "situacao": "Ativa",
            },
        )

    monkeypatch.setattr(rotas, "_cache_receita", OrderedDict())
    monkeypatch.setattr(rotas, "monotonic", lambda: relogio[0])
    monkeypatch.setattr(rotas, "_proxima_receitaws", 0.0)
    monkeypatch.setattr(
        receita, "cliente_http", lambda: httpx.Client(transport=httpx.MockTransport(responder))
    )
    caplog.set_level(logging.INFO, logger="httpx")
    rota = "/base-corretores/receita"
    assert clientes["corretor"].post(rota, json={"cnpj": ALFA}).status_code == 403
    invalido = "11111111111111"
    r = clientes["ana"].post(rota, json={"cnpj": invalido})
    assert r.status_code == 422 and invalido not in r.text
    assert not chamadas
    formatado = f"{ALFA[:2]}.{ALFA[2:5]}.{ALFA[5:8]}/{ALFA[8:12]}-{ALFA[12:]}"
    r = clientes["ana"].post(rota, json={"cnpj": formatado})
    assert r.status_code == status
    assert chamadas == ["brasilapi.com.br"] + (["receitaws.com.br"] if principal != 200 else [])
    if status == 200:
        assert r.json() == {
            "razao_social": "Alfa Fictícia",
            "municipio": "Sorocaba",
            "situacao": "ATIVA",
            "nome_fantasia": None,
            "bairro": None,
            "uf": None,
        }
        total = len(chamadas)
        for papel in ("adm", "gestor"):
            assert clientes[papel].post(rota, json={"cnpj": ALFA}).json() == r.json()
        assert len(chamadas) == total
        assert rotas._cache_receita[ALFA][1].model_dump() == r.json()
        relogio[0] += 24 * 60 * 60
        assert clientes["ana"].post(rota, json={"cnpj": ALFA}).json() == r.json()
        assert len(chamadas) == 2 * total
    else:
        assert not rotas._cache_receita
    assert ALFA not in caplog.text


def test_receita_limita_concorrencia_sem_bloquear_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import BoundedSemaphore, Event

    from fastapi import HTTPException

    from app.base_corretores import schemas
    from tests.fixtures.base_corretores.gerar_planilha import BETA

    iniciou, liberar = Event(), Event()
    beta = schemas.ReceitaSaida(
        razao_social="Beta Fictícia",
        nome_fantasia=None,
        municipio=None,
        bairro=None,
        uf=None,
        situacao=None,
    )

    def responder(req: httpx.Request) -> httpx.Response:
        assert req.extensions["timeout"]["read"] == 2
        iniciou.set()
        assert liberar.wait(timeout=3)
        raise httpx.ReadTimeout("indisponível")

    monkeypatch.setattr(rotas, "_cache_receita", OrderedDict({BETA: (150.0, beta)}))
    monkeypatch.setattr(rotas, "monotonic", lambda: 100.0)
    monkeypatch.setattr(rotas, "_proxima_receitaws", 150.0)
    monkeypatch.setattr(rotas, "_vagas_receita", BoundedSemaphore(1))
    monkeypatch.setattr(
        receita, "cliente_http", lambda: httpx.Client(transport=httpx.MockTransport(responder))
    )
    corpo = schemas.ReceitaEntrada(cnpj=ALFA)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pendente = pool.submit(rotas.consultar_receita, corpo)
        try:
            assert iniciou.wait(timeout=1)
            consulta_cache = pool.submit(rotas.consultar_receita, schemas.ReceitaEntrada(cnpj=BETA))
            assert consulta_cache.result(timeout=1) == beta
            with pytest.raises(HTTPException) as ocupada:
                pool.submit(rotas.consultar_receita, corpo).result(timeout=1)
            assert ocupada.value.status_code == 503
        finally:
            liberar.set()
        with pytest.raises(HTTPException) as indisponivel:
            pendente.result(timeout=1)
        assert indisponivel.value.status_code == 503
    assert ALFA not in rotas._cache_receita
