"""Rotas de leitura da produção da Ezze (spec 060, parte 6). Só dado fictício."""

import json
import os
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, text

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.ezze import gravar as gravador
from app.ezze import rotas
from app.ezze.valor import ClassificacaoRamo, liquido_endosso
from tests.conftest import criar_inquilino, criar_usuario, logar, novo_cliente
from tests.test_carteira_db import inserir_corretor

A, B = "9001", "9002"
PF = "pf-0123456789ab"
CNPJ = "11222333000181"
AP1, AP2, AP3 = "10000000000000001", "10000000000000002", "10000000000000003"
NOV = "2026-11-01"
# o 5º dia útil de dezembro de 2026 é o dia 7; o de janeiro de 2027, o dia 8 (dia 1º é feriado)
Gravar = Callable[..., None]
Ler = Callable[..., dict[str, Any]]


@pytest.fixture(autouse=True)
def hoje(monkeypatch: pytest.MonkeyPatch) -> Callable[[date], None]:
    def mudar(dia: date) -> None:
        monkeypatch.setattr(rotas, "_hoje", lambda: dia)

    mudar(date(2026, 12, 20))
    return mudar


def ap(numero: str, *endossos: tuple[str, int], codigo: str | None = A, **mudar: Any) -> Any:
    """Uma versão inteira da apólice; cada endosso é (emissão, centavos), numerado na ordem."""
    return numero, {
        "produto": "Produto Fictício",
        "ramo": "Ramo Fictício",
        "emissao": endossos[0][0],
        "emissao_lista": endossos[0][0],
        "vigencia_ini": "2026-01-01",
        "vigencia_fim": "2027-01-01",
        "status": "Emitida",
        "forma_pagamento": "Boleto",
        "valor_total_centavos": sum(v for _, v in endossos),
        "valor_detalhe_informativo_centavos": None,
        "corretor_codigo": codigo,
        "corretor_id": None,
        "comissao_pct": None,
        "comissoes": [],
        "listada_em": [codigo or A],
        "na_lista": True,
        "a_conferir": [] if codigo else ["lider"],
        "endossos": {
            str(i): {
                "tipo": "Apólice",
                "emissao": emissao,
                "valor_total_centavos": valor,
                "situacao_parcela": "Pendente",
                "diverge": False,
                "parcelas": {1: {"vencimento": emissao, "valor_centavos": valor, "status": "Paga"}},
            }
            for i, (emissao, valor) in enumerate(endossos)
        },
    } | mudar


def inserir_coleta(
    engine: Engine,
    dono: uuid.UUID,
    quando: str,
    *versoes: Any,
    situacao: str = "ok",
    falha: str | None = None,
    periodo_fim: str | None = None,
) -> None:
    """Uma coleta e as versões que ela viu; o período é o do leitor (do mês anterior até o dia).

    `periodo_fim` troca o fim do período.
    """
    if len(quando) == 10:
        quando += "T12:30:00-03:00"
    dia = date.fromisoformat(quando[:10])
    with engine.begin() as conn:
        coleta = conn.execute(
            text(
                "INSERT INTO ezze_coletas (tenant_id, sha256, coletada_em, periodo_ini,"
                " periodo_fim, situacao, falha, contagens)"
                " VALUES (:t, :sha, :em, :ini, :fim, :s, :f, '{}') RETURNING id"
            ),
            {
                "t": dono,
                "sha": uuid.uuid4().hex * 2,
                "em": quando,
                "ini": (dia.replace(day=1) - timedelta(1)).replace(day=1),
                "fim": periodo_fim or dia,
                "s": situacao,
                "f": falha,
            },
        ).scalar_one()
        gravador._inserir_versoes(conn, dono, coleta, dict(versoes))


@pytest.fixture
def gravar(owner_engine: Engine, tenant: uuid.UUID) -> Gravar:
    def gravar(quando: str, *versoes: Any, dono: uuid.UUID = tenant, **opcoes: Any) -> None:
        inserir_coleta(owner_engine, dono, quando, *versoes, **opcoes)

    return gravar


@pytest.fixture
def cliente(owner_engine: Engine, tenant: uuid.UUID) -> Any:
    criar_usuario(owner_engine, tenant, "gestora@exemplo.test", "gestor")
    return logar(novo_cliente(), "gestora@exemplo.test")


def _get(cliente: Any, url: str) -> dict[str, Any]:
    r = cliente.get(url)
    assert r.status_code == 200, r.text
    assert "pf-" not in r.text and CNPJ not in r.text
    corpo: dict[str, Any] = r.json()
    return corpo


