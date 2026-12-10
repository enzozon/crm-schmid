"""Spec 020 (T20-1) no banco: rascunho por token, CHECK bancário, RLS por tenant e papel,
funções internas com checagem própria e inventário de ACL. Só dados fictícios."""

import hashlib
import json
import secrets
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.conftest import criar_usuario
from tests.test_producao_db import Pessoa, entrar
from tests.test_producao_db import equipe as equipe
from tests.test_publico_pedido import CNPJ, CNPJ_B
from tests.test_publico_pedido import tenant as tenant

AVISO = hashlib.sha256(b"aviso ficticio").digest()
CONTATO = {
    "cnpj": CNPJ,
    "razao_social": "Corretora Ficticia Ltda",
    "contato_nome": "Contato Ficticio",
    "email": "contato@exemplo.com",
    "telefone": "(27) 90000-0000",
}
BANCARIAS = ("banco_codigo", "agencia", "conta", "digito", "pix_tipo", "pix_chave", "pagamento")
TABELAS = ("cadastro_leads", "cadastro_lead_historico", "funil_etapas_dia")


def h(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def novo() -> str:
    return secrets.token_urlsafe(32)


def chamar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.begin() as conn:
        return conn.execute(text(sql), params).scalar()


def detalhe(engine: Engine, sql: str, **params: Any) -> str | None:
    """DETAIL do P0001 (o campo) ou o SQLSTATE de outro erro."""
    with pytest.raises(DBAPIError) as info, engine.begin() as conn:
        conn.execute(text(sql), params)
    orig = info.value.orig
    if getattr(orig, "sqlstate", None) == "P0001":
        return getattr(orig.diag, "message_detail", None)  # type: ignore[union-attr]
    return getattr(orig, "sqlstate", None)


def criar(publico: Engine, token: str, **dados: Any) -> None:
    chamar(
        publico,
        "SELECT publico_rascunho_criar(:h, CAST(:d AS jsonb), '2026-12-09', :a)",
        h=h(token),
        d=json.dumps(CONTATO | dados),
        a=AVISO,
    )


SALVAR = "SELECT publico_rascunho_salvar(:h, :e, CAST(:d AS jsonb))"


def salvar(publico: Engine, token: str, etapa: int, **dados: Any) -> None:
    chamar(publico, SALVAR, h=h(token), e=etapa, d=json.dumps(dados))


def ler(publico: Engine, token: str) -> dict[str, Any]:
    return chamar(publico, "SELECT publico_rascunho_ler(:h)", h=h(token))  # type: ignore[no-any-return]


def lead(owner: Engine, token: str | None = None, id_: Any = None) -> dict[str, Any] | None:
    with owner.connect() as conn:
        linha = (
            conn.execute(
                text("SELECT * FROM cadastro_leads WHERE token_hash = :h OR id = :i"),
                {"h": h(token) if token else None, "i": id_},
            )
            .mappings()
            .one_or_none()
        )
    return dict(linha) if linha else None


def historico(owner: Engine, id_: Any) -> list[dict[str, Any]]:
    with owner.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                text("SELECT * FROM cadastro_lead_historico WHERE lead_id = :i ORDER BY id"),
                {"i": id_},
            ).mappings()
        ]


def como(app_engine: Engine, pessoa: Pessoa, sql: str, **params: Any) -> Any:
    with app_engine.begin() as conn:
        entrar(conn, pessoa)
        return conn.execute(text(sql), params).all()


def erro_app(app_engine: Engine, pessoa: Pessoa, sql: str, **params: Any) -> str | None:
    with pytest.raises(DBAPIError) as info, app_engine.begin() as conn:
        entrar(conn, pessoa)
        conn.execute(text(sql), params)
    orig = info.value.orig
    if getattr(orig, "sqlstate", None) == "P0001":
        return getattr(orig.diag, "message_detail", None)  # type: ignore[union-attr]
    return getattr(orig, "sqlstate", None)


