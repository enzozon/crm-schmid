"""Spec 067, parte 1. Todo HTML e todo nome aqui são fictícios."""

import time
from collections.abc import Iterable
from datetime import date
from decimal import Decimal

import pytest

from app.producao.importadores.consulta_expressa_html import COLUNAS, ler
from app.producao.importadores.modelos import ErroImportacao

SEGURADO = "Fulano Ficticio"


def linha(
    apolice: str = "100",
    item: str = "0",
    endosso: str = "0",
    liquido: str = "R$ 1.000,00",
    **outras: str,
) -> list[str]:
    celulas = dict(
        zip(
            COLUNAS,
            [
                "1",
                "Auto",
                apolice,
                item,
                endosso,
                "01/01/2027 a 01/01/2028",
                SEGURADO,
                "9",
                "15/12/2026",
                "4",
                liquido,
                "R$ 1.073,80",
                "",
            ],
            strict=True,
        )
    )
    celulas.update(outras)
    return list(celulas.values())


def tr(celulas: Iterable[str]) -> str:
    return "<tr>" + "".join(f"<td>{c}</td>" for c in celulas) + "</tr>"


def cabeca(codigo: str = "111") -> str:
    return (
        "<table>"
        + tr(["Corretor", f"{codigo} - Corretora Teste"])
        + tr(["Assessoria", "222 - Assessoria Teste"])
        + "</table>"
    )


def dados(*linhas: list[str], colunas: tuple[str, ...] = COLUNAS) -> str:
    return "<table>" + tr(colunas) + "".join(tr(x) for x in linhas) + "</table>"


def bloco(*linhas: list[str], codigo: str = "111") -> str:
    return cabeca(codigo) + dados(*linhas)


def pagina(*blocos: str) -> str:
    # tabela de leiaute por fora, com script, style e select, como no portal
    return (
        "<html><head><style>td{}</style><script>var t='<table>R$';</script></head><body>"
        "<table><tr><td><select><option>TODOS</option></select>"
        + "".join(blocos)
        + "</td></tr></table></body></html>"
    )


def test_le_linha_e_descarta_segurado() -> None:
    lida = ler(pagina(bloco(linha(liquido="R$ 1.234,56"))))
    (x,) = lida.linhas
    assert (x.corretor_codigo, x.corretor_nome) == ("111", "Corretora Teste")
    assert (x.apolice, x.item, x.endosso, x.emissao) == ("100", 0, 0, date(2026, 12, 15))
    assert x.liquido == lida.resumo.producao == Decimal("1234.56")
    assert x.fora is None
    assert SEGURADO not in repr(lida)


def test_regras_e_resumo() -> None:
    lida = ler(
        pagina(
            bloco(
                linha("1", "0", liquido="R$ 300,00"),  # frota: o 0 é a soma
                linha("1", "1", liquido="R$ 100,00"),
                linha("1", "2", liquido="R$ 200,00"),
                linha("2", endosso="3", liquido="-R$ 50,00"),
                linha("3", item="1", liquido="R$ 10,00"),  # item único conta
                linha("4", item="7", endosso="1", liquido="R$ -5,00"),  # endosso sem item 0
                linha("4", item="8", endosso="1", liquido="R$ 5,00"),
            ),
            bloco(linha(liquido="R$ 7,00"), codigo="0333"),
            bloco(linha(liquido="R$ 9,00"), codigo="444"),
        ),
        corretoras_fora=["333", "444"],
    )
    r = lida.resumo
    assert (r.soma_crua, r.frota, r.endosso, r.corretoras, r.producao) == tuple(
        map(Decimal, ("576.00", "300.00", "-50.00", "16.00", "310.00"))
    )
    assert len(lida.linhas) == 9


def test_bloco_sem_dado() -> None:
    lida = ler(pagina(bloco(["Não existem dados para a consulta"]), bloco(linha(), codigo="5")))
    assert len(lida.linhas) == 1
    assert ler(pagina(bloco(["Não existem"]))).resumo.producao == 0


