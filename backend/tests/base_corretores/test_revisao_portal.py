"""Fila de revisão da leitura dos portais (spec 043): Nova no portal (criar, ligar, descartar) e
Saiu do portal (sem cadastro ou manter). Só dados fictícios."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.base_corretores.test_api import clientes as clientes
from tests.base_corretores.test_importador_db import consultar, corretor
from tests.base_corretores.test_leitura_portal import CPF, NOVA, OUTRA
from tests.base_corretores.test_leitura_portal import corretor as criar_corretor
from tests.base_corretores.test_revisao_db import item
from tests.fixtures.base_corretores.gerar_planilha import ALFA, BETA

ROTA = "/base-corretores/revisao"


def _novo(owner_engine: Engine, tenant: uuid.UUID, doc: str, codigo: str = "E9") -> int:
    return item(
        owner_engine,
        tenant,
        "novo_no_portal",
        None,
        seguradora="Ezze",
        codigo=codigo,
        nome_na_seguradora="Omicron Ficticia",
        motivo="nome_parecido",
        documento=doc,
    )


def _decidir(c: TestClient, fila: int, **corpo: str) -> int:
    return c.post(f"{ROTA}/{fila}/decisao", json=corpo).status_code


def test_nova_cria_com_origem_portal_e_resumo_mascarado(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    fila = _novo(owner_engine, tenant, NOVA)
    resumo = clientes["adm"].get(ROTA, params={"tipo": "novo_no_portal"}).json()["itens"][0]
    assert NOVA not in resumo["resumo"] and NOVA[-2:] in resumo["resumo"]
    assert _decidir(clientes["gestor"], fila, acao="nova") == 200
    criado = corretor(owner_engine, NOVA)
    assert (criado.origem, criado.etapa) == ("portal", "prospecto")  # sem SUSEP: prospecto
    vinculo = consultar(
        owner_engine,
        "SELECT status_verificado::text AS s, fonte::text AS f FROM vinculos_seguradora"
        " WHERE corretor_id = :c AND seguradora = 'ezze'",
        c=criado.id,
    )
    assert [(v.s, v.f) for v in vinculo] == [("cadastrado", "portal")]
    assert consultar(
        owner_engine,
        "SELECT 1 FROM aliases_seguradora WHERE corretor_id = :c AND codigo = 'E9'"
        " AND status_revisao = 'aprovado'",
        c=criado.id,
    )
    assert (
        consultar(owner_engine, "SELECT corretor_id FROM fila_revisao WHERE id = :f", f=fila)[
            0
        ].corretor_id
        == criado.id
    )


def test_nova_com_documento_na_base_recusa(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    fila = _novo(owner_engine, tenant, ALFA)
    assert _decidir(clientes["gestor"], fila, acao="nova") == 409
    assert (
        consultar(owner_engine, "SELECT resolvido_em FROM fila_revisao WHERE id = :f", f=fila)[
            0
        ].resolvido_em
        is None
    )


def test_nova_com_codigo_aprovado_de_outro_corretor_recusa(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    beta = corretor(owner_engine, BETA)
    ligar = _novo(owner_engine, tenant, OUTRA, codigo="E11")
    assert _decidir(clientes["gestor"], ligar, acao="trocar", corretor_id=str(beta.id)) == 200
    fila = _novo(owner_engine, tenant, NOVA, codigo="E11")
    assert _decidir(clientes["gestor"], fila, acao="nova") == 409
    assert not consultar(owner_engine, "SELECT 1 FROM corretores WHERE documento = :d", d=NOVA)
    (item_,) = consultar(
        owner_engine, "SELECT resolvido_em FROM fila_revisao WHERE id = :f", f=fila
    )
    assert item_.resolvido_em is None


def test_ligar_a_existente_mantem_fonte_portal(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    fila = _novo(owner_engine, tenant, NOVA, codigo="E10")
    beta = corretor(owner_engine, BETA)
    assert _decidir(clientes["gestor"], fila, acao="trocar", corretor_id=str(beta.id)) == 200
    assert consultar(
        owner_engine,
        "SELECT 1 FROM vinculos_seguradora WHERE corretor_id = :c AND seguradora = 'ezze'"
        " AND fonte = 'portal' AND codigo_na_seguradora = 'E10'",
        c=beta.id,
    )
    assert consultar(
        owner_engine,
        "SELECT 1 FROM aliases_seguradora WHERE corretor_id = :c AND codigo = 'E10'"
        " AND status_revisao = 'aprovado'",
        c=beta.id,
    )


def test_ligar_a_pf_fora_da_lista_sem_gravar_o_cpf_na_decisao(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    pf = criar_corretor(owner_engine, tenant, "Pessoa Ficticia", "11144477735")
    fila = _novo(owner_engine, tenant, "", codigo="E12")
    assert _decidir(clientes["gestor"], fila, acao="trocar", corretor_id=str(pf)) == 200
    assert consultar(
        owner_engine,
        "SELECT 1 FROM vinculos_seguradora v JOIN aliases_seguradora a USING (corretor_id)"
        " WHERE v.corretor_id = :c AND v.codigo_na_seguradora = 'E12' AND v.fonte = 'portal'"
        " AND a.codigo = 'E12' AND a.status_revisao = 'aprovado'",
        c=pf,
    )
    linha = consultar(
        owner_engine,
        "SELECT f.decisao, a.decisao AS auditada, a.corretor_id FROM fila_revisao f"
        " JOIN auditoria_revisao a ON a.fila_id = f.id WHERE f.id = :f",
        f=fila,
    )[0]
    assert (linha.decisao, linha.auditada, linha.corretor_id) == (f"trocar:{pf}", "trocar", pf)


def test_item_aberto_ha_mais_de_um_ano_expira_sem_dado_pessoal(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    velho, novo = (_novo(owner_engine, tenant, CPF, codigo=c) for c in ("E13", "E14"))
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE fila_revisao SET criado_em = now() - interval '13 months' WHERE id = :f"),
            {"f": velho},
        )
        conn.execute(text("SELECT fila_revisao_expurgar()"))
    itens = {
        i.id: i
        for i in consultar(
            owner_engine,
            "SELECT id, decisao, payload FROM fila_revisao WHERE id IN (:v, :n)",
            v=velho,
            n=novo,
        )
    }
    assert (itens[velho].decisao, itens[velho].payload) == ("expirado", {"expurgado": velho})
    assert itens[novo].decisao is None and itens[novo].payload["documento"] == CPF


def test_descartar_pf_apaga_o_cpf_do_item(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    fila = _novo(owner_engine, tenant, CPF, codigo="pf-abc")
    antes = consultar(owner_engine, "SELECT count(*) AS n FROM corretores")[0].n
    assert _decidir(clientes["adm"], fila, acao="ignorar") == 403  # decisão segue com o gestor
    assert _decidir(clientes["gestor"], fila, acao="ignorar") == 200
    payload = consultar(owner_engine, "SELECT payload FROM fila_revisao WHERE id = :f", f=fila)
    assert "documento" not in payload[0].payload
    assert consultar(owner_engine, "SELECT count(*) AS n FROM corretores")[0].n == antes


def test_saiu_do_portal_marca_sem_cadastro_ou_mantem(
    clientes: dict[str, TestClient], owner_engine: Engine, tenant: uuid.UUID
) -> None:
    alfa = corretor(owner_engine, ALFA)
    sai, fica = (
        item(
            owner_engine,
            tenant,
            "saiu_do_portal",
            ALFA,
            seguradora="Mapfre",
            codigo="100",
            motivo="ausente_na_fonte",
            desde=desde,
        )
        for desde in ("2026-12-01", "2026-12-02")
    )
    assert _decidir(clientes["gestor"], fica, acao="ignorar") == 409
    status = "SELECT status_verificado::text AS s FROM vinculos_seguradora"
    status += " WHERE corretor_id = :c AND seguradora = 'mapfre'"
    assert consultar(owner_engine, status, c=alfa.id)[0].s == "cadastrado"
    assert _decidir(clientes["gestor"], sai, acao="aprovar") == 409
    from tests.base_corretores.test_leitura_portal import sql

    sql(
        owner_engine,
        "INSERT INTO ausencias_portal"
        " VALUES (:t,:c,'mapfre',3,(now() AT TIME ZONE 'America/Sao_Paulo')::date)",
        t=tenant,
        c=alfa.id,
    )
    sql(
        owner_engine,
        "UPDATE vinculos_seguradora SET fonte='portal', verificado_em='2026-11-30'"
        " WHERE corretor_id=:c AND seguradora='mapfre'",
        c=alfa.id,
    )
    assert _decidir(clientes["gestor"], fica, acao="ignorar") == 200
    assert _decidir(clientes["gestor"], sai, acao="aprovar") == 200
    assert consultar(owner_engine, status, c=alfa.id)[0].s == "sem_cadastro"
    # desfazível: volta ao estado de antes
    assert clientes["gestor"].post(f"{ROTA}/{sai}/desfazer").status_code in (200, 204)
    assert consultar(owner_engine, status, c=alfa.id)[0].s == "cadastrado"
    # re-verificação no mesmo dia invalida a ausência pendente sob lock
    sql(
        owner_engine,
        "UPDATE vinculos_seguradora SET verificado_em=now()"
        " WHERE corretor_id=:c AND seguradora='mapfre'",
        c=alfa.id,
    )
    assert _decidir(clientes["gestor"], sai, acao="aprovar") == 409


def test_pf_anonima_no_vinculo_e_decisao_so_gestor_na_funcao_e_rls(
    clientes: dict[str, TestClient],
    owner_engine: Engine,
    app_engine: Engine,
    tenant: uuid.UUID,
) -> None:
    import pytest
    from sqlalchemy.exc import DBAPIError

    from app.base_corretores import leitura_portal as lp
    from tests.base_corretores.test_leitura_portal import sql
    from tests.test_producao_db import Pessoa, entrar

    anon = criar_corretor(owner_engine, tenant, "Anon PF", None, anonimizado=True)
    sql(
        owner_engine,
        "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora, status_verificado,"
        " codigo_na_seguradora, fonte) VALUES (:t, :c, 'ezze', 'sem_cadastro', :cod, 'portal')",
        t=tenant,
        c=anon,
        cod=lp.pf_codigo(CPF),
    )
    fila = _novo(owner_engine, tenant, CPF, codigo=lp.pf_codigo(CPF))
    assert _decidir(clientes["gestor"], fila, acao="nova") == 409

    for papel in ("administrativo", "comercial"):
        pessoa = Pessoa(owner_engine, tenant, f"rls_{papel}@exemplo.test", papel)
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            entrar(conn, pessoa)
            conn.execute(text("SELECT revisao_portal_aplicar(:f)"), {"f": fila})
        assert getattr(erro.value.orig, "sqlstate", None) == "42501"
        assert "sem permissão" in str(erro.value.orig)
        with pytest.raises(DBAPIError) as erro_rls, app_engine.begin() as conn:
            entrar(conn, pessoa)
            conn.execute(
                text(
                    "UPDATE fila_revisao SET decisao='ignorar', resolvido_por=:u,"
                    " resolvido_em=now() WHERE id=:f"
                ),
                {"u": pessoa.id, "f": fila},
            )
        assert getattr(erro_rls.value.orig, "sqlstate", None) == "42501"


@pytest.mark.parametrize("fonte", [None, "csv", "manual"])
def test_aprovar_mapfre_nao_grava_o_codigo_sintetico(
    clientes: dict[str, TestClient],
    owner_engine: Engine,
    tenant: uuid.UUID,
    fonte: str | None,
) -> None:
    cid = criar_corretor(owner_engine, tenant, "Omicron Ficticia", NOVA)
    if fonte:
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
                    " status_verificado, codigo_na_seguradora, fonte) VALUES"
                    " (:t, :c, 'mapfre', 'cadastrado', '123', CAST(:f AS fonte_vinculo))"
                ),
                {"t": tenant, "c": cid, "f": fonte},
            )
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo,"
                " nome_na_seguradora, status_revisao) VALUES"
                " (:t, 'mapfre', 'nome-0123456789ab', 'Omicron Ficticia', 'pendente')"
            ),
            {"t": tenant},
        )
    fila = item(
        owner_engine,
        tenant,
        "match_nome",
        None,
        seguradora="Mapfre",
        codigo="nome-0123456789ab",
        nome_na_seguradora="Omicron Ficticia",
        candidatos=[{"corretor_id": str(cid), "confianca": 100}],
        pre_aprovar=True,
    )
    assert _decidir(clientes["gestor"], fila, acao="aprovar") == 200
    (vinculo,) = consultar(
        owner_engine,
        "SELECT codigo_na_seguradora AS c FROM vinculos_seguradora"
        " WHERE corretor_id = :c AND seguradora = 'mapfre'",
        c=cid,
    )
    assert vinculo.c == ("123" if fonte else None)
