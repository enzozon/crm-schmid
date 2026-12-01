"""Adapters de listas das seguradoras: chave do CLI -> leitor do arquivo da fonte."""

from collections.abc import Callable
from pathlib import Path

from app.base_corretores.adapters import mapfre_csv
from app.base_corretores.matcher import RegistroFonte

ADAPTERS: dict[str, Callable[[Path], list[RegistroFonte]]] = {"mapfre": mapfre_csv.ler}
FONTES = {"mapfre": "csv"}  # fonte_vinculo de cada adapter; ausente = portal
PARCIAIS = {"mapfre"}  # Q19: lista parcial, ausência vira "conferir no portal"
