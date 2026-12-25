"""API da Anthropic falsa para os robôs (spec 048): lê o pedido e aponta o elemento combinado."""

import json
import re
from typing import Any

import httpx
import pytest

from app.robos import diagnostico


class IAFalsa:
    def __init__(self) -> None:
        self.pedidos: list[str] = []
        self.procurar = ""  # expressão da linha do retrato que ela vai apontar
        self.confianca = 0.9
        self.fora = False

    def responder(self, request: httpx.Request) -> httpx.Response:
        self.pedidos.append(json.loads(request.content)["messages"][0]["content"])
        if self.fora:
            return httpx.Response(529)
        numero = re.search(rf"\[(\d+)\] <[^\n]*{self.procurar}", self.pedidos[-1])
        resposta: dict[str, Any] = {
            "causa": "layout_mudou",
            "explicacao_pt": "A página mudou.",
            "seletor_sugerido": None,
            "elemento": int(numero[1]) if numero else None,
            "confianca": self.confianca,
        }
        return httpx.Response(
            200, json={"content": [{"type": "text", "text": json.dumps(resposta)}]}
        )


@pytest.fixture
def ia_falsa(monkeypatch: pytest.MonkeyPatch) -> IAFalsa:
    ia, original = IAFalsa(), diagnostico.chamar
    cliente = httpx.Client(transport=httpx.MockTransport(ia.responder))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-ficticia")
    monkeypatch.setattr(
        diagnostico, "chamar", lambda falha, _cliente=None: original(falha, cliente)
    )
    return ia