def test_etapas_1_a_4_sem_chave_bancaria(
    owner_engine: Engine, publico_engine: Engine, tenant: uuid.UUID
) -> None:
    token = novo()
    criar(publico_engine, token)
    salvar(publico_engine, token, 2, seguradoras=["excelsior"])
    salvar(publico_engine, token, 3, cep="01001-000", uf="es", simples=True, aliquota_iss=2)
    salvar(publico_engine, token, 4)
    linha = lead(owner_engine, token)
    assert linha is not None
    assert linha["status"] == "a_ligar" and linha["etapa_concluida"] == 4
    assert linha["tenant_id"] == tenant and linha["email"] == "contato@exemplo.com"
    assert linha["dados"] == {
        "seguradoras": ["excelsior"],
        "cep": "01001000",
        "uf": "ES",
        "simples": True,
        "aliquota_iss": 2,
    }
    assert not set(linha["dados"]) & set(BANCARIAS)
    assert linha["aviso_versao"] == "2026-12-09" and bytes(linha["aviso_hash"]) == AVISO
    lido = ler(publico_engine, token)
    assert lido["etapa_concluida"] == 4 and lido["contato"]["cnpj"] == CNPJ
    assert lido["dados"]["seguradoras"] == ["excelsior"]


@pytest.mark.parametrize("chave", BANCARIAS)
def test_chave_bancaria_recusada_e_check(
    owner_engine: Engine, publico_engine: Engine, tenant: uuid.UUID, chave: str
) -> None:
    token = novo()
    criar(publico_engine, token)
    antes = lead(owner_engine, token)
    assert detalhe(publico_engine, SALVAR, h=h(token), e=2, d=json.dumps({chave: "1"})) == chave
    assert lead(owner_engine, token) == antes
    # mesmo um UPDATE direto do operador esbarra no CHECK
    with pytest.raises(DBAPIError) as info, owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE cadastro_leads SET dados = CAST(:d AS jsonb)"),
            {"d": json.dumps({chave: "1"})},
        )
    assert getattr(info.value.orig, "sqlstate", None) == "23514"


def test_chave_desconhecida_nao_ecoa(publico_engine: Engine, tenant: uuid.UUID) -> None:
    token = novo()
    criar(publico_engine, token)
    d = json.dumps({"fulano@exemplo.com": "x"})
    assert detalhe(publico_engine, SALVAR, h=h(token), e=2, d=d) == "dados"


def test_isolamento_por_token(
    owner_engine: Engine, publico_engine: Engine, tenant: uuid.UUID
) -> None:
    a, b = novo(), novo()
    criar(publico_engine, a)
    criar(publico_engine, b, contato_nome="Outro Contato Ficticio")  # mesmo CNPJ: dois leads
    antes_b = lead(owner_engine, b)
    assert ler(publico_engine, a)["contato"]["contato_nome"] == "Contato Ficticio"
    salvar(publico_engine, a, 2, seguradoras=["mapfre"])
    chamar(publico_engine, "SELECT publico_rascunho_descartar(:h)", h=h(a))
    assert lead(owner_engine, a) is None
    assert lead(owner_engine, b) == antes_b
    assert detalhe(publico_engine, "SELECT publico_rascunho_ler(:h)", h=h(a)) == "token"
    chamar(publico_engine, "SELECT publico_rascunho_descartar(:h)", h=h(novo()))  # sem erro


def test_descartar_apaga_historico(
    owner_engine: Engine, publico_engine: Engine, tenant: uuid.UUID
) -> None:
    token = novo()
    criar(publico_engine, token)
    salvar(publico_engine, token, 2)
    id_ = lead(owner_engine, token)["id"]  # type: ignore[index]
    assert len(historico(owner_engine, id_)) == 1
    chamar(publico_engine, "SELECT publico_rascunho_descartar(:h)", h=h(token))
    assert lead(owner_engine, id_=id_) is None and historico(owner_engine, id_) == []


def test_crm_publico_sem_select_e_so_as_publico(publico_engine: Engine, tenant: uuid.UUID) -> None:
    for tabela in TABELAS:
        assert detalhe(publico_engine, f"SELECT 1 FROM {tabela}") == "42501"
    with publico_engine.connect() as conn:
        executa = set(
            conn.execute(
                text(
                    "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
                    " WHERE n.nspname = 'public'"
                    " AND has_function_privilege('crm_publico', p.oid, 'EXECUTE')"
                    " AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid"
                    " AND d.classid = 'pg_proc'::regclass AND d.deptype = 'e')"
                )
            ).scalars()
        )
    assert {
        "publico_rascunho_criar",
        "publico_rascunho_salvar",
        "publico_rascunho_ler",
        "publico_rascunho_descartar",
        "publico_funil_evento",
        "publico_criar_pedido",
    } <= executa
    assert all(nome.startswith("publico_") for nome in executa)
    assert "cadastro_criar_pedido_portal" not in executa


