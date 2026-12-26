"""Rota de leitura da produção da Suhai (spec 061, parte 8). Só dado fictício."""

import json
import os
import uuid
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, text

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.suhai_producao import rotas
from tests.conftest import criar_inquilino, criar_usuario, logar, novo_cliente
from tests.test_carteira_db import inserir_corretor
from tests.test_suhai_producao_rls import coleta, inserir, total

A, B = "990001", "990002"
PF = "pf-0123456789ab"
CNPJ = "11222333000181"
NOV = "2026-11-01"
# o 5º dia útil de dezembro de 2026 é o dia 7; o de janeiro de 2027, o dia 8 (dia 1º é feriado)
Linha = dict[str, Any]
Gravar = Callable[..., uuid.UUID]
Ler = Callable[..., dict[str, Any]]


@pytest.fixture(autouse=True)
def hoje(monkeypatch: pytest.MonkeyPatch) -> Callable[[date], None]:
    def mudar(dia: date) -> None:
        monkeypatch.setattr(rotas, "_hoje", lambda: dia)

    mudar(date(2026, 12, 20))
    return mudar


@pytest.fixture
def gravar(owner_engine: Engine, tenant: uuid.UUID) -> Gravar:
    """Uma coleta e as versões que ela viu; por padrão cobre só novembro."""

    def gravar(quando: str, *linhas: Linha, dono: uuid.UUID = tenant, **mudar: Any) -> uuid.UUID:
        if len(quando) == 10:
            quando += "T08:20:00-03:00"
        c = coleta(dono, coletada_em=quando, **{"periodo_fim": "2026-11-30"} | mudar)
        inserir(owner_engine, "suhai_coletas", c)
        for linha in linhas:
            inserir(owner_engine, "suhai_totais", total(dono, c["id"], **linha))
        ident: uuid.UUID = c["id"]
        return ident

    return gravar


def v(quantidade: int, valor: int, codigo: str = A, **mudar: Any) -> Linha:
    return {
        "documento": "apolice",
        "corretor_codigo": codigo,
        "quantidade": quantidade,
        "valor_centavos": valor,
    } | mudar


@pytest.fixture
def ler(owner_engine: Engine, tenant: uuid.UUID) -> Ler:
    criar_usuario(owner_engine, tenant, "gestora@exemplo.test", "gestor")
    cliente = logar(novo_cliente(), "gestora@exemplo.test")

    def ler(ano: int = 2026) -> dict[str, Any]:
        r = cliente.get(f"/producao/suhai?ano={ano}")
        assert r.status_code == 200, r.text
        assert "pf-" not in r.text and CNPJ not in r.text
        corpo: dict[str, Any] = r.json()
        return corpo

    return ler


@pytest.fixture
def corretora(owner_engine: Engine, tenant: uuid.UUID) -> Callable[[str], uuid.UUID]:
    dono = criar_usuario(owner_engine, tenant, "dona@exemplo.test", "comercial")

    def criar(nome: str, documento: str = CNPJ) -> uuid.UUID:
        with owner_engine.begin() as conn:
            return inserir_corretor(
                conn, tenant, dono, "", tipo="pj", documento=documento, nome=nome
            )

    return criar


def n(quantidade: int, valor: int) -> dict[str, int]:
    return {"quantidade": quantidade, "valor_centavos": valor}


def numeros(linha: dict[str, Any]) -> tuple[Any, Any, Any]:
    return linha["atual"], linha["fechado"], linha["ajuste"]


def test_so_o_gestor_le(owner_engine: Engine, tenant: uuid.UUID, corretora: Any) -> None:
    assert novo_cliente().get("/producao/suhai?ano=2026").status_code == 401
    for papel in ("administrativo", "comercial", "corretor"):
        email = f"{papel}@exemplo.test"
        dela = corretora("Corretora Inventada") if papel == "corretor" else None
        with owner_engine.begin() as conn:  # sem parceria ativa o corretor nem entra
            conn.execute(text("UPDATE corretores SET etapa = 'ativo', susep = 'SUSEP-FICT'"))
        criar_usuario(owner_engine, tenant, email, papel, corretor_id=dela)
        r = logar(novo_cliente(), email).get("/producao/suhai?ano=2026")
        assert r.status_code == 403, papel


