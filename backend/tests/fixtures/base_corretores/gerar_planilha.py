"""Gera planilha_ficticia.xlsx no layout da "BASE DE CORRETORES" (só dados fictícios; CNPJ e CPF
gerados). Rodar de backend/:  uv run python -m tests.fixtures.base_corretores.gerar_planilha
"""

from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook

from app.base_corretores.planilha import SEGURADORAS
from tests.test_carteira_db import gerar_cnpj, gerar_cpf

DESTINO = Path(__file__).with_name("planilha_ficticia.xlsx")
CABECALHO = [
    "Corretoras", "CNPJ", "Cidade", *SEGURADORAS, "Susep", "Bairro", "Coluna 17",
    "Multicálculo", "Contato", "Observações", "Ultima Visita", "Dias", "Proxima Visita",
]  # fmt: skip
ALFA = gerar_cnpj("012345670001")  # zero à esquerda: o float do Excel o perde
BETA = gerar_cnpj("223344550001")
GAMA = gerar_cnpj("033445560001")
ZETA = gerar_cnpj("556677880001")
CPF = gerar_cpf("123456789")
NOME_ALFA = "ALFA CORRETORA DE SEGUROS LTDA"


def linha(
    nome: str | None,
    cnpj: Any,
    cidade: str | None = None,
    status: dict[str, str] | None = None,
    susep: float | None = None,
    **extra: Any,
) -> list[Any]:
    st = status or {}
    return [
        nome, cnpj, cidade, *(st.get(s) for s in SEGURADORAS), susep, extra.get("bairro"),
        None, extra.get("multi"), extra.get("contato"), extra.get("obs"), extra.get("visita"),
        extra.get("dias"), extra.get("proxima"),
    ]  # fmt: skip


LINHAS = [
    linha(
        NOME_ALFA + " \n",
        float(ALFA),
        "Vitória",
        {"Mapfre": "Cadastrado", "Youse": "Filial", "Suhai": "Em processo"},
        123456.0,
        bairro="Centro",
        multi="Sim",
        contato="Contato Fictício Alfa",
        obs="10/03 - visita fictícia / 15/04: retorno fictício",
        visita=datetime(2026, 5, 4),
        dias=30,
        proxima="=WORKDAY(W3,X3)",
    ),
    linha("BETA CORRETORA (GRUPO ALFA)", BETA, "Serra"),
    linha("GAMA CORRETORA", float(GAMA), "Vila Velha", {"Bradesco": "Cadastrado"}),
    linha("DELTA CORRETORA SEM CNPJ", None, "Cariacica"),
    linha("ALFA REPETIDA CORRETORA", float(ALFA), "Vitória"),
    linha("EPSILON CORRETORA", 12345678000100.0),
    linha(
        "ZETA CORRETORA",
        ZETA,
        status={"Zurich": "Status Fictício", "Mapfre": " não  APROVADO "},
        visita="ontem fictício",
        dias="trinta",
    ),
    linha(
        "Fulano Corretor Fictício",
        float(CPF),
        "Guarapari",
        {"Ezze": "Produtor"},
        654321.0,
        obs="observação fictícia sem data",
    ),
    linha("   ", None, "Linha só com cidade"),
    [None] * len(CABECALHO),
    [None] * len(CABECALHO),
]


def gerar(destino: Path = DESTINO) -> None:
    wb = Workbook()
    oficial = wb.active
    assert oficial is not None
    oficial.title = "OFICIAL"
    oficial.append(["BASE DE CORRETORES"])
    oficial.append(CABECALHO)
    for valores in LINHAS:
        oficial.append(valores)
    contatos = wb.create_sheet("CONTATOS")  # sem cabeçalho, como a real; 1 a 3 colunas
    contatos.append(["Alfa Corretora de Seguros Ltda", 27999990000.0, "Contato Fictício Um"])
    contatos.append(["Corretora Inexistente Fictícia", "(27) 3333-0000", "Contato Fictício Dois"])
    contatos.append(["Corretora Só Nome Fictícia"])
    contatos.append(["GAMA CORRETORA", 27988887777.0])
    inativar = wb.create_sheet("CORRETORES PARA INATIVAR")
    inativar.append(["Corretor", "Cnpj", "Motivo", "Cias", "Data o pedido"])
    inativar.append([None, None, None, "Mapfre"])  # só Cias: modelo vazio
    wb.save(destino)


if __name__ == "__main__":
    gerar()