@pytest.fixture
def ler(cliente: Any) -> Ler:
    def ler(ano: int = 2026) -> dict[str, Any]:
        return _get(cliente, f"/producao/ezze?ano={ano}")

    return ler


@pytest.fixture
def apolices(cliente: Any) -> Ler:
    def apolices(mes: str = "2026-11", **q: Any) -> dict[str, Any]:
        filtros = "".join(f"&{k}={v}" for k, v in q.items())
        return _get(cliente, f"/producao/ezze/apolices?mes={mes}{filtros}")

    return apolices


@pytest.fixture
def corretora(owner_engine: Engine, tenant: uuid.UUID) -> Callable[..., uuid.UUID]:
    dono = criar_usuario(owner_engine, tenant, "dona@exemplo.test", "comercial")

    def criar(nome: str, documento: str = CNPJ) -> uuid.UUID:
        with owner_engine.begin() as conn:
            return inserir_corretor(
                conn, tenant, dono, "", tipo="pj", documento=documento, nome=nome
            )

    return criar


def n(
    endossos: int,
    apolices: int,
    valor: int,
    liquido: int | None = None,
    classe: ClassificacaoRamo = "com_iof",
) -> dict[str, int]:
    return {
        "endossos": endossos,
        "apolices": apolices,
        "valor_total_centavos": valor,
        "liquido_centavos": liquido_endosso(valor, classe) if liquido is None else liquido,
    }


def numeros(linha: dict[str, Any]) -> tuple[Any, Any, Any]:
    return linha["atual"], linha["fechado"], linha["ajuste"]


def mes_de(corpo: dict[str, Any], mes: str = NOV) -> dict[str, Any]:
    [achado] = [m for m in corpo["meses"] if m["mes"] == mes]
    return dict(achado)


@pytest.mark.parametrize("url", ["/producao/ezze?ano=2026", "/producao/ezze/apolices?mes=2026-11"])
def test_so_o_gestor_le(url: str, owner_engine: Engine, tenant: uuid.UUID, corretora: Any) -> None:
    assert novo_cliente().get(url).status_code == 401
    for papel in ("administrativo", "comercial", "corretor"):
        email = f"{papel}@exemplo.test"
        dela = corretora("Corretora Inventada") if papel == "corretor" else None
        with owner_engine.begin() as conn:  # sem parceria ativa o corretor nem entra
            conn.execute(text("UPDATE corretores SET etapa = 'ativo', susep = 'SUSEP-FICT'"))
        criar_usuario(owner_engine, tenant, email, papel, corretor_id=dela)
        assert logar(novo_cliente(), email).get(url).status_code == 403, papel


def test_sem_coleta_e_vazio_e_outro_tenant_nao_aparece(
    gravar: Gravar, ler: Ler, apolices: Ler, owner_engine: Engine
) -> None:
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    gravar("2026-12-02", ap(AP1, ("2026-11-10", 300)), dono=outro)
    assert ler() == {
        "ano": 2026,
        "dados_em": None,
        "ultima_coleta": None,
        "cotador_em": None,
        "meses": [],
    }
    assert apolices() == {"total": 0, "pagina": 1, "por_pagina": 50, "apolices": []}


def test_cada_endosso_conta_no_mes_da_sua_emissao(gravar: Gravar, ler: Ler) -> None:
    gravar(
        "2026-12-02",
        ap(AP1, ("2026-11-10", 300), ("2026-11-20", 50), ("2026-12-01", 7)),
        ap(AP2, ("2026-11-11", -80)),  # estorno
    )
    corpo = ler()
    assert numeros(mes_de(corpo)) == (n(3, 2, 270, 251), n(3, 2, 270, 251), n(0, 0, 0))
    assert numeros(mes_de(corpo, "2026-12-01")) == (n(1, 1, 7), None, None)


def test_mes_aberto_nao_tem_fechado_nem_ajuste(gravar: Gravar, ler: Ler, hoje: Any) -> None:
    gravar("2026-12-02", ap(AP1, ("2026-11-10", 300)))
    hoje(date(2026, 12, 7))
    mes = mes_de(ler())
    assert (mes["aberto"], mes["fechado_em"], numeros(mes)) == (
        True,
        None,
        (n(1, 1, 300), None, None),
    )
    hoje(date(2026, 12, 8))
    mes = mes_de(ler())
    assert (mes["aberto"], mes["fechado_depois_do_prazo"]) == (False, False)
    assert numeros(mes) == (n(1, 1, 300), n(1, 1, 300), n(0, 0, 0))