def _lead_y(owner: Engine, tenant_y: uuid.UUID) -> uuid.UUID:
    with owner.begin() as conn:
        id_: uuid.UUID = conn.execute(
            text(
                "INSERT INTO cadastro_leads (tenant_id, cnpj, telefone, etapa_concluida,"
                " aviso_versao, aviso_hash) VALUES (:t, :c, '27900000000', 1, 'v', :a)"
                " RETURNING id"
            ),
            {"t": tenant_y, "c": CNPJ_B, "a": AVISO},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO funil_etapas_dia (tenant_id, dia, etapa, acao, total)"
                " VALUES (:t, current_date, 1, 'entrou', 7)"
            ),
            {"t": tenant_y},
        )
        conn.execute(
            text(
                "INSERT INTO cadastro_lead_historico (tenant_id, lead_id, tipo)"
                " VALUES (:t, :l, 'link')"
            ),
            {"t": tenant_y, "l": id_},
        )
    return id_


def test_rls_por_tenant_e_papel(
    owner_engine: Engine,
    app_engine: Engine,
    publico_engine: Engine,
    equipe: dict[str, Pessoa],
) -> None:
    token = novo()
    criar(publico_engine, token)
    salvar(publico_engine, token, 2)
    chamar(publico_engine, "SELECT publico_funil_evento(1, 'entrou', NULL, NULL)")
    id_x = lead(owner_engine, token)["id"]  # type: ignore[index]
    id_y = _lead_y(owner_engine, equipe["gestor_t2"].tenant)
    for nome in ("gestor", "administrativo"):
        for tabela in TABELAS:
            linhas = como(app_engine, equipe[nome], f"SELECT tenant_id FROM {tabela}")
            assert {r.tenant_id for r in linhas} == {equipe["gestor"].tenant}
    assert [
        r.id for r in como(app_engine, equipe["gestor_t2"], "SELECT id FROM cadastro_leads")
    ] == [id_y]
    for tabela in TABELAS:
        assert como(app_engine, equipe["comercial"], f"SELECT 1 FROM {tabela}") == []
    # crm_app só lê: escrita direta é recusada
    for sql in (
        "UPDATE cadastro_leads SET status = 'liguei'",
        "DELETE FROM cadastro_leads",
        "INSERT INTO funil_etapas_dia (tenant_id, dia, etapa, acao) VALUES"
        " (app_current_tenant(), current_date, 1, 'entrou')",
    ):
        assert erro_app(app_engine, equipe["gestor"], sql) == "42501"
    assert lead(owner_engine, id_=id_x)["status"] == "a_ligar"  # type: ignore[index]


