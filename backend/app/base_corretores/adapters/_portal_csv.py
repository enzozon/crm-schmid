"""Leitor comum dos CSVs coletados dos portais: codigo;nome;cnpj;status_no_portal;..."""

import csv
from pathlib import Path

from app.base_corretores.matcher import RegistroFonte
from app.base_corretores.normalizacao import normalizar_documento


def ler_coletado(caminho: Path) -> list[RegistroFonte]:
    registros: list[RegistroFonte] = []
    with caminho.open(encoding="utf-8-sig", newline="") as f:
        leitor = csv.reader(f, delimiter=";")
        cab = next(leitor, None)
        if not cab or cab[0].strip() != "codigo":
            raise ValueError("Cabeçalho malformado na linha 1")
        for n, linha in enumerate(leitor, start=2):
            if not linha:
                continue
            if len(linha) < 4 or not linha[0].strip() or not linha[1].strip():
                raise ValueError(f"Registro malformado na linha {n}")
            doc = normalizar_documento(linha[2]) if linha[2].strip() else None
            if doc is not None and doc.motivo:
                raise ValueError(f"Documento inválido na linha {n}")
            cnpj = doc.digitos if doc and doc.tipo == "pj" else None
            registros.append(
                RegistroFonte(linha[0].strip(), linha[1].strip(), cnpj, linha[3].strip(), None)
            )
    return registros
