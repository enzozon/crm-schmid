"""Adapters de listas das seguradoras: chave do CLI -> leitor do arquivo da fonte."""

from collections.abc import Callable
from pathlib import Path

from app.base_corretores.adapters import (
    bradesco_csv,
    ezze_csv,
    justos_csv,
    mapfre_csv,
    suhai_csv,
    youse_csv,
    zurich_csv,
)
from app.base_corretores.matcher import RegistroFonte

ADAPTERS: dict[str, Callable[[Path], list[RegistroFonte]]] = {
    "mapfre": mapfre_csv.ler,
    "youse": youse_csv.ler,
    "suhai": suhai_csv.ler,
    "justos": justos_csv.ler,
    "ezze": ezze_csv.ler,
    "bradesco": bradesco_csv.ler,
    "zurich": zurich_csv.ler,
}
FONTES = {"mapfre": "csv"}  # fonte_vinculo de cada adapter; ausente = portal
# Q19: lista parcial (Zurich não traz CNPJ), ausência vira "conferir no portal"
PARCIAIS = {"mapfre", "zurich"}
