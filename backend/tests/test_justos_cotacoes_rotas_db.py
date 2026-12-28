# ruff: noqa: F811, E402
"""Rota das cotações da Justos por corretora (#564): só dados fictícios, PostgreSQL com RLS."""

import os
from datetime import date, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.auth.deps import nome_cookie
from app.justos.coletor import FUSO
from app.justos.cotacoes import Leitura, gravar_cotacoes
from tests.conftest import criar_sessao, criar_usuario, logar, novo_cliente
from tests.test_carteira_db import gerar_cnpj, inserir_corretor
from tests.test_justos_db import sql
from tests.test_metas_c1 import Time, time_a, time_b, vincular  # noqa: F401

A, B, C, D, E = (gerar_cnpj(f"{n}0000000000{n}"[:12]) for n in range(1, 6))
FEV = date(2026, 2, 1)
DURANTE = datetime(2026, 2, 28, 23, 0, tzinfo=FUSO)  # já é março em UTC
DEPOIS = datetime(2026, 3, 1, 6, 0, tzinfo=FUSO)
MAIS_TARDE = datetime(2026, 3, 2, 6, 0, tzinfo=FUSO)
LISTAS = ("cotam_e_nao_vendem", "sem_cotacao", "sem_dado")


def cadastrar(
    engine: Engine, time: Time, nome: str, documento: str, quem: str = "davi", **extra: Any
) -> UUID:
    with engine.begin() as conn:
        return inserir_corretor(
            conn, time.tenant, time.ids[quem], nome,
            tipo="pj", nome=nome, documento=documento, **extra,
        )  # fmt: skip


def cotacoes(
    engine: Engine, time: Time, *linhas: tuple[str, str | None, int | None, datetime | None],
    incompleto: bool = False,
) -> None:  # fmt: skip
    """Cada linha: slug, CNPJ, total e data da leitura; sem total, a leitura falhou."""
    sql(
        engine,
        "INSERT INTO justos_cotacoes_meses(tenant_id,competencia,lida_em,incompleto,"
        "tem_sem_ligacao) VALUES(:t,:m,:em,:i,:l)",
        t=time.tenant, m=FEV, em=DEPOIS, i=incompleto, l=any(li[1] is None for li in linhas),
    )  # fmt: skip
    for slug, documento, total, lida_em in linhas:
        sql(
            engine,
            "INSERT INTO justos_cotacoes(tenant_id,competencia,slug,documento,a_conferir,total,"
            "lida_em,falha) VALUES(:t,:m,:s,:d,:a,:n,:em,:f)",
            t=time.tenant, m=FEV, s=slug, d=documento, n=total, em=lida_em,
            a=None if documento else "sem_ligacao",
            f="tempo_esgotado" if total is None else None,
        )  # fmt: skip


def producao(
    engine: Engine, time: Time, *linhas: tuple[str, int], quando: datetime = DEPOIS
) -> None:
    sql(
        engine,
        "INSERT INTO justos_corretoras_meses(tenant_id,competencia,atualizado_em)"
        " VALUES(:t,:m,:em)",
        t=time.tenant, m=FEV, em=quando,
    )  # fmt: skip
    for documento, quantidade in linhas:
        sql(
            engine,
            "INSERT INTO justos_corretoras(tenant_id,competencia,documento,premio_centavos,"
            "quantidade) VALUES(:t,:m,:d,1000,:q)",
            t=time.tenant, m=FEV, d=documento, q=quantidade,
        )  # fmt: skip


def ler(time: Time, quem: str, mes: date = FEV) -> Any:
    r = time.cliente(quem).get("/justos/cotacoes", params={"competencia": str(mes)})
    assert r.status_code == 200, r.text
    return r.json()


def nomes(resposta: Any) -> dict[str, list[str]]:
    return {lista: [i["nome"] for i in resposta[lista]] for lista in LISTAS}


def motivos(resposta: Any) -> dict[str, str]:
    return {i["nome"]: i["motivo"] for i in resposta["sem_dado"]}


