"""Adapter do CSV de valores distribuídos da Mapfre."""

import csv
from pathlib import Path

from app.base_corretores.matcher import RegistroFonte

TRUNCADO_EM = 30


def ler(caminho: Path) -> list[RegistroFonte]:
    registros: list[RegistroFonte] = []
    with caminho.open(encoding="utf-8-sig", newline="") as f:
        leitor = csv.reader(f, delimiter=";")
        next(leitor, None)
        for n, linha in enumerate(leitor, start=2):
            if not linha:
                continue
            hierarquia = linha[0].replace("\u200b", "").strip()
            codigo, sep, nome = hierarquia.partition(" - ")
            if not sep:
                raise ValueError(f"Hierarquia malformada na linha {n}")
            registros.append(RegistroFonte(codigo.strip(), nome.strip(), None, None, TRUNCADO_EM))
    return registros