def test_funcoes_internas_conferem_tenant_e_papel(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    token = novo()
    criar(publico_engine, token)
    id_ = lead(owner_engine, token)["id"]  # type: ignore[index]
    antes = lead(owner_engine, id_=id_)
    atualizar = "SELECT funil_lead_atualizar(:i, CAST(:m AS jsonb))"
    link = "SELECT funil_lead_gerar_link(:i, :h)"
    m = json.dumps({"status": "liguei"})
    assert erro_app(app_engine, equipe["gestor_t2"], atualizar, i=id_, m=m) == "P0002"
    assert erro_app(app_engine, equipe["gestor_t2"], link, i=id_, h=h(novo())) == "P0002"
    assert erro_app(app_engine, equipe["comercial"], atualizar, i=id_, m=m) == "42501"
    assert erro_app(app_engine, equipe["comercial"], link, i=id_, h=h(novo())) == "42501"
    assert lead(owner_engine, id_=id_) == antes and historico(owner_engine, id_) == []


def test_retomada_pelo_link_e_link_duas_vezes(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    sessao = novo()
    criar(publico_engine, sessao)
    id_ = lead(owner_engine, sessao)["id"]  # type: ignore[index]
    gestor = equipe["gestor"]
    como(
        app_engine,
        gestor,
        "SELECT funil_lead_atualizar(:i, CAST(:m AS jsonb))",
        i=id_,
        m=json.dumps({"status": "liguei"}),
    )
    primeiro, segundo = novo(), novo()
    for token in (primeiro, segundo):
        como(app_engine, gestor, "SELECT funil_lead_gerar_link(:i, :h)", i=id_, h=h(token))
    assert detalhe(publico_engine, "SELECT publico_rascunho_ler(:h)", h=h(primeiro)) == "token"
    assert detalhe(publico_engine, "SELECT publico_rascunho_ler(:h)", h=h(sessao)) == "token"
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE cadastro_leads SET retomado_em = now() - interval '3 days'"),
        )
    salvar(publico_engine, segundo, 2, seguradoras=["mapfre"])
    linha = lead(owner_engine, id_=id_)
    assert linha is not None and linha["status"] == "retomou"
    hist = historico(owner_engine, id_)
    links = [r for r in hist if r["tipo"] == "link"]
    assert len(links) == 2 and all(r["de"] is None and r["para"] is None for r in links)
    assert all(r["autor_id"] == gestor.id for r in links)
    assert {(r["tipo"], r["de"], r["para"], r["autor_id"]) for r in hist[-2:]} == {
        ("status", "liguei", "retomou", None),
        ("retomada", None, "2", None),
    }
    with owner_engine.connect() as conn:
        assert conn.execute(
            text("SELECT retomado_em > now() - interval '1 minute' FROM cadastro_leads")
        ).scalar_one()
    # a gravação pela sessão não encurta o link de 7 dias
    assert (linha["token_expira_em"] - linha["retomado_em"]).days >= 6


def test_validade_dos_tokens(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    sessao, link = novo(), novo()
    criar(publico_engine, sessao)
    criar(publico_engine, novo(), contato_nome="Segundo Ficticio")
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE cadastro_leads SET token_expira_em = now() - interval '1 second'"
                " WHERE token_hash = :h"
            ),
            {"h": h(sessao)},
        )
    assert detalhe(publico_engine, "SELECT publico_rascunho_ler(:h)", h=h(sessao)) == "token"
    assert detalhe(publico_engine, SALVAR, h=h(sessao), e=2, d="{}") == "token"
    with owner_engine.connect() as conn:
        id_ = conn.execute(
            text("SELECT id FROM cadastro_leads WHERE contato_nome = 'Segundo Ficticio'")
        ).scalar_one()
    expira = como(
        app_engine, equipe["gestor"], "SELECT funil_lead_gerar_link(:i, :h)", i=id_, h=h(link)
    )[0][0]
    assert 6.9 < (expira - lead(owner_engine, link)["criado_em"]).total_seconds() / 86400 < 7.1  # type: ignore[index]
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE cadastro_leads SET token_expira_em = token_expira_em - interval '7 days'"
                " WHERE id = :i"
            ),
            {"i": id_},
        )
    assert detalhe(publico_engine, "SELECT publico_rascunho_ler(:h)", h=h(link)) == "token"


def test_cnpj_imutavel_e_etapa_nao_regride(
    owner_engine: Engine, publico_engine: Engine, tenant: uuid.UUID
) -> None:
    token = novo()
    criar(publico_engine, token)
    salvar(publico_engine, token, 4)
    assert detalhe(publico_engine, SALVAR, h=h(token), e=1, d=json.dumps({"cnpj": CNPJ_B})) == (
        "cnpj"
    )
    salvar(publico_engine, token, 2, seguradoras=["excelsior"])
    assert lead(owner_engine, token)["etapa_concluida"] == 4  # type: ignore[index]
    salvar(publico_engine, token, 1, cnpj=CNPJ, contato_nome="Nome Novo Ficticio")
    assert lead(owner_engine, token)["contato_nome"] == "Nome Novo Ficticio"  # type: ignore[index]
    # ao menos um telefone continua obrigatório
    assert detalhe(publico_engine, SALVAR, h=h(token), e=1, d=json.dumps({"telefone": None})) == (
        "telefone"
    )


def test_validacao_vira_campo_nunca_500(publico_engine: Engine, tenant: uuid.UUID) -> None:
    criar_sql = "SELECT publico_rascunho_criar(:h, CAST(:d AS jsonb), 'v', :a)"
    for campo, valor in (("email", "invalido"), ("telefone", "abc"), ("cnpj", "11111111111111")):
        d = json.dumps(CONTATO | {campo: valor})
        assert detalhe(publico_engine, criar_sql, h=h(novo()), d=d, a=AVISO) == campo
    sem_tel = {k: v for k, v in CONTATO.items() if k != "telefone"}
    assert detalhe(publico_engine, criar_sql, h=h(novo()), d=json.dumps(sem_tel), a=AVISO) == (
        "telefone"
    )
    assert (
        detalhe(publico_engine, criar_sql, h=h(novo()), d=json.dumps(CONTATO), a=b"curto")
        == "aviso"
    )
    token = novo()
    criar(publico_engine, token)
    grande = {
        c: [secrets.token_hex(50) for _ in range(30)]
        for c in ("multicalculo", "foco", "seguradoras")
    }
    salvar(publico_engine, token, 2, **{"multicalculo": grande["multicalculo"]})
    salvar(publico_engine, token, 2, **{"foco": grande["foco"]})
    assert (
        detalhe(
            publico_engine, SALVAR, h=h(token), e=2, d=json.dumps(grande | {"susep": "x" * 200})
        )
        == "dados"
    )


