"""Autopreenchimento do portal (spec 017, regra 7): Receita + SUSEP em até 5 s, com cache.

Projeção mínima: razão social e endereço da Receita; da SUSEP, só código e situação (nome e
documento devolvidos pela SUSEP não saem). O CNPJ nunca vai a log.
"""

import logging
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturoEsgotado
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Any, Literal

import httpx
from pydantic import BaseModel

from app.base_corretores import receita, susep
from app.base_corretores.rotas import _reservar_receitaws

ORCAMENTO = 5.0
TIMEOUT_HTTP = 2.0
TTL = 24 * 60 * 60
LIMITE_CACHE = 1024
CACHE_SUSEP = Path.home() / ".cache" / "crm" / "publico-susep"

Situacao = Literal["ok", "ausente", "falha"]


class Endereco(BaseModel):
    cep: str | None
    logradouro: str | None
    numero: str | None
    complemento: str | None
    bairro: str | None
    municipio: str | None
    uf: str | None


class CnpjSaida(BaseModel):
    receita: Situacao
    razao_social: str | None = None
    endereco: Endereco | None = None
    susep: Situacao
    susep_codigo: str | None = None
    susep_situacao: str | None = None


def _ocultar_susep(registro: logging.LogRecord) -> bool:
    args = registro.args
    if isinstance(args, tuple) and len(args) > 1 and isinstance(args[1], httpx.URL):
        if str(args[1]).startswith(susep.URL):
            registro.args = (args[0], susep.URL + "?[mascarado]", *args[2:])
    return True


logging.getLogger("httpx").addFilter(_ocultar_susep)

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="publico-cnpj")
_vagas = BoundedSemaphore(2)  # consultas simultâneas; cheio -> 503
_lock = Lock()
_cache: OrderedDict[str, tuple[float, CnpjSaida]] = OrderedDict()


def _texto(valor: object) -> str | None:
    return (str(valor).strip() or None) if valor is not None else None


def _digitos(valor: object) -> str | None:
    if valor is None:
        return None
    return "".join(c for c in str(valor) if c.isdigit()) or None


def _projetar(d: dict[str, Any]) -> tuple[str | None, Endereco]:
    """BrasilAPI (razao_social, descricao_tipo_de_logradouro) ou ReceitaWS (nome)."""
    razao = _texto(d.get("razao_social") if "razao_social" in d else d.get("nome"))
    logradouro = _texto(d.get("logradouro"))
    tipo = _texto(d.get("descricao_tipo_de_logradouro"))
    if tipo and logradouro and not logradouro.upper().startswith(tipo.upper()):
        logradouro = f"{tipo} {logradouro}"
    cep = _digitos(d.get("cep"))
    return razao, Endereco(
        cep=cep if cep and len(cep) == 8 else None,
        logradouro=logradouro,
        numero=_texto(d.get("numero")),
        complemento=_texto(d.get("complemento")),
        bairro=_texto(d.get("bairro")),
        municipio=_texto(d.get("municipio")),
        uf=_texto(d.get("uf")),
    )


def _buscar(cliente: httpx.Client, url: str) -> tuple[dict[str, Any] | None, bool]:
    """(dados, ausente): 404 da BrasilAPI ou 'não encontrado' da ReceitaWS = ausente."""
    try:
        r = cliente.get(url, timeout=TIMEOUT_HTTP)
        if r.status_code == 404:
            return None, True
        if r.status_code != 200:
            return None, False
        d = r.json()
    except (httpx.HTTPError, ValueError):
        return None, False
    if receita._valido(d):
        return d, False
    ausente = isinstance(d, dict) and "não encontrad" in str(d.get("message", "")).lower()
    return None, ausente


def _receita(cnpj: str) -> tuple[Situacao, dict[str, Any] | None]:
    with receita.cliente_http() as cliente:
        d, ausente = _buscar(cliente, receita.BRASILAPI.format(cnpj))
        if d is None and _reservar_receitaws():
            d, ausente_reserva = _buscar(cliente, receita.RECEITAWS.format(cnpj))
            ausente = ausente or ausente_reserva
    if d is not None:
        return "ok", d
    return ("ausente" if ausente else "falha"), None


class _Estourou(Exception):
    pass


def _susep(cnpj: str, limite: float) -> susep.RegistroSusep | None | Literal["falha"]:
    def dormir(segundos: float) -> None:
        if time.monotonic() + segundos > limite:
            raise _Estourou
        time.sleep(segundos)

    with httpx.Client(timeout=TIMEOUT_HTTP, headers={"User-Agent": receita.USER_AGENT}) as c:
        try:
            return susep.consultar_susep(cnpj, CACHE_SUSEP, c, dormir)
        except _Estourou:
            return "falha"


def consultar(cnpj: str) -> CnpjSaida | None:
    """None = sem vaga (503). Falha de uma fonte não derruba a outra."""
    with _lock:
        entrada = _cache.get(cnpj)
        if entrada is not None and entrada[0] > time.monotonic():
            _cache.move_to_end(cnpj)
            return entrada[1]
    if not _vagas.acquire(blocking=False):
        return None
    try:
        limite = time.monotonic() + ORCAMENTO
        f_receita = _pool.submit(_receita, cnpj)
        f_susep = _pool.submit(_susep, cnpj, limite)
        try:
            sit_receita, dados = f_receita.result(timeout=max(0.0, limite - time.monotonic()))
        except FuturoEsgotado:
            sit_receita, dados = "falha", None
        try:
            reg = f_susep.result(timeout=max(0.0, limite - time.monotonic()))
        except FuturoEsgotado:
            reg = "falha"
    finally:
        _vagas.release()
    saida = CnpjSaida(receita=sit_receita, susep="falha")
    if dados is not None:
        saida.razao_social, saida.endereco = _projetar(dados)
    if reg is None:
        saida.susep = "ausente"
    elif reg != "falha":
        saida.susep, saida.susep_codigo, saida.susep_situacao = "ok", reg.corretor_id, reg.situacao
    if saida.receita != "falha" and saida.susep != "falha":  # falha não entra no cache
        with _lock:
            _cache[cnpj] = (time.monotonic() + TTL, saida)
            _cache.move_to_end(cnpj)
            if len(_cache) > LIMITE_CACHE:
                _cache.popitem(last=False)
    return saida