def test_fechado_no_prazo_e_a_ultima_ok_com_a_foto_e_o_ajuste(gravar: Gravar, ler: Ler) -> None:
    gravar("2026-12-02", ap(AP1, ("2026-11-10", 300)), ap(AP2, ("2026-11-11", 200), codigo=B))
    # só AP1 mudou na que fecha: AP2 vem da coleta anterior. 22h em São Paulo já é dia 8 em UTC
    gravar("2026-12-07T22:00:00-03:00", ap(AP1, ("2026-11-10", 400)))
    gravar("2026-12-08T00:10:00-03:00", ap(AP1, ("2026-11-10", 100)), ap(AP3, ("2026-11-12", 500)))
    mes = mes_de(ler())
    assert datetime.fromisoformat(mes["fechado_em"]) == datetime.fromisoformat(
        "2026-12-07T22:00:00-03:00"
    )
    assert mes["fechado_depois_do_prazo"] is False
    assert numeros(mes) == (n(3, 3, 800, 745), n(2, 2, 600, 559), n(1, 1, 200, 186))
    assert {s["codigo"]: numeros(s) for s in mes["sem_corretora"]} == {
        A: (n(2, 2, 600, 559), n(1, 1, 400, 373), n(1, 1, 200, 186)),
        B: (n(1, 1, 200), n(1, 1, 200), n(0, 0, 0)),
    }


def test_fechado_depois_do_prazo_e_a_primeira_ok(gravar: Gravar, ler: Ler) -> None:
    gravar("2026-12-03", situacao="falha", falha="erro_portal")
    gravar("2026-12-04", ap(AP1, ("2026-11-10", 100)), situacao="incompleta")
    gravar("2026-12-10", ap(AP1, ("2026-11-10", 300)))
    gravar("2026-12-11", ap(AP1, ("2026-11-10", 450)))
    mes = mes_de(ler())
    assert mes["fechado_em"].startswith("2026-12-10") and mes["fechado_depois_do_prazo"] is True
    assert numeros(mes) == (n(1, 1, 450), n(1, 1, 300), n(0, 0, 150))


@pytest.mark.parametrize(
    ("quando", "situacao"), [("2026-11-30", "ok"), ("2026-12-02", "incompleta")]
)
def test_meio_do_mes_e_incompleta_nao_fecham(
    quando: str, situacao: str, gravar: Gravar, ler: Ler
) -> None:
    gravar(quando, ap(AP1, ("2026-11-10", 300)), situacao=situacao)
    mes = mes_de(ler())
    assert (mes["aberto"], mes["fechado_em"], mes["fechado_depois_do_prazo"]) == (
        False,
        None,
        False,
    )
    assert numeros(mes) == (n(1, 1, 300), None, None)
    assert numeros(mes["sem_corretora"][0]) == (n(1, 1, 300), None, None)
    assert mes["dados_em"].startswith(quando)


def test_periodo_que_para_no_meio_do_mes_nao_fecha(gravar: Gravar, ler: Ler) -> None:
    gravar("2026-12-02", ap(AP1, ("2026-11-10", 300)), periodo_fim="2026-11-15")
    mes = mes_de(ler())
    assert (mes["fechado_em"], numeros(mes)) == (None, (n(1, 1, 300), None, None))


def test_ok_do_dia_primeiro_fecha_o_mes(gravar: Gravar, ler: Ler) -> None:
    gravar("2026-12-01", ap(AP1, ("2026-11-10", 300)))
    mes = mes_de(ler())
    assert mes["fechado_em"].startswith("2026-12-01")
    assert numeros(mes) == (n(1, 1, 300), n(1, 1, 300), n(0, 0, 0))


def test_endosso_novo_em_apolice_antiga_vira_ajuste_e_mes_sem_coleta_aparece(
    gravar: Gravar, ler: Ler
) -> None:
    gravar("2026-12-02", ap(AP1, ("2026-11-10", 300)))
    # o rodízio trouxe endossos anteriores ao período: um de novembro e um de agosto
    gravar(
        "2027-01-15",
        ap(AP1, ("2026-11-10", 300), ("2026-11-25", 40), ("2026-08-05", 9)),
    )
    corpo = ler()
    assert numeros(mes_de(corpo)) == (n(2, 1, 340, 316), n(1, 1, 300), n(1, 0, 40))
    agosto = mes_de(corpo, "2026-08-01")
    assert (agosto["dados_em"], agosto["fechado_em"]) == (None, None)
    assert numeros(agosto) == (n(1, 1, 9), None, None)
    assert [m["mes"] for m in corpo["meses"]] == ["2026-08-01", NOV, "2026-12-01"]


