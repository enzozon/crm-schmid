"""Spec 010 no banco: portal do corretor. Dois tenants, corretores A e B, linhas não vinculadas,
prévia, substituído e duas seguradoras; o corretor lê só pelas portal_* e só o próprio.
Só dados fictícios (@exemplo.test, documentos gerados)."""

import subprocess
import threading
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

import tests.test_carteira_db as carteira
from app.auth.seguranca import gerar_hash_senha, hash_token
from tests.conftest import (
    criar_inquilino,
    criar_sessao,
    criar_usuario,
    exige_crm_auth,
    logar_2fa,
    novo_cliente,
)

BACKEND = Path(__file__).resolve().parent.parent
REF = date(2026, 11, 20)
REF_ANO_ANTERIOR = date(2025, 12, 31)
REF_SO_B = date(2026, 9, 20)
COMPETENCIA = date(2026, 10, 1)
SEGURADO_A = "Segurado Ficticio Alfa"
SEGURADO_B = "Segurado Ficticio Beta"
TERMO = "2026-12-01-rascunho"
Pessoa = carteira.Pessoa
contexto = carteira.contexto


@dataclass
class Mundo:
    tenant: uuid.UUID
    tenant2: uuid.UUID
    gestor: Pessoa
    administrativo: Pessoa
    comercial: Pessoa
    gestor2: Pessoa
    corretores: dict[str, uuid.UUID]  # a, b, n (prospecto), z (tenant 2)
    usuarios: dict[str, uuid.UUID]  # a, b, z (corretores externos)
    tokens: dict[str, str]


def sqlstate(erro: BaseException) -> str | None:
    return getattr(getattr(erro, "orig", None), "sqlstate", None)


def erro_sql(conn: Connection, sql: str, params: dict[str, Any] | None = None) -> str | None:
    ponto = conn.begin_nested()
    try:
        conn.execute(text(sql), params or {})
    except DBAPIError as erro:
        return sqlstate(erro)
    finally:
        ponto.rollback()
    return None


def lote(
    conn: Connection,
    tenant: uuid.UUID,
    usuario: uuid.UUID,
    fonte: str,
    referencia: date,
    situacao: str = "ativo",
    seguradora: str = "bradesco",
) -> uuid.UUID:
    confirmado = "now()" if situacao in ("ativo", "substituido") else "NULL"
    importacao: uuid.UUID = conn.execute(
        text(
            "INSERT INTO importacoes_producao (tenant_id, fonte, referencia, situacao, seguradora,"
            f" importado_por, confirmado_em) VALUES (:t, CAST(:f AS fonte_producao), :r,"
            f" CAST(:s AS situacao_importacao), :seg, :u, {confirmado}) RETURNING id"
        ),
        {"t": tenant, "f": fonte, "r": referencia, "s": situacao, "seg": seguradora, "u": usuario},
    ).scalar_one()
    return importacao


def pel(
    conn: Connection,
    tenant: uuid.UUID,
    importacao: uuid.UUID,
    corretor: uuid.UUID | None,
    linha: int,
    realizado: float,
    produto: str = "total",
    periodo: str = "mes",
    pct_cresc_real: float | None = None,
) -> None:
    conn.execute(
        text(
            "INSERT INTO producao_corretor (tenant_id, importacao_id, linha_origem, corretor_id,"
            " nome_origem, produto, periodo, realizado, objetivo, pct_real_obj, itens,"
            " pct_obj_grupo_bi, pct_cresc_real) VALUES (:t, :i, :l, :c, :n,"
            " CAST(:p AS produto_producao), CAST(:pe AS periodo_producao), :r, :r * 2, 50, 3,"
            " 7.5, :cr)"
        ),
        {
            "t": tenant,
            "i": importacao,
            "l": linha,
            "c": corretor,
            "n": f"NOME FICTICIO {linha}",
            "p": produto,
            "pe": periodo,
            "r": realizado,
            "cr": pct_cresc_real,
        },
    )


def parcela(
    conn: Connection,
    tenant: uuid.UUID,
    importacao: uuid.UUID,
    corretor: uuid.UUID,
    linha: int,
    apolice: str,
    segurado: str,
    premio: float,
) -> None:
    conn.execute(
        text(
            "INSERT INTO premio_aceito_parcelas (tenant_id, importacao_id, corretor_id,"
            " linha_origem, competencia, apolice, parcela, ramo, ramo_interno, premio,"
            " segurado_nome) VALUES (:t, :i, :c, :l, :comp, :a, '1', 'AUT', '531', :p, :s)"
        ),
        {
            "t": tenant,
            "i": importacao,
            "c": corretor,
            "l": linha,
            "comp": COMPETENCIA,
            "a": apolice,
            "p": premio,
            "s": segurado,
        },
    )
    conn.execute(
        text(
            "INSERT INTO premio_aceito_corretor (tenant_id, importacao_id, corretor_id,"
            " competencia, produto, premio, parcelas, apolices)"
            " VALUES (:t, :i, :c, :comp, 'auto', :p, 1, 1)"
        ),
        {"t": tenant, "i": importacao, "c": corretor, "comp": COMPETENCIA, "p": premio},
    )


def aceitar_termo(owner_engine: Engine, usuario: uuid.UUID, tenant: uuid.UUID) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO aceites_termo (tenant_id, usuario_id, versao) VALUES (:t, :u, :v)"),
            {"t": tenant, "u": usuario, "v": TERMO},
        )


