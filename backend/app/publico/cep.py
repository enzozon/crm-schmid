"""Consulta pública via ViaCEP com BrasilAPI como fonte de reserva."""

import asyncio
import re
import time
from collections import OrderedDict
from threading import Lock
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, Field

ORCAMENTO = 3.0
PRAZO_VIACEP = 1.5
TTL = 7 * 24 * 60 * 60
LIMITE_CACHE = 1024

VIACEP = "https://viacep.com.br/ws/{cep}/json/"
BRASILAPI = "https://brasilapi.com.br/api/cep/v2/{cep}"


class CepSaida(BaseModel):
    cep: Annotated[str, Field(pattern=r"^[0-9]{8}$")]
    logradouro: Annotated[str, Field(max_length=120)]
    bairro: Annotated[str, Field(max_length=120)]
    cidade: Annotated[str, Field(min_length=1, max_length=120)]
    uf: Annotated[str, Field(pattern=r"^[A-Z]{2}$")]


Resultado = CepSaida | Literal["ausente", "falha"]
_lock = Lock()
_cache: OrderedDict[str, tuple[float, CepSaida]] = OrderedDict()


def _texto(valor: object) -> str:
    if not isinstance(valor, str):
        raise ValueError("texto inválido")
    return valor.strip()


async def _buscar(cliente: httpx.AsyncClient, cep: str, *, reserva: bool) -> Resultado:
    url = (BRASILAPI if reserva else VIACEP).format(cep=cep)
    try:
        resposta = await cliente.get(url)
        if resposta.status_code == 404 and reserva:
            return "ausente"
        if resposta.status_code != 200:
            return "falha"
        dados = resposta.json()
        if not isinstance(dados, dict):
            return "falha"
        erro = dados.get("erro")
        if not reserva and (erro is True or erro == "true"):
            return "ausente"
        cep_fonte = _texto(dados.get("cep"))
        if not re.fullmatch(r"[0-9]{5}-?[0-9]{3}", cep_fonte) or cep_fonte.replace("-", "") != cep:
            return "falha"
        logradouro = dados.get("street" if reserva else "logradouro")
        bairro = dados.get("neighborhood" if reserva else "bairro")
        return CepSaida(
            cep=cep,
            logradouro=_texto("" if logradouro is None else logradouro),
            bairro=_texto("" if bairro is None else bairro),
            cidade=_texto(dados.get("city" if reserva else "localidade")),
            uf=_texto(dados.get("state" if reserva else "uf")).upper(),
        )
    except (httpx.HTTPError, ValueError):
        return "falha"


async def consultar(cep: str) -> Resultado:
    with _lock:
        entrada = _cache.get(cep)
        if entrada is not None and entrada[0] > time.monotonic():
            _cache.move_to_end(cep)
            return entrada[1]

    try:
        async with asyncio.timeout(ORCAMENTO), httpx.AsyncClient(timeout=ORCAMENTO) as cliente:
            try:
                async with asyncio.timeout(PRAZO_VIACEP):
                    saida = await _buscar(cliente, cep, reserva=False)
            except TimeoutError:
                saida = "falha"
            if saida == "falha":
                saida = await _buscar(cliente, cep, reserva=True)
    except TimeoutError:
        return "falha"

    if isinstance(saida, CepSaida):
        with _lock:
            _cache[cep] = (time.monotonic() + TTL, saida)
            _cache.move_to_end(cep)
            if len(_cache) > LIMITE_CACHE:
                _cache.popitem(last=False)
    return saida
