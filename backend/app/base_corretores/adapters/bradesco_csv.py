"""Adapter do CSV coletado do portal Bradesco (coluna documento: CPF ou CNPJ)."""

from pathlib import Path

from app.base_corretores.adapters._portal_csv import ler_coletado
from app.base_corretores.matcher import RegistroFonte


def ler(caminho: Path) -> list[RegistroFonte]:
    return ler_coletado(caminho, documento=5)
