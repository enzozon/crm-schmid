"""Spec 021a (C1): vínculos de metas só pela CLI, carteira pelo código comercial, configuração só
do editor e RLS com dois inquilinos. Só dados fictícios (@exemplo.test; nomes inventados)."""

# ruff: noqa: F811  (cad é fixture importada de test_cadastro_db)

import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app import cli
from tests.conftest import (
    criar_inquilino,
    criar_sessao,
    criar_usuario,
    logar,
    novo_cliente,
)
from tests.test_cadastro_carteira_db import concluir, um
from tests.test_cadastro_db import Cad, cad, criar, dados, par_de  # noqa: F401
from tests.test_carteira_db import contexto, gerar_cnpj

HOJE = datetime.now(ZoneInfo("America/Sao_Paulo")).date()  # o "hoje" do banco (spec 021)


def vincular(email: str, *args: str) -> int:
    return cli.main(["metas-vincular-usuario", "--email", email, *args])


def metas(owner_engine: Engine, usuario: uuid.UUID) -> Any:
    with owner_engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT codigo_comercial, comercial_ativo, editor_metas_ponto"
                " FROM metas_usuarios WHERE usuario_id = :u"
            ),
            {"u": usuario},
        ).first()


def sqlstate(erro: pytest.ExceptionInfo[DBAPIError]) -> str | None:
    return getattr(erro.value.orig, "sqlstate", None)


class Time:
    """Por inquilino: editor sem código, gestor comercial com código (sem editor), comercial
    com código e gestor sem nada."""

    def __init__(self, owner_engine: Engine, tenant: uuid.UUID, sufixo: str) -> None:
        self.tenant = tenant
        self.emails = {
            "editor": f"editor{sufixo}@exemplo.test",
            "lia": f"lia{sufixo}@exemplo.test",
            "davi": f"davi{sufixo}@exemplo.test",
            "gestor": f"gestor{sufixo}@exemplo.test",
        }
        self.ids = {
            "editor": criar_usuario(owner_engine, tenant, self.emails["editor"], "gestor"),
            "lia": criar_usuario(
                owner_engine, tenant, self.emails["lia"], "gestor", codigo_comercial=None
            ),
            "davi": criar_usuario(
                owner_engine, tenant, self.emails["davi"], "comercial", codigo_comercial=None
            ),
            "gestor": criar_usuario(owner_engine, tenant, self.emails["gestor"], "gestor"),
        }
        assert vincular(self.emails["editor"], "--editor", "on") == 0
        assert vincular(self.emails["lia"], "--codigo", f"lia{sufixo}", "--comercial", "on") == 0
        assert vincular(self.emails["davi"], "--codigo", f"davi{sufixo}", "--comercial", "on") == 0

    def cliente(self, nome: str) -> TestClient:
        return logar(novo_cliente(), self.emails[nome])


@pytest.fixture
def time_a(owner_engine: Engine, tenant: uuid.UUID) -> Time:
    return Time(owner_engine, tenant, "")


@pytest.fixture
def time_b(owner_engine: Engine, time_a: Time) -> Time:
    return Time(owner_engine, criar_inquilino(owner_engine, "Outra assessoria"), "b")


# --- CLI: única via de concessão ---


def test_cli_vincula_audita_e_revoga_sessoes(owner_engine: Engine, tenant: uuid.UUID) -> None:
    alvo = criar_usuario(owner_engine, tenant, "rui@exemplo.test", "gestor")
    token = criar_sessao(owner_engine, tenant, alvo)
    [versao] = um(owner_engine, "SELECT credencial_versao FROM usuarios WHERE id = :u", u=alvo)

    assert vincular("RUI@exemplo.test", "--codigo", "rui", "--comercial", "on") == 0

    assert tuple(metas(owner_engine, alvo)) == ("rui", True, False)
    [depois] = um(owner_engine, "SELECT credencial_versao FROM usuarios WHERE id = :u", u=alvo)
    assert depois["credencial_versao"] == versao["credencial_versao"] + 1
    assert um(owner_engine, "SELECT 1 FROM sessoes WHERE usuario_id = :u", u=alvo) == []
    [aud] = um(owner_engine, "SELECT operador, antes, depois FROM auditoria_metas")
    assert aud["operador"].startswith("cli:") and aud["antes"] is None
    assert aud["depois"]["codigo_comercial"] == "rui"
    assert token  # a sessão existia antes

    # repetir sem mudança não audita nem revoga
    criar_sessao(owner_engine, tenant, alvo)
    assert vincular("rui@exemplo.test", "--comercial", "on") == 0
    assert len(um(owner_engine, "SELECT 1 FROM auditoria_metas")) == 1
    assert len(um(owner_engine, "SELECT 1 FROM sessoes WHERE usuario_id = :u", u=alvo)) == 1