def test_soma_os_slugs_do_cnpj_antes_da_taxa_e_separa_as_listas(
    time_a: Time, owner_engine: Engine
) -> None:
    a = cadastrar(owner_engine, time_a, "Alfa", A)
    for nome, documento in (("Beta", B), ("Gama", C), ("Delta", D)):
        cadastrar(owner_engine, time_a, nome, documento)
    # Parceria encerrada sem movimento não é cobrada em lista nenhuma.
    cadastrar(owner_engine, time_a, "Encerrada", E, etapa="encerrado")
    cotacoes(
        owner_engine, time_a,
        ("alfa-1", A, 30, MAIS_TARDE), ("alfa-2", A, 10, DEPOIS), ("beta", B, 7, DEPOIS),
        ("gama", C, 0, DEPOIS), ("solta", None, 9, DEPOIS), ("encerrada", E, 0, DEPOIS),
    )  # fmt: skip
    producao(owner_engine, time_a, (A, 5))
    r = ler(time_a, "editor", date(2026, 2, 17))  # qualquer dia vale pelo mês
    assert (r["competencia"], r["completo"]) == ("2026-02-01", False)
    assert "com repetição" in r["regra"]
    assert (r["sem_ligacao"], r["pessoas_fisicas"]) == (1, 0)
    assert r["producao_parcial"] is False
    alfa = r["itens"][0]
    assert datetime.fromisoformat(alfa.pop("lida_em")) == DEPOIS  # a mais antiga das somadas
    assert alfa == {
        "corretor_id": str(a),
        "nome": "Alfa",
        "cotacoes": 40,
        "emitidas": 5,
        "conversao_bp": 1250,
    }
    assert [(i["nome"], i["cotacoes"], i["emitidas"], i["conversao_bp"]) for i in r["itens"]] == [
        ("Alfa", 40, 5, 1250),
        ("Beta", 7, 0, 0),
        ("Gama", 0, 0, None),  # sem cotação não há taxa
        ("Delta", None, 0, None),
    ]
    assert nomes(r) == {
        "cotam_e_nao_vendem": ["Beta"],
        "sem_cotacao": ["Gama"],
        "sem_dado": ["Delta"],
    }


def test_so_a_corretora_sem_leitura_boa_vai_para_sem_dado(
    time_a: Time, owner_engine: Engine
) -> None:
    for nome, documento in (("Alfa", A), ("Beta", B), ("Gama", C), ("Delta", D), ("Eta", E)):
        cadastrar(owner_engine, time_a, nome, documento)
    r = ler(time_a, "editor")  # nada lido
    assert r["completo"] is False
    assert r["sem_ligacao"] is r["pessoas_fisicas"] is r["producao_parcial"] is None
    assert r["tem_sem_ligacao"] is r["sem_cadastro"] is None
    assert nomes(r) == {
        "cotam_e_nao_vendem": [],
        "sem_cotacao": [],
        "sem_dado": ["Alfa", "Beta", "Delta", "Eta", "Gama"],
    }
    assert set(motivos(r).values()) == {"leitura_falhou"}  # nada se sabe do cadastro
    assert r["leitura_incompleta"] is None
    assert {(i["cotacoes"], i["emitidas"], i["lida_em"]) for i in r["itens"]} == {
        (None, None, None)
    }
    # Alfa: um dos slugs nunca foi lido, e a soma parcial não vale. Delta: um dos slugs foi lido
    # antes de o mês acabar. Eta: só há leitura de antes do fim, e a releitura falhou.
    cotacoes(
        owner_engine, time_a,
        ("alfa-1", A, 4, DEPOIS), ("alfa-2", A, None, None), ("beta", B, 8, DEPOIS),
        ("gama", C, 0, DEPOIS), ("delta-1", D, 0, DURANTE), ("delta-2", D, 0, DEPOIS),
        ("eta", E, 5, DURANTE), incompleto=True,
    )  # fmt: skip
    sql(owner_engine, "UPDATE justos_cotacoes SET falha='erro_portal' WHERE slug='eta'")
    producao(owner_engine, time_a, (A, 1))
    r = ler(time_a, "editor")
    assert r["completo"] is False  # alguma falhou
    assert {i["nome"]: (i["cotacoes"], i["conversao_bp"]) for i in r["itens"]} == {
        "Alfa": (None, None),
        "Beta": (8, 0),
        "Gama": (0, None),
        "Delta": (0, None),
        "Eta": (5, None),
    }
    assert {k: sorted(v) for k, v in nomes(r).items()} == {
        "cotam_e_nao_vendem": ["Beta"],
        "sem_cotacao": ["Gama"],
        "sem_dado": ["Alfa", "Delta", "Eta"],
    }
    assert motivos(r) == {
        "Alfa": "leitura_falhou",
        "Delta": "lida_antes_do_fim",
        "Eta": "lida_antes_do_fim",
    }