@pytest.fixture
def mundo(owner_engine: Engine, tenant: uuid.UUID) -> Iterator[Mundo]:
    tenant2 = criar_inquilino(owner_engine, "Outra assessoria")
    gestor = Pessoa(owner_engine, tenant, "gestor@exemplo.test", "gestor")
    adm = Pessoa(owner_engine, tenant, "adm@exemplo.test", "administrativo")
    com = Pessoa(owner_engine, tenant, "comercial@exemplo.test", "comercial")
    gestor2 = Pessoa(owner_engine, tenant2, "gestor2@exemplo.test", "gestor")
    com2 = criar_usuario(owner_engine, tenant2, "comercial2@exemplo.test", "comercial")
    with owner_engine.begin() as conn:
        ativo = {"etapa": "ativo", "susep": "SUSEP-FICT"}
        corretores = {
            "a": carteira.inserir_corretor(conn, tenant, com.id, "100000001", **ativo),
            "b": carteira.inserir_corretor(conn, tenant, com.id, "200000002", **ativo),
            "n": carteira.inserir_corretor(conn, tenant, com.id, "300000003"),
            "z": carteira.inserir_corretor(conn, tenant2, com2, "400000004", **ativo),
        }
        conn.execute(
            text(
                "INSERT INTO seguradoras (codigo, nome) VALUES ('outra', 'Outra Fictícia')"
                " ON CONFLICT DO NOTHING"
            )
        )
        a, b, z = corretores["a"], corretores["b"], corretores["z"]
        u = gestor.id
        mapa = lote(conn, tenant, u, "mapa_pdf", REF)
        pel(conn, tenant, mapa, a, 0, 100, produto="auto")
        pel(conn, tenant, mapa, a, 0, 100)
        pel(conn, tenant, mapa, a, 0, 1000, periodo="ano", pct_cresc_real=25)
        pel(conn, tenant, mapa, b, 1, 999)
        pel(conn, tenant, mapa, None, 2, 555)  # não vinculada
        pel(conn, tenant, lote(conn, tenant, u, "mapa_pdf", REF, "previa"), a, 0, 777)
        pel(
            conn,
            tenant,
            lote(conn, tenant, u, "mapa_pdf", date(2026, 10, 20), "substituido"),
            a,
            0,
            666,
        )
        pel(
            conn,
            tenant,
            lote(conn, tenant, u, "mapa_pdf", REF_ANO_ANTERIOR),
            a,
            0,
            800,
            periodo="ano",
        )
        pel(conn, tenant, lote(conn, tenant, u, "mapa_pdf", REF, seguradora="outra"), a, 0, 4444)
        pel(conn, tenant, lote(conn, tenant, u, "mapa_pdf", REF_SO_B), b, 0, 321)
        pa = lote(conn, tenant, u, "premio_aceito_xls", COMPETENCIA)
        parcela(conn, tenant, pa, a, 0, "AP-0001", SEGURADO_A, 50)
        parcela(conn, tenant, pa, b, 1, "AP-0002", SEGURADO_B, 70)
        pel(conn, tenant2, lote(conn, tenant2, gestor2.id, "mapa_pdf", REF), z, 0, 123)
    usuarios = {
        k: criar_usuario(
            owner_engine,
            tenant2 if k == "z" else tenant,
            f"corretor.{k}@exemplo.test",
            "corretor",
            corretor_id=corretores[k],
        )
        for k in ("a", "b", "z")
    }
    tokens = {}
    for k, usuario in usuarios.items():
        t = tenant2 if k == "z" else tenant
        aceitar_termo(owner_engine, usuario, t)
        tokens[k] = criar_sessao(owner_engine, t, usuario)
    yield Mundo(tenant, tenant2, gestor, adm, com, gestor2, corretores, usuarios, tokens)


def como(conn: Connection, mundo: Mundo, quem: str) -> None:
    contexto(conn, mundo.tenant2 if quem == "z" else mundo.tenant, mundo.tokens[quem])


def consultar(app_engine: Engine, mundo: Mundo, quem: str, sql: str, **params: Any) -> list[Any]:
    with app_engine.begin() as conn:
        como(conn, mundo, quem)
        return list(conn.execute(text(sql), params).mappings())


PARCELAS = "SELECT * FROM portal_parcelas('bradesco', :c, :b, 1)"


# --- usuarios (regra 7) ---


def test_usuarios_corretor_ve_so_a_propria_linha(app_engine: Engine, mundo: Mundo) -> None:
    with app_engine.begin() as conn:
        como(conn, mundo, "a")
        assert list(conn.execute(text("SELECT id FROM usuarios")).scalars()) == [
            mundo.usuarios["a"]
        ]
        # GUCs forjáveis não mudam a identidade (vem de app.sessao)
        conn.execute(
            text(
                "SELECT set_config('app.papel', 'gestor', true),"
                " set_config('app.usuario', :g, true)"
            ),
            {"g": str(mundo.gestor.id)},
        )
        assert conn.execute(text("SELECT count(*) FROM usuarios")).scalar_one() == 1
    with app_engine.begin() as conn:
        contexto(conn, mundo.tenant, None)
        assert conn.execute(text("SELECT count(*) FROM usuarios")).scalar_one() == 0
    with app_engine.begin() as conn:
        contexto(conn, mundo.tenant, mundo.gestor.token)
        # gestor, adm, comercial + 2 corretores do tenant 1
        assert conn.execute(text("SELECT count(*) FROM usuarios")).scalar_one() == 5
        # sem recursão: funções que leem usuarios funcionam dentro da política
        assert conn.execute(text("SELECT app_current_papel()::text")).scalar_one() == "gestor"


# --- isolamento (regras 10, 11, 13) ---

INTERNAS = (
    "producao_corretor",
    "premio_aceito_corretor",
    "producao_vigente",
    "producao_grupo",
    "vinculos_producao",
    "importacoes_producao",
    "importacoes_producao_ativas",
    "corretores",
    "interacoes_corretor",
    "ramos_internos",
)


def test_corretor_le_zero_linhas_nas_tabelas_internas(app_engine: Engine, mundo: Mundo) -> None:
    with app_engine.begin() as conn:
        como(conn, mundo, "a")
        for relacao in INTERNAS:
            assert conn.execute(text(f"SELECT count(*) FROM {relacao}")).scalar_one() == 0, relacao
        for sem_grant in ("premio_aceito_parcelas", "auditoria_producao", "portal_cotas"):
            assert erro_sql(conn, f"SELECT count(*) FROM {sem_grant}") == "42501", sem_grant
        assert (
            erro_sql(
                conn,
                "SELECT * FROM portal_pel(:t, :c, 'bradesco')",
                {"t": mundo.tenant, "c": mundo.corretores["b"]},
            )
            == "42501"
        )


