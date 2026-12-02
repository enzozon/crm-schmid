"""Planilha consolidada de vínculos (AXA/Excelsior/Pottencial, Q30): uma aba, uma linha por
corretora x seguradora. Colunas achadas pelo nome do cabeçalho, que pode se repetir no meio."""

import hashlib
from pathlib import Path
from typing import Literal

from openpyxl import load_workbook

from app.base_corretores.matcher import RegistroFonte
from app.base_corretores.normalizacao import normalizar_documento, normalizar_nome

_SEGURADORAS = {
    "axa": "axa",
    "excelsior": "excelsior",
    "potencial": "pottencial",
    "pottencial": "pottencial",
}
_COLUNAS = ("Corretora", "CPF/CNPJ", "Seguradora", "Observação", "Tipo")


def _hash(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()[:12]


def _txt(v: object) -> str:
    return "" if v is None else str(v).strip()


def ler(
    caminho: Path, seguradora: Literal["axa", "excelsior", "pottencial"]
) -> list[RegistroFonte]:
    wb = load_workbook(caminho, read_only=True, data_only=True)
    try:
        linhas = wb.worksheets[0].iter_rows(values_only=True)
        pos: dict[str, int] | None = None
        registros: list[RegistroFonte] = []
        for n, cels in enumerate(linhas, start=1):
            textos = [_txt(c) for c in cels]
            if pos is None:
                if "Corretora" in textos and "CPF/CNPJ" in textos:
                    pos = {c: textos.index(c) for c in _COLUNAS if c in textos}
                    if len(pos) < 4:  # Tipo é opcional
                        raise ValueError(f"Cabeçalho malformado na linha {n}")
                continue

            cols = {c: textos[i] if i < len(textos) else "" for c, i in pos.items()}

            nome = cols["Corretora"]
            if not nome or nome == "Corretora":  # linha em branco ou cabeçalho repetido
                continue
            if _SEGURADORAS.get(cols["Seguradora"].lower()) != seguradora:
                continue
            obs = cols["Observação"]
            deduzido = bool(obs) or cols.get("Tipo") == "Não confirmado"
            bruto = cols["CPF/CNPJ"]
            doc = normalizar_documento(bruto)
            if doc.motivo == "sem_documento":
                registros.append(
                    RegistroFonte("sem-doc-" + _hash(normalizar_nome(nome)), nome, None, None, None)
                )
                continue
            if doc.motivo and not deduzido:
                raise ValueError(f"Documento inválido na linha {n}")
            if doc.tipo == "pf":
                codigo = "pf-" + _hash(str(doc.digitos))
                registros.append(RegistroFonte(codigo, nome, None, None, None))
            elif deduzido:  # CNPJ deduzido não é prova: só sugestão, casa por nome
                sug = doc.digitos if doc.tipo == "pj" else None
                registros.append(
                    RegistroFonte(
                        "sem-doc-" + _hash(normalizar_nome(nome)),
                        nome,
                        None,
                        None,
                        None,
                        None,
                        sug,
                        obs or None,
                    )  # fmt: skip
                )
            else:
                registros.append(RegistroFonte(str(doc.digitos), nome, doc.digitos, None, None))
        if pos is None:
            raise ValueError("Cabeçalho malformado na linha 1")
        return registros
    finally:
        wb.close()