def test_releitura_com_falha_nao_tira_a_corretora_com_leitura_boa_do_mes_fechado(
    time_a: Time, owner_engine: Engine
) -> None:
    for nome, documento in (("Alfa", A), ("Beta", B), ("Gama", C)):
        cadastrar(owner_engine, time_a, nome, documento)
    cotacoes(
        owner_engine, time_a,
        ("alfa-1", A, 30, DEPOIS), ("alfa-2", A, 10, MAIS_TARDE), ("beta", B, 8, DEPOIS),
        ("gama", C, 0, DEPOIS), incompleto=True,
    )  # fmt: skip
    sql(owner_engine, "UPDATE justos_cotacoes SET falha='erro_portal' WHERE slug<>'alfa-2'")
    producao(owner_engine, time_a, (A, 5))
    r = ler(time_a, "editor")
    assert nomes(r) == {"cotam_e_nao_vendem": ["Beta"], "sem_cotacao": ["Gama"], "sem_dado": []}
    assert [(i["nome"], i["cotacoes"], i["conversao_bp"]) for i in r["itens"]] == [
        ("Alfa", 40, 1250),
        ("Beta", 8, 0),
        ("Gama", 0, None),
    ]
    assert {datetime.fromisoformat(i["lida_em"]) for i in r["itens"]} == {DEPOIS}
    assert r["completo"] is False  # a última rodada teve falha
    assert r["leitura_incompleta"] is True


def test_falha_de_encerrada_nunca_lida_aparece_no_aviso(time_a: Time, owner_engine: Engine) -> None:
    cadastrar(owner_engine, time_a, "Alfa", A)
    cadastrar(owner_engine, time_a, "Encerrada", E, quem="lia", etapa="encerrado")
    cotacoes(
        owner_engine, time_a, ("alfa", A, 3, DEPOIS), ("encerrada", E, None, None), incompleto=True
    )
    producao(owner_engine, time_a, (A, 1))
    for quem in ("editor", "davi"):
        r = ler(time_a, quem)
        assert (r["completo"], r["leitura_incompleta"], r["sem_dado"]) == (False, True, [])
        assert "Encerrada" not in str(r)


@pytest.mark.parametrize("quando", [None, DURANTE])
def test_sem_a_producao_do_mes_fechado_so_vale_a_lista_sem_cotacao(
    time_a: Time, owner_engine: Engine, quando: datetime | None
) -> None:
    cadastrar(owner_engine, time_a, "Alfa", A)
    cadastrar(owner_engine, time_a, "Beta", B)
    cotacoes(owner_engine, time_a, ("alfa", A, 3, DEPOIS), ("beta", B, 0, DEPOIS))
    if quando:
        producao(owner_engine, time_a, quando=quando)
    r = ler(time_a, "editor")
    assert r["completo"] is False
    assert r["producao_parcial"] is (True if quando else None)
    assert nomes(r) == {"cotam_e_nao_vendem": [], "sem_cotacao": ["Beta"], "sem_dado": []}
    # Sem o detalhe da produção, "não emitiu" não foi lido: não é zero.
    assert [(i["emitidas"], i["conversao_bp"]) for i in r["itens"]] == [
        (0 if quando else None, None)
    ] * 2


