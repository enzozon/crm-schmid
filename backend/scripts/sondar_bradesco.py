"""Sondagem anônima (nível 2) das APIs de CONSULTA Bradesco Seguros, só em dsv/hml.

Regras: NO MÁXIMO 1 chamada por endpoint, SEM token, POST com corpo vazio sintético `{}`,
timeout curto. Registra só status, cabeçalhos relevantes (sem cookies), formato do erro
(content-type e chaves do JSON, sem valores) e sinais de TLS/mTLS. Produção e escrita: proibidos.

Uso: uv run python scripts/sondar_bradesco.py [--ambiente dsv|hml] > resumo.md
"""

from __future__ import annotations

import argparse
import json
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# Permite tanto a execução direta quanto a importação nos testes.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.integracoes.bradesco.hosts import HOSTS, destino_permitido  # noqa: E402

# Só consulta (Swaggers públicos do portal de desenvolvedores). Nada de escrita aqui.
ENDPOINTS = (
    ("auth (sem credencial)", "/V2/Auth"),
    ("apolicesRenovar", "/V2/WSBL-GerenciaCarteiraCsp/service/apolicesRenovar"),
    ("parcelas (atraso)", "/V2/WSBL-GerenciaCarteiraCsp/service/parcelas"),
    ("pendentes", "/V2/WSBL-GerenciaCarteiraCsp/service/pendentes"),
    ("lista-endossos", "/V2/WSBL-GerenciaCarteiraCsp/service/lista-endossos"),
    ("historicoApolices", "/V2/WSBL-CotacaoCSP/service/historicoApolices"),
    ("historicoApoliceCompleto", "/V2/WSBL-CotacaoCSP/service/historicoApoliceCompleto"),
    ("parcelas-abertas", "/V2/WSBL-CotacaoCSP/service/parcelas-abertas"),
    ("listarParcelasApolice", "/V2/WSBL-CotacaoCSP/service/listarParcelasApolice"),
)
CABECALHOS = (
    "content-type",
    "www-authenticate",
    "server",
    "strict-transport-security",
    "x-ratelimit-limit",
    "x-ratelimit-remaining",
    "retry-after",
)
TIMEOUT = 8


def _formato(corpo: bytes, content_type: str) -> str:
    if not corpo:
        return "vazio"
    if "json" in content_type:
        try:
            dado: Any = json.loads(corpo)
        except ValueError:
            return f"json inválido ({len(corpo)} bytes)"
        if isinstance(dado, dict):
            return "json, chaves: " + ", ".join(sorted(dado)[:10])
        return f"json {type(dado).__name__}"
    return f"{content_type.split(';')[0] or 'desconhecido'} ({len(corpo)} bytes)"


class _SemRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def sondar(ambiente: str, caminho: str) -> dict[str, str]:
    servico = "auth" if caminho == "/V2/Auth" else "auto"
    host = HOSTS[servico].get(ambiente)
    url = f"https://{host}{caminho}"
    if caminho not in {rota for _, rota in ENDPOINTS} or not destino_permitido(
        url, servico, ambiente
    ):
        raise ValueError("Ambiente ou rota fora do escopo da sondagem.")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SemRedirect())
    req = urllib.request.Request(
        url, data=b"{}", method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with opener.open(req, timeout=TIMEOUT) as resp:
            status, cab, corpo = resp.status, resp.headers, resp.read(4096)
    except urllib.error.HTTPError as erro:
        with erro:
            status, cab, corpo = erro.code, erro.headers, erro.read(4096)
    except ssl.SSLError as erro:
        motivo = getattr(erro, "reason", None) or type(erro).__name__
        return {"status": "erro TLS", "tls": f"falha no handshake ({motivo}); possível mTLS"}
    except urllib.error.URLError as erro:
        motivo = erro.reason
        if isinstance(motivo, ssl.SSLError):
            nome = getattr(motivo, "reason", None) or type(motivo).__name__
            return {"status": "erro TLS", "tls": f"falha no handshake ({nome}); possível mTLS"}
        return {"status": "sem resposta", "tls": f"{type(motivo).__name__}"}
    except TimeoutError:
        return {"status": "timeout", "tls": "-"}
    ct = cab.get("content-type", "")
    relevantes = {h: cab[h] for h in CABECALHOS if cab.get(h)}
    return {
        "status": str(status),
        "tls": "handshake ok sem certificado de cliente",
        "cabecalhos": "; ".join(f"{k}: {v}" for k, v in relevantes.items()) or "-",
        "formato": _formato(corpo, ct),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ambiente", choices=sorted(HOSTS["auto"]), default="dsv")
    args = parser.parse_args()
    print(f"| Endpoint ({args.ambiente}) | Status | TLS | Cabeçalhos | Formato do erro |")
    print("|---|---|---|---|---|")
    for nome, caminho in ENDPOINTS:  # 1 chamada por endpoint
        r = sondar(args.ambiente, caminho)
        print(
            f"| {nome} | {r['status']} | {r['tls']} | {r.get('cabecalhos', '-')} "
            f"| {r.get('formato', '-')} |"
        )


if __name__ == "__main__":
    main()
