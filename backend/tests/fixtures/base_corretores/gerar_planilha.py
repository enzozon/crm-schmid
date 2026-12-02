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


DESTINO_CONSOLIDADA = Path(__file__).with_name("consolidada_ficticia.xlsx")
CAB_CONSOLIDADA = [
    "Nº", "Corretora", "CPF/CNPJ", "Tipo", "Situação na base", "Status na base", "Linha na base",
    "Observação", "Seguradora", "Assessoria", "Razão social", "Data Base", "Canal", "KAM",
    "Produtor",
]  # fmt: skip
OBS_DEDUZIDO = "Foi localizado um cadastro com nome semelhante, mas sem evidência suficiente."
FICT_A = gerar_cnpj("998877660001")
FICT_B = gerar_cnpj("887766550001")
FICT_C = gerar_cnpj("776655440001")


def mascarar(d: str) -> str:
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


def _lin(nome: str | None, doc: str | None, seg: str | None, tipo: str = "Pessoa Jurídica",
         obs: str | None = None) -> list[Any]:  # fmt: skip
    return [None, nome, doc, tipo, None, None, None, obs, seg] + [None] * 6


def gerar_consolidada(destino: Path = DESTINO_CONSOLIDADA) -> None:
    """Layout da planilha consolidada AXA/Excelsior/Pottencial (Q30), dados fictícios."""
    wb = Workbook()
    aba = wb.active
    assert aba is not None
    aba.title = "Vínculos por seguradora"
    aba.append(CAB_CONSOLIDADA)
    aba.append(_lin(NOME_ALFA, mascarar(ALFA), "AXA"))
    aba.append(_lin(NOME_ALFA, mascarar(ALFA), "Excelsior"))
    aba.append(_lin("GAMA CORRETORA", mascarar(GAMA), "Excelsior", obs=OBS_DEDUZIDO))
    aba.append(_lin("IOTA CORRETORA FICTICIA", mascarar(FICT_A), "Excelsior", "Não confirmado"))
    aba.append(_lin(None, None, None))  # linha em branco
    aba.append(CAB_CONSOLIDADA)  # cabeçalho repetido no meio
    aba.append(_lin("KAPPA CORRETORA FICTICIA", mascarar(FICT_B), "Potencial"))
    aba.append(_lin("LAMBDA CORRETORA FICTICIA", None, "Potencial"))
    aba.append(_lin("Fulano Corretor Fictício", mascarar(CPF), "Potencial", "Pessoa Física"))
    aba.append(_lin("MI CORRETORA FICTICIA", mascarar(FICT_C), "AXA"))
    wb.save(destino)


if __name__ == "__main__":
    gerar()
    gerar_consolidada()