def test_mes_corrente_fica_sem_taxa_e_com_as_listas_vazias(
    time_a: Time, owner_engine: Engine
) -> None:
    cadastrar(owner_engine, time_a, "Alfa", A)
    cadastrar(owner_engine, time_a, "Beta", B)
    cotacoes(
        owner_engine, time_a, ("alfa", A, 3, DURANTE), ("beta", B, 0, DURANTE), incompleto=True
    )
    producao(owner_engine, time_a, quando=DURANTE)
    r = ler(time_a, "editor")
    assert r["completo"] is False
    assert nomes(r) == {
        "cotam_e_nao_vendem": [],
        "sem_cotacao": [],
        "sem_dado": ["Alfa", "Beta"],
    }
    assert {i["conversao_bp"] for i in r["itens"]} == {None}


def test_quantidade_sem_ligacao_so_para_quem_ve_todas_as_carteiras(
    time_a: Time, time_b: Time, owner_engine: Engine
) -> None:
    cadastrar(owner_engine, time_a, "Alfa", A)
    cotacoes(
        owner_engine, time_a,
        ("alfa", A, 3, DEPOIS), ("solta-1", None, 9, DEPOIS), ("solta-2", None, None, None),
        ("pessoa", None, 2, DEPOIS), ("dupla", None, 2, DEPOIS), incompleto=True,
    )  # fmt: skip
    for slug, motivo in (("pessoa", "pessoa_fisica"), ("dupla", "mais_de_um_documento")):
        sql(
            owner_engine, "UPDATE justos_cotacoes SET a_conferir=:a WHERE slug=:s", a=motivo, s=slug
        )
    cotacoes(owner_engine, time_b, ("alheia", None, 1, DEPOIS))
    r = time_a.cliente("editor").get("/justos/cotacoes", params={"competencia": str(FEV)})
    # Pessoa física nunca se liga a CNPJ: contada à parte, para o aviso poder zerar.
    assert (r.json()["sem_ligacao"], r.json()["pessoas_fisicas"]) == (3, 1)
    assert not any(slug in r.text for slug in ("solta", '"pessoa"', "dupla"))
    comercial = ler(time_a, "davi")  # nem zero: o comercial não recebe
    assert comercial["sem_ligacao"] is comercial["pessoas_fisicas"] is None
    outro = ler(time_b, "editor")
    assert (outro["sem_ligacao"], outro["pessoas_fisicas"]) == (1, 0)


def test_cadastro_sem_ligacao_deixa_o_mes_incompleto_e_avisa_o_comercial(
    time_a: Time, owner_engine: Engine
) -> None:
    cadastrar(owner_engine, time_a, "Alfa", A)
    producao(owner_engine, time_a, (A, 2))

    def gravar(*ligacoes: tuple[str, str]) -> None:
        with Session(owner_engine) as db, db.begin():
            leituras = [Leitura("alfa-1", 0), Leitura("alfa-2", 50)]
            assert not gravar_cotacoes(db, time_a.tenant, FEV, leituras, ligacoes, DEPOIS)

    gravar(("alfa-1", A))  # o outro cadastro do mesmo CNPJ ainda não se ligou
    for quem, quantidade in (("editor", 1), ("davi", None)):
        r = ler(time_a, quem)
        assert (r["completo"], r["tem_sem_ligacao"]) == (False, True)
        assert r["sem_ligacao"] == quantidade
        assert "alfa-2" not in str(r)
    gravar(("alfa-2", A))
    for quem in ("editor", "davi"):
        r = ler(time_a, quem)
        assert (r["completo"], r["tem_sem_ligacao"]) == (True, False)
        assert (r["itens"][0]["cotacoes"], r["itens"][0]["conversao_bp"]) == (50, 400)


def test_cnpj_sem_cadastro_na_base_e_contado_a_parte(time_a: Time, owner_engine: Engine) -> None:
    cadastrar(owner_engine, time_a, "Alfa", A)
    cotacoes(owner_engine, time_a, ("alfa", A, 3, DEPOIS), ("fora", B, 4, DEPOIS))
    producao(owner_engine, time_a, (A, 1))
    r = ler(time_a, "editor")
    assert (r["completo"], r["sem_cadastro"], r["sem_ligacao"]) == (False, 1, 0)
    assert "fora" not in str(r) and B not in str(r)
    comercial = ler(time_a, "davi")  # as listas são só da carteira: nada falta nelas
    assert (comercial["completo"], comercial["sem_cadastro"]) == (True, None)
    cadastrar(owner_engine, time_a, "Beta", B, quem="lia")
    r = ler(time_a, "editor")
    assert (r["completo"], r["sem_cadastro"]) == (True, 0)


