"""Spec 017e (F2b1): ingresso no Caddy de produção (deploy/local/Caddyfile), de verdade.

Sobe o Caddy com o Caddyfile versionado (só portas, upstream e raiz trocadas) na frente de um
upstream falso que devolve o que recebeu. Prova: o host público só alcança /api/publico/*, o host
do CRM não alcança /api/publico e o IP que chega ao backend é o que o Caddy reescreveu.
"""

import base64
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

CADDYFILE = Path(__file__).resolve().parents[2] / "deploy" / "local" / "Caddyfile"
PUBLICO = "hero-api.tschmid.com.br"
CRM = "crm.exemplo.test"
# sem proxy do ambiente: o Caddy de teste está em loopback
_http = httpx.Client(trust_env=False, timeout=5)


def _caddy() -> str:
    candidatos = [
        os.environ.get("CADDY"),
        # o shim do mise falha fora do deploy/local (sem versão definida): binário instalado antes
        *map(str, sorted(Path.home().glob(".local/share/mise/installs/caddy/*/caddy"))),
        shutil.which("caddy"),
    ]
    for c in candidatos:
        if c and Path(c).is_file() and os.access(c, os.X_OK):
            return c
    if os.environ.get("CI"):
        raise RuntimeError("caddy ausente no CI")
    pytest.skip("caddy não instalado")


_LOG: list[Path] = []
CNPJ_FICTICIO = "11222333000181"


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _Eco(BaseHTTPRequestHandler):
    recebidos: list[dict[str, Any]] = []

    def _responder(self) -> None:
        tamanho = int(self.headers.get("content-length") or 0)
        self.rfile.read(tamanho)
        dados = {"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}}
        _Eco.recebidos.append(dados)
        corpo = json.dumps(dados).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    do_GET = do_POST = do_OPTIONS = _responder

    def log_message(self, *_args: object) -> None:
        pass


@pytest.fixture(scope="module")
def caddy(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    binario = _caddy()
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), _Eco)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    raiz = tmp_path_factory.mktemp("crm")
    (raiz / "current" / "www" / "assets").mkdir(parents=True)
    (raiz / "current" / "www" / "index.html").write_text("<p>SPA do CRM</p>")
    (raiz / "current" / "www" / "assets" / "app-teste.js").write_text("console.log(1);")
    porta = _porta_livre()
    texto = CADDYFILE.read_text()
    for antigo, novo in (
        ("127.0.0.1:8000", f"127.0.0.1:{upstream.server_address[1]}"),
        (":8080", f":{porta}"),
        ("{$CRM_RAIZ}", str(raiz)),
    ):
        assert antigo in texto
        texto = texto.replace(antigo, novo)
    config = raiz / "Caddyfile"
    config.write_text(texto)
    log = raiz / "caddy.log"
    _LOG.append(log)
    processo = subprocess.Popen(
        [binario, "run", "--config", str(config), "--adapter", "caddyfile"],
        stdout=subprocess.DEVNULL,
        stderr=log.open("wb"),
    )
    base = f"http://127.0.0.1:{porta}"
    try:
        for _ in range(100):
            try:
                _http.get(base, timeout=0.2)
                break
            except httpx.TransportError:
                time.sleep(0.05)
        else:
            raise RuntimeError("caddy não subiu")
        yield base
    finally:
        processo.terminate()
        processo.wait(10)
        upstream.shutdown()


def _get(base: str, host: str, caminho: str, **kw: object) -> httpx.Response:
    _Eco.recebidos.clear()
    headers = {"Host": host, **kw.pop("headers", {})}  # type: ignore[dict-item]
    return _http.get(base + caminho, headers=headers)


def test_host_publico_encaminha_so_api_publico(caddy: str) -> None:
    r = _get(caddy, PUBLICO, "/api/publico/requisitos?seguradoras=bradesco")
    assert r.status_code == 200
    assert r.json()["path"] == "/publico/requisitos?seguradoras=bradesco"
    assert "noindex" in r.headers["x-robots-tag"]


@pytest.mark.parametrize(
    "caminho",
    [
        "/",
        "/index.html",
        "/openapi.json",
        "/api/openapi.json",
        "/api/health",
        "/api/auth/me",
        "/api/cadastros/pares",
        "/api/publico",
        "/api/publico/../cadastros/pares",
        "/api/publico/%2e%2e/cadastros/pares",
    ],
)
def test_host_publico_nao_alcanca_o_crm(caddy: str, caminho: str) -> None:
    r = _get(caddy, PUBLICO, caminho)
    assert r.status_code == 404
    assert "SPA do CRM" not in r.text
    assert _Eco.recebidos == [] or all(
        str(x["path"]).startswith("/publico/") and ".." not in str(x["path"])
        for x in _Eco.recebidos
    )