def test_referencias_so_de_lotes_ativos_com_linhas_de_a(app_engine: Engine, mundo: Mundo) -> None:
    rows = consultar(app_engine, mundo, "a", "SELECT * FROM portal_referencias()")
    assert {(r["seguradora"], r["fonte"], r["referencia"]) for r in rows} == {
        ("bradesco", "mapa_pdf", REF),
        ("bradesco", "mapa_pdf", REF_ANO_ANTERIOR),
        ("bradesco", "premio_aceito_xls", COMPETENCIA),
        ("outra", "mapa_pdf", REF),
    }
    b = consultar(app_engine, mundo, "b", "SELECT referencia FROM portal_referencias()")
    assert REF_SO_B in {r["referencia"] for r in b}


def test_ficha_so_do_proprio_e_por_seguradora(app_engine: Engine, mundo: Mundo) -> None:
    sql = "SELECT * FROM portal_ficha(:s, NULL, 'mes')"
    a = consultar(app_engine, mundo, "a", sql, s="bradesco")
    assert {(r["produto"], float(r["realizado"])) for r in a} == {("auto", 100), ("total", 100)}
    assert {r["referencia"] for r in a} == {REF}
    colunas = set(a[0])
    assert colunas == {
        "nome",
        "referencia",
        "produto",
        "realizado",
        "objetivo",
        "pct_real_obj",
        "itens",
    }
    outra = consultar(app_engine, mundo, "a", sql, s="outra")
    assert [float(r["realizado"]) for r in outra] == [4444]  # sem soma cruzada
    z = consultar(app_engine, mundo, "z", sql, s="bradesco")
    assert [float(r["realizado"]) for r in z] == [123]


def test_parcelas_so_do_proprio_e_segurado_pela_regra_20(
    app_engine: Engine, owner_engine: Engine, mundo: Mundo
) -> None:
    a = consultar(app_engine, mundo, "a", PARCELAS, c=COMPETENCIA, b=None)
    assert [(r["apolice"], r["segurado"], r["total"]) for r in a] == [("AP-0001", None, 1)]
    assert set(a[0]) == {"apolice", "parcela", "produto", "premio", "segurado", "total"}
    assert a[0]["produto"] == "auto"
    # termo RASCUNHO: a busca não olha o nome (não vira oráculo)
    assert consultar(app_engine, mundo, "a", PARCELAS, c=COMPETENCIA, b="Alfa") == []
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE termos_uso SET revisado_juridico = true"))
    a = consultar(app_engine, mundo, "a", PARCELAS, c=COMPETENCIA, b="alfa")
    assert [r["segurado"] for r in a] == [SEGURADO_A]
    b = consultar(app_engine, mundo, "b", PARCELAS, c=COMPETENCIA, b=None)
    assert [r["segurado"] for r in b] == [SEGURADO_B]
    # 6 corretores ativos no tenant: volta nulo até existir 2FA
    for i in range(4):
        criar_usuario(
            owner_engine,
            mundo.tenant,
            f"extra{i}@exemplo.test",
            "corretor",
            corretor_id=mundo.corretores["a"],
        )
    a = consultar(app_engine, mundo, "a", PARCELAS, c=COMPETENCIA, b=None)
    assert [r["segurado"] for r in a] == [None]


def test_parcelas_validam_busca_e_pagina(app_engine: Engine, mundo: Mundo) -> None:
    with app_engine.begin() as conn:
        como(conn, mundo, "a")
        for busca, pagina in (("ab", 1), ("x" * 61, 1), (None, 0), (None, 201)):
            assert (
                erro_sql(
                    conn,
                    "SELECT * FROM portal_parcelas('bradesco', :c, :b, :p)",
                    {"c": COMPETENCIA, "b": busca, "p": pagina},
                )
                == "CR422"
            )


def test_sessao_de_outro_tenant_nao_le_nada(app_engine: Engine, mundo: Mundo) -> None:
    with app_engine.begin() as conn:
        contexto(conn, mundo.tenant2, mundo.tokens["a"])  # tenant forjado
        assert conn.execute(text("SELECT app_current_corretor()")).scalar_one() is None
        assert list(conn.execute(text(PARCELAS), {"c": COMPETENCIA, "b": None})) == []
        assert list(conn.execute(text("SELECT * FROM portal_referencias()"))) == []


# --- escrita (regra 12) ---


def test_corretor_nao_escreve_em_producao_nem_carteira(app_engine: Engine, mundo: Mundo) -> None:
    a = mundo.corretores["a"]
    with app_engine.begin() as conn:
        como(conn, mundo, "a")
        for sql in (
            "SELECT producao_publicar(gen_random_uuid(), NULL, NULL)",
            "SELECT producao_vincular('NOME FICTICIO 2', :a, ARRAY[]::uuid[])",
            "SELECT producao_descartar(gen_random_uuid())",
            "SELECT producao_limpar_previas()",
            "SELECT producao_revincular_documento('10000000119')",
            "SELECT producao_preparar_previa(gen_random_uuid())",
            "SELECT * FROM producao_parcelas_ler(:a, NULL, NULL, 50, 0)",
            "SELECT * FROM dados_bancarios_ler(:a)",
            "SELECT dados_bancarios_gravar(:a, NULL, NULL, NULL, NULL, 'pix', 'corretor',"
            " NULL, NULL)",
        ):
            assert erro_sql(conn, sql, {"a": a}) == "42501", sql
        assert (
            conn.execute(text("UPDATE corretores SET nome = 'X' WHERE id = :a"), {"a": a}).rowcount
            == 0
        )
        assert (
            erro_sql(
                conn,
                "INSERT INTO interacoes_corretor (tenant_id, corretor_id, tipo)"
                " VALUES (:t, :a, 'outro')",
                {"t": mundo.tenant, "a": a},
            )
            is not None
        )
        assert (
            erro_sql(
                conn,
                "INSERT INTO importacoes_producao (tenant_id, fonte) VALUES (:t, 'mapa_pdf')",
                {"t": mundo.tenant},
            )
            == "42501"
        )


