"""Diagnóstico offline. Prontidão do runtime não equivale a homologação do portal."""

import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

DEPENDENCIAS = ("pydantic", "playwright", "pypdf")


def avaliar_runtime(python: tuple[int, int], dependencias: dict[str, str], chromium: bool) -> dict:
    bloqueios = []
    if python < (3, 12):
        bloqueios.append("python_incompativel")
    if any(not dependencias.get(nome) for nome in DEPENDENCIAS):
        bloqueios.append("dependencias_ausentes")
    if not chromium:
        bloqueios.append("chromium_ausente")
    return {
        "runtime_pronto": not bloqueios,
        "python": f"{python[0]}.{python[1]}",
        "dependencias": {nome: dependencias.get(nome) for nome in DEPENDENCIAS},
        "chromium_instalado": chromium,
        "bloqueios": bloqueios,
        "homologacao_portal": "nao_executada",
        "integracao_crm": "contrato_sem_transporte",
        "envio_real_habilitado": False,
    }


def diagnosticar() -> dict:
    dependencias = {}
    for nome in DEPENDENCIAS:
        try:
            dependencias[nome] = version(nome)
        except PackageNotFoundError:
            pass
    try:
        with sync_playwright() as pw:
            chromium = Path(pw.chromium.executable_path).is_file()
    except (PlaywrightError, OSError):
        chromium = False
    return avaliar_runtime(sys.version_info[:2], dependencias, chromium)