def test_cli_codigo_estavel_e_nao_reatribuido(owner_engine: Engine, tenant: uuid.UUID) -> None:
    a = criar_usuario(owner_engine, tenant, "rui@exemplo.test", "gestor")
    b = criar_usuario(owner_engine, tenant, "eva@exemplo.test", "comercial", codigo_comercial=None)
    assert vincular("rui@exemplo.test", "--codigo", "rui") == 0
    assert vincular("rui@exemplo.test", "--codigo", "rui2") == 1  # código definido não muda
    assert vincular("eva@exemplo.test", "--codigo", "rui") == 1  # nem passa a outra pessoa
    assert vincular("eva@exemplo.test", "--comercial", "on") == 1  # ativo exige código
    assert vincular("eva@exemplo.test", "--codigo", "Eva!") == 1  # formato
    assert vincular("ninguem@exemplo.test", "--editor", "on") == 1
    assert tuple(metas(owner_engine, a)) == ("rui", False, False)
    assert metas(owner_engine, b) is None
    # desativar preserva o código; reativar volta ao mesmo
    assert vincular("rui@exemplo.test", "--comercial", "on") == 0
    assert vincular("rui@exemplo.test", "--comercial", "off") == 0
    assert tuple(metas(owner_engine, a)) == ("rui", False, False)


def test_funcoes_de_sessao(app_engine: Engine, owner_engine: Engine, time_a: Time) -> None:
    def ler(nome: str) -> Any:
        token = criar_sessao(owner_engine, time_a.tenant, time_a.ids[nome])
        with app_engine.begin() as conn:
            contexto(conn, time_a.tenant, token)
            return conn.execute(
                text("SELECT app_current_codigo_comercial() c, app_current_editor_metas() e")
            ).one()

    assert tuple(ler("editor")) == (None, True)  # editor sem código não importa vendas próprias
    assert tuple(ler("lia")) == ("lia", False)
    assert tuple(ler("gestor")) == (None, False)
    assert vincular(time_a.emails["lia"], "--comercial", "off") == 0
    assert tuple(ler("lia")) == (None, False)  # código só vale ativo


# --- teste negativo de privilégio ---


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE metas_usuarios SET editor_metas_ponto = true",
        "UPDATE metas_usuarios SET codigo_comercial = 'outro'",
        "INSERT INTO metas_usuarios (tenant_id, usuario_id, editor_metas_ponto)"
        " VALUES (:t, :u, true)",
        "DELETE FROM metas_usuarios",
        "SELECT metas_vincular_usuario(:e, 'novo', true, true, 'invasor')",
    ],
)
def test_crm_app_e_crm_auth_nao_concedem(
    app_engine: Engine, auth_engine: Engine, owner_engine: Engine, time_a: Time, sql: str
) -> None:
    lia = time_a.ids["lia"]
    token = criar_sessao(owner_engine, time_a.tenant, lia)
    params = {"t": time_a.tenant, "u": time_a.ids["gestor"], "e": time_a.emails["lia"]}
    for engine in (app_engine, auth_engine):
        with pytest.raises(DBAPIError) as erro, engine.begin() as conn:
            contexto(conn, time_a.tenant, token)
            conn.execute(text(sql), params)
        assert sqlstate(erro) == "42501"
    assert tuple(metas(owner_engine, lia)) == ("lia", True, False)
    assert metas(owner_engine, time_a.ids["gestor"]) is None