# --- sessão 2 h / 24 h (regra 9) ---


def _sessao_com(owner_engine: Engine, token: str, campo: str, delta: str) -> None:
    extra = "" if campo == "ultimo_uso" else ", ultimo_uso = now()"
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                f"UPDATE sessoes SET {campo} = now() - CAST(:d AS interval){extra}"
                " WHERE token_hash = :h"
            ),
            {"d": delta, "h": hash_token(token)},
        )


def _valida(app_engine: Engine, mundo: Mundo, quem: str) -> tuple[bool, bool]:
    with app_engine.begin() as conn:
        como(conn, mundo, quem)
        usuario = conn.execute(text("SELECT app_current_usuario()")).scalar_one()
    with app_engine.begin() as conn:
        sessao = conn.execute(
            text("SELECT * FROM auth_sessao(:h)"), {"h": hash_token(mundo.tokens[quem])}
        ).first()
    return usuario is not None, sessao is not None


@pytest.mark.parametrize(
    ("campo", "limite"), [("ultimo_uso", "2 hours"), ("criada_em", "24 hours")]
)
def test_sessao_do_corretor_na_fronteira(
    app_engine: Engine, owner_engine: Engine, mundo: Mundo, campo: str, limite: str
) -> None:
    _sessao_com(owner_engine, mundo.tokens["a"], campo, f"{limite} - 1 second")
    assert _valida(app_engine, mundo, "a") == (True, True)
    _sessao_com(owner_engine, mundo.tokens["a"], campo, f"{limite} + 1 second")
    assert _valida(app_engine, mundo, "a") == (False, False)


def test_interno_segue_12h_7d(app_engine: Engine, owner_engine: Engine, mundo: Mundo) -> None:
    mundo.tokens["g"] = mundo.gestor.token
    _sessao_com(owner_engine, mundo.gestor.token, "ultimo_uso", "3 hours")
    with app_engine.begin() as conn:
        contexto(conn, mundo.tenant, mundo.gestor.token)
        assert conn.execute(text("SELECT app_current_usuario()")).scalar_one() == mundo.gestor.id


def test_emissao_grava_24h_para_corretor(owner_engine: Engine, mundo: Mundo) -> None:
    with novo_cliente() as cliente:
        logar_2fa(cliente, "corretor.a@exemplo.test")
        assert cliente.get("/auth/me").status_code == 200
    with owner_engine.connect() as conn:
        expira = (
            conn.execute(
                text(
                    "SELECT expira_em_absoluto - criada_em FROM sessoes"
                    " WHERE usuario_id = :u AND mfa_verificado_em IS NOT NULL"
                    " ORDER BY criada_em DESC"
                ),
                {"u": mundo.usuarios["a"]},
            )
            .scalars()
            .first()
        )
    assert expira is not None and expira.total_seconds() == 24 * 3600


# --- revogação (regras 4 e 6) ---


def _convite_pendente(owner_engine: Engine, mundo: Mundo) -> tuple[uuid.UUID, bytes]:
    pendente = criar_usuario(
        owner_engine,
        mundo.tenant,
        "pendente@exemplo.test",
        "corretor",
        senha=None,
        corretor_id=mundo.corretores["a"],
    )
    token = b"convite-ficticio"
    with owner_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO convites (token_hash, tenant_id, usuario_id) VALUES (:h, :t, :u)"),
            {"h": hash_token(token.decode()), "t": mundo.tenant, "u": pendente},
        )
    return pendente, hash_token(token.decode())


def _etapa(app_engine: Engine, mundo: Mundo, etapa: str) -> None:
    with app_engine.begin() as conn:
        contexto(conn, mundo.tenant, mundo.gestor.token)
        conn.execute(
            text("UPDATE corretores SET etapa = CAST(:e AS etapa_corretor) WHERE id = :a"),
            {"e": etapa, "a": mundo.corretores["a"]},
        )


def _contar(owner_engine: Engine, sql: str, **params: Any) -> int:
    with owner_engine.connect() as conn:
        n: int = conn.execute(text(sql), params).scalar_one()
    return n


def test_encerrar_derruba_sessao_e_convite_e_reativar_nao_reabre(
    app_engine: Engine, owner_engine: Engine, auth_engine: Engine, mundo: Mundo
) -> None:
    pendente, convite = _convite_pendente(owner_engine, mundo)
    _etapa(app_engine, mundo, "inativo")  # D8: inativo mantém
    assert _valida(app_engine, mundo, "a") == (True, True)
    _etapa(app_engine, mundo, "encerrado")
    usuarios = [mundo.usuarios["a"], pendente]
    assert (
        _contar(owner_engine, "SELECT count(*) FROM sessoes WHERE usuario_id = ANY(:u)", u=usuarios)
        == 0
    )
    assert (
        _contar(
            owner_engine, "SELECT count(*) FROM convites WHERE usuario_id = ANY(:u)", u=usuarios
        )
        == 0
    )
    assert (
        _contar(
            owner_engine,
            "SELECT count(*) FROM auditoria_auth WHERE evento = 'acesso_revogado'",
        )
        == 2
    )
    _etapa(app_engine, mundo, "ativo")
    with auth_engine.begin() as conn:  # senha antiga não volta
        assert (
            conn.execute(text("SELECT * FROM auth_credencial('corretor.a@exemplo.test')")).first()
            is None
        )
        assert (
            conn.execute(text("SELECT auth_convite_preview(:h)"), {"h": convite}).scalar_one()
            is None
        )
    assert (
        _contar(
            owner_engine,
            "SELECT count(*) FROM sessoes WHERE usuario_id = :u",
            u=mundo.usuarios["b"],
        )
        == 1
    )


