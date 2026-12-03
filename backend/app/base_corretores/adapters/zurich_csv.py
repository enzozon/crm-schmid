"""Adapter do CSV coletado do portal Zurich (o portal não tem status: presença = cadastrado)."""

from pathlib import Path

from app.base_corretores.adapters._portal_csv import ler_coletado
from app.base_corretores.matcher import RegistroFonte


def ler(caminho: Path) -> list[RegistroFonte]:
    return ler_coletado(caminho, sem_status=True)