def test_endosso_que_sumiu_da_versao_nova_nao_conta(gravar: Gravar, ler: Ler) -> None:
    gravar("2026-12-02", ap(AP1, ("2026-11-10", 300), ("2026-11-20", 50)))
    gravar("2026-12-10", ap(AP1, ("2026-11-10", 300)))
    assert numeros(mes_de(ler())) == (n(1, 1, 300), n(2, 1, 350, 326), n(-1, 0, -50))


def test_troca_de_lider_nao_altera_o_total(gravar: Gravar, ler: Ler, corretora: Any) -> None:
    velha, nova = corretora("Corretora Velha"), corretora("Corretora Nova", "11444777000161")
    gravar("2026-12-02", ap(AP1, ("2026-11-10", 300), corretor_id=velha))
    gravar("2026-12-10", ap(AP1, ("2026-11-10", 300), codigo=B, corretor_id=nova))
    mes = mes_de(ler())
    [linha] = mes["corretoras"]
    assert (linha["corretor_id"], linha["nome"]) == (str(nova), "Corretora Nova")
    assert numeros(linha) == numeros(mes) == (n(1, 1, 300), n(1, 1, 300), n(0, 0, 0))


def test_grupos_somam_o_total(
    gravar: Gravar, ler: Ler, corretora: Any, owner_engine: Engine
) -> None:
    ligada = corretora("Fulana Inventada 52998224725")
    some = corretora("Nome Que Some", "11444777000161")
    gravar(
        "2026-12-02",
        ap(AP1, ("2026-11-10", 100), corretor_id=ligada),
        ap(AP2, ("2026-11-10", 20), codigo=PF, corretor_id=some),
        ap(AP3, ("2026-11-10", 3), codigo=None),
    )
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET anonimizado_em = now() WHERE id = :id"), {"id": some}
        )
    corpo = ler()
    mes = mes_de(corpo)
    [linha] = mes["corretoras"]
    assert linha["nome"].startswith("Fulana Inventada") and "52998224725" not in linha["nome"]
    [sem] = mes["sem_corretora"]
    assert (sem["codigo"], sem["codigo_pf"], sem["atual"]) == (None, True, n(1, 1, 20))
    assert mes["lider_a_conferir"]["atual"] == n(1, 1, 3)
    assert mes["atual"] == n(3, 3, 123, 115)
    assert mes["apolices_a_conferir"] == 1
    assert "Nome Que Some" not in json.dumps(corpo) and str(some) not in json.dumps(corpo)


def test_marcas_e_datas_do_mes(gravar: Gravar, ler: Ler) -> None:
    numero, versao = ap(AP1, ("2026-11-10", 300), na_lista=False)
    versao["endossos"]["0"]["diverge"] = True
    gravar("2026-12-02", (numero, versao))
    gravar("2026-12-03", situacao="incompleta")
    gravar("2026-12-04", situacao="falha", falha="portal_vazio")
    corpo = ler()
    assert corpo["dados_em"].startswith("2026-12-03")
    ultima = corpo["ultima_coleta"]
    assert ultima.pop("coletada_em").startswith("2026-12-04")
    assert ultima == {"situacao": "falha", "falha": "portal_vazio"}
    mes = mes_de(corpo)
    assert mes["dados_em"].startswith("2026-12-03")
    assert (mes["endossos_divergentes"], mes["apolices_fora_da_lista"]) == (1, 1)
    assert mes["atual"] == n(1, 1, 300)


def test_virada_de_ano(gravar: Gravar, ler: Ler, hoje: Any) -> None:
    gravar("2027-01-08", ap(AP1, ("2026-12-10", 300)), ap(AP2, ("2027-01-02", 100)))
    gravar("2027-01-11", ap(AP1, ("2026-12-10", 400)))
    hoje(date(2027, 1, 8))
    assert mes_de(ler(), "2026-12-01")["aberto"] is True
    hoje(date(2027, 1, 11))
    mes = mes_de(ler(), "2026-12-01")
    assert mes["fechado_depois_do_prazo"] is False
    assert numeros(mes) == (n(1, 1, 400), n(1, 1, 300), n(0, 0, 100, 94))
    [jan] = ler(2027)["meses"]
    assert (jan["mes"], jan["aberto"], jan["atual"]) == ("2027-01-01", True, n(1, 1, 100))