def test_corrida_aceite_x_encerramento_sem_sessao_valida(
    app_engine: Engine, owner_engine: Engine, auth_engine: Engine, mundo: Mundo
) -> None:
    pendente, convite = _convite_pendente(owner_engine, mundo)
    resultado: list[Any] = []
    with app_engine.connect() as conn:
        tx = conn.begin()
        contexto(conn, mundo.tenant, mundo.gestor.token)
        conn.execute(
            text("UPDATE corretores SET etapa = 'encerrado' WHERE id = :a"),
            {"a": mundo.corretores["a"]},
        )

        def aceitar() -> None:
            with auth_engine.begin() as c:
                resultado.append(
                    c.execute(
                        text("SELECT * FROM auth_2fa_aceitar_convite(:t, :s, '\\x0b', NULL, NULL)"),
                        {"t": convite, "s": gerar_hash_senha("senha-ficticia-123")},
                    ).first()
                )

        fio = threading.Thread(target=aceitar)
        fio.start()
        fio.join(1)
        assert fio.is_alive()  # espera o FOR SHARE no corretor
        tx.commit()
        fio.join(10)
    assert resultado == [None]
    assert (
        _contar(owner_engine, "SELECT count(*) FROM sessoes WHERE usuario_id = :u", u=pendente) == 0
    )


# --- convite (regras 3, 17, 20) e papel (regra 1) ---


def _convidar(auth_engine: Engine, quem: Pessoa, email: str, corretor: uuid.UUID) -> Any:
    with auth_engine.begin() as conn:
        contexto(conn, quem.tenant, quem.token)
        return conn.execute(
            text(
                "SELECT * FROM auth_convidar_corretor(:e, 'Nome Ficticio', :c, :h, NULL, 'gestor')"
            ),
            {"e": email, "c": corretor, "h": uuid.uuid4().bytes},
        ).one()


def _erro_convite(
    auth_engine: Engine, quem: Pessoa, email: str, corretor: uuid.UUID
) -> tuple[str | None, str]:
    with pytest.raises(DBAPIError) as info:
        _convidar(auth_engine, quem, email, corretor)
    return sqlstate(info.value), info.value.orig.diag.message_primary  # type: ignore[union-attr]


def test_convite_de_corretor(auth_engine: Engine, owner_engine: Engine, mundo: Mundo) -> None:
    exige_crm_auth()
    criado = _convidar(auth_engine, mundo.gestor, "novo@exemplo.test", mundo.corretores["a"])
    with owner_engine.connect() as conn:
        u = conn.execute(
            text("SELECT papel::text, corretor_id FROM usuarios WHERE id = :u"),
            {"u": criado.usuario_id},
        ).one()
    assert (u.papel, u.corretor_id) == ("corretor", mundo.corretores["a"])
    for quem in (mundo.administrativo, mundo.comercial):
        assert (
            _erro_convite(auth_engine, quem, "x@exemplo.test", mundo.corretores["a"])[0] == "42501"
        )
    inexistente = _erro_convite(auth_engine, mundo.gestor, "x@exemplo.test", uuid.uuid4())
    assert inexistente[0] == "CR404"
    for corretor in (mundo.corretores["z"], mundo.corretores["n"]):  # outro tenant, prospecto
        assert _erro_convite(auth_engine, mundo.gestor, "x@exemplo.test", corretor) == inexistente
    existente = _erro_convite(
        auth_engine, mundo.gestor, "corretor.b@exemplo.test", mundo.corretores["a"]
    )
    outro_tenant = _erro_convite(
        auth_engine, mundo.gestor, "gestor2@exemplo.test", mundo.corretores["a"]
    )
    assert existente == outro_tenant == ("CR409", "email_indisponivel")
    # a, b, novo = 3 ativos; mais 2 = 5; o 6º recusa
    for i in range(2):
        _convidar(auth_engine, mundo.gestor, f"mais{i}@exemplo.test", mundo.corretores["b"])
    assert (
        _erro_convite(auth_engine, mundo.gestor, "sexto@exemplo.test", mundo.corretores["b"])[0]
        == "CR422"
    )


def test_revalida_vinculo_ao_reemitir_e_redefinir(
    auth_engine: Engine, owner_engine: Engine, mundo: Mundo
) -> None:
    pendente, _ = _convite_pendente(owner_engine, mundo)
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET etapa = 'perdido' WHERE id = :a"),
            {"a": mundo.corretores["a"]},
        )
    with auth_engine.begin() as conn:
        contexto(conn, mundo.tenant, mundo.gestor.token)
        for sql, u in (
            ("SELECT auth_reemitir_convite(:u, '\\x01', NULL)", pendente),
            ("SELECT auth_redefinir_acesso(:u, '\\x02', NULL)", mundo.usuarios["a"]),
        ):
            assert erro_sql(conn, sql, {"u": u}) == "CR404"


def test_papel_corretor_nunca_troca(
    auth_engine: Engine, owner_engine: Engine, mundo: Mundo
) -> None:
    with auth_engine.begin() as conn:
        contexto(conn, mundo.tenant, mundo.gestor.token)
        for usuario, papel in (
            (mundo.usuarios["a"], "comercial"),
            (mundo.usuarios["a"], "gestor"),
            (mundo.comercial.id, "corretor"),
            (mundo.gestor.id, "corretor"),  # autotroca
        ):
            assert (
                erro_sql(
                    conn,
                    "SELECT auth_alterar_usuario(:u, NULL, CAST(:p AS papel_usuario), NULL, NULL)",
                    {"u": usuario, "p": papel},
                )
                == "CR422"
            )
        conn.execute(
            text("SELECT auth_alterar_usuario(:u, 'Novo Nome', NULL, false, NULL)"),
            {"u": mundo.usuarios["a"]},
        )
    assert (
        _contar(
            owner_engine,
            "SELECT count(*) FROM sessoes WHERE usuario_id = :u",
            u=mundo.usuarios["a"],
        )
        == 0
    )