def test_gestor_comum_nao_concede_pela_api(owner_engine: Engine, time_a: Time) -> None:
    lia = time_a.cliente("lia")  # gestor no CRM inteiro, com código, sem editor
    for corpo in (
        {"editor_metas_ponto": True},
        {"codigo_comercial": "outro"},
        {"comercial_ativo": False},
    ):
        assert lia.patch(f"/usuarios/{time_a.ids['gestor']}", json=corpo).status_code == 422
        assert lia.patch(f"/usuarios/{time_a.ids['lia']}", json=corpo).status_code == 422
        assert lia.patch("/metas/configuracao", json=corpo).status_code == 422
    editor = time_a.cliente("editor")
    resp = editor.patch("/metas/configuracao", json={"editor_metas_ponto": True})
    assert resp.status_code == 422  # nem o editor concede pela API
    assert tuple(metas(owner_engine, time_a.ids["lia"])) == ("lia", True, False)
    assert metas(owner_engine, time_a.ids["gestor"]) is None
    assert len(um(owner_engine, "SELECT 1 FROM metas_vigencias")) == 0


# --- carteira desacoplada do papel ---


def test_comercial_promovido_a_gestor_segue_responsavel(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    criar_usuario(owner_engine, tenant, "chefe@exemplo.test", "gestor")
    ana = criar_usuario(
        owner_engine, tenant, "ana@exemplo.test", "comercial", codigo_comercial="ana"
    )
    sem = criar_usuario(owner_engine, tenant, "sem@exemplo.test", "gestor")
    cli_gestor = logar(novo_cliente(), "chefe@exemplo.test")
    criado = cli_gestor.post(
        "/corretores",
        json={"tipo": "pj", "documento": gerar_cnpj("111111110001"), "nome": "Corretora Um",
              "responsavel_id": str(ana)},
    )  # fmt: skip
    assert criado.status_code == 201, criado.text
    corretor = criado.json()["id"]

    with owner_engine.begin() as conn:  # promoção a gestor; o código segue ativo
        conn.execute(text("UPDATE usuarios SET papel = 'gestor' WHERE id = :u"), {"u": ana})

    ids = [r["id"] for r in cli_gestor.get("/usuarios/responsaveis").json()]
    assert ids == [str(ana)]  # gestores sem código fora
    detalhe = cli_gestor.get(f"/corretores/{corretor}").json()
    assert detalhe["responsavel"]["valido"] is True
    [item] = cli_gestor.get("/corretores").json()["itens"]
    assert item["responsavel"]["valido"] is True
    # o gatilho aceita o gestor com código e recusa o gestor sem código
    outro = {"tipo": "pj", "nome": "Corretora Dois", "responsavel_id": str(ana)}
    resp = cli_gestor.post("/corretores", json={**outro, "documento": gerar_cnpj("222222220001")})
    assert resp.status_code == 201
    resp = cli_gestor.post(
        "/corretores",
        json={**outro, "documento": gerar_cnpj("333333330001"), "responsavel_id": str(sem)},
    )
    assert resp.status_code == 422
    troca = cli_gestor.put(f"/corretores/{corretor}/responsavel", json={"responsavel_id": str(sem)})
    assert troca.status_code == 422

    # código desativado: deixa de ser responsável válido
    assert vincular("ana@exemplo.test", "--comercial", "off") == 0
    cli_gestor = logar(novo_cliente(), "chefe@exemplo.test")
    assert cli_gestor.get("/usuarios/responsaveis").json() == []
    assert cli_gestor.get(f"/corretores/{corretor}").json()["responsavel"]["valido"] is False


def test_promover_pedido_usa_codigo_comercial(
    app_engine: Engine, owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    tenant = cad.tenant
    inativo = criar_usuario(owner_engine, tenant, "ivo@exemplo.test", "comercial")
    legado = criar_usuario(owner_engine, tenant, "leo@exemplo.test", "comercial")
    assert vincular("comercial@exemplo.com", "--codigo", "com", "--comercial", "on") == 0
    assert vincular("ivo@exemplo.test", "--codigo", "ivo") == 0  # linha com comercial_ativo=false
    with owner_engine.begin() as conn:  # o comercial do cadastro vira gestor; mantém o código
        conn.execute(text("UPDATE usuarios SET papel = 'gestor' WHERE id = :u"), {"u": cad.com.id})
    cnpjs = [None, "444444440001", "555555550001", "666666660001"]
    for cnpj in cnpjs:
        extra = {"cnpj": gerar_cnpj(cnpj)} if cnpj else {}
        criar(publico_engine, dados(seguradoras=("excelsior",), **extra))
    pedidos = um(owner_engine, "SELECT id FROM pedidos_cadastro ORDER BY criado_em, id")
    # gestor com código; gestor sem código, comercial com vínculo inativo -> "A distribuir";
    # comercial ainda sem vínculo (transição) segue responsável
    responsaveis = [cad.com.id, cad.gestor.id, inativo, legado]
    with owner_engine.begin() as conn:
        for pedido, r in zip(pedidos, responsaveis, strict=True):
            conn.execute(
                text("UPDATE pedidos_cadastro SET responsavel_id = :r WHERE id = :p"),
                {"r": r, "p": pedido["id"]},
            )
    pares = um(
        owner_engine,
        "SELECT s.id, s.pedido_id FROM pedido_seguradoras s WHERE s.seguradora = 'excelsior'",
    )
    for par in pares:
        concluir(app_engine, owner_engine, cad, par["id"])
    resp = {
        r["pedido"]: (r["responsavel_id"], r["sistema"])
        for r in um(
            owner_engine,
            "SELECT p.id AS pedido, c.responsavel_id, u.sistema FROM pedidos_cadastro p"
            " JOIN corretores c ON c.id = p.corretor_id JOIN usuarios u ON u.id = c.responsavel_id",
        )
    }
    assert resp[pedidos[0]["id"]] == (cad.com.id, False)
    assert resp[pedidos[1]["id"]][1] is True
    assert resp[pedidos[2]["id"]][1] is True
    assert resp[pedidos[3]["id"]] == (legado, False)


def test_transicao_comercial_sem_vinculo(owner_engine: Engine, tenant: uuid.UUID) -> None:
    """Até o operador vincular, papel comercial sem linha em metas_usuarios segue válido;
    com linha, vale só comercial_ativo; gestor sem código nunca."""
    criar_usuario(owner_engine, tenant, "chefe@exemplo.test", "gestor")
    leo = criar_usuario(owner_engine, tenant, "leo@exemplo.test", "comercial")
    ivo = criar_usuario(owner_engine, tenant, "ivo@exemplo.test", "comercial")
    sem = criar_usuario(owner_engine, tenant, "sem@exemplo.test", "gestor")
    assert vincular("ivo@exemplo.test", "--editor", "off") == 0  # linha sem código, inativa
    cliente = logar(novo_cliente(), "chefe@exemplo.test")
    assert [r["id"] for r in cliente.get("/usuarios/responsaveis").json()] == [str(leo)]
    base = {"tipo": "pj", "nome": "Corretora Tres"}
    criado = cliente.post(
        "/corretores",
        json={**base, "documento": gerar_cnpj("777777770001"), "responsavel_id": str(leo)},
    )
    assert criado.status_code == 201, criado.text
    assert criado.json()["responsavel"]["valido"] is True
    for i, recusado in enumerate((ivo, sem)):
        resp = cliente.post(
            "/corretores",
            json={
                **base,
                "documento": gerar_cnpj(f"88888888000{i}"),
                "responsavel_id": str(recusado),
            },
        )
        assert resp.status_code == 422
    # vínculo inativo posterior tira a validade de quem já tem carteira
    assert vincular("leo@exemplo.test", "--codigo", "leo") == 0
    assert (
        cliente.get(f"/corretores/{criado.json()['id']}").json()["responsavel"]["valido"] is False
    )


# --- configuração ---


def test_editor_gere_vigencias_preservando_historico(owner_engine: Engine, time_a: Time) -> None:
    editor = time_a.cliente("editor")
    davi = str(time_a.ids["davi"])
    inicio = HOJE - timedelta(days=60)
    resp = editor.patch(
        "/metas/configuracao",
        json={
            "vigencias_novas": [
                {"tipo": "ponto", "usuario_id": davi, "active_from": str(inicio)},
                {"tipo": "acumulado", "usuario_id": davi, "seguradora_codigo": "bradesco",
                 "active_from": str(inicio)},
                {"tipo": "produto", "usuario_id": davi, "seguradora_codigo": "axa",
                 "produto": "Vida", "active_from": str(inicio)},
            ],
            "aliases_novos": [{"alias": "Áxa Seguros", "seguradora_codigo": "axa"}],
            "datas": {"inicio_programa": "2026-11-01"},
        },
    )  # fmt: skip
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert {v["tipo"] for v in corpo["vigencias"]} == {"ponto", "acumulado", "produto"}
    assert all(v["criado_por"] == str(time_a.ids["editor"]) for v in corpo["vigencias"])
    assert [a["alias"] for a in corpo["aliases"]] == ["axaseguros"]
    ponto = next(v for v in corpo["vigencias"] if v["tipo"] == "ponto")

    # desabilitar (fim ontem) e reabilitar depois preserva o período anterior
    ontem = HOJE - timedelta(days=1)
    resp = editor.patch(
        "/metas/configuracao",
        json={"vigencias_encerrar": [{"id": ponto["id"], "active_until": str(ontem)}]},
    )
    assert resp.status_code == 200
    sobreposta = {"tipo": "ponto", "usuario_id": davi, "active_from": str(ontem)}
    assert (
        editor.patch("/metas/configuracao", json={"vigencias_novas": [sobreposta]}).status_code
        == 409
    )
    nova = {"tipo": "ponto", "usuario_id": davi, "active_from": str(HOJE + timedelta(days=5))}
    assert editor.patch("/metas/configuracao", json={"vigencias_novas": [nova]}).status_code == 200
    # período encerrado no passado não se reescreve
    resp = editor.patch(
        "/metas/configuracao",
        json={"vigencias_encerrar": [{"id": ponto["id"], "active_until": str(HOJE)}]},
    )
    assert resp.status_code == 409
    corpo = editor.get("/metas/configuracao").json()
    periodos = [
        (v["active_from"], v["active_until"]) for v in corpo["vigencias"] if v["tipo"] == "ponto"
    ]
    assert periodos == [(str(inicio), str(ontem)), (nova["active_from"], None)]

    # datas: só acrescenta
    editor.patch("/metas/configuracao", json={"datas": {"inicio_programa": "2026-12-01"}})
    datas = editor.get("/metas/configuracao").json()["datas"]
    assert [d["valor"] for d in datas] == ["2026-11-01", "2026-12-01"]


def test_configuracao_valida_entradas(owner_engine: Engine, time_a: Time, time_b: Time) -> None:
    editor = time_a.cliente("editor")

    def patch(corpo: dict[str, Any]) -> int:
        return editor.patch("/metas/configuracao", json=corpo).status_code

    hoje = str(HOJE)
    gestor = str(time_a.ids["gestor"])
    assert patch({"vigencias_novas": [{"tipo": "acumulado", "usuario_id": gestor,
                  "seguradora_codigo": "bradesco", "active_from": hoje}]}) == 422  # fmt: skip
    assert patch({"vigencias_novas": [{"tipo": "acumulado", "usuario_id": str(time_a.ids["davi"]),
                  "seguradora_codigo": "inexistente", "active_from": hoje}]}) == 422  # fmt: skip
    assert patch({"vigencias_novas": [{"tipo": "ponto", "usuario_id": str(time_a.ids["davi"]),
                  "seguradora_codigo": "bradesco", "active_from": hoje}]}) == 422  # fmt: skip
    # FK cruzada: pessoa de outro inquilino
    assert patch({"vigencias_novas": [{"tipo": "ponto", "usuario_id": str(time_b.ids["davi"]),
                  "active_from": hoje}]}) == 422  # fmt: skip
    assert patch({"aliases_novos": [{"alias": "!!", "seguradora_codigo": "axa"}]}) == 422
    assert patch({"aliases_novos": [{"alias": "AXA BR", "seguradora_codigo": "axa"}]}) == 200
    assert patch({"aliases_novos": [{"alias": "axabr", "seguradora_codigo": "axa"}]}) == 409
    assert patch({"vigencias_encerrar": [{"id": str(uuid.uuid4()), "active_until": hoje}]}) == 404
    assert len(um(owner_engine, "SELECT 1 FROM metas_vigencias")) == 0


def test_configuracao_pessoas_ativas_e_mensagens_vigencia(
    owner_engine: Engine, time_a: Time
) -> None:
    inativo_sistema = criar_usuario(
        owner_engine, time_a.tenant, "desligado@exemplo.test", "comercial", ativo=False
    )
    sem_comercial = criar_usuario(
        owner_engine, time_a.tenant, "ivo@exemplo.test", "comercial", codigo_comercial=None
    )
    assert vincular("ivo@exemplo.test", "--codigo", "ivo") == 0  # comercial_ativo=False

    editor = time_a.cliente("editor")
    cfg = editor.get("/metas/configuracao")
    assert cfg.status_code == 200
    pessoas_ids = {p["id"] for p in cfg.json()["pessoas"]}
    assert str(inativo_sistema) in pessoas_ids  # continua listado: vigências antigas mantêm o nome
    assert {str(time_a.ids["davi"]), str(sem_comercial)} <= pessoas_ids

    # Comercial ativo + Bradesco acumulado: grava com sucesso
    ok = editor.patch(
        "/metas/configuracao",
        json={
            "vigencias_novas": [
                {
                    "tipo": "acumulado",
                    "usuario_id": str(time_a.ids["davi"]),
                    "seguradora_codigo": "bradesco",
                    "active_from": "2026-12-01",
                }
            ]
        },
    )
    assert ok.status_code in (200, 201), ok.text
    assert any(
        v["tipo"] == "acumulado"
        and v["usuario_id"] == str(time_a.ids["davi"])
        and v["seguradora_codigo"] == "bradesco"
        for v in ok.json()["vigencias"]
    )

    # Sem comercial ativo (CR422): mensagem clara
    for uid in (sem_comercial, inativo_sistema):
        erro_422 = editor.patch(
            "/metas/configuracao",
            json={
                "vigencias_novas": [
                    {
                        "tipo": "acumulado",
                        "usuario_id": str(uid),
                        "seguradora_codigo": "bradesco",
                        "active_from": "2026-12-01",
                    }
                ]
            },
        )
        assert erro_422.status_code == 422
        assert erro_422.json()["detail"] == "Essa pessoa não está como comercial ativa nas metas"

    # Vigência sobreposta (CR409): mensagem clara
    erro_409 = editor.patch(
        "/metas/configuracao",
        json={
            "vigencias_novas": [
                {
                    "tipo": "acumulado",
                    "usuario_id": str(time_a.ids["davi"]),
                    "seguradora_codigo": "bradesco",
                    "active_from": "2026-12-15",
                }
            ]
        },
    )
    assert erro_409.status_code == 409
    assert erro_409.json()["detail"] == "Já existe vigência nesse período"


def test_leitura_por_perfil(time_a: Time) -> None:
    assert time_a.cliente("gestor").get("/metas/configuracao").status_code == 403
    for nome, editor in (("lia", False), ("davi", False), ("editor", True)):
        corpo = time_a.cliente(nome).get("/metas/configuracao").json()
        assert corpo["editor"] is editor
    davi = time_a.cliente("davi")
    resp = davi.patch("/metas/configuracao", json={"datas": {"inicio_ponto": str(HOJE)}})
    assert resp.status_code == 403


# --- RLS: duas pessoas por inquilino, dois inquilinos ---


def test_rls_isola_inquilinos(
    app_engine: Engine, owner_engine: Engine, time_a: Time, time_b: Time
) -> None:
    for t in (time_a, time_b):
        cliente = t.cliente("editor")
        resp = cliente.patch(
            "/metas/configuracao",
            json={
                "vigencias_novas": [
                    {"tipo": "ponto", "usuario_id": str(t.ids[p]), "active_from": str(HOJE)}
                    for p in ("lia", "davi")
                ],
                "aliases_novos": [{"alias": f"x{t.tenant.hex[:6]}", "seguradora_codigo": "axa"}],
            },
        )  # fmt: skip
        assert resp.status_code == 200, resp.text
    vig_b = um(
        owner_engine, "SELECT id FROM metas_vigencias WHERE tenant_id = :t", t=time_b.tenant
    )[0]["id"]
    alias_b = um(
        owner_engine,
        "SELECT id FROM metas_seguradora_aliases WHERE tenant_id = :t",
        t=time_b.tenant,
    )[0]["id"]

    token = criar_sessao(owner_engine, time_a.tenant, time_a.ids["davi"])
    with app_engine.begin() as conn:
        contexto(conn, time_a.tenant, token)
        usuarios = set(conn.execute(text("SELECT usuario_id FROM metas_usuarios")).scalars())
        assert usuarios == {time_a.ids[p] for p in ("editor", "lia", "davi")}
        vig = set(conn.execute(text("SELECT tenant_id FROM metas_vigencias")).scalars())
        assert vig == {time_a.tenant}
        por_id = conn.execute(text("SELECT 1 FROM metas_vigencias WHERE id = :i"), {"i": vig_b})
        assert por_id.first() is None
        aliases = conn.execute(text("SELECT count(*) FROM metas_seguradora_aliases")).scalar()
        assert aliases == 1
        # comercial não grava, nem por SQL direto
        alterou = conn.execute(
            text("UPDATE metas_vigencias SET active_until = :d RETURNING id"), {"d": HOJE}
        ).first()
        assert alterou is None

    # o editor de A não encerra vigência nem apaga alias de B (404), nem cria em B
    editor_a = time_a.cliente("editor")
    resp = editor_a.patch(
        "/metas/configuracao",
        json={"vigencias_encerrar": [{"id": str(vig_b), "active_until": str(HOJE)}]},
    )
    assert resp.status_code == 404
    assert (
        editor_a.patch("/metas/configuracao", json={"aliases_remover": [str(alias_b)]}).status_code
        == 404
    )
    token_editor = criar_sessao(owner_engine, time_a.tenant, time_a.ids["editor"])
    with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
        contexto(conn, time_a.tenant, token_editor)
        conn.execute(
            text(
                "INSERT INTO metas_vigencias (tenant_id, tipo, usuario_id, active_from,"
                " criado_por) VALUES (:t, 'ponto', :u, :d, :u)"
            ),
            {"t": time_b.tenant, "u": time_b.ids["davi"], "d": HOJE},
        )
    # o gatilho não acha a pessoa de B (CR422) antes de a RLS recusar a linha (42501)
    assert sqlstate(erro) in {"42501", "CR422"}
    # gestor sem editor nem código não lê a configuração do próprio inquilino
    token_gestor = criar_sessao(owner_engine, time_a.tenant, time_a.ids["gestor"])
    with app_engine.begin() as conn:
        contexto(conn, time_a.tenant, token_gestor)
        assert conn.execute(text("SELECT count(*) FROM metas_vigencias")).scalar() == 0
    assert len(um(owner_engine, "SELECT 1 FROM metas_vigencias")) == 4


def test_grants(owner_engine: Engine) -> None:
    [linha] = um(
        owner_engine,
        "SELECT has_function_privilege('crm_app',"
        " 'metas_vincular_usuario(text, text, boolean, boolean, text)', 'EXECUTE') AS app,"
        " has_function_privilege('crm_auth',"
        " 'metas_vincular_usuario(text, text, boolean, boolean, text)', 'EXECUTE') AS auth,"
        " has_table_privilege('crm_app', 'metas_usuarios', 'UPDATE') AS upd,"
        " has_table_privilege('crm_auth', 'metas_usuarios', 'SELECT') AS auth_sel,"
        " has_table_privilege('crm_app', 'auditoria_metas', 'SELECT') AS aud,"
        " (SELECT relforcerowsecurity FROM pg_class WHERE relname = 'metas_usuarios') AS forca",
    )
    assert dict(linha) == {
        "app": False, "auth": False, "upd": False, "auth_sel": False, "aud": False, "forca": True,
    }  # fmt: skip