def test_apolices_do_mes_com_endossos_e_parcelas(gravar: Gravar, apolices: Ler) -> None:
    gravar("2026-12-02", ap(AP1, ("2026-11-10", 1)), ap(AP2, ("2026-12-01", 5)))
    gravar("2026-12-03", ap(AP1, ("2026-10-01", 100), ("2026-11-10", 300), codigo=PF))
    corpo = apolices()
    [linha] = corpo["apolices"]
    assert (corpo["total"], linha["numero"], linha["codigo"], linha["codigo_pf"]) == (
        1,
        AP1,
        None,
        True,
    )
    assert [(e["endosso"], e["valor_total_centavos"], e["no_mes"]) for e in linha["endossos"]] == [
        ("0", 100, False),
        ("1", 300, True),
    ]
    assert linha["endossos"][1]["parcelas"] == [
        {"parcela": 1, "vencimento": "2026-11-10", "valor_centavos": 300, "status": "Paga"}
    ]


def test_apolices_paginadas_e_filtradas(
    gravar: Gravar, apolices: Ler, corretora: Any, cliente: Any
) -> None:
    c = corretora("Corretora Inventada")
    muitas = [ap(f"{i:017}", ("2026-11-10", i), corretor_id=c) for i in range(1, 52)]
    gravar(
        "2026-12-02",
        *muitas,
        ap(AP2, ("2026-11-10", 1), codigo=B),
        ap(AP3, ("2026-11-30", 1), codigo=None),
    )
    um, dois = apolices(), apolices(pagina=2)
    assert (um["total"], len(um["apolices"]), len(dois["apolices"])) == (53, 50, 3)
    vistos = [a["numero"] for a in um["apolices"] + dois["apolices"]]
    assert vistos == sorted(set(vistos))
    assert apolices(pagina=3) == {"total": 53, "pagina": 3, "por_pagina": 50, "apolices": []}
    dela = apolices(corretor_id=c)
    assert dela["total"] == 51 and dela["apolices"][0]["corretora"] == "Corretora Inventada"
    assert [a["numero"] for a in apolices(grupo="sem_corretora")["apolices"]] == [AP2]
    assert [a["numero"] for a in apolices(grupo="lider_a_conferir")["apolices"]] == [AP3]
    url = f"/producao/ezze/apolices?mes=2026-11&corretor_id={c}&grupo=sem_corretora"
    assert cliente.get(url).status_code == 422
    assert cliente.get("/producao/ezze/apolices?mes=2026-13").status_code == 422


def test_apolices_mascaram_o_cpf_do_nome_de_mei(
    gravar: Gravar, apolices: Ler, corretora: Any
) -> None:
    ligada = corretora("Fulana Inventada 52998224725")
    gravar("2026-12-02", ap(AP1, ("2026-11-10", 100), corretor_id=ligada))
    [linha] = apolices()["apolices"]
    assert linha["corretora"].startswith("Fulana Inventada")
    assert "52998224725" not in json.dumps(linha)


def test_apolice_de_corretora_anonimizada_vem_sem_corretora(
    gravar: Gravar, apolices: Ler, corretora: Any, owner_engine: Engine
) -> None:
    some = corretora("Nome Que Some")
    gravar("2026-12-02", ap(AP1, ("2026-11-10", 100), corretor_id=some))
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET anonimizado_em = now() WHERE id = :id"), {"id": some}
        )
    [linha] = apolices(grupo="sem_corretora")["apolices"]
    assert (linha["numero"], linha["corretor_id"], linha["corretora"]) == (AP1, None, None)


def test_apolice_que_perdeu_o_endosso_do_mes_sai_da_lista(gravar: Gravar, apolices: Ler) -> None:
    gravar("2026-12-02", ap(AP1, ("2026-10-01", 100), ("2026-11-10", 300)))
    gravar("2026-12-10", ap(AP1, ("2026-10-01", 100)))
    assert apolices() == {"total": 0, "pagina": 1, "por_pagina": 50, "apolices": []}


def test_liquido_arredondado_por_endosso_restituicao_e_garantia_sem_iof(
    gravar: Gravar, ler: Ler
) -> None:
    # dois endossos de 1000: cada um dá 931 -> soma 1862 (somar antes daria 2000 / 1.0738 = 1863)
    # restituição negativa de -50 arredonda meio para longe do zero (-47)
    num_rest, versao_rest = ap(
        AP2,
        ("2026-11-10", 1000),
        ("2026-11-15", -50),
        ramo="ATIVIDADES",
        codigo=B,
    )
    versao_rest["endossos"]["1"]["tipo"] = "Restituição"
    gravar(
        "2026-12-02",
        ap(AP1, ("2026-11-10", 1000), ("2026-11-20", 1000), ramo="Patrimonial"),
        (num_rest, versao_rest),
        ap(AP3, ("2026-11-12", 10738), ramo="Seguro Garantia", codigo=None),
    )
    mes = mes_de(ler())
    assert mes["transporte"] is None
    assert mes["a_parte"] is None
    # AP1: 1862; AP2: 931 - 47 = 884; AP3 (garantia): 10738 -> total líquido 13484
    assert mes["atual"] == n(5, 3, 13688, 13484)
    assert mes["lider_a_conferir"]["atual"] == n(1, 1, 10738, 10738)
    por_codigo = {s["codigo"]: s["atual"] for s in mes["sem_corretora"]}
    assert por_codigo == {
        A: n(2, 1, 2000, 1862),
        B: n(2, 1, 950, 884),
    }


