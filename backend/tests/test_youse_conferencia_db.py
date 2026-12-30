# ruff: noqa: F811, E402
"""Segundo cálculo da Youse (spec 055). Os resultados esperados foram escritos à mão."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from typing import Any

import pytest
from sqlalchemy import Engine, text

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.producao.youse_conferencia import conferir_mes
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401
from tests.youse_ficticio import NOV, OUT, mes, pacote

ROTA = "/producao/youse/conferencia"
SEM_DADO = ("sem_prova", "indicador_fora_dos_relatorios", None)

TOPO_VENDAS = (
    "Produto,Número da apólice,Tipo,Duração do contrato,Opção de parcelamento,"
    "Data de início da vigência,Data do fim da vigência,Valor da parcela,Valor total,"
    "Custos de impostos,Prêmio líquido,MESP\n"
)
TOPO_CANC = (
    "Número da apólice,Motivo do cancelamento,Data do cancelamento,Data da emissão,"
    "Meses da emissão,Valor total,Custos de impostos,Prêmio líquido\n"
)
# Três vendas novas (parcela 350,60; total 3.506,00; líquido 3.155,40) e uma renovação.
VENDAS = TOPO_VENDAS + (
    'auto,9001,Venda nova,12,10x,03/11/2026,03/11/2027,"R$ 100,10","R$ 1.001,00",'
    '"100,10","900,90","0,00"\n'
    'auto,9002,Venda nova,12,10x,10/11/2026,10/11/2027,"200,20","2.002,00",'
    '"200,20","1.801,80","0,00"\n'
    'auto,9003,Venda nova,12,10x,30/11/2026,30/11/2027,"50,30","503,00","50,30","452,70","0,00"\n'
    'auto,9004,Renovação,12,10x,15/11/2026,15/11/2027,"70,00","700,00","70,00","630,00","0,00"\n'
)
# Dois cancelamentos: a 9003, vendida no mês, e uma apólice antiga. Total 803,00.
CANC = TOPO_CANC + (
    '9003,Pedido,30/11/2026,30/11/2026,0,"503,00","50,30","452,70"\n'
    '8001,Pedido,12/11/2026,12/08/2026,3,"300,00","30,00","270,00"\n'
)


def linha(vendas: str = VENDAS, canc: str = CANC, **mudar: Any) -> dict[str, Any]:
    """O mês como vem do banco, com o indicador igual ao relatório."""
    v, c = vendas.encode(), canc.encode()
    return {
        "competencia": NOV,
        "periodo_fim": date(2026, 11, 30),
        "vendas_novas": Decimal("350.60"),
        "premio_emitido": Decimal("3506.00"),
        "premio_liquido": Decimal("3155.40"),
        "apolices_ativas": 11,
        "vendas_realizadas": 3,
        "cotacoes_realizadas": 20,
        "renovacoes": 1,
        "cancelamento_valor": Decimal("803.00"),
        "cancelamentos_qtd": 2,
        "vendas_guardado": True,
        "vendas_conteudo": v,
        "vendas_sha256": sha256(v).hexdigest(),
        "cancelamentos_guardado": True,
        "cancelamentos_conteudo": c,
        "cancelamentos_sha256": sha256(c).hexdigest(),
    } | mudar


def situacoes(mes: dict[str, Any]) -> dict[str, tuple[str, str | None, str | None]]:
    return {
        m.medida: (m.situacao, m.motivo, None if m.diferenca is None else str(m.diferenca))
        for m in conferir_mes(mes)
    }


def so(resultado: dict[str, Any], situacao: str) -> set[str]:
    return {medida for medida, r in resultado.items() if r[0] == situacao}


VENDA = {"vendas_novas", "premio_emitido", "premio_liquido", "vendas_realizadas"}
CANCELAMENTO = {"cancelamento_valor", "cancelamentos_qtd"}
NUNCA = {"apolices_ativas", "cotacoes_realizadas"}


def test_mes_que_confere() -> None:
    assert situacoes(linha()) == {
        "vendas_novas": ("confere", None, "0.00"),
        "premio_emitido": ("confere", None, "0.00"),
        "premio_liquido": ("confere", None, "0.00"),
        "vendas_realizadas": ("confere", None, "0"),
        "renovacoes": ("confere", None, "0"),
        "cancelamento_valor": ("confere", None, "0.00"),
        "cancelamentos_qtd": ("confere", None, "0"),
        "apolices_ativas": SEM_DADO,
        "cotacoes_realizadas": SEM_DADO,
    }


@pytest.mark.parametrize(
    ("publicado", "situacao"),
    [("3506.00", "confere"), ("3506.01", "diverge"), ("3505.99", "diverge"), ("3505", "diverge")],
)
def test_dinheiro_nao_tem_folga(publicado: str, situacao: str) -> None:
    r = situacoes(linha(premio_emitido=Decimal(publicado)))
    assert r["premio_emitido"][0] == situacao
    assert r["premio_liquido"][0] == "confere"


def test_quantidade_nao_tem_folga() -> None:
    r = situacoes(linha(renovacoes=0, cancelamentos_qtd=3))
    assert r["renovacoes"] == ("diverge", "linhas_fora_sem_explicacao", "1")
    assert r["cancelamentos_qtd"] == ("diverge", "diferente", "-1")


SEM_A_9003: dict[str, Any] = {
    "vendas_novas": Decimal("300.30"),
    "premio_emitido": Decimal("3003.00"),
    "premio_liquido": Decimal("2702.70"),
    "vendas_realizadas": 2,
}


def test_venda_cancelada_no_mes_fora_do_indicador_e_parcial() -> None:
    r = situacoes(linha(**SEM_A_9003))
    fora = "linhas_fora_do_indicador"
    assert r["vendas_novas"] == ("parcial", fora, "50.30")
    assert r["premio_emitido"] == ("parcial", fora, "503.00")
    assert r["premio_liquido"] == ("parcial", fora, "452.70")
    assert r["vendas_realizadas"] == ("parcial", fora, "1")
    assert so(r, "confere") == {"renovacoes"} | CANCELAMENTO


def test_cancelamento_fora_do_indicador_e_parcial() -> None:
    r = situacoes(linha(cancelamento_valor=Decimal("503.00"), cancelamentos_qtd=1))
    assert r["cancelamento_valor"] == ("parcial", "linhas_fora_do_indicador", "300.00")
    assert r["cancelamentos_qtd"] == ("parcial", "linhas_fora_do_indicador", "1")


@pytest.mark.parametrize(
    "mudar",
    [
        # a mesma linha tem que explicar as quatro medidas
        SEM_A_9003 | {"premio_liquido": Decimal("2702.69")},
        # falta a 9001, que não foi cancelada no mês
        {
            "vendas_novas": Decimal("250.50"),
            "premio_emitido": Decimal("2505.00"),
            "premio_liquido": Decimal("2254.50"),
            "vendas_realizadas": 2,
        },
    ],
    ids=["valor_nao_fecha", "venda_nao_cancelada"],
)
def test_linha_fora_sem_explicacao_diverge(mudar: dict[str, Any]) -> None:
    r = situacoes(linha(**mudar))
    assert so(r, "diverge") == VENDA
    assert {r[m][1] for m in VENDA} == {"linhas_fora_sem_explicacao"}


def test_linha_de_centavos_fora_aparece() -> None:
    canc = CANC + '8002,Pedido,13/11/2026,13/08/2026,3,"0,02","0,00","0,02"\n'
    r = situacoes(linha(canc=canc))
    assert r["cancelamento_valor"] == ("parcial", "linhas_fora_do_indicador", "0.02")
    assert r["cancelamentos_qtd"] == ("parcial", "linhas_fora_do_indicador", "1")


@pytest.mark.parametrize(
    ("contados", "valor", "situacao"),
    # 200 cancelamentos de 1,00 a 200,00, soma 20.100,00
    [
        (199, "20093.00", "parcial"),  # fora: o de 7,00
        (1, "7.00", "parcial"),  # fora: todos menos o de 7,00
        (199, "20099.50", "diverge"),  # nenhum vale 0,50
        (197, "20094.00", "diverge"),  # 1 + 2 + 3 explicaria, mas são 1.313.400 combinações
    ],
)
def test_muitas_linhas(contados: int, valor: str, situacao: str) -> None:
    canc = TOPO_CANC + "".join(
        f'{7000 + i},Pedido,12/11/2026,12/08/2026,3,"{i},00","0,00","{i},00"\n'
        for i in range(1, 201)
    )
    r = situacoes(linha(canc=canc, cancelamentos_qtd=contados, cancelamento_valor=Decimal(valor)))
    assert (r["cancelamentos_qtd"][0], r["cancelamento_valor"][0]) == (situacao, situacao)


@pytest.mark.parametrize(
    ("mudar", "motivo"),
    [
        ({"vendas_guardado": False, "vendas_conteudo": None}, "relatorio_ausente"),
        ({"vendas_conteudo": None}, "relatorio_excluido"),
        ({"vendas_conteudo": VENDAS.encode() + b"\n"}, "relatorio_alterado"),
        ({"vendas": "Nome,CPF\nPESSOA FICTICIA,000\n"}, "relatorio_ilegivel"),
        ({"vendas": "Nome,CPF\n"}, "relatorio_ilegivel"),
        ({"vendas": ""}, "relatorio_ilegivel"),
        ({"vendas": VENDAS.replace("2.002,00", "2002.00")}, "relatorio_ilegivel"),
        ({"vendas": VENDAS + "auto,9005\n"}, "relatorio_ilegivel"),
        # coluna repetida: valeria só a última
        ({"vendas": VENDAS.replace("Custos de impostos", "Valor total")}, "relatorio_ilegivel"),
        ({"vendas": VENDAS.replace("Tipo,", "Outro,")}, "relatorio_ilegivel"),
        ({"vendas": VENDAS + VENDAS.splitlines(True)[-1]}, "relatorio_ilegivel"),
        ({"vendas": VENDAS.replace("03/11/2026", "31/10/2026")}, "relatorio_de_outro_periodo"),
        ({"vendas": VENDAS.replace("30/11/2026", "01/12/2026")}, "relatorio_de_outro_periodo"),
    ],
)
def test_sem_o_relatorio_de_vendas_nao_ha_prova(mudar: dict[str, Any], motivo: str) -> None:
    r = situacoes(linha(**mudar))
    assert so(r, "sem_prova") == VENDA | {"renovacoes"} | NUNCA
    assert {r[m] for m in VENDA | {"renovacoes"}} == {("sem_prova", motivo, None)}
    assert so(r, "confere") == CANCELAMENTO


@pytest.mark.parametrize(
    ("canc", "motivo"),
    [
        (CANC + CANC.splitlines(True)[-1], "relatorio_ilegivel"),
        (CANC.replace("12/11/2026", "01/12/2026"), "relatorio_de_outro_periodo"),
    ],
    ids=["apolice_repetida", "depois_do_fim"],
)
def test_sem_o_relatorio_de_cancelamentos_nao_ha_prova(canc: str, motivo: str) -> None:
    r = situacoes(linha(canc=canc))
    assert {r[m] for m in CANCELAMENTO} == {("sem_prova", motivo, None)}
    assert so(r, "confere") == VENDA | {"renovacoes"}


@pytest.mark.parametrize(
    ("valor", "situacao"),
    # cancelamentos de 1, 2, 5 e 9 (soma 17), dois fora do indicador
    [("14.00", "parcial"), ("15.00", "diverge")],  # 1 + 2 explica 3; só 1 + 1 daria 2
)
def test_a_mesma_linha_nao_explica_duas_vezes(valor: str, situacao: str) -> None:
    canc = TOPO_CANC + "".join(
        f'{7000 + i},Pedido,12/11/2026,12/08/2026,3,"{i},00","0,00","{i},00"\n'
        for i in (1, 2, 5, 9)
    )
    r = situacoes(linha(canc=canc, cancelamentos_qtd=2, cancelamento_valor=Decimal(valor)))
    assert r["cancelamento_valor"][0] == situacao


def test_sem_cancelamentos_a_venda_fora_fica_sem_prova() -> None:
    """Sem o relatório não dá para saber se a venda que falta foi cancelada."""
    sem: dict[str, Any] = {"cancelamentos_conteudo": None}
    assert so(situacoes(linha(**sem)), "confere") == VENDA | {"renovacoes"}
    r = situacoes(linha(**sem, **SEM_A_9003))
    assert so(r, "sem_prova") == VENDA | CANCELAMENTO | NUNCA
    assert r["vendas_realizadas"] == ("sem_prova", "relatorio_excluido", "1")


def test_mes_sem_venda_confere_com_zero() -> None:
    zeros = dict.fromkeys(("vendas_novas", "premio_emitido", "premio_liquido"), Decimal("0.00"))
    zeros |= {"cancelamento_valor": Decimal("0.00")}
    contagens = dict.fromkeys(("vendas_realizadas", "renovacoes", "cancelamentos_qtd"), 0)
    mes = linha(TOPO_VENDAS, TOPO_CANC, **zeros, **contagens)
    assert so(situacoes(mes), "confere") == VENDA | {"renovacoes"} | CANCELAMENTO
    r = situacoes(mes | {"premio_emitido": Decimal("0.01")})
    assert r["premio_emitido"] == ("diverge", "diferente", "-0.01")


# --- pela API, com o banco e a RLS ---


def importar(cliente: Any, dados: bytes) -> None:
    r = cliente.post("/producao/youse/coletas", files={"arquivo": ("youse.zip", dados)})
    assert r.status_code == 200, r.text


def consultar(cliente: Any) -> list[dict[str, Any]]:
    r = cliente.get(ROTA)
    assert r.status_code == 200, r.text
    assert "9000000000001" not in r.text  # a apólice de `youse_ficticio`
    corpo: list[dict[str, Any]] = r.json()
    return corpo


def medida(mes: dict[str, Any], nome: str) -> dict[str, Any]:
    achada: dict[str, Any] = next(m for m in mes["medidas"] if m["medida"] == nome)
    return achada


def test_api_confere_e_um_real_alterado_diverge(time_a: Time, owner_engine: Engine) -> None:
    gestor = time_a.cliente("gestor")
    importar(gestor, pacote(mes(OUT, 1000), mes(NOV, 2000)))
    # substituído e prévia não entram: só o ativo de cada mês
    importar(gestor, pacote(mes(NOV, 5000, confere=False), idade=30))
    outubro, novembro = consultar(gestor)
    assert (outubro["competencia"], novembro["competencia"]) == ("2026-10-01", "2026-11-01")
    for m in (outubro, novembro):
        assert {x["medida"] for x in m["medidas"] if x["situacao"] == "sem_prova"} == NUNCA
        assert {x["situacao"] for x in m["medidas"]} == {"confere", "sem_prova"}
    assert medida(novembro, "premio_emitido") == {
        "medida": "premio_emitido",
        "situacao": "confere",
        "motivo": None,
        "publicado": "2000.00",
        "refeito": "2000.00",
        "diferenca": "0.00",
    }

    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE producao_youse_mensal SET premio_emitido = premio_emitido + 1"
                " WHERE competencia = '2026-11-01' AND situacao = 'ativo'"
            )
        )
    outubro, novembro = consultar(gestor)
    alterada = medida(novembro, "premio_emitido")
    assert (alterada["situacao"], alterada["diferenca"]) == ("diverge", "-1.00")
    assert [x["medida"] for x in novembro["medidas"] if x["situacao"] == "diverge"] == [
        "premio_emitido"
    ]
    assert medida(outubro, "premio_emitido")["situacao"] == "confere"


def test_api_relatorio_excluido_e_sem_prova(time_a: Time, owner_engine: Engine) -> None:
    gestor = time_a.cliente("gestor")
    importar(gestor, pacote(mes(date(2020, 11, 1), 700), idade=6 * 365 * 24 * 60))
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE producao_youse_relatorios SET conteudo = NULL"))
    (novembro,) = consultar(gestor)
    assert datetime.fromisoformat(novembro["coletado_em"]) < datetime.now(UTC)
    assert {x["situacao"] for x in novembro["medidas"]} == {"sem_prova"}
    assert medida(novembro, "premio_emitido") == {
        "medida": "premio_emitido",
        "situacao": "sem_prova",
        "motivo": "relatorio_excluido",
        "publicado": "700.00",
        "refeito": None,
        "diferenca": None,
    }


@pytest.mark.parametrize("papel", ["comercial", "administrativo"])
def test_api_so_gestor(time_a: Time, owner_engine: Engine, papel: str) -> None:
    importar(time_a.cliente("gestor"), pacote(mes(NOV)))
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE usuarios SET papel = :p WHERE id = :u"),
            {"p": papel, "u": time_a.ids["davi"]},
        )
    assert time_a.cliente("davi").get(ROTA).status_code == 403


def test_api_isolamento_entre_tenants(time_a: Time, time_b: Time) -> None:
    importar(time_a.cliente("gestor"), pacote(mes(NOV)))
    assert consultar(time_b.cliente("gestor")) == []
    assert len(consultar(time_a.cliente("gestor"))) == 1


def test_previa_mais_nova_sinaliza_o_ativo_sem_mudar_seu_valor(time_a: Time) -> None:
    gestor = time_a.cliente("editor")

    def importar(idade: int, *, confere: bool) -> None:
        resposta = gestor.post(
            "/producao/youse/coletas",
            files={"arquivo": ("youse.zip", pacote(mes(NOV, confere=confere), idade=idade))},
        )
        assert resposta.status_code == 200, resposta.text

    def ler() -> tuple[dict[str, Any], dict[str, Any]]:
        params = {"mes": str(NOV)}
        return tuple(
            next(
                s
                for s in gestor.get(rota, params=params).json()["seguradoras"]
                if s["seguradora"] == "youse"
            )
            for rota in ("/producao/conferencia", "/producao/fechamento")
        )

    importar(60, confere=True)
    importar(90, confere=False)
    antes, fechamento = ler()
    assert antes["estado"] != "nao_bate"
    marca = gestor.post(
        "/producao/fechamento/marcas",
        json={"mes": str(NOV), "seguradora": "youse", "versao": fechamento["versao"]},
    )
    assert marca.status_code == 200, marca.text

    importar(30, confere=False)
    depois, fechamento = ler()
    assert (depois["estado"], depois["motivo"]) == ("nao_bate", "previa_nao_confere")
    assert depois["crm"] == antes["crm"]
    assert fechamento["segunda_fonte"]["motivo"] == "previa_nao_confere"
    assert fechamento["marca"]["mudou"] is True
    marca = gestor.post(
        "/producao/fechamento/marcas",
        json={"mes": str(NOV), "seguradora": "youse", "versao": fechamento["versao"]},
    )
    assert marca.status_code == 409