def test_sem_coleta_e_vazio_e_outro_tenant_nao_aparece(
    gravar: Gravar, ler: Ler, owner_engine: Engine
) -> None:
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    gravar("2026-12-02", v(3, 300), dono=outro)
    assert ler() == {"ano": 2026, "dados_em": None, "ultima_coleta": None, "meses": []}


def test_mes_aberto_nao_tem_fechado_nem_ajuste(gravar: Gravar, ler: Ler, hoje: Any) -> None:
    gravar(
        "2026-12-02",
        v(3, 300),
        v(-1, -50, documento="endosso"),
        v(1, 70, mes="2026-12-01"),
        periodo_fim="2026-12-31",
    )
    hoje(date(2026, 12, 7))  # o 5º dia útil ainda é aberto
    nov, dez = ler()["meses"]
    assert (nov["mes"], nov["aberto"], nov["fechado_em"]) == (NOV, True, None)
    assert nov["fechado_depois_do_prazo"] is False
    assert [(t["documento"], *numeros(t)) for t in nov["totais"]] == [
        ("apolice", n(3, 300), None, None),
        ("endosso", n(-1, -50), None, None),
    ]
    assert numeros(dez["sem_corretora"][0]) == (n(1, 70), None, None)
    hoje(date(2026, 12, 8))
    nov, dez = ler()["meses"]
    assert (nov["aberto"], dez["aberto"]) == (False, True)
    assert numeros(nov["totais"][0]) == (n(3, 300), n(3, 300), n(0, 0))


def test_fechado_no_prazo_e_a_foto_do_mes_inteiro_com_ajuste(gravar: Gravar, ler: Ler) -> None:
    gravar("2026-12-02", v(3, 300), v(2, 200, B))
    # a que fecha só viu mudança em A: B vem da coleta anterior. 22h em São Paulo já é dia 8 em UTC
    gravar("2026-12-07T22:00:00-03:00", v(4, 400))
    gravar("2026-12-08T00:10:00-03:00", v(1, 100), v(5, 500, "990003"))
    [mes] = ler()["meses"]
    # o mesmo instante: o fuso do texto é o da sessão do banco (UTC no CI)
    fechado_em = datetime.fromisoformat(mes["fechado_em"])
    assert fechado_em == datetime.fromisoformat("2026-12-07T22:00:00-03:00")
    assert mes["fechado_depois_do_prazo"] is False
    assert {s["codigo"]: numeros(s) for s in mes["sem_corretora"]} == {
        A: (n(1, 100), n(4, 400), n(-3, -300)),
        B: (n(2, 200), n(2, 200), n(0, 0)),
        "990003": (n(5, 500), n(0, 0), n(5, 500)),
    }
    assert numeros(mes["totais"][0]) == (n(8, 800), n(6, 600), n(2, 200))


def test_fechado_depois_do_prazo_e_a_primeira_coleta_boa(gravar: Gravar, ler: Ler) -> None:
    # nem canário, nem falha, nem coleta que não cobre o mês fecham
    gravar("2026-12-02", tipo="canario")
    gravar("2026-12-03", situacao="falha", falha="erro_portal")
    gravar("2026-12-04", periodo_ini="2026-12-01", periodo_fim="2026-12-31")
    gravar("2026-12-10", v(3, 300))
    gravar("2026-12-11", v(4, 450))
    mes = ler()["meses"][0]
    assert mes["fechado_em"].startswith("2026-12-10")
    assert mes["fechado_depois_do_prazo"] is True
    assert numeros(mes["totais"][0]) == (n(4, 450), n(3, 300), n(1, 150))


def test_coleta_antes_do_fim_do_mes_nao_fecha(gravar: Gravar, ler: Ler) -> None:
    gravar("2026-11-30T23:59:00-03:00", v(3, 300))
    [mes] = ler()["meses"]
    assert (mes["aberto"], mes["fechado_em"], mes["fechado_depois_do_prazo"]) == (
        False,
        None,
        False,
    )
    assert numeros(mes["totais"][0]) == (n(3, 300), None, None)
    assert numeros(mes["sem_corretora"][0]) == (n(3, 300), None, None)
    gravar("2026-12-10", v(4, 400))
    [mes] = ler()["meses"]
    assert mes["fechado_em"].startswith("2026-12-10") and mes["fechado_depois_do_prazo"] is True
    assert numeros(mes["totais"][0]) == (n(4, 400), n(4, 400), n(0, 0))