def test_transporte_e_a_parte_fora_do_total_com_fechado_ajuste_e_contagens(
    gravar: Gravar, ler: Ler, corretora: Any
) -> None:
    c = corretora("Corretora Inventada")
    num_tr, tr_fechada = ap(
        "10000000000000010",
        ("2026-11-10", 5000),
        ramo="R.C. Trans. Desvio de Carga - RC-DC",
        corretor_id=c,
        na_lista=False,
        a_conferir=["status_desconhecido"],
    )
    tr_fechada["endossos"]["0"]["diverge"] = True
    num_vd, vd_fechada = ap(
        "10000000000000011",
        ("2026-11-11", 2000),
        ramo="Vida em Grupo",
        codigo=B,
        na_lista=False,
    )
    vd_fechada["endossos"]["0"]["diverge"] = True
    gravar(
        "2026-12-02",
        ap(AP1, ("2026-11-10", 10738), ramo="Patrimonial", corretor_id=c),
        ap(AP2, ("2026-11-10", 500), ramo="Rural", codigo=B),
        ap(AP3, ("2026-11-10", 10738), ramo="Seguro Garantia", codigo=None),
        (num_tr, tr_fechada),
        (num_vd, vd_fechada),
    )
    # após o fechamento: ajuste em transporte e em vida, além de um novo endosso de garantia
    _, tr_atual = ap(
        "10000000000000010",
        ("2026-11-10", 5000),
        ("2026-11-25", 1000),
        ramo="R.C. Trans. Desvio de Carga - RC-DC",
        corretor_id=c,
        na_lista=False,
        a_conferir=["status_desconhecido"],
    )
    tr_atual["endossos"]["0"]["diverge"] = True
    gravar(
        "2026-12-10",
        ap(AP3, ("2026-11-10", 10738), ("2026-11-20", 2000), ramo="Seguro Garantia", codigo=None),
        (num_tr, tr_atual),
        ap(
            "10000000000000011",
            ("2026-11-11", 2000),
            ("2026-11-28", 300),
            ramo="Habitacional",
            codigo=B,
        ),
    )
    mes = mes_de(ler())
    # total e grupos contam apenas com_iof e sem_iof, somando exatamente
    esperado_atual = n(4, 3, 23976, 23238)
    esperado_fechado = n(3, 3, 21976, 21238)
    esperado_ajuste = n(1, 0, 2000, 2000)
    assert numeros(mes) == (esperado_atual, esperado_fechado, esperado_ajuste)
    # os três grupos somam o total em atual, fechado e ajuste
    for campo in ("atual", "fechado", "ajuste"):
        linhas = [*mes["corretoras"], *mes["sem_corretora"], mes["lider_a_conferir"]]
        assert mes[campo] == {
            k: sum(linha[campo][k] for linha in linhas)
            for k in ("endossos", "apolices", "valor_total_centavos", "liquido_centavos")
        }
    # transporte e à parte ficam separados com liquido_centavos == 0
    assert numeros(mes["transporte"]) == (
        n(2, 1, 6000, 0),
        n(1, 1, 5000, 0),
        n(1, 0, 1000, 0),
    )
    assert numeros(mes["a_parte"]) == (
        n(2, 1, 2300, 0),
        n(1, 1, 2000, 0),
        n(1, 0, 300, 0),
    )
    # contagens excluem transporte e à parte (só AP3 tem líder a conferir)
    assert (
        mes["endossos_divergentes"],
        mes["apolices_a_conferir"],
        mes["apolices_fora_da_lista"],
    ) == (0, 1, 0)