# --- termo (regra 14) ---


@pytest.mark.parametrize(
    ("ip", "esperado"),
    [
        ("203.0.113.77", "203.0.113.0/24"),
        ("2001:db8:1:2::5", "2001:db8:1::/48"),
        ("203.0.113.0/24", "203.0.113.0/24"),
        ("2001:db8:1::/48", "2001:db8:1::/48"),
        ("abc", None),
        (None, None),
    ],
)
def test_aceite_termo_normaliza_ip(
    app_engine: Engine, owner_engine: Engine, mundo: Mundo, ip: str | None, esperado: str | None
) -> None:
    parametros = {"u": mundo.usuarios["a"], "v": TERMO}
    with owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM aceites_termo WHERE usuario_id = :u AND versao = :v"), parametros
        )

    with app_engine.begin() as conn:
        como(conn, mundo, "a")
        conn.execute(text("SELECT portal_aceitar_termo(:v, :ip)"), {"v": TERMO, "ip": ip})
        gravado = conn.execute(
            text("SELECT ip_truncado FROM aceites_termo WHERE usuario_id = :u AND versao = :v"),
            parametros,
        ).scalar_one()
        assert gravado == esperado


def test_termo_pendente_zera_e_aceite_idempotente(
    app_engine: Engine, owner_engine: Engine, mundo: Mundo
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM aceites_termo WHERE usuario_id = :u"), {"u": mundo.usuarios["a"]}
        )
    assert consultar(app_engine, mundo, "a", PARCELAS, c=COMPETENCIA, b=None) == []
    with app_engine.begin() as conn:
        como(conn, mundo, "a")
        assert erro_sql(conn, "SELECT portal_aceitar_termo('versao-antiga')") == "CR409"

    def aceitar(_: int) -> None:
        with app_engine.begin() as conn:
            como(conn, mundo, "a")
            conn.execute(text("SELECT portal_aceitar_termo(:v)"), {"v": TERMO})

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(aceitar, range(2)))
    sql = "SELECT count(*) FROM aceites_termo WHERE usuario_id = :u"
    assert _contar(owner_engine, sql, u=mundo.usuarios["a"]) == 1
    assert len(consultar(app_engine, mundo, "a", PARCELAS, c=COMPETENCIA, b=None)) == 1
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO termos_uso (versao, texto, publicado_em)"
                " VALUES ('v2-ficticia', 'Texto ficticio', now() + interval '1 second')"
            )
        )
    assert consultar(app_engine, mundo, "a", PARCELAS, c=COMPETENCIA, b=None) == []


@pytest.fixture
def termo_original(owner_engine: Engine, limpa_auth: None) -> Iterator[None]:
    yield
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM termos_uso WHERE versao <> :v"), {"v": TERMO})
        conn.execute(text("UPDATE termos_uso SET revisado_juridico = false"))


@pytest.fixture(autouse=True)
def _restaura_termo(termo_original: None) -> None:
    return None


# --- cota (regra 15) ---


def _longe_da_virada_do_minuto(conn: Connection, folga_s: int = 15) -> None:
    # A cota usa o minuto de início da transação. Aguarda pelo relógio do banco.
    conn.execute(
        text(
            "SELECT pg_sleep(falta + 0.1) FROM ("
            " SELECT 60 - EXTRACT(SECOND FROM clock_timestamp()) AS falta"
            ") AS janela WHERE falta < :folga_s"
        ),
        {"folga_s": folga_s},
    )


def test_cota_por_usuario_somando_sessoes_e_concorrente(
    app_engine: Engine, owner_engine: Engine, mundo: Mundo
) -> None:
    segunda = criar_sessao(owner_engine, mundo.tenant, mundo.usuarios["a"])

    def consumir(i: int) -> bool:
        with app_engine.begin() as conn:
            contexto(conn, mundo.tenant, mundo.tokens["a"] if i % 2 else segunda)
            ok: bool = conn.execute(
                text("SELECT portal_cota_consumir('parcelas', :ip)"), {"ip": f"10.0.{i}.0/24"}
            ).scalar_one()
        return ok

    with owner_engine.connect() as conn:
        _longe_da_virada_do_minuto(conn)

    with ThreadPoolExecutor(1) as pool:  # app_engine tem 1 conexão: concorrência no próximo
        resultados = list(pool.map(consumir, range(35)))
    assert resultados.count(True) == 30


def test_cota_concorrente_nao_ultrapassa(owner_engine: Engine, mundo: Mundo) -> None:
    from app.db import make_app_engine
    from tests.conftest import db_url

    engine = make_app_engine(db_url("DATABASE_URL"), pool_size=8, max_overflow=0)
    try:

        def consumir(_: int) -> bool:
            with engine.begin() as conn:
                como(conn, mundo, "b")
                ok: bool = conn.execute(
                    text("SELECT portal_cota_consumir('parcelas', '10.1.1.0/24')")
                ).scalar_one()
            return ok

        with owner_engine.connect() as conn:
            _longe_da_virada_do_minuto(conn)

        with ThreadPoolExecutor(8) as pool:
            resultados = list(pool.map(consumir, range(40)))
    finally:
        engine.dispose()
    assert resultados.count(True) == 30
    assert (
        _contar(
            owner_engine,
            "SELECT count(*) FROM auditoria_portal WHERE usuario_id = :u AND rota = 'parcelas'",
            u=mundo.usuarios["b"],
        )
        == 40
    )