def test_host_publico_caixa_alta_so_chega_ao_publico(caddy: str) -> None:
    """O matcher de caminho do Caddy ignora caixa: /API/publico/* ainda só alcança /publico."""
    r = _get(caddy, PUBLICO, "/API/publico/requisitos")
    assert [x["path"] for x in _Eco.recebidos] in ([], ["/publico/requisitos"])
    assert "SPA do CRM" not in r.text


def test_host_do_crm_nao_alcanca_api_publico(caddy: str) -> None:
    r = _get(caddy, CRM, "/api/publico/requisitos")
    assert r.status_code == 404
    assert _Eco.recebidos == []
    assert _get(caddy, CRM, "/api/health").json()["path"] == "/health"
    assert "SPA do CRM" in _get(caddy, CRM, "/qualquer").text


def test_ip_que_chega_ao_backend_e_o_reescrito_pelo_caddy(caddy: str) -> None:
    """O cloudflared (loopback, confiável) manda Cf-Connecting-IP; XFF do cliente não passa."""
    r = _get(
        caddy,
        PUBLICO,
        "/api/publico/requisitos",
        headers={"Cf-Connecting-IP": "203.0.113.7", "X-Forwarded-For": "198.51.100.9"},
    )
    recebidos = r.json()["headers"]
    assert recebidos["cf-connecting-ip"] == "203.0.113.7"
    assert "198.51.100.9" not in json.dumps(recebidos)


def test_host_publico_corta_corpo_grande(caddy: str) -> None:
    _Eco.recebidos.clear()
    r = _http.post(
        caddy + "/api/publico/eventos",
        headers={"Host": PUBLICO, "Content-Type": "application/json"},
        content=b"{" + b" " * 20_000 + b"}",
    )
    assert r.status_code == 413


def test_access_log_sem_uri_bruta(caddy: str) -> None:
    """O CNPJ vai no caminho: nem o host público nem o recusado no CRM o gravam no log."""
    _get(caddy, PUBLICO, f"/api/publico/cnpj/{CNPJ_FICTICIO}?x={CNPJ_FICTICIO}")
    _get(caddy, CRM, f"/api/publico/cnpj/{CNPJ_FICTICIO}")
    _get(caddy, CRM, f"/API/Publico/cnpj/{CNPJ_FICTICIO}")
    _get(caddy, CRM, "/api/health?marcador=1")
    for _ in range(50):
        texto = _LOG[-1].read_text()
        if texto.count('"logger":"http.log.access') >= 4:
            break
        time.sleep(0.05)
    assert texto.count('"logger":"http.log.access') >= 4
    assert CNPJ_FICTICIO not in texto
    assert '"uri":"/api/health?_"' in texto  # o CRM continua registrando o caminho sem query


def test_access_log_mascara_token_de_download(caddy: str) -> None:
    token = "token-ficticio-t133b"
    for caminho in ("/api/cadastros/documentos/baixar", "/api/c%61dastros/documentos/baixar"):
        assert _get(caddy, CRM, f"{caminho}/{token}").status_code == 200
    assert token not in _LOG[-1].read_text()


def test_assets_inexistente_responde_404_sem_cache_longo(caddy: str) -> None:
    ausente = _get(caddy, CRM, "/assets/nao-existe-123.js")
    assert ausente.status_code == 404
    assert "SPA do CRM" not in ausente.text
    cache_ausente = ausente.headers.get("cache-control", "")
    assert "immutable" not in cache_ausente
    assert "max-age=31536000" not in cache_ausente

    existente = _get(caddy, CRM, "/assets/app-teste.js")
    assert existente.status_code == 200
    assert existente.headers.get("cache-control") == "public, max-age=31536000, immutable"

    spa = _get(caddy, CRM, "/qualquer")
    assert spa.status_code == 200
    assert spa.headers.get("cache-control") == "no-cache"


def test_tela_crm_envia_csp_com_hash_do_tema_sem_tocar_api(caddy: str) -> None:
    index_html = (Path(__file__).resolve().parents[2] / "frontend" / "index.html").read_text()
    match = re.search(r"<script>(.*?)</script>", index_html, re.S)
    assert match is not None
    digest = hashlib.sha256(match.group(1).encode()).digest()
    hash_tema = "sha256-" + base64.b64encode(digest).decode()

    r = _get(caddy, CRM, "/")
    assert r.status_code == 200
    assert r.headers.get("x-frame-options") == "DENY"
    csp = r.headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp
    assert f"script-src 'self' '{hash_tema}'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "object-src 'none'" in csp
    assert "base-uri 'self'" in csp
    diretivas = {d.split()[0]: d.split()[1:] for d in csp.split(";")}
    # O Google Maps exige worker de blob: (spec 049, regra 16); script segue sem blob: nem curinga.
    assert diretivas["worker-src"] == ["'self'", "blob:"]
    assert diretivas["script-src"] == [
        "'self'",
        f"'{hash_tema}'",
        "https://maps.googleapis.com",
        "https://maps.gstatic.com",
    ]
    assert "*" not in csp

    api = _get(caddy, CRM, "/api/health")
    assert api.status_code == 200
    assert "content-security-policy" not in api.headers