def test_troca_de_ramo_transporte_e_automovel_fica_no_ajuste(gravar: Gravar, ler: Ler) -> None:
    transporte, auto = "R.C. Trans. Rodoviário Carga - RCTR-C", "AUTOMÓVEL"
    d1, d2 = ("2026-11-10", 10738), ("2026-11-10", 21476)
    gravar("2026-12-02", ap(AP1, d1, ramo=transporte), ap(AP2, d2, ramo=auto, codigo=B))
    gravar("2026-12-20", ap(AP1, d1, ramo=auto), ap(AP2, d2, ramo=transporte, codigo=B))
    mes = mes_de(ler())
    assert numeros(mes) == (
        n(1, 1, 10738, 10000),
        n(1, 1, 21476, 20000),
        n(0, 0, -10738, -10000),
    )
    assert numeros(mes["transporte"]) == (
        n(1, 1, 21476, 0),
        n(1, 1, 10738, 0),
        n(0, 0, 10738, 0),
    )
    assert {s["codigo"]: numeros(s) for s in mes["sem_corretora"]} == {
        A: (n(1, 1, 10738, 10000), n(0, 0, 0, 0), n(1, 1, 10738, 10000)),
        B: (n(0, 0, 0, 0), n(1, 1, 21476, 20000), n(-1, -1, -21476, -20000)),
    }


def test_troca_de_ramo_garantia_e_automovel_fica_no_ajuste(gravar: Gravar, ler: Ler) -> None:
    garantia, auto = "Seguro Garantia", "AUTOMÓVEL"
    d1, d2 = ("2026-11-10", 10738), ("2026-11-10", 21476)
    gravar("2026-12-02", ap(AP1, d1, ramo=garantia), ap(AP2, d2, ramo=auto, codigo=B))
    gravar("2026-12-20", ap(AP1, d1, ramo=auto), ap(AP2, d2, ramo=garantia, codigo=B))
    mes = mes_de(ler())
    assert (mes["transporte"], mes["a_parte"]) == (None, None)
    assert numeros(mes) == (
        n(2, 2, 32214, 31476),
        n(2, 2, 32214, 30738),
        n(0, 0, 0, 738),
    )
    assert {s["codigo"]: numeros(s) for s in mes["sem_corretora"]} == {
        A: (n(1, 1, 10738, 10000), n(1, 1, 10738, 10738), n(0, 0, 0, -738)),
        B: (n(1, 1, 21476, 21476), n(1, 1, 21476, 20000), n(0, 0, 0, 1476)),
    }


def test_troca_de_ramo_vida_e_automovel_fica_no_ajuste(gravar: Gravar, ler: Ler) -> None:
    vida, auto = "Vida em Grupo", "AUTOMÓVEL"
    d1, d2 = ("2026-11-10", 10738), ("2026-11-10", 21476)
    gravar("2026-12-02", ap(AP1, d1, ramo=vida), ap(AP2, d2, ramo=auto, codigo=B))
    gravar("2026-12-20", ap(AP1, d1, ramo=auto), ap(AP2, d2, ramo=vida, codigo=B))
    mes = mes_de(ler())
    assert numeros(mes) == (
        n(1, 1, 10738, 10000),
        n(1, 1, 21476, 20000),
        n(0, 0, -10738, -10000),
    )
    assert numeros(mes["a_parte"]) == (
        n(1, 1, 21476, 0),
        n(1, 1, 10738, 0),
        n(0, 0, 10738, 0),
    )
    assert {s["codigo"]: numeros(s) for s in mes["sem_corretora"]} == {
        A: (n(1, 1, 10738, 10000), n(0, 0, 0, 0), n(1, 1, 10738, 10000)),
        B: (n(0, 0, 0, 0), n(1, 1, 21476, 20000), n(-1, -1, -21476, -20000)),
    }


