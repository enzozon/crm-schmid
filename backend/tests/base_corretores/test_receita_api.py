import logging
from pathlib import Path
from types import SimpleNamespace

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
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    principal: int,
    reserva: int,
    status: int,
) -> None:
    chamadas: list[str] = []

    def responder(req: httpx.Request) -> httpx.Response:
        assert req.url.path.endswith(f"/{ALFA}")
        host = req.url.host
        chamadas.append(host)
        if host == "brasilapi.com.br":
            return httpx.Response(
                principal,
                json={
                    "razao_social": "Alfa Fictícia",
                    "municipio": "Sorocaba",
                    "descricao_situacao_cadastral": "Ativa",
                },
            )
        assert host == "receitaws.com.br"
        return httpx.Response(
            reserva,
            json={
                "nome": "Alfa Fictícia",
                "municipio": "Sorocaba",
                "situacao": "Ativa",
            },
        )

    monkeypatch.setattr(rotas, "_cache_receita", lambda: SimpleNamespace(name=tmp_path))
    monkeypatch.setattr(
        receita, "cliente_http", lambda: httpx.Client(transport=httpx.MockTransport(responder))
    )
    monkeypatch.setattr(receita, "ESPERAS", (0,))
    monkeypatch.setattr(receita, "_ultima_receitaws", None)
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
    assert ALFA not in caplog.text