def test_so_quem_nao_tem_cadastro_na_justos_nao_impede_o_mes_completo(
    time_a: Time, owner_engine: Engine
) -> None:
    cadastrar(owner_engine, time_a, "Alfa", A)
    cotacoes(owner_engine, time_a, ("alfa", A, 3, DEPOIS))
    producao(owner_engine, time_a, (A, 1))
    cadastrar(owner_engine, time_a, "Beta", B)
    for quem in ("editor", "davi"):
        r = ler(time_a, quem)
        assert (r["completo"], r["leitura_incompleta"]) == (True, False)
        assert motivos(r) == {"Beta": "sem_cadastro_na_justos"}
    sql(
        owner_engine,
        "INSERT INTO justos_cotacoes(tenant_id,competencia,slug,a_conferir,total,lida_em)"
        " VALUES(:t,:m,'solta','pessoa_fisica',9,:em)",
        t=time_a.tenant, m=FEV, em=DEPOIS,
    )  # fmt: skip
    # Pessoa física não pode ser a Beta, que tem CNPJ.
    assert motivos(ler(time_a, "editor")) == {"Beta": "sem_cadastro_na_justos"}
    # Um solto com zero pode ser a Beta: não se afirma que ela não existe na Justos.
    sql(
        owner_engine,
        "UPDATE justos_cotacoes SET a_conferir='sem_ligacao',total=0 WHERE slug='solta'",
    )
    r = ler(time_a, "editor")
    assert (r["completo"], r["tem_sem_ligacao"]) == (False, False)
    assert motivos(r) == {"Beta": "sem_ligacao"}
    # Com cotação, o aviso do mês chega também ao comercial, sem quantidade nem nome.
    sql(owner_engine, "UPDATE justos_cotacoes SET total=9 WHERE slug='solta'")
    sql(owner_engine, "UPDATE justos_cotacoes_meses SET tem_sem_ligacao=true")
    r = ler(time_a, "davi")
    assert (r["completo"], r["sem_ligacao"], motivos(r)) == (False, None, {"Beta": "sem_ligacao"})
    assert "solta" not in str(r)


def test_quem_cotou_em_outro_mes_e_zerou_neste_sai_sem_cotacao(
    time_a: Time, owner_engine: Engine
) -> None:
    for nome, documento in (("Alfa", A), ("Beta", B), ("Gama", C)):
        cadastrar(owner_engine, time_a, nome, documento)
    cotacoes(owner_engine, time_a, ("alfa", A, 3, DEPOIS))
    producao(owner_engine, time_a, (A, 1))
    sql(
        owner_engine,
        "INSERT INTO justos_cotacoes_meses(tenant_id,competencia,lida_em,incompleto,"
        "tem_sem_ligacao) VALUES(:t,'2026-01-01',:em,false,false)",
        t=time_a.tenant, em=DEPOIS,
    )  # fmt: skip
    sql(
        owner_engine,
        "INSERT INTO justos_cotacoes(tenant_id,competencia,slug,documento,total,lida_em)"
        " VALUES(:t,'2026-01-01','beta',:d,2,:em)",
        t=time_a.tenant, d=B, em=DEPOIS,
    )  # fmt: skip
    for quem in ("editor", "davi"):
        r = ler(time_a, quem)
        assert (r["completo"], nomes(r)["sem_cotacao"]) == (True, ["Beta"])
        assert [(i["cotacoes"], i["conversao_bp"]) for i in r["sem_cotacao"]] == [(0, None)]
        assert r["sem_cotacao"][0]["lida_em"]
        assert motivos(r) == {"Gama": "sem_cadastro_na_justos"}  # nunca apareceu em mês nenhum
    # Mês incompleto ou com cadastro solto que cotou não prova o zero.
    sql(owner_engine, "UPDATE justos_cotacoes_meses SET tem_sem_ligacao=true")
    assert motivos(ler(time_a, "editor"))["Beta"] == "sem_ligacao"
    sql(owner_engine, "UPDATE justos_cotacoes_meses SET tem_sem_ligacao=false,incompleto=true")
    r = ler(time_a, "editor")
    assert (nomes(r)["sem_cotacao"], "Beta" in motivos(r)) == ([], True)


