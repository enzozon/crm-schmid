"""Texto canônico do aceite (regra 14, spec 017f): o servidor recalcula o hash do que foi exibido.

Cópia exata de portal/src/lib/cadastro.ts (TERMO_VERSAO, ITENS_ACEITE, textoCiencia, textoAceite);
os dois lados testam o mesmo hash fixo. Mudou o texto, mude a versão nos dois.
"""

import hashlib
from collections.abc import Iterable

TERMO_VERSAO = "2026-12-08"
ITENS = {
    "termo": (
        "Li e autorizo o uso e o compartilhamento dos dados pessoais e profissionais da corretora"
        " com as seguradoras parceiras, para fins de cadastro e credenciamento, conforme a"
        " política de privacidade."
    ),
    "ia_anthropic": (
        "Autorizo o tratamento dos documentos enviados por inteligência artificial (Anthropic),"
        " só para conferir os dados digitados, sempre com revisão de uma pessoa da equipe."
    ),
    "envio_seguradoras": (
        "Autorizo o envio dos dados e documentos às seguradoras escolhidas neste cadastro."
    ),
    "exclusao_12_meses": (
        "Estou ciente de que os documentos são excluídos 12 meses depois da conclusão do cadastro."
    ),
}


def texto_ciencia(nome: str) -> str:
    return f"Declaro ciência dos Termos e Condições da {nome} para o cadastro de corretoras."


def texto_aceite(nomes: Iterable[str]) -> str:
    """Texto exibido: versão, os 4 itens e a Ciência de cada seguradora, na ordem exibida."""
    return "\n".join([f"Termo {TERMO_VERSAO}", *ITENS.values(), *(texto_ciencia(n) for n in nomes)])


def sha256_aceite(nomes: Iterable[str]) -> str:
    return hashlib.sha256(texto_aceite(nomes).encode()).hexdigest()
