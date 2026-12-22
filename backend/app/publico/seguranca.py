"""IP confiável, limites por janela e Turnstile do portal público (spec 017e)."""

import ipaddress
import logging
import time
from collections import deque
from threading import Lock
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException, Request

from app.ip import grupo_ip
from app.publico.config import get_publico_settings

SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
CABECALHO_TURNSTILE = "x-turnstile-token"
# a Cloudflare responde 400 com estes códigos quando o segredo do servidor é inválido
SEGREDO_RECUSADO = frozenset({"invalid-input-secret", "missing-input-secret"})
_log = logging.getLogger(__name__)


def ip_publico(request: Request) -> str:
    """Cf-Connecting-IP só quando o socket é loopback (cloudflared -> Caddy -> API, tudo em
    127.0.0.1; o Caddy reescreve o cabeçalho). De fora, vale o IP do socket."""
    socket_ip = request.client.host if request.client else ""
    try:
        loopback = ipaddress.ip_address(socket_ip).is_loopback
    except ValueError:
        loopback = False
    if loopback and (cf := request.headers.get("cf-connecting-ip")):
        try:
            return str(ipaddress.ip_address(cf.strip()))
        except ValueError:
            pass
    return socket_ip


class Limite:
    """Janela deslizante em memória: vale para 1 processo (o uvicorn do notebook).
    shortcut: some ao reiniciar e não soma entre processos; com mais workers, ir para o banco."""

    MAX_CHAVES = 10_000

    def __init__(self, maximo: int, janela: float) -> None:
        self.maximo = maximo
        self.janela = janela
        self._lock = Lock()
        self._marcas: dict[str, deque[float]] = {}
        self._ultima_limpeza = 0.0

    def permitir(self, chave: str) -> bool:
        agora = time.monotonic()
        corte = agora - self.janela
        with self._lock:
            if chave not in self._marcas and len(self._marcas) >= self.MAX_CHAVES:
                # limpa no máximo 1x/s; se continuar cheio, recusa chave nova (falha fechada)
                if agora - self._ultima_limpeza >= 1.0:
                    self._ultima_limpeza = agora
                    self._marcas = {k: v for k, v in self._marcas.items() if v and v[-1] > corte}
                if len(self._marcas) >= self.MAX_CHAVES:
                    return False
            marcas = self._marcas.setdefault(chave, deque())
            while marcas and marcas[0] <= corte:
                marcas.popleft()
            if len(marcas) >= self.maximo:
                return False
            marcas.append(agora)
            return True

    def limpar(self) -> None:
        with self._lock:
            self._marcas.clear()


def exigir(limite: Limite, chave: str) -> None:
    if not limite.permitir(grupo_ip(chave)):
        raise HTTPException(429, detail="muitas_requisicoes", headers={"Retry-After": "60"})


def _siteverify(dados: dict[str, str]) -> dict[str, Any]:
    with httpx.Client(timeout=5.0) as cliente:
        resposta = cliente.post(SITEVERIFY, data=dados)
        # 200 = veredito; 400 só para ler os error-codes (nunca aprova); o resto vira 503
        if resposta.status_code not in (200, 400):
            raise ValueError("siteverify com status inesperado")
        corpo = resposta.json()
    if not isinstance(corpo, dict):
        raise ValueError("siteverify fora do formato")  # vira 503 (fechado), não 500
    if resposta.status_code != 200:
        corpo["success"] = False
    return corpo


def validar_turnstile(request: Request, acao: str, ip: str) -> None:
    """Antes de qualquer operação cara. Uso único: o siteverify recusa token já validado.
    Em produção confere também hostname e action (as chaves de teste devolvem valores fixos)."""
    config = get_publico_settings()
    segredo = config.segredo_turnstile
    if segredo is None:
        raise HTTPException(503, detail="portal_indisponivel")
    token = request.headers.get(CABECALHO_TURNSTILE)
    if not token or len(token) > 2048:
        raise HTTPException(403, detail="verificacao_falhou")
    try:
        r = _siteverify({"secret": segredo, "response": token, "remoteip": ip})
    except (httpx.HTTPError, ValueError) as erro:
        _log.error("siteverify do Turnstile indisponível: %s", type(erro).__name__)
        raise HTTPException(503, detail="verificacao_indisponivel") from None
    codigos = r.get("error-codes")
    if isinstance(codigos, list) and SEGREDO_RECUSADO.intersection(map(str, codigos)):
        # erro de configuração, não do visitante: 503 e log (só os códigos, nunca o segredo)
        _log.error("TURNSTILE_SECRET_KEY recusada pela Cloudflare: %s", sorted(map(str, codigos)))
        raise HTTPException(503, detail="verificacao_indisponivel")
    ok = r.get("success") is True
    if ok and config.producao:
        hosts = {urlsplit(o).hostname for o in config.origens}
        h = r.get("hostname")
        ok = isinstance(h, str) and h in hosts and r.get("action") == acao
    if not ok:
        raise HTTPException(403, detail="verificacao_falhou")