ERROS = {
    "cabeçalho": (
        pagina(cabeca() + dados(linha(), colunas=(*COLUNAS[:-2], "Premio", "Total"))),
        "Cabeçalho diferente",
    ),
    "primeira coluna renomeada": (
        pagina(cabeca() + dados(linha(), colunas=("Companhia", *COLUNAS[1:]))),
        "fora de uma tabela",
    ),
    "primeira coluna renomeada, sinal solto": (
        pagina(
            bloco(linha("2")),
            dados(
                linha(liquido="- R$ 5,00", **{"Valor Prêmio Total": "- R$ 5,00"}),
                colunas=("Companhia", *COLUNAS[1:]),
            ),
        ),
        "fora de uma tabela",
    ),
    "texto solto em tabela": (
        pagina(bloco(linha()), "<table>R$ 500,00</table>"),
        "fora de uma tabela",
    ),
    "texto solto depois do bloco": (
        pagina(bloco(linha())).replace("</body>", "<div>R$ <b>500,00</b></div></body>"),
        "fora de uma tabela",
    ),
    "tabela dentro de célula de dados": (
        pagina(bloco(linha("100<table><tr><td>-7</td></tr></table>"))),
        "dentro da tabela de dados",
    ),
    "select sem fim": (pagina(bloco(linha()), "<select>", bloco(linha("2"))), "incompleta"),
    "repetida com zero à esquerda": (
        pagina(bloco(linha()), bloco(linha(), codigo="0111")),
        "repetida",
    ),
    "sem corretora": (pagina(dados(linha())), "sem corretora"),
    "segunda tabela sem corretora": (
        pagina(bloco(linha()) + dados(linha("2"))),
        "sem corretora",
    ),
    "corretora sem tabela": (pagina(cabeca() + bloco(linha())), "sem tabela de dados"),
    "última corretora sem tabela": (pagina(bloco(linha()), cabeca()), "sem tabela de dados"),
    "corretora ilegível": (pagina(cabeca("x") + dados(linha())), "código e nome"),
    "tabela só com cabeçalho": (pagina(bloco()), "sem linhas"),
    "coluna a menos": (pagina(bloco(linha()[:-1])), "colunas"),
    "coluna a mais": (pagina(bloco([*linha(), "x"])), "colunas"),
    "valor": (pagina(bloco(linha(liquido="R$ 1,234.56"))), "Valor inválido"),
    "valor vazio": (pagina(bloco(linha(liquido=""))), "Valor inválido"),
    "total": (pagina(bloco(linha(**{"Valor Prêmio Total": "?"}))), "Valor inválido"),
    "data": (pagina(bloco(linha(**{"Data de Emissão": "31/02/2026"}))), "Data"),
    "data curta": (pagina(bloco(linha(**{"Data de Emissão": "1/2/2026"}))), "Data"),
    "item": (pagina(bloco(linha(item=""))), "Item inválido"),
    "endosso": (pagina(bloco(linha(endosso="x"))), "Endosso inválido"),
    "apólice": (pagina(bloco(linha(""))), "em branco"),
    "sem bloco": (pagina(), "Nenhum bloco"),
    "repetida": (pagina(bloco(linha(), linha())), "repetida"),
    "repetida em outro bloco": (pagina(bloco(linha()), bloco(linha())), "repetida"),
    "cortada": (pagina(bloco(linha())).split("</table>")[0], "incompleta"),
    "cortada entre blocos": (bloco(linha()), "incompleta"),
}


@pytest.mark.parametrize(("html", "mensagem"), ERROS.values(), ids=ERROS.keys())
def test_recusa(html: str, mensagem: str) -> None:
    with pytest.raises(ErroImportacao, match=mensagem) as erro:
        ler(html)
    assert SEGURADO not in str(erro.value)


def test_frota_so_com_itens_soma_todos_e_avisa() -> None:
    lido = ler(pagina(bloco(linha(item="1"), linha(item="3", liquido="R$ 50,00"))))
    assert lido.resumo.producao == Decimal("1050.00")
    assert lido.resumo.frota == Decimal("0.00")
    assert lido.resumo.frotas_sem_item_0 == 1


def test_codigo_com_e_sem_zero_e_a_mesma_corretora() -> None:
    lido = ler(pagina(bloco(linha()), bloco(linha(item="1"), codigo="0111")))
    assert lido.resumo.frota == lido.resumo.producao == Decimal("1000.00")


def test_codigo_fora_vazio_nao_tira_ninguem() -> None:
    lido = ler(pagina(bloco(linha(), codigo="000")), corretoras_fora=["", " "])
    assert lido.resumo.producao == Decimal("1000.00")


def test_espaco_solto_nao_deixa_a_leitura_lenta() -> None:
    inicio = time.perf_counter()
    ler(pagina(bloco(linha())).replace("</body>", " " * 100_000 + "</body>"))
    assert time.perf_counter() - inicio < 5