def test_cota_de_ip_so_em_parcelas_e_entre_tenants(
    app_engine: Engine, owner_engine: Engine, mundo: Mundo
) -> None:
    extras = {  # mais dois corretores externos: 4 x 30 parcelas = 120 no mesmo IP
        "a2": (mundo.tenant, mundo.corretores["a"]),
        "z2": (mundo.tenant2, mundo.corretores["z"]),
    }
    sessoes = {k: (mundo.tenant2 if k == "z" else mundo.tenant, mundo.tokens[k]) for k in "abz"}
    for k, (t, corretor) in extras.items():
        u = criar_usuario(
            owner_engine, t, f"corretor.{k}@exemplo.test", "corretor", corretor_id=corretor
        )
        aceitar_termo(owner_engine, u, t)
        sessoes[k] = (t, criar_sessao(owner_engine, t, u))

    def consumir(quem: str, rota: str, ip: str = "10.9.9.0/24") -> bool:
        with app_engine.begin() as conn:
            contexto(conn, *sessoes[quem])
            ok: bool = conn.execute(
                text("SELECT portal_cota_consumir(:r, :ip)"), {"r": rota, "ip": ip}
            ).scalar_one()
        return ok

    # tráfego de outras rotas no mesmo IP não conta
    assert all(consumir("a", "producao") for _ in range(100))
    assert all(consumir("z", "referencias") for _ in range(100))
    with owner_engine.connect() as conn:
        _longe_da_virada_do_minuto(conn)
    assert all(consumir(k, "parcelas") for k in ("a", "b", "z", "a2") for _ in range(30))
    assert not consumir("z2", "parcelas")  # 121ª do IP, vinda do outro tenant
    assert consumir("z2", "parcelas", "10.9.8.0/24")
    assert consumir("z2", "evolucao")  # outras rotas seguem sem teto de IP


def test_teto_do_piloto_na_reativacao(
    auth_engine: Engine, owner_engine: Engine, mundo: Mundo
) -> None:
    extras = [
        criar_usuario(
            owner_engine,
            mundo.tenant,
            f"teto{i}@exemplo.test",
            "corretor",
            corretor_id=mundo.corretores["b"],
        )
        for i in range(3)
    ]  # a, b + 3 = 5 ativos

    def alterar(usuario: uuid.UUID, ativo: bool) -> str | None:
        try:
            with auth_engine.begin() as conn:
                contexto(conn, mundo.tenant, mundo.gestor.token)
                conn.execute(
                    text("SELECT auth_alterar_usuario(:u, NULL, NULL, :a, NULL)"),
                    {"u": usuario, "a": ativo},
                )
        except DBAPIError as erro:
            return sqlstate(erro)
        return None

    assert alterar(extras[0], False) is None  # 4
    criar_usuario(
        owner_engine,
        mundo.tenant,
        "teto9@exemplo.test",
        "corretor",
        corretor_id=mundo.corretores["b"],
    )  # 5 de novo
    assert alterar(extras[0], True) == "CR422"
    assert alterar(extras[1], True) is None  # já ativo: sem mudança, sem teto
    assert alterar(extras[1], False) is None  # 4
    assert alterar(extras[0], True) is None  # volta a 5, no limite
    assert (
        _contar(
            owner_engine,
            "SELECT count(*) FROM usuarios WHERE tenant_id = :t AND papel = 'corretor' AND ativo",
            t=mundo.tenant,
        )
        == 5
    )


# --- remapeamento histórico (casos de borda) ---

VINCULAR = "SELECT producao_vincular(:k, :c, ARRAY[CAST(:i AS uuid)], :ok)"


def _vincular(
    app_engine: Engine,
    quem: Pessoa,
    chave: str,
    corretor: uuid.UUID,
    imp: uuid.UUID,
    ok: int | None,
) -> tuple[str | None, Any]:
    with app_engine.begin() as conn:
        contexto(conn, quem.tenant, quem.token)
        try:
            with conn.begin_nested():
                n = conn.execute(
                    text(VINCULAR), {"k": chave, "c": corretor, "i": imp, "ok": ok}
                ).scalar_one()
        except DBAPIError as erro:
            return sqlstate(erro), erro.orig.diag.message_primary  # type: ignore[union-attr]
    return None, n


def test_remapeamento_exige_gestor_e_confirmacao(
    app_engine: Engine, owner_engine: Engine, mundo: Mundo
) -> None:
    a, b = mundo.corretores["a"], mundo.corretores["b"]
    with owner_engine.connect() as conn:
        linha = {
            r.linha_origem: r
            for r in conn.execute(
                text(
                    "SELECT pc.linha_origem, pc.chave_origem, pc.importacao_id"
                    " FROM producao_corretor pc JOIN importacoes_producao i"
                    " ON i.id = pc.importacao_id WHERE pc.tenant_id = :t"
                    " AND i.fonte = 'mapa_pdf' AND i.referencia = :r AND i.situacao = 'ativo'"
                    " AND i.seguradora = 'bradesco' AND pc.linha_origem IN (1, 2)"
                ),
                {"t": mundo.tenant, "r": REF},
            )
        }
    hist, pend = linha[1], linha[2]  # linha 1 é de B; linha 2 sem corretor

    def dono(r: Any) -> Any:
        return _contar_um(owner_engine, r)

    # B -> A: administrativo não remapeia histórico
    assert (
        _vincular(app_engine, mundo.administrativo, hist.chave_origem, a, hist.importacao_id, 1)[0]
        == "42501"
    )
    # gestor: A tem usuário externo, sem confirmar devolve o impacto sem escrever
    assert _vincular(app_engine, mundo.gestor, hist.chave_origem, a, hist.importacao_id, None) == (
        "CR409",
        "confirmar_transferencia:1",
    )
    assert dono(hist) == b
    # confirmação de um impacto diferente do atual pede nova confirmação, sem escrever
    assert _vincular(app_engine, mundo.gestor, hist.chave_origem, a, hist.importacao_id, 2) == (
        "CR409",
        "confirmar_transferencia:1",
    )
    assert dono(hist) == b
    assert _vincular(app_engine, mundo.gestor, hist.chave_origem, a, hist.importacao_id, 1) == (
        None,
        1,
    )
    assert dono(hist) == a
    # pendente -> A: administrativo pode, mas também confirma (destino com portal)
    assert _vincular(
        app_engine, mundo.administrativo, pend.chave_origem, a, pend.importacao_id, None
    ) == ("CR409", "confirmar_transferencia:1")
    assert dono(pend) is None
    assert _vincular(
        app_engine, mundo.administrativo, pend.chave_origem, a, pend.importacao_id, 1
    ) == (None, 1)


