# ruff: noqa: F811, E402
"""Justos (spec 045, #430): excluir lançamento manual em mês aberto e publicar mês a mês.
Só valores e pessoas fictícios, PostgreSQL com RLS."""

import os
import subprocess
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as Esgotado
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos import rotas
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_justos_db import (
    ABERTA,
    ANTERIOR,
    FECHADA,
    VENDA,
    importar,
    linha,
    montar,
    previa_csv,
    publicada,
    sql,
    vender,
)
from tests.test_metas_c1 import HOJE, Time, time_a, time_b, vincular  # noqa: F401

MANUAIS = "/justos/renda/manuais"
RELOGIO = "(now() AT TIME ZONE 'America/Sao_Paulo')::date"
DEFINICOES = """SELECT pg_get_functiondef(oid) FROM pg_proc
    WHERE proname LIKE 'justos\\_%' ORDER BY proname"""


@pytest.fixture
def virada(owner_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Dia 1 do mês corrente: ANTERIOR ainda está em fechamento, então há dois meses abertos."""
    originais = [d for (d,) in sql(owner_engine, DEFINICOES) if RELOGIO in d]
    # publicar, despublicar e excluir; menos que isso é sobra de um teste morto no meio
    assert len(originais) == 3, "desça à 0081 e suba de novo para restaurar as funções"
    with owner_engine.begin() as conn:
        for d in originais:
            conn.execute(text(d.replace(RELOGIO, f"'{ABERTA}'::date")))
    monkeypatch.setattr(rotas, "_abertura", lambda _: ANTERIOR)
    yield
    with owner_engine.begin() as conn:
        for d in originais:
            conn.execute(text(d))


def acumular(engine: Engine, time: Time, titular: str, dia: Any) -> None:
    sql(
        engine,
        """INSERT INTO metas_acumulados(tenant_id,usuario_id,seguradora_codigo,data,produtos)
        VALUES(:t,:u,'justos',:d,'{"auto": 1500, "vida": 500}')""",
        t=time.tenant,
        u=time.ids[titular],
        d=dia,
    )


def excluir(cliente: Any, tipo: str, ident: Any, dia: Any = ABERTA, valor: int = 1000) -> Any:
    visto = {"data": str(dia), "valor_centavos": valor}
    return cliente.delete(f"{MANUAIS}/{tipo}/{ident}", params=visto)


def venda_id(engine: Engine, ident: str = "ficticia") -> UUID:
    [(r,)] = sql(engine, "SELECT id FROM metas_vendas WHERE id_venda=:i", i=ident)
    return UUID(str(r))


def test_lista_exclui_audita_e_libera_a_publicacao(time_a: Time, owner_engine: Engine) -> None:
    editor = time_a.cliente("editor")
    vender(owner_engine, time_a, "davi", ABERTA, "vênda-1")
    vender(owner_engine, time_a, "davi", FECHADA, "fechada")
    acumular(owner_engine, time_a, "lia", HOJE)
    sql(
        owner_engine,
        VENDA.replace("'justos'", "'bradesco'"),
        t=time_a.tenant,
        u=time_a.ids["davi"],
        d=ABERTA,
        i="outra",
    )
    assert vincular(time_a.emails["davi"], "--comercial", "off") == 0  # inativo também bloqueia
    lista = editor.get(MANUAIS).json()
    assert {(x["tipo"], x["data"], x["valor_centavos"]) for x in lista} == {
        ("venda", str(ABERTA), 1000),
        ("acumulado", str(HOJE), 2000),
    }
    assert all(x["titular"] for x in lista)
    pos = importar(editor, time_a, montar({ABERTA: 10000})).json()
    for x in lista:
        assert editor.post(f"/justos/renda/{pos['id']}/publicar").status_code == 409
        visto = (x["tipo"], x["id"], x["data"], x["valor_centavos"])
        assert excluir(editor, *visto).status_code == 204
        assert excluir(editor, *visto).status_code == 404
    assert editor.get(MANUAIS).json() == []
    r = editor.post(f"/justos/renda/{pos['id']}/publicar")
    assert r.status_code == 200 and r.json()["competencias_puladas"] == []

    trilha = sql(
        owner_engine,
        "SELECT alvo_id,operador,antes,depois->'justos_manual_excluido' FROM auditoria_metas"
        " WHERE depois ? 'justos_manual_excluido'",
    )
    assert {o for _, o, _, _ in trilha} == {f"editor:{time_a.ids['editor']}"}
    por_tipo = {d["tipo"]: (alvo, antes) for alvo, _, antes, d in trilha}
    alvo, antes = por_tipo["venda"]
    assert alvo == time_a.ids["davi"]
    assert (antes["valor"], antes["id_venda"], antes["data"]) == (1000, "vênda-1", str(ABERTA))
    alvo, antes = por_tipo["acumulado"]
    assert alvo == time_a.ids["lia"] and antes["produtos"] == {"auto": 1500, "vida": 500}


@pytest.mark.parametrize("tipo", ["venda", "acumulado"])
@pytest.mark.parametrize("mudou", ["valor", "data"])
def test_nao_exclui_se_mudou_depois_de_visto(
    time_a: Time, owner_engine: Engine, tipo: str, mudou: str
) -> None:
    editor = time_a.cliente("editor")
    if tipo == "venda":
        vender(owner_engine, time_a, "davi", ABERTA)
        tabela, valor = "metas_vendas", "valor=1001"
    else:
        acumular(owner_engine, time_a, "davi", ABERTA)
        tabela, valor = "metas_acumulados", 'produtos=\'{"auto": 1500, "vida": 501}\''
    [x] = editor.get(MANUAIS).json()
    troca = valor if mudou == "valor" else "data=data+1"
    sql(owner_engine, f"UPDATE {tabela} SET {troca}")
    r = excluir(editor, tipo, x["id"], x["data"], x["valor_centavos"])
    assert r.status_code == 409 and r.json()["detail"] == "O lançamento mudou; confira de novo"
    assert len(sql(owner_engine, f"SELECT 1 FROM {tabela}")) == 1
    [x] = editor.get(MANUAIS).json()
    assert excluir(editor, tipo, x["id"], x["data"], x["valor_centavos"]).status_code == 204


def test_nao_exclui_mes_fechado_nem_outra_seguradora(time_a: Time, owner_engine: Engine) -> None:
    editor = time_a.cliente("editor")
    vender(owner_engine, time_a, "davi", FECHADA)
    acumular(owner_engine, time_a, "lia", FECHADA)
    [(acumulado,)] = sql(owner_engine, "SELECT id FROM metas_acumulados")
    for tipo, ident in (("venda", venda_id(owner_engine)), ("acumulado", acumulado)):
        r = excluir(editor, tipo, ident)
        assert r.status_code == 409 and "fechada" in r.json()["detail"]
    sql(
        owner_engine,
        VENDA.replace("'justos'", "'bradesco'"),
        t=time_a.tenant,
        u=time_a.ids["davi"],
        d=ABERTA,
        i="outra",
    )
    assert excluir(editor, "venda", venda_id(owner_engine, "outra")).status_code == 404
    assert excluir(editor, "acumulado", venda_id(owner_engine, "outra")).status_code == 404
    assert excluir(editor, "venda", uuid4()).status_code == 404
    assert excluir(editor, "meta", uuid4()).status_code == 422
    assert len(sql(owner_engine, "SELECT 1 FROM metas_vendas")) == 2
    assert len(sql(owner_engine, "SELECT 1 FROM metas_acumulados")) == 1


def test_permissao_e_isolamento_entre_tenants(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine
) -> None:
    vender(owner_engine, time_a, "davi", ABERTA)
    ident = venda_id(owner_engine)
    for nome in ("davi", "lia"):  # nem o próprio titular
        cliente = time_a.cliente(nome)
        assert cliente.get(MANUAIS).status_code == 403
        assert excluir(cliente, "venda", ident).status_code == 403
    outro = time_b.cliente("editor")
    assert outro.get(MANUAIS).json() == []
    assert excluir(outro, "venda", ident).status_code == 404
    # direto no banco: a função repete as regras e o crm_app não ganhou DELETE
    casos = [
        (time_a, "davi", "SELECT justos_manual_excluir('venda',:i,CURRENT_DATE,1000)", "CR403"),
        (time_b, "editor", "SELECT justos_manual_excluir('venda',:i,CURRENT_DATE,1000)", "CR404"),
        (time_a, "editor", "DELETE FROM metas_vendas WHERE id=:i", "42501"),
        (time_a, "editor", "DELETE FROM metas_acumulados WHERE id=:i", "42501"),
    ]
    for time, nome, comando, estado in casos:
        token = criar_sessao(owner_engine, time.tenant, time.ids[nome])
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, time.tenant, token)
            conn.execute(text(comando), {"i": ident})
        assert getattr(erro.value.orig, "sqlstate", None) == estado
    assert venda_id(owner_engine) == ident


@pytest.mark.parametrize(("manual", "publicado"), [(ABERTA, ANTERIOR), (ANTERIOR, ABERTA)])
def test_publica_o_mes_livre_e_pula_o_que_tem_manual(
    time_a: Time, owner_engine: Engine, virada: None, manual: Any, publicado: Any
) -> None:
    editor = time_a.cliente("editor")
    vender(owner_engine, time_a, "davi", manual)
    pos = importar(editor, time_a, montar({FECHADA: 5, ANTERIOR: 700, ABERTA: 900})).json()
    for _ in range(2):  # repetir devolve o mesmo e não audita de novo
        r = editor.post(f"/justos/renda/{pos['id']}/publicar")
        assert r.status_code == 200, r.text
        assert r.json()["competencias_publicadas"] == [str(publicado)]
        assert r.json()["competencias_pendentes"] == [str(manual)]
        assert r.json()["competencias_fora"] == [str(FECHADA)]
        assert r.json()["competencias_puladas"] == [
            {"competencia": str(manual), "motivo": "lancamento_manual"}
        ]
    [(depois,)] = sql(
        owner_engine,
        "SELECT depois->'justos_publicada' FROM auditoria_metas WHERE depois ? 'justos_publicada'",
    )
    assert depois["competencias"] == [str(publicado)]
    assert depois["puladas"] == {str(manual): "lancamento_manual"}
    assert linha(editor, time_a, mes=FECHADA)["realizado"] == 0
    # excluído o manual, publicar de novo completa
    assert excluir(editor, "venda", venda_id(owner_engine), manual).status_code == 204
    r = editor.post(f"/justos/renda/{pos['id']}/publicar").json()
    assert r["competencias_puladas"] == [] and r["competencias_pendentes"] == []
    # a auditoria desta chamada só traz o mês gravado nela
    ultima = sql(
        owner_engine,
        "SELECT antes,depois->'justos_publicada'->'competencias' FROM auditoria_metas"
        " WHERE depois ? 'justos_publicada' ORDER BY id DESC LIMIT 1",
    )
    assert [tuple(x) for x in ultima] == [(None, [str(manual)])]


def test_pula_mes_de_outro_titular_e_409_se_nada_serve(
    time_a: Time, owner_engine: Engine, virada: None
) -> None:
    editor = time_a.cliente("editor")
    do_davi = publicada(editor, time_a, montar({ABERTA: 100}), "davi")
    pos = importar(editor, time_a, montar({ANTERIOR: 700, ABERTA: 900}, idade=30)).json()
    r = editor.post(f"/justos/renda/{pos['id']}/publicar")
    assert r.status_code == 200, r.text
    assert r.json()["competencias_publicadas"] == [str(ANTERIOR)]
    assert r.json()["competencias_puladas"] == [
        {"competencia": str(ABERTA), "motivo": "outro_titular"}
    ]
    assert linha(editor, time_a, "davi")["realizado"] == 100
    # um mês com manual e o outro de outro titular: nada a publicar
    assert editor.post(f"/justos/renda/{pos['id']}/despublicar").status_code == 200
    vender(owner_engine, time_a, "lia", ANTERIOR)
    r = editor.post(f"/justos/renda/{pos['id']}/publicar")
    assert r.status_code == 409
    assert r.json()["detail"] == (
        f"Nenhum mês pode ser publicado: {str(ANTERIOR)[:7]} (tem lançamento manual), "
        f"{str(ABERTA)[:7]} (publicado para outro titular; despublique antes)"
    )
    assert [
        str(i) for (i,) in sql(owner_engine, "SELECT importacao_id FROM justos_renda_competencias")
    ] == [do_davi]


def _espera(futuro: "Future[Any]") -> None:
    with pytest.raises(Esgotado):
        futuro.result(timeout=1)


@pytest.mark.parametrize("trava", ["venda", "competencia", "justos"])
def test_excluir_espera_as_travas_do_lancamento(
    time_a: Time, owner_engine: Engine, trava: str
) -> None:
    editor = time_a.cliente("editor")
    vender(owner_engine, time_a, "davi", ABERTA, "vênda-1")
    ident = venda_id(owner_engine, "vênda-1")
    t, davi = time_a.tenant, time_a.ids["davi"]
    chave = {
        "venda": f'["venda", "{t}", "justos", "v\\u00eanda-1"]',
        "competencia": f'["competencia", "{t}", "{davi}", "justos", "{ABERTA}"]',
        "justos": f"justos:{t}",
    }[trava]
    with ThreadPoolExecutor(1) as pool:
        with owner_engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"), {"k": chave})
            futuro = pool.submit(excluir, editor, "venda", ident)
            _espera(futuro)
        assert futuro.result(timeout=20).status_code == 204


def test_publicar_espera_a_exclusao_e_passa(
    time_a: Time, app_engine: Engine, owner_engine: Engine
) -> None:
    editor = time_a.cliente("editor")
    vender(owner_engine, time_a, "davi", ABERTA)
    ident = venda_id(owner_engine)
    pos = importar(editor, time_a, montar({ABERTA: 10000})).json()["id"]
    token = criar_sessao(owner_engine, time_a.tenant, time_a.ids["editor"])
    with ThreadPoolExecutor(1) as pool:
        with app_engine.begin() as conn:
            contexto(conn, time_a.tenant, token)
            conn.execute(
                text("SELECT justos_manual_excluir('venda',:i,:d,1000)"), {"i": ident, "d": ABERTA}
            )
            futuro = pool.submit(editor.post, f"/justos/renda/{pos}/publicar")
            _espera(futuro)
        assert futuro.result(timeout=20).status_code == 200


def test_excluir_publicar_e_lancar_ao_mesmo_tempo(time_a: Time, owner_engine: Engine) -> None:
    """Qualquer ordem serve, desde que ninguém trave nem o mês fique com manual e publicação."""
    editor, outro, lia = (time_a.cliente(n) for n in ("editor", "editor", "lia"))
    pos = importar(editor, time_a, montar({ABERTA: 10000})).json()["id"]
    for _ in range(5):
        sql(owner_engine, "DELETE FROM justos_renda_competencias")
        sql(owner_engine, "DELETE FROM metas_vendas")
        assert (
            lia.post(f"/metas/importacoes/{previa_csv(lia).json()['id']}/confirmar").status_code
            == 200
        )
        ident = venda_id(owner_engine, "manual-1")
        previa = previa_csv(lia).json()["id"]
        with ThreadPoolExecutor(3) as pool:
            exclusao = pool.submit(excluir, editor, "venda", ident, HOJE)
            publicacao = pool.submit(outro.post, f"/justos/renda/{pos}/publicar")
            lancamento = pool.submit(lia.post, f"/metas/importacoes/{previa}/confirmar")
            assert exclusao.result(timeout=30).status_code == 204
            assert publicacao.result(timeout=30).status_code in (200, 409)
            assert lancamento.result(timeout=30).status_code in (200, 409)
        manual = sql(owner_engine, "SELECT 1 FROM metas_vendas")
        oficial = sql(owner_engine, "SELECT 1 FROM justos_renda_competencias")
        assert not (manual and oficial)


def test_migracao_desce_para_as_funcoes_da_0082_e_sobe(owner_engine: Engine) -> None:
    estado = """SELECT pg_get_functiondef(oid),proacl::text FROM pg_proc
        WHERE proname LIKE 'justos\\_%' ORDER BY proname"""

    def alembic(*args: str) -> list[Any]:
        raiz = Path(__file__).resolve().parents[1]
        r = subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return sql(owner_engine, estado)

    novas = sql(owner_engine, estado)
    try:
        descida = alembic("downgrade", "0082")
        # saem justos_manual_excluir, justos_coleta_configurar e justos_renda_publicar_meses
        assert len(descida) == len(novas) - 3
        alembic("downgrade", "0081")
        assert alembic("upgrade", "0082") == descida
    finally:
        volta = alembic("upgrade", "head")
    assert volta == novas
