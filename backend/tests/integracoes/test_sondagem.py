import importlib
import io
import urllib.request
from email.message import Message
from http.client import HTTPResponse
from typing import cast
from urllib.response import addinfourl

import pytest

sondar_bradesco = importlib.import_module("scripts.sondar_bradesco")


def test_sondagem_bloqueia_redirect_e_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    urls: list[str] = []

    class TransporteSimulado(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> HTTPResponse:
            urls.append(req.full_url)
            assert req.get_method() == "POST"
            assert req.data == b"{}"
            assert not req.has_proxy()
            headers = Message()
            headers["Location"] = "https://example.invalid/"
            response = addinfourl(io.BytesIO(b""), headers, req.full_url, 302)
            response.msg = "Found"  # type: ignore[attr-defined]
            return cast(HTTPResponse, response)

    construir = urllib.request.build_opener

    def opener(*handlers: urllib.request.BaseHandler) -> urllib.request.OpenerDirector:
        return construir(*handlers, TransporteSimulado())

    monkeypatch.setenv("https_proxy", "http://proxy.example.invalid:8080")
    monkeypatch.setattr(urllib.request, "build_opener", opener)
    assert sondar_bradesco.sondar("dsv", "/V2/Auth")["status"] == "302"
    with pytest.raises(ValueError):
        sondar_bradesco.sondar("dsv", "/V2/Auth?extra=1")
    with pytest.raises(ValueError):
        sondar_bradesco.sondar("prd", "/V2/Auth")
    assert urls == ["https://sauto.dsv.bradescoseguros.com.br/V2/Auth"]