def test_responsavel_e_observacao(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    token = novo()
    criar(publico_engine, token)
    id_ = lead(owner_engine, token)["id"]  # type: ignore[index]
    tenant = equipe["gestor"].tenant
    inativo = criar_usuario(owner_engine, tenant, "inativo@exemplo.test", "gestor", ativo=False)
    pendente = criar_usuario(owner_engine, tenant, "pendente@exemplo.test", "gestor", senha=None)
    sql = "SELECT funil_lead_atualizar(:i, CAST(:m AS jsonb))"
    for recusado in (
        equipe["comercial"].id,
        equipe["gestor_t2"].id,
        inativo,
        pendente,
        "nao-e-uuid",
    ):
        m = json.dumps({"responsavel_id": str(recusado)})
        assert erro_app(app_engine, equipe["gestor"], sql, i=id_, m=m) == "responsavel_id"
    adm = equipe["administrativo"].id
    m = json.dumps({"responsavel_id": str(adm), "observacao": "Ligar de manhã"})
    como(app_engine, equipe["gestor"], sql, i=id_, m=m)
    como(app_engine, equipe["gestor"], sql, i=id_, m=json.dumps({"responsavel_id": None}))
    assert lead(owner_engine, id_=id_)["responsavel_id"] is None  # type: ignore[index]
    assert lead(owner_engine, id_=id_)["observacao"] == "Ligar de manhã"  # type: ignore[index]
    hist = [(r["tipo"], r["de"], r["para"]) for r in historico(owner_engine, id_)]
    assert hist == [
        ("responsavel", None, str(adm)),
        ("observacao", None, "Ligar de manhã"),
        ("responsavel", str(adm), None),
    ]
    assert erro_app(app_engine, equipe["gestor"], sql, i=id_, m="{}") == "dados"
    m = json.dumps({"observacao": "x" * 1001})
    assert erro_app(app_engine, equipe["gestor"], sql, i=id_, m=m) == "observacao"


def test_link_recusado_para_convertido_ou_vencido(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    token = novo()
    criar(publico_engine, token)
    id_ = lead(owner_engine, token)["id"]  # type: ignore[index]
    sql = "SELECT funil_lead_gerar_link(:i, :h)"
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE cadastro_leads SET retomado_em = now() - interval '91 days'"))
    assert erro_app(app_engine, equipe["gestor"], sql, i=id_, h=h(novo())) == "lead"
    assert lead(owner_engine, id_=id_)["token_hash"] == h(token)  # type: ignore[index]


def test_funil_evento_anonimo(
    owner_engine: Engine, publico_engine: Engine, tenant: uuid.UUID
) -> None:
    evento = "SELECT publico_funil_evento(:e, :a, :c, :s)"
    chamar(publico_engine, evento, e=1, a="entrou", c=None, s=None)
    chamar(publico_engine, evento, e=1, a="concluiu", c=None, s=99999)
    chamar(publico_engine, evento, e=1, a="concluiu", c=None, s=20)
    chamar(publico_engine, evento, e=2, a="saiu", c="fulano@exemplo.com", s=None)
    chamar(publico_engine, evento, e=2, a="saiu", c="email", s=None)
    assert detalhe(publico_engine, evento, e=6, a="entrou", c=None, s=None) == "etapa"
    assert detalhe(publico_engine, evento, e=1, a="voltou", c=None, s=None) == "acao"
    with owner_engine.connect() as conn:
        linhas = {
            (r.etapa, r.acao, r.campo, r.faixa): (r.total, r.segundos_soma)
            for r in conn.execute(text("SELECT * FROM funil_etapas_dia"))
        }
        colunas = set(
            conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns"
                    " WHERE table_name = 'funil_etapas_dia'"
                )
            ).scalars()
        )
    assert linhas == {
        (1, "entrou", "", 0): (1, 0),
        (1, "concluiu", "", 5): (1, 3600),
        (1, "concluiu", "", 1): (1, 20),
        (2, "saiu", "outro", 0): (1, 0),
        (2, "saiu", "email", 0): (1, 0),
    }
    assert colunas == {
        "tenant_id",
        "dia",
        "etapa",
        "acao",
        "campo",
        "faixa",
        "total",
        "segundos_soma",
    }
