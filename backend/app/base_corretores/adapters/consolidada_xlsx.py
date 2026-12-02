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
_OBRIGATORIAS = ("Corretora", "CPF/CNPJ", "Seguradora")
_COLUNAS = (*_OBRIGATORIAS, "Observação", "Tipo")


def _hash(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()[:12]


def _txt(v: object) -> str:
    return "" if v is None else str(v).strip()


def ler(
    caminho: Path, seguradora: Literal["axa", "excelsior", "pottencial"]
) -> list[RegistroFonte]:
    wb = load_workbook(caminho, read_only=True, data_only=True)
    try:
        pos: dict[str, int] | None = None
        registros: dict[str, RegistroFonte] = {}  # por codigo: repetição = a 1ª vale
        for n, cels in enumerate(wb.worksheets[0].iter_rows(values_only=True), start=1):
            textos = [_txt(c) for c in cels]
            if pos is None:
                if "Corretora" in textos or "CPF/CNPJ" in textos:
                    pos = {c: textos.index(c) for c in _COLUNAS if c in textos}
                    for obrigatoria in _OBRIGATORIAS:
                        if obrigatoria not in pos:
                            raise ValueError(f"Cabeçalho sem coluna {obrigatoria}")
                continue
            cols = {c: textos[i] if i < len(textos) else "" for c, i in pos.items()}
            nome = cols["Corretora"]
            if not nome or nome == "Corretora":  # linha em branco ou cabeçalho repetido
                continue
            nome_seg = cols["Seguradora"]
            if not nome_seg:
                continue
            alvo = _SEGURADORAS.get(nome_seg.lower())
            if alvo is None:
                raise ValueError(f"Seguradora desconhecida {nome_seg!r} na linha {n}")
            if alvo != seguradora:
                continue
            obs = cols.get("Observação") or None
            deduzido = bool(obs) or cols.get("Tipo") == "Não confirmado"
            doc = normalizar_documento(cols["CPF/CNPJ"])
            sem_doc = "sem-doc-" + _hash(normalizar_nome(nome))
            if doc.motivo == "sem_documento":
                reg = RegistroFonte(sem_doc, nome, None, None, None, observacao=obs)
            elif doc.motivo and not deduzido:
                raise ValueError(f"Documento inválido na linha {n}")
            elif doc.tipo == "pf":
                reg = RegistroFonte(
                    "pf-" + _hash(str(doc.digitos)), nome, None, None, None, observacao=obs
                )
            elif deduzido:  # CNPJ deduzido não é prova: só sugestão, casa por nome
                sug = doc.digitos if doc.tipo == "pj" else None
                reg = RegistroFonte(
                    sem_doc, nome, None, None, None, cnpj_sugerido=sug, observacao=obs
                )
            else:
                reg = RegistroFonte(str(doc.digitos), nome, doc.digitos, None, None)
            registros.setdefault(reg.codigo, reg)
        if pos is None:
            raise ValueError("Cabeçalho sem coluna Corretora")
        return list(registros.values())
    finally:
        wb.close()