def test_error_log_global_filtra_cabecalhos_uri_e_ips(tmp_path: Path) -> None:
    binario = _caddy()
    porta_caddy = _porta_livre()
    porta_morta = _porta_livre()
    raiz = tmp_path / "crm"
    (raiz / "current" / "www").mkdir(parents=True)
    (raiz / "current" / "www" / "index.html").write_text("<p>SPA</p>")

    texto = CADDYFILE.read_text()
    for antigo, novo in (
        ("127.0.0.1:8000", f"127.0.0.1:{porta_morta}"),
        (":8080", f":{porta_caddy}"),
        ("{$CRM_RAIZ}", str(raiz)),
        ("lb_try_duration 30s", "lb_try_duration 50ms"),
    ):
        assert antigo in texto
        texto = texto.replace(antigo, novo)
    config = raiz / "Caddyfile"
    config.write_text(texto)
    log = raiz / "caddy.log"
    processo = subprocess.Popen(
        [binario, "run", "--config", str(config), "--adapter", "caddyfile"],
        stdout=subprocess.DEVNULL,
        stderr=log.open("wb"),
    )
    base = f"http://127.0.0.1:{porta_caddy}"
    try:
        for _ in range(100):
            try:
                _http.get(base, headers={"Host": CRM}, timeout=0.2)
                break
            except httpx.TransportError:
                time.sleep(0.05)
        else:
            raise RuntimeError("caddy não subiu")

        r = _http.get(
            base + "/api/health?segredo=valor-ficticio",
            headers={
                "Host": CRM,
                "Cf-Access-Jwt-Assertion": "jwt-ficticio-o8",
                "Cf-Access-Authenticated-User-Email": "operacao@exemplo.test",
                "Cf-Connecting-IP": "203.0.113.42",
            },
        )
        assert r.status_code == 502

        linhas_erro: list[dict[str, Any]] = []
        for _ in range(50):
            for linha in log.read_text().splitlines():
                try:
                    evento = json.loads(linha)
                except json.JSONDecodeError:
                    continue
                if str(evento.get("logger", "")).startswith("http.log.error"):
                    linhas_erro.append(evento)
            if linhas_erro:
                break
            time.sleep(0.05)

        assert linhas_erro, f"nenhum http.log.error encontrado em:\n{log.read_text()}"
        bruto = log.read_text()
        assert "jwt-ficticio-o8" not in bruto
        assert "operacao@exemplo.test" not in bruto
        assert "valor-ficticio" not in bruto
        assert "203.0.113.42" not in bruto
        req = linhas_erro[-1].get("request", {})
        for campo in ("headers", "uri", "remote_ip", "client_ip"):
            assert campo not in req
    finally:
        processo.terminate()
        processo.wait(10)


def test_reverse_proxy_segura_pedido_durante_reinicio_curto(tmp_path: Path) -> None:
    binario = _caddy()
    assert CADDYFILE.read_text().count("lb_try_duration 30s") == 2

    porta_caddy = _porta_livre()
    porta_api = _porta_livre()
    raiz = tmp_path / "crm"
    (raiz / "current" / "www").mkdir(parents=True)
    (raiz / "current" / "www" / "index.html").write_text("<p>SPA</p>")

    texto = CADDYFILE.read_text()
    for antigo, novo in (
        ("127.0.0.1:8000", f"127.0.0.1:{porta_api}"),
        (":8080", f":{porta_caddy}"),
        ("{$CRM_RAIZ}", str(raiz)),
    ):
        texto = texto.replace(antigo, novo)
    config = raiz / "Caddyfile"
    config.write_text(texto)
    processo = subprocess.Popen(
        [binario, "run", "--config", str(config), "--adapter", "caddyfile"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{porta_caddy}"
    upstream: ThreadingHTTPServer | None = None
    try:
        for _ in range(100):
            try:
                _http.get(base, headers={"Host": CRM}, timeout=0.2)
                break
            except httpx.TransportError:
                time.sleep(0.05)
        else:
            raise RuntimeError("caddy não subiu")

        def subir_api_depois() -> None:
            nonlocal upstream
            time.sleep(0.3)
            upstream = ThreadingHTTPServer(("127.0.0.1", porta_api), _Eco)
            threading.Thread(target=upstream.serve_forever, daemon=True).start()

        threading.Thread(target=subir_api_depois, daemon=True).start()
        r = _http.get(base + "/api/health", headers={"Host": CRM}, timeout=5)
        assert r.status_code == 200
        assert r.json()["path"] == "/health"
    finally:
        processo.terminate()
        processo.wait(10)
        if upstream is not None:
            upstream.shutdown()