def test_troca_de_ramo_com_cotador_mantem_producao_e_liquido_do_cotador(
    gravar: Gravar, ler: Ler, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    with owner_engine.begin() as conn:
        leitura = conn.execute(
            text(
                "INSERT INTO ezze_cotador_leituras (tenant_id, contagens, gravada_em)"
                " VALUES (:t, '{}', '2026-12-01T12:00:00-03:00') RETURNING id"
            ),
            {"t": tenant},
        ).scalar_one()
        for numero, valor, codigo in (
            (AP1, 8000, "COT1"),
            (AP2, 15000, "COT2"),
            (AP3, 4000, "COT3"),
        ):
            conn.execute(
                text(
                    "INSERT INTO ezze_cotador_apolices (tenant_id, numero, leitura_id, emissao,"
                    " situacao, valor_centavos, corretor_codigo)"
                    " VALUES (:t, :n, :l, '2026-11-10', 'Emitida', :v, :c)"
                ),
                {"t": tenant, "n": numero, "l": leitura, "v": valor, "c": codigo},
            )
    transporte, garantia, vida, auto = (
        "R.C. Trans. Rodoviário Carga - RCTR-C",
        "Seguro Garantia",
        "Vida em Grupo",
        "AUTOMÓVEL",
    )
    d1, d2 = ("2026-11-10", 10738), ("2026-11-10", 21476)
    gravar(
        "2026-12-02",
        ap(AP1, d1, ramo=transporte),
        ap(AP2, d2, ramo=auto, codigo=B),
        ap(AP3, d1, ramo=garantia),
    )
    gravar(
        "2026-12-20",
        ap(AP1, d1, ramo=auto),
        ap(AP2, d2, ramo=vida, codigo=B),
        ap(AP3, d1, ramo=auto),
    )
    mes = mes_de(ler())
    assert (mes["transporte"], mes["a_parte"]) == (None, None)
    assert numeros(mes) == (
        n(3, 3, 42952, 27000),
        n(3, 3, 42952, 27000),
        n(0, 0, 0, 0),
    )


def test_coleta_gravada_no_meio_da_leitura_fica_para_a_proxima(
    gravar: Gravar, ler: Ler, monkeypatch: pytest.MonkeyPatch
) -> None:
    dia = ("2026-11-10", 10738)
    gravar("2026-12-02", ap(AP1, dia, ramo="AUTOMÓVEL"))
    original = rotas._fotos

    def com_coleta_no_meio(*args: Any) -> Any:
        monkeypatch.setattr(rotas, "_fotos", original)
        gravar("2026-12-03", ap(AP2, dia, ramo="AUTOMÓVEL"))
        return original(*args)

    monkeypatch.setattr(rotas, "_fotos", com_coleta_no_meio)
    assert mes_de(ler())["atual"] == n(1, 1, 10738, 10000)
    assert mes_de(ler())["atual"] == n(2, 2, 21476, 20000)


def test_apolices_filtros_classificacao_e_paginacao(
    gravar: Gravar, apolices: Ler, ler: Ler, corretora: Any
) -> None:
    c = corretora("Corretora Inventada")
    prod = [
        ap(f"{i:017}", ("2026-11-10", 10738), ramo="Patrimonial", corretor_id=c)
        for i in range(1, 52)
    ]
    gravar(
        "2026-12-02",
        *prod,
        ap("20000000000000001", ("2026-11-10", 500), ramo="RCTR-C", corretor_id=c),
        ap("20000000000000002", ("2026-11-10", 600), ramo="Acidentes Pessoais", corretor_id=c),
        ap("20000000000000003", ("2026-11-10", 700), ramo="Seguro Rural", codigo=B),
        ap("20000000000000004", ("2026-11-10", 800), ramo="Transporte Nacional", codigo=B),
        ap("20000000000000005", ("2026-11-10", 900), ramo="Garantia", codigo=None),
        ap("20000000000000006", ("2026-11-10", 1000), ramo="Prestamista", codigo=None),
    )
    mes = mes_de(ler())
    # filtro por corretora exclui transporte e à parte e bate com o total da corretora
    p1 = apolices(corretor_id=c, pagina=1)
    p2 = apolices(corretor_id=c, pagina=2)
    assert (p1["total"], len(p1["apolices"]), len(p2["apolices"])) == (51, 50, 1)
    assert p1["total"] == mes["corretoras"][0]["atual"]["apolices"]
    assert all(a["classificacao_ramo"] == "com_iof" for a in p1["apolices"] + p2["apolices"])

    # sem_corretora e lider_a_conferir excluem transporte e à parte
    sem = apolices(grupo="sem_corretora")
    assert [(a["numero"], a["classificacao_ramo"]) for a in sem["apolices"]] == [
        ("20000000000000003", "sem_iof")
    ]
    lider = apolices(grupo="lider_a_conferir")
    assert [(a["numero"], a["classificacao_ramo"]) for a in lider["apolices"]] == [
        ("20000000000000005", "sem_iof")
    ]

    # grupos novos de transporte e a_parte
    tr = apolices(grupo="transporte")
    assert [(a["numero"], a["classificacao_ramo"]) for a in tr["apolices"]] == [
        ("20000000000000001", "transporte"),
        ("20000000000000004", "transporte"),
    ]
    parte = apolices(grupo="a_parte")
    assert [(a["numero"], a["classificacao_ramo"]) for a in parte["apolices"]] == [
        ("20000000000000002", "a_parte"),
        ("20000000000000006", "a_parte"),
    ]

    # sem filtro continua trazendo tudo com paginação exata
    todas_p1, todas_p2 = apolices(pagina=1), apolices(pagina=2)
    assert (todas_p1["total"], len(todas_p1["apolices"]), len(todas_p2["apolices"])) == (57, 50, 7)
