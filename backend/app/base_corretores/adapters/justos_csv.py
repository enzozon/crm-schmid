"""Adapter da exportação oficial de corretoras do portal Justos (sem coluna de status)."""

import csv
import re
from pathlib import Path

from app.base_corretores.matcher import RegistroFonte
from app.base_corretores.normalizacao import normalizar_documento

COLUNAS = ("Nome", "CNPJ/CPF", "SUSEP")  # Email/Telefone nunca são lidos


def ler(caminho: Path) -> list[RegistroFonte]:
    registros: list[RegistroFonte] = []
    with caminho.open(encoding="utf-8-sig", newline="") as f:
        leitor = csv.DictReader(f, delimiter=";")
        if not set(COLUNAS) <= set(leitor.fieldnames or ()):
            raise ValueError("Cabeçalho malformado na linha 1")
        for n, linha in enumerate(leitor, start=2):
            if None in linha or None in linha.values():  # colunas a mais ou a menos
                raise ValueError(f"Registro malformado na linha {n}")
            nome, bruto = linha["Nome"].strip(), linha["CNPJ/CPF"]
            doc = normalizar_documento(bruto)
            cnpj = doc.digitos if doc.tipo == "pj" else None  # PF fica fora
            susep = re.sub(r"\D", "", linha["SUSEP"])
            codigo = susep or re.sub(r"\D", "", bruto)
            if not nome or not codigo or (doc.motivo and not susep):
                raise ValueError(f"Registro malformado na linha {n}")
            registros.append(RegistroFonte(codigo, nome, cnpj, None, None))
    return registros