def _contar_um(owner_engine: Engine, r: Any) -> Any:
    with owner_engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT corretor_id FROM producao_corretor WHERE importacao_id = :i"
                " AND linha_origem = :l"
            ),
            {"i": r.importacao_id, "l": r.linha_origem},
        ).scalar_one()


# --- migração ---

SNAPSHOT_SQL = (
    "SELECT 'pol', format('%s|%s|%s|%s|%s', tablename, policyname, roles, qual, with_check)"
    " FROM pg_policies WHERE schemaname = 'public'"
    " UNION ALL SELECT 'tab', format('%s|%s|%s', table_name, grantee, privilege_type)"
    " FROM information_schema.role_table_grants WHERE table_schema = 'public'"
    " UNION ALL SELECT 'col', format('%s|%s|%s|%s', table_name, column_name, grantee,"
    " privilege_type) FROM information_schema.column_privileges WHERE table_schema = 'public'"
    " UNION ALL SELECT 'vis', format('%s|%s', viewname, definition) FROM pg_views"
    " WHERE schemaname = 'public'"
    " UNION ALL SELECT 'fun', format('%s|%s|%s', p.oid::regprocedure, p.proacl,"
    " md5(pg_get_functiondef(p.oid))) FROM pg_proc p JOIN pg_namespace n"
    " ON n.oid = p.pronamespace WHERE n.nspname = 'public' AND p.prokind = 'f'"
    " AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass"
    " AND d.objid = p.oid AND d.deptype = 'e')"
    " UNION ALL SELECT 'idx', indexdef FROM pg_indexes WHERE schemaname = 'public'"
)


def _snapshot(owner_engine: Engine) -> set[tuple[str, str]]:
    with owner_engine.connect() as conn:
        return {(a, b) for a, b in conn.execute(text(SNAPSHOT_SQL))}


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["alembic", *args], cwd=BACKEND, capture_output=True, text=True)


@pytest.mark.usefixtures("limpa_auth")
def test_0007_desce_limpa_e_recusa_atomicamente(
    owner_engine: Engine, app_engine: Engine, auth_engine: Engine, tenant: uuid.UUID
) -> None:
    app_engine.dispose()
    auth_engine.dispose()
    assert _alembic("downgrade", "0006").returncode == 0
    antes = _snapshot(owner_engine)
    # só até a 0007: com migrações acima, downgrade 0006 desce a 0008 antes da recusa da 0007
    assert _alembic("upgrade", "0007").returncode == 0
    gestor = criar_usuario(owner_engine, tenant, "g@exemplo.test", "comercial")
    with owner_engine.begin() as conn:
        a = carteira.inserir_corretor(conn, tenant, gestor, "100000001")
        conn.execute(
            text("INSERT INTO seguradoras VALUES ('outra', 'Outra') ON CONFLICT DO NOTHING")
        )
    corretor = criar_usuario(owner_engine, tenant, "c@exemplo.test", "corretor", corretor_id=a)
    com_corretor = _alembic("downgrade", "0006")
    assert com_corretor.returncode != 0 and "recusado" in com_corretor.stderr
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM usuarios WHERE id = :u"), {"u": corretor})
        for seguradora in ("bradesco", "outra"):
            lote(conn, tenant, gestor, "mapa_pdf", REF, seguradora=seguradora)
    colisao = _alembic("downgrade", "0006")
    assert colisao.returncode != 0 and "recusado" in colisao.stderr
    assert _alembic("current").stdout.startswith("0007")
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM importacoes_producao WHERE seguradora = 'outra'"))
    assert _alembic("downgrade", "0006").returncode == 0
    depois = _snapshot(owner_engine)
    assert _alembic("upgrade", "head").returncode == 0
    assert depois == antes


def test_0013_normaliza_ips_preexistentes_e_preserva_no_downgrade(
    owner_engine: Engine, tenant: uuid.UUID
) -> None:
    casos = [
        ("203.0.113.42", "203.0.113.0/24"),
        ("2001:db8:1:2::42", "2001:db8:1::/48"),
        ("198.51.100.0/24", "198.51.100.0/24"),
        ("ip-invalido", None),
        (None, None),
    ]
    usuarios = [
        criar_usuario(owner_engine, tenant, f"backfill-{i}@exemplo.test", "comercial")
        for i in range(len(casos))
    ]
    esperados = {usuario: esperado for usuario, (_, esperado) in zip(usuarios, casos, strict=True)}
    try:
        migracao = _alembic("downgrade", "0012")
        assert migracao.returncode == 0, migracao.stderr
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO aceites_termo (tenant_id, usuario_id, versao, ip_truncado)"
                    " VALUES (:tenant, :usuario, :versao, :ip)"
                ),
                [
                    {"tenant": tenant, "usuario": usuario, "versao": TERMO, "ip": ip}
                    for usuario, (ip, _) in zip(usuarios, casos, strict=True)
                ],
            )

        for comando, revisao in (("upgrade", "0013"), ("downgrade", "0012")):
            migracao = _alembic(comando, revisao)
            assert migracao.returncode == 0, migracao.stderr
            with owner_engine.connect() as conn:
                aceites = conn.execute(
                    text(
                        "SELECT usuario_id, ip_truncado FROM aceites_termo"
                        " WHERE usuario_id = ANY(:u)"
                    ),
                    {"u": usuarios},
                )
                assert {usuario: ip for usuario, ip in aceites} == esperados
    finally:
        migracao = _alembic("upgrade", "head")
        assert migracao.returncode == 0, migracao.stderr