def test_quem_emitiu_sem_cadastro_na_lista_lida_deixa_o_mes_incompleto(
    time_a: Time, owner_engine: Engine
) -> None:
    cadastrar(owner_engine, time_a, "Alfa", A)
    cadastrar(owner_engine, time_a, "Beta", B)
    cotacoes(owner_engine, time_a, ("alfa", A, 5, DEPOIS))
    producao(owner_engine, time_a, (A, 1), (B, 4))
    for quem in ("editor", "davi"):
        corpo = ler(time_a, quem)
        assert motivos(corpo) == {"Beta": "leitura_falhou"}
        assert corpo["completo"] is False


def test_comercial_so_recebe_a_propria_carteira(time_a: Time, owner_engine: Engine) -> None:
    cadastrar(owner_engine, time_a, "Alfa", A)
    cadastrar(owner_engine, time_a, "Beta", B, quem="lia")
    cadastrar(owner_engine, time_a, "Gama", C, quem="lia")  # sem leitura: também não vaza
    cotacoes(owner_engine, time_a, ("alfa", A, 3, DEPOIS), ("beta", B, 4, DEPOIS))
    producao(owner_engine, time_a, (A, 1), (B, 2))
    r = ler(time_a, "davi")
    assert [(i["nome"], i["cotacoes"], i["emitidas"]) for i in r["itens"]] == [("Alfa", 3, 1)]
    assert nomes(r) == {lista: [] for lista in LISTAS}
    for quem in ("editor", "lia"):  # gestores
        assert [i["nome"] for i in ler(time_a, quem)["itens"]] == ["Beta", "Alfa", "Gama"]


def test_mesma_permissao_da_rota_por_corretora(time_a: Time, owner_engine: Engine) -> None:
    a = cadastrar(owner_engine, time_a, "Alfa", A)
    externo = criar_usuario(
        owner_engine, time_a.tenant, "externo@exemplo.test", "corretor", corretor_id=a
    )
    criar_usuario(owner_engine, time_a.tenant, "adm@exemplo.test", "administrativo")
    criar_usuario(owner_engine, time_a.tenant, "adm2@exemplo.test", "administrativo")
    assert vincular("adm2@exemplo.test", "--editor", "on") == 0
    corretor = novo_cliente()
    corretor.cookies.set(nome_cookie(), criar_sessao(owner_engine, time_a.tenant, externo))
    for cliente, esperado in (
        (novo_cliente(), 401),
        (corretor, 403),
        (time_a.cliente("gestor"), 403),  # sem acesso às metas
        (logar(novo_cliente(), "adm@exemplo.test"), 403),
        (logar(novo_cliente(), "adm2@exemplo.test"), 200),
        (time_a.cliente("editor"), 200),
        (time_a.cliente("davi"), 200),
    ):
        for rota in ("/justos/corretoras", "/justos/cotacoes"):
            assert cliente.get(rota, params={"competencia": str(FEV)}).status_code == esperado


def test_isolamento_entre_inquilinos(time_a: Time, time_b: Time, owner_engine: Engine) -> None:
    for time, nome, total in ((time_a, "Alfa", 3), (time_b, "Outra", 8)):
        cadastrar(owner_engine, time, nome, A)  # o mesmo CNPJ nos dois
        cotacoes(owner_engine, time, ("alfa", A, total, DEPOIS))
        producao(owner_engine, time, (A, 1))
    for time, nome, total in ((time_a, "Alfa", 3), (time_b, "Outra", 8)):
        for quem in ("editor", "davi"):
            itens = ler(time, quem)["itens"]
            assert [(i["nome"], i["cotacoes"], i["emitidas"]) for i in itens] == [(nome, total, 1)]
