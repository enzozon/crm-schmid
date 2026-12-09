"""Confere se todas as operações do OpenAPI têm um título na documentação."""

import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
METODOS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
TITULO = re.compile(r"^### ([A-Z]+) (/\S+)[ \t]*$", re.MULTILINE)


def main() -> int:
    contrato = json.loads((RAIZ / "backend/openapi.json").read_text(encoding="utf-8"))
    esperadas = {
        (metodo.upper(), caminho)
        for caminho, operacoes in contrato["paths"].items()
        for metodo in operacoes
        if metodo in METODOS
    }
    documentadas = {
        operacao
        for arquivo in (RAIZ / "docs/api").glob("*.md")
        for operacao in TITULO.findall(arquivo.read_text(encoding="utf-8"))
    }
    faltantes = esperadas - documentadas
    if faltantes:
        for metodo, caminho in sorted(faltantes):
            print(f"Falta documentar: {metodo} {caminho}")
        return 1

    print(f"{len(esperadas)} operações do OpenAPI documentadas.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
