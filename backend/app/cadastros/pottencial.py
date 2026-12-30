"""Ficha que a extensão do Chrome usa para preencher o cadastro da Pottencial (spec 065).

Os nomes dos campos são os do site. A extensão preenche e uma pessoa avança cada passo; o envio
está bloqueado nela (repositório bot-pottencial-cadastro).
"""

import re
import unicodedata
from collections.abc import Mapping
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

RECUSAS = ("cadastro_encerrado", "sem_aceite", "sem_responsavel", "divergencia_bloqueia")
# aviso de muitas fichas abertas em sequência (#650)
LIMITE_FICHAS = 10
JANELA_MINUTOS = 60


def muitas_fichas(db: Session) -> list[tuple[UUID, UUID, int]]:
    """(tenant, usuário, pedidos diferentes) de quem atingiu o limite em algum intervalo de
    JANELA_MINUTOS das últimas 24 h: Telegram ou timer parado não perde a rajada. Lê a auditoria
    como dono do banco: o agrupamento por tenant é o que separa os inquilinos."""
    linhas = db.execute(
        text("""
            WITH aberturas AS (
                SELECT id, tenant_id, usuario_id, pedido_id, em
                  FROM auditoria_cadastro
                 WHERE acao = 'abrir_pottencial' AND usuario_id IS NOT NULL
                   AND em > now() - interval '24 hours'
            ), janelas AS (
                SELECT fim.tenant_id, fim.usuario_id, count(DISTINCT a.pedido_id) AS total
                  FROM aberturas fim
                  JOIN aberturas a
                    ON a.tenant_id = fim.tenant_id AND a.usuario_id = fim.usuario_id
                   AND a.em <= fim.em AND a.em > fim.em - make_interval(mins => :janela)
                 GROUP BY fim.id, fim.tenant_id, fim.usuario_id
            )
            SELECT tenant_id, usuario_id, max(total)
              FROM janelas
             GROUP BY tenant_id, usuario_id
            HAVING max(total) >= :limite
        """),
        {"janela": JANELA_MINUTOS, "limite": LIMITE_FICHAS},
    )
    return [(tenant, usuario, total) for tenant, usuario, total in linhas]


class Passo1(BaseModel):
    partnerName: str
    partnerDocument: str


class Passo2(BaseModel):
    sponsorName: str
    sponsorDocument: str
    sponsorPhone: str
    sponsorEmail: str
    confirmSponsorEmail: str


class Passo3(BaseModel):
    howArrived: str = "Assessoria"
    performedPreviousContact: str = "Assessoria"
    busca: str = "SCHMID"
    # nome na lista do site; se não bater, a extensão mostra os nomes que encontrou
    assessoria: str = "SCHMID ASSESSORIA"


class FichaPottencial(BaseModel):
    formato: Literal["pottencial-ficha-1"] = "pottencial-ficha-1"
    passo1: Passo1
    passo2: Passo2
    passo3: Passo3 = Passo3()


class FichaRecusada(BaseModel):
    detail: Literal["cadastro_encerrado", "sem_aceite", "sem_responsavel", "divergencia_bloqueia"]


class DadoRecusado(Exception):
    """Leva só o nome do campo, nunca o valor."""

    def __init__(self, campo: str) -> None:
        super().__init__(campo)
        self.campo = campo


def _nome(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return " ".join("".join(c for c in decomposto if not unicodedata.combining(c)).upper().split())


def _celular(texto: str) -> str:
    numero = re.sub(r"\D", "", texto)
    return numero[2:] if len(numero) == 13 and numero.startswith("55") else numero


# O que o site aceita em cada campo. CNPJ e CPF já chegam com o dígito conferido pelo portal.
_ACEITA = {
    "razao_social": r"[A-Z0-9&.\- ]+",
    "cnpj": r"[A-Z0-9]{12}[0-9]{2}",
    "responsavel_nome": r"[A-Z]+( [A-Z]+)+",
    "responsavel_cpf": r"[0-9]{11}",
    "responsavel_celular": r"[1-9][0-9]9[0-9]{8}",
    "email": r"[A-Z0-9&_-]+(\.[A-Z0-9&_-]+)*@([A-Z0-9-]+\.)+[A-Z]{2,}",
}


def montar_ficha(linha: Mapping[str, Any]) -> FichaPottencial:
    bruto = {campo: str(linha[campo] or "") for campo in _ACEITA}
    dados = {
        "razao_social": _nome(bruto["razao_social"]),
        "cnpj": re.sub(r"[.\-/\s]", "", bruto["cnpj"]).upper(),
        "responsavel_nome": _nome(bruto["responsavel_nome"]),
        "responsavel_cpf": re.sub(r"\D", "", bruto["responsavel_cpf"]),
        "responsavel_celular": _celular(bruto["responsavel_celular"]),
        "email": bruto["email"].strip().upper(),
    }
    for campo, aceita in _ACEITA.items():
        if not re.fullmatch(aceita, dados[campo]):
            raise DadoRecusado(campo)
    return FichaPottencial(
        passo1=Passo1(partnerName=dados["razao_social"], partnerDocument=dados["cnpj"]),
        passo2=Passo2(
            sponsorName=dados["responsavel_nome"],
            sponsorDocument=dados["responsavel_cpf"],
            sponsorPhone=dados["responsavel_celular"],
            sponsorEmail=dados["email"],
            confirmSponsorEmail=dados["email"],
        ),
    )
