"""Registro de exportação (S10): quem exportou, com que filtros e quantas linhas."""

import json
from collections.abc import Mapping
from typing import Literal

from sqlalchemy import text
from sqlalchemy.orm import Session


def auditar_exportacao(
    db: Session,
    alvo: Literal["base", "corretoras", "comparativo", "regioes", "youse"],
    filtros: Mapping[str, object],
    linhas: int,
) -> None:
    """Na transação da requisição: sem registro, o arquivo não sai. A busca é texto livre (nome,
    CPF/CNPJ), então grava só que houve busca."""
    limpos = {k: True if k == "busca" else v for k, v in filtros.items() if v}
    db.execute(
        text("SELECT exportacao_auditar(:a, CAST(:f AS jsonb), :n)"),
        {"a": alvo, "f": json.dumps(limpos), "n": linhas},
    )