def test_coleta_do_primeiro_dia_seguinte_fecha_sem_marca(gravar: Gravar, ler: Ler) -> None:
    gravar("2026-11-10", v(3, 300))
    gravar("2026-12-01T00:01:00-03:00", v(4, 400))
    [mes] = ler()["meses"]
    assert mes["fechado_em"].startswith("2026-12-01") and mes["fechado_depois_do_prazo"] is False
    assert numeros(mes["totais"][0]) == (n(4, 400), n(4, 400), n(0, 0))


def test_data_dos_dados_e_a_da_coleta_que_cobriu_o_mes(gravar: Gravar, ler: Ler) -> None:
    gravar("2026-12-10", periodo_fim="2026-12-31")
    gravar("2026-12-18")
    corpo = ler()
    assert [m["dados_em"][:10] for m in corpo["meses"]] == ["2026-12-18", "2026-12-10"]
    assert corpo["dados_em"].startswith("2026-12-18")


def test_ligacao_perdida_nao_volta_para_a_corretora_anterior(
    gravar: Gravar, ler: Ler, corretora: Any
) -> None:
    gravar("2026-12-02", v(3, 300, corretor_id=corretora("Corretora Velha")))
    gravar("2026-12-03", v(3, 300))
    [mes] = ler()["meses"]
    assert (mes["corretoras"], mes["sem_corretora"][0]["codigo"]) == ([], A)


def test_anonimizada_nao_devolve_a_ligacao_a_corretora_anterior(
    gravar: Gravar, ler: Ler, corretora: Any, owner_engine: Engine
) -> None:
    velha, nova = corretora("Corretora Velha"), corretora("Nome Que Some", "11444777000161")
    gravar("2026-12-02", v(3, 300, corretor_id=velha))
    gravar("2026-12-03", v(3, 300, corretor_id=nova))
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET anonimizado_em = now() WHERE id = :id"), {"id": nova}
        )
    [mes] = ler()["meses"]
    assert (mes["corretoras"], mes["sem_corretora"][0]["codigo"]) == ([], A)


def test_versao_so_com_pf_ou_vinculo_da_ajuste_zero_e_troca_a_corretora(
    gravar: Gravar, ler: Ler, corretora: Any
) -> None:
    velha, nova = corretora("Corretora Velha"), corretora("Corretora Nova", "11444777000161")
    gravar("2026-12-02", v(3, 300, corretor_id=velha), v(2, 200, B))
    gravar("2026-12-10", v(3, 300, corretor_id=nova), v(2, 200, B, pf_codigo=PF))
    [mes] = ler()["meses"]
    [linha] = mes["corretoras"]
    assert (linha["corretor_id"], linha["nome"]) == (str(nova), "Corretora Nova")
    assert numeros(linha) == (n(3, 300), n(3, 300), n(0, 0))
    assert numeros(mes["sem_corretora"][0]) == (n(2, 200), n(2, 200), n(0, 0))


def test_ligacao_feita_depois_vale_no_mes_que_a_coleta_ja_nao_cobre(
    gravar: Gravar, ler: Ler, corretora: Any
) -> None:
    nova = corretora("Corretora Nova")
    gravar("2026-12-02", v(3, 300))
    dez = {"periodo_ini": "2026-12-01", "periodo_fim": "2026-12-31"}
    gravar("2026-12-15", v(1, 100, mes="2026-12-01", corretor_id=nova), **dez)
    nov = ler()["meses"][0]
    assert nov["sem_corretora"] == []
    assert nov["corretoras"][0]["corretor_id"] == str(nova)


def test_carga_antiga_nao_passa_na_frente_da_ligacao_confirmada_depois(
    gravar: Gravar, ler: Ler, corretora: Any
) -> None:
    certa, engano = corretora("Corretora Certa"), corretora("Engano", "11444777000161")
    gravar("2026-12-02", v(3, 300, corretor_id=certa))
    # um mês avulso viu outra ligação; a coleta seguinte de novembro confirmou a primeira sem
    # gravar versão nova
    out = {"periodo_ini": "2026-10-01", "periodo_fim": "2026-10-31"}
    gravar("2026-12-03", v(1, 100, mes="2026-10-01", corretor_id=engano), **out)
    gravar("2026-12-04")
    assert [m["corretoras"][0]["corretor_id"] for m in ler()["meses"]] == [str(certa)] * 2


