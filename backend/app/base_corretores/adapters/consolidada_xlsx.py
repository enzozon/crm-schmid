"""Planilha consolidada de vínculos (AXA/Excelsior/Pottencial, Q30): uma aba, uma linha por
corretora x seguradora. Colunas achadas pelo nome do cabeçalho, que pode se repetir no meio.

A Pottencial também manda o formato "Export": `Assessoria` e duas colunas `Corretora`
(nome e CNPJ), sem coluna Seguradora."""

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
        registros: dict[str, RegistroFonte] = {}  # por codigo: repetição funde na 1ª
        for n, cels in enumerate(wb.worksheets[0].iter_rows(values_only=True), start=1):
            textos = [_txt(c) for c in cels]
            if pos is None:
                export = seguradora == "pottencial" and "Assessoria" in textos
                if export and textos.count("Corretora") == 2:
                    nome_i = textos.index("Corretora")
                    pos = {"Corretora": nome_i, "CPF/CNPJ": textos.index("Corretora", nome_i + 1)}
                elif "Corretora" in textos and "CPF/CNPJ" in textos:
                    pos = {c: textos.index(c) for c in _COLUNAS if c in textos}
                    for obrigatoria in _OBRIGATORIAS:
                        if obrigatoria not in pos:
                            raise ValueError(f"Cabeçalho sem coluna {obrigatoria}")
                continue
            cols = {c: textos[i] if i < len(textos) else "" for c, i in pos.items()}
            nome = cols["Corretora"]
            if not nome or nome == "Corretora":  # linha em branco ou cabeçalho repetido
                continue
            nome_seg = cols.get("Seguradora", seguradora)  # Export não tem a coluna
            if not nome_seg:
                continue
            alvo = _SEGURADORAS.get(nome_seg.lower())
            if alvo is None:
                raise ValueError(f"Seguradora desconhecida {nome_seg!r} na linha {n}")
            if alvo != seguradora:
                continue
            nao_confirmado = cols.get("Tipo") == "Não confirmado"
            # sem texto da fonte, o motivo da dúvida vira a observação
            obs = cols.get("Observação") or ("Não confirmado" if nao_confirmado else None)
            deduzido = bool(obs)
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
            antigo = registros.get(reg.codigo)
            if antigo is not None:  # duplicata funde: dúvida de qualquer linha vale
                reg = antigo._replace(
                    observacao=antigo.observacao or reg.observacao,
                    cnpj_sugerido=antigo.cnpj_sugerido or reg.cnpj_sugerido,
                )
            registros[reg.codigo] = reg
        if pos is None:
            raise ValueError("Cabeçalho sem coluna Corretora")
        return list(registros.values())
    finally:
        wb.close()
