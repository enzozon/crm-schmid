"""Leitor comum dos CSVs coletados dos portais: codigo;nome;cnpj;status_no_portal;..."""

import csv
import hashlib
import re
from pathlib import Path

from app.base_corretores.matcher import RegistroFonte
from app.base_corretores.normalizacao import normalizar_documento


def ler_coletado(
    caminho: Path, sem_status: bool = False, documento: int | None = None
) -> list[RegistroFonte]:
    """sem_status: o portal não tem status (presença = cadastrado, status_no_portal None).
    documento: índice da coluna CPF/CNPJ obrigatória; CPF nunca vira código (vira pf-<hash>)."""
    registros: list[RegistroFonte] = []
    minimo = 4 if documento is None else documento + 1
    with caminho.open(encoding="utf-8-sig", newline="") as f:
        leitor = csv.reader(f, delimiter=";")
        cab = next(leitor, None)
        if not cab or cab[0].strip() != "codigo" or len(cab) < minimo:
            raise ValueError("Cabeçalho malformado na linha 1")
        if documento is not None and cab[documento].strip() != "documento":
            raise ValueError("Cabeçalho malformado na linha 1")
        for n, linha in enumerate(leitor, start=2):
            if not linha:
                continue
            if (
                len(linha) < minimo
                or not linha[0].strip()
                or not linha[1].strip()
                or (sem_status and linha[3].strip())  # export sem status nunca o preenche
            ):
                raise ValueError(f"Registro malformado na linha {n}")
            bruto = linha[2 if documento is None else documento]
            doc = normalizar_documento(bruto) if bruto.strip() or documento is not None else None
            if doc is not None and doc.motivo:
                raise ValueError(f"Documento inválido na linha {n}")
            if documento is not None and linha[2].strip():  # cnpj preenchido = o documento
                if doc is None or doc.tipo != "pj" or re.sub(r"\D", "", linha[2]) != doc.digitos:
                    raise ValueError(f"Registro malformado na linha {n}")
            codigo = linha[0].strip()
            if doc and doc.tipo == "pf":  # CPF nunca vira código
                codigo = "pf-" + hashlib.sha256(str(doc.digitos).encode()).hexdigest()[:12]
            cnpj = doc.digitos if doc and doc.tipo == "pj" else None
            cpf = doc.digitos if doc and doc.tipo == "pf" else None
            status = None if sem_status else linha[3].strip()
            registros.append(RegistroFonte(codigo, linha[1].strip(), cnpj, status, None, cpf=cpf))
    return registros