def test_codigos_da_mesma_corretora_somam_por_documento(
    gravar: Gravar, ler: Ler, corretora: Any
) -> None:
    c = corretora("Corretora Inventada")
    gravar(
        "2026-12-02",
        v(3, 300, corretor_id=c),
        v(2, 200, B, corretor_id=c),
        v(-1, -40, documento="endosso", corretor_id=c),
    )
    assert [(x["documento"], x["atual"]) for x in ler()["meses"][0]["corretoras"]] == [
        ("apolice", n(5, 500)),
        ("endosso", n(-1, -40)),
    ]


def test_cpf_no_nome_de_mei_nao_sai(gravar: Gravar, ler: Ler, corretora: Any) -> None:
    gravar("2026-12-02", v(3, 300, corretor_id=corretora("Fulana Inventada 52998224725")))
    [linha] = ler()["meses"][0]["corretoras"]
    assert linha["nome"].startswith("Fulana Inventada") and "52998224725" not in linha["nome"]


def test_corretora_que_virou_zero_continua_com_o_ajuste(
    gravar: Gravar, ler: Ler, corretora: Any
) -> None:
    c = corretora("Corretora Inventada")
    gravar("2026-12-02", v(3, 300, corretor_id=c))
    gravar("2026-12-10", v(0, 0, corretor_id=c))
    [linha] = ler()["meses"][0]["corretoras"]
    assert numeros(linha) == (n(0, 0), n(3, 300), n(-3, -300))


def test_virada_de_ano(gravar: Gravar, ler: Ler, hoje: Any) -> None:
    periodo = {"periodo_ini": "2026-12-01", "periodo_fim": "2027-01-31"}
    dez, jan = {"mes": "2026-12-01"}, {"mes": "2027-01-01"}
    gravar("2027-01-08", v(3, 300, **dez), v(1, 100, **jan), **periodo)
    gravar("2027-01-11", v(4, 400, **dez), **periodo)
    hoje(date(2027, 1, 8))
    assert ler()["meses"][0]["aberto"] is True
    hoje(date(2027, 1, 11))
    [mes] = ler()["meses"]
    assert (mes["mes"], mes["fechado_depois_do_prazo"]) == ("2026-12-01", False)
    assert numeros(mes["totais"][0]) == (n(4, 400), n(3, 300), n(1, 100))
    [mes] = ler(2027)["meses"]
    assert (mes["mes"], mes["aberto"]) == ("2027-01-01", True)
    assert mes["totais"][0]["atual"] == n(1, 100)


def test_mes_sem_producao_aparece_zerado(gravar: Gravar, ler: Ler) -> None:
    gravar("2026-12-02")
    [mes] = ler()["meses"]
    assert (mes["mes"], mes["corretoras"], mes["sem_corretora"]) == (NOV, [], [])
    assert [numeros(t) for t in mes["totais"]] == [(n(0, 0),) * 3] * 2


def test_ultima_coleta_com_falha_mantem_o_dado_e_ignora_canario(gravar: Gravar, ler: Ler) -> None:
    gravar("2026-12-02", v(3, 300))
    gravar("2026-12-03", situacao="falha", falha="portal_vazio")
    gravar("2026-12-04", tipo="canario")
    gravar("2026-12-05", tipo="canario", situacao="falha", falha="erro_portal")
    corpo = ler()
    assert corpo["dados_em"].startswith("2026-12-02")
    ultima = corpo["ultima_coleta"]
    assert ultima.pop("coletada_em").startswith("2026-12-03")
    assert ultima == {"situacao": "falha", "falha": "portal_vazio"}
    assert corpo["meses"][0]["totais"][0]["atual"] == n(3, 300)


def test_anonimizado_vai_para_sem_corretora_e_conta_no_total(
    gravar: Gravar, ler: Ler, corretora: Any, owner_engine: Engine
) -> None:
    c = corretora("Nome Que Some")
    gravar("2026-12-02", v(3, 300, corretor_id=c, pf_codigo=PF), v(2, 200, B))
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE corretores SET anonimizado_em = now()"))
    corpo = ler()
    [mes] = corpo["meses"]
    assert mes["corretoras"] == []
    assert [s["codigo"] for s in mes["sem_corretora"]] == [A, B]
    assert mes["totais"][0]["atual"] == n(5, 500)
    assert "Nome Que Some" not in json.dumps(corpo) and str(c) not in json.dumps(corpo)
