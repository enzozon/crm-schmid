# ruff: noqa: F811, E402
"""Atualização automática dos meses abertos da Justos (spec 046, regra 10): portal falso, só dados
fictícios, PostgreSQL com RLS."""

import os
import subprocess
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.base_corretores.dias_uteis import proxima_visita
from app.justos import coleta
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_justos_coleta_db import (
    configurar,
    extratos,
    outro_dia,
    portal,  # noqa: F401
    posicoes,
)
from tests.test_justos_db import (
    ABERTA,
    ANTERIOR,
    FECHADA,
    importar,
    linha,
    montar,
    oficializar,
    publicada,
    sql,
    vender,
)
from tests.test_justos_manual_db import virada  # noqa: F401
from tests.test_metas_c1 import HOJE, Time, time_a, time_b  # noqa: F401

# Até o primeiro dia útil o mês anterior ainda está aberto e segue outra regra.
ANTERIOR_ABERTO = proxima_visita(ABERTA - timedelta(1), 1) >= HOJE  # type: ignore[operator]
so_mes_corrente = pytest.mark.skipif(ANTERIOR_ABERTO, reason="há dois meses abertos")


def coletar(engine: Engine, time: Time, portal: Any, premio: str, **opcoes: Any) -> Any:
    """Uma coleta em um dia novo; devolve a posição vigente."""
    outro_dia(engine)
    portal(extratos(premio, **opcoes))
    assert coleta.rodar(engine, time.tenant) is True
    return next(p for p in posicoes(engine, time.tenant) if p.ativa)


def publicar(time: Time, posicao: Any) -> Any:
    r = time.cliente("editor").post(f"/justos/renda/{posicao.id}/publicar")
    assert r.status_code == 200, r.text
    return r.json()


def ativar(engine: Engine, time: Time, portal: Any, titular: str = "lia") -> Any:
    """Liga a coleta, grava 1.000,00 no mês aberto e publica como editor."""
    assert configurar(time, titular).status_code == 200
    p = coletar(engine, time, portal, "100.00")
    publicar(time, p)
    return p


def estado(time: Time) -> Any:
    return time.cliente("editor").get("/justos/coleta").json()


def oficiais(engine: Engine, time: Time) -> dict[date, Any]:
    linhas = sql(
        engine,
        "SELECT competencia,importacao_id FROM justos_renda_competencias WHERE tenant_id=:t",
        t=time.tenant,
    )
    return {c.competencia: c.importacao_id for c in linhas}


def realizado(time: Time, titular: str = "lia", mes: date = ABERTA) -> int:
    valor: int = linha(time.cliente("editor"), time, titular, mes)["realizado"]
    return valor


def test_sem_publicacao_do_editor_nada_publica(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    for premio in ("100.00", "200.00"):
        coletar(owner_engine, time_a, portal, premio)
    assert oficiais(owner_engine, time_a) == {}
    assert realizado(time_a) == 0
    e = estado(time_a)
    assert (e["publicar_automatico"], e["suspensa_por"], e["meses_pulados"]) == (False, None, [])


def test_mes_publicado_se_atualiza_e_a_auditoria_distingue(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    primeira = ativar(owner_engine, time_a, portal)
    assert estado(time_a)["publicar_automatico"] is True
    sql(owner_engine, "DELETE FROM auditoria_metas WHERE NOT depois ? 'justos_publicada'")
    nova = coletar(owner_engine, time_a, portal, "250.00")
    assert nova.id != primeira.id
    assert oficiais(owner_engine, time_a)[ABERTA] == nova.id
    assert realizado(time_a) == 250000
    auditoria = sql(owner_engine, "SELECT operador,antes,depois FROM auditoria_metas ORDER BY id")
    assert [a.operador for a in auditoria] == [
        f"editor:{time_a.ids['editor']}",
        "coleta-justos",
    ]
    assert auditoria[1].antes[str(ABERTA)] == str(primeira.id)
    assert auditoria[1].depois["justos_publicada"]["importacao"] == str(nova.id)


def test_ligar_e_suspender_ficam_na_auditoria(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    p = ativar(owner_engine, time_a, portal)
    publicar(time_a, p)  # repetir não audita
    time_a.cliente("editor").post(f"/justos/renda/{p.id}/despublicar")
    trocas = sql(
        owner_engine,
        "SELECT antes->'justos_automatica' AS a, depois->'justos_automatica' AS d"
        " FROM auditoria_metas WHERE depois ? 'justos_automatica' ORDER BY id",
    )
    assert [tuple(t) for t in trocas] == [(False, True), (True, False)]


@so_mes_corrente
def test_mes_novo_entra_so_com_o_anterior_publicado(
    time_a: Time, time_b: Time, owner_engine: Engine, portal: Any
) -> None:
    for time, anterior in ((time_a, True), (time_b, False)):
        p = ativar(owner_engine, time, portal)
        # Virada do mês simulada: o corrente ainda não foi publicado.
        sql(owner_engine, "DELETE FROM justos_renda_competencias WHERE tenant_id=:t", t=time.tenant)
        oficializar(owner_engine, time, p.id, ANTERIOR if anterior else FECHADA)
        nova = coletar(owner_engine, time, portal, "300.00")
        assert oficiais(owner_engine, time).get(ABERTA) == (nova.id if anterior else None)
        assert realizado(time) == (300000 if anterior else 0)
    # sem o anterior, o mês continua pendente para o editor
    dono = {"usuario_id": str(time_b.ids["lia"])}
    vigente = time_b.cliente("editor").get("/justos/renda", params=dono).json()["vigente"]
    assert str(ABERTA) in vigente["competencias_pendentes"]


def test_dia_um_atualiza_anterior_e_inclui_corrente(
    time_a: Time, owner_engine: Engine, portal: Any, virada: None
) -> None:
    primeira = ativar(owner_engine, time_a, portal)
    sql(
        owner_engine,
        "DELETE FROM justos_renda_competencias WHERE tenant_id=:t AND competencia=:m",
        t=time_a.tenant,
        m=ABERTA,
    )
    assert oficiais(owner_engine, time_a) == {ANTERIOR: primeira.id}
    nova = coletar(owner_engine, time_a, portal, "200.00", mes=ANTERIOR)
    assert oficiais(owner_engine, time_a) == {ANTERIOR: nova.id, ABERTA: nova.id}


def test_mes_fechado_intocado(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    editor = time_a.cliente("editor")
    ident = publicada(editor, time_a, montar({FECHADA: 50000, ABERTA: 10000}))
    oficializar(owner_engine, time_a, ident, FECHADA)

    def fechado() -> Any:
        r = editor.get("/justos/renda", params={"usuario_id": str(time_a.ids["lia"])}).json()
        [o] = [o for o in r["oficial"] if o["mes"]["month"] == str(FECHADA)]
        return o, linha(editor, time_a, mes=FECHADA)

    antes = fechado()
    ativar(owner_engine, time_a, portal)
    nova = coletar(owner_engine, time_a, portal, "999.00", mes=FECHADA)
    assert oficiais(owner_engine, time_a)[ABERTA] == nova.id  # a automática rodou
    [do_portal] = [m for m in nova.payload["months"] if m["month"] == str(FECHADA)]
    assert do_portal["premium_cents"] == 999000 and do_portal["commission_panel_cents"] == 777
    assert antes[0]["mes"]["commission_panel_cents"] != 777
    assert fechado() == antes


@so_mes_corrente
def test_mes_com_manual_e_pulado_e_informado(
    time_a: Time, owner_engine: Engine, portal: Any, capsys: Any
) -> None:
    p = ativar(owner_engine, time_a, portal)
    sql(owner_engine, "DELETE FROM justos_renda_competencias")
    oficializar(owner_engine, time_a, p.id, ANTERIOR)
    vender(owner_engine, time_a, "davi", ABERTA)
    coletar(owner_engine, time_a, portal, "300.00")
    assert ABERTA not in oficiais(owner_engine, time_a)
    assert realizado(time_a) == 0
    e = estado(time_a)
    assert e["publicar_automatico"] is True and e["falha"] is None
    assert e["meses_pulados"] == [{"competencia": str(ABERTA), "motivo": "lancamento_manual"}]
    assert "meses pulados na publicação 1" in capsys.readouterr().out
    # resolvido o conflito, a próxima coleta publica e limpa o aviso
    sql(owner_engine, "DELETE FROM metas_vendas")
    coletar(owner_engine, time_a, portal, "300.00")
    assert realizado(time_a) == 300000
    assert estado(time_a)["meses_pulados"] == []


@so_mes_corrente
def test_mes_de_outro_titular_e_pulado(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    p = ativar(owner_engine, time_a, portal)
    configurar(time_a, "davi")
    do_davi = coletar(owner_engine, time_a, portal, "200.00")
    sql(owner_engine, "UPDATE justos_coleta_config SET publicar_automatico=true")
    oficializar(owner_engine, time_a, do_davi.id, ANTERIOR)
    coletar(owner_engine, time_a, portal, "300.00")
    assert oficiais(owner_engine, time_a)[ABERTA] == p.id
    assert estado(time_a)["meses_pulados"] == [
        {"competencia": str(ABERTA), "motivo": "outro_titular"}
    ]


def test_despublicar_suspende_ate_nova_publicacao(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    p = ativar(owner_engine, time_a, portal)
    # Mesmo com o mês anterior publicado, o despublicado não volta sozinho.
    if not ANTERIOR_ABERTO:
        oficializar(owner_engine, time_a, p.id, ANTERIOR)
    r = time_a.cliente("editor").post(f"/justos/renda/{p.id}/despublicar")
    assert r.status_code == 200
    e = estado(time_a)
    assert (e["publicar_automatico"], e["suspensa_por"]) == (False, "despublicada")
    nova = coletar(owner_engine, time_a, portal, "200.00")
    assert ABERTA not in oficiais(owner_engine, time_a)
    publicar(time_a, nova)
    e = estado(time_a)
    assert (e["publicar_automatico"], e["suspensa_por"]) == (True, None)
    coletar(owner_engine, time_a, portal, "300.00")
    assert realizado(time_a) == 300000


def test_troca_de_titular_suspende(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    p = ativar(owner_engine, time_a, portal)
    configurar(time_a, "davi")
    e = estado(time_a)
    assert (e["publicar_automatico"], e["suspensa_por"]) == (False, "titular_trocado")
    nova = coletar(owner_engine, time_a, portal, "200.00")
    assert oficiais(owner_engine, time_a)[ABERTA] == p.id
    assert (realizado(time_a), realizado(time_a, "davi")) == (100000, 0)
    # libera o mês do anterior, publica o novo; despublicar o anterior não mexe na do novo
    editor = time_a.cliente("editor")
    assert editor.post(f"/justos/renda/{p.id}/despublicar").status_code == 200
    assert estado(time_a)["suspensa_por"] == "titular_trocado"
    publicar(time_a, nova)
    coletar(owner_engine, time_a, portal, "300.00")
    assert (realizado(time_a), realizado(time_a, "davi")) == (0, 300000)


def test_desligar_a_coleta_suspende(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    p = ativar(owner_engine, time_a, portal)
    configurar(time_a, ligada=False)
    publicar(time_a, p)  # com a coleta desligada, publicar não ativa
    assert estado(time_a)["publicar_automatico"] is False
    configurar(time_a)
    e = estado(time_a)
    assert (e["publicar_automatico"], e["suspensa_por"]) == (False, "coleta_desligada")
    coletar(owner_engine, time_a, portal, "200.00")
    assert oficiais(owner_engine, time_a)[ABERTA] == p.id


def test_publicar_arquivo_nao_ativa(time_a: Time, owner_engine: Engine) -> None:
    editor = time_a.cliente("editor")
    ident = importar(editor, time_a, montar({ABERTA: 10000})).json()["id"]
    configurar(time_a)
    assert editor.post(f"/justos/renda/{ident}/publicar").status_code == 200
    assert estado(time_a)["publicar_automatico"] is False


def test_falha_na_publicacao_desfaz_tudo(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    p = ativar(owner_engine, time_a, portal)
    posicoes_antes = posicoes(owner_engine, time_a.tenant)
    oficiais_antes = sql(owner_engine, "SELECT * FROM justos_renda_competencias")
    sql(
        owner_engine,
        """CREATE FUNCTION falha_ficticia() RETURNS trigger LANGUAGE plpgsql AS
        $$ BEGIN RAISE EXCEPTION 'falha fictícia'; END $$;
        CREATE TRIGGER falha_ficticia BEFORE UPDATE ON justos_renda_competencias
            FOR EACH ROW EXECUTE FUNCTION falha_ficticia()""",
    )
    try:
        outro_dia(owner_engine)
        portal(extratos("200.00"))
        assert coleta.rodar(owner_engine, time_a.tenant) is False
    finally:
        sql(owner_engine, "DROP FUNCTION falha_ficticia() CASCADE")
    assert posicoes(owner_engine, time_a.tenant) == posicoes_antes
    assert sql(owner_engine, "SELECT * FROM justos_renda_competencias") == oficiais_antes
    assert oficiais(owner_engine, time_a)[ABERTA] == p.id and realizado(time_a) == 100000
    [(motivo, aviso)] = portal.avisos
    assert motivo == "justos_falha" and "atualização das Metas falhou" in aviso
    e = estado(time_a)
    assert e["falha"] == aviso and e["publicar_automatico"] is True
    # a segunda tentativa do dia conclui
    portal(extratos("200.00"))
    assert coleta.rodar(owner_engine, time_a.tenant) is True
    assert realizado(time_a) == 200000


def test_dois_tenants(time_a: Time, time_b: Time, owner_engine: Engine, portal: Any) -> None:
    for time in (time_a, time_b):
        ativar(owner_engine, time, portal)
    # manual e publicação do B não interferem no A, nem o contrário
    antes_b = (
        posicoes(owner_engine, time_b.tenant),
        oficiais(owner_engine, time_b),
        estado(time_b),
    )
    portal(extratos("200.00"))
    atrasa = "UPDATE justos_coleta_config SET ultima_coleta_em=NULL WHERE tenant_id=:t"
    sql(owner_engine, atrasa, t=time_a.tenant)
    assert coleta.rodar(owner_engine, time_a.tenant) is True
    assert (realizado(time_a), realizado(time_b)) == (200000, 100000)
    assert antes_b == (
        posicoes(owner_engine, time_b.tenant),
        oficiais(owner_engine, time_b),
        estado(time_b),
    )


def test_comercial_titular_sem_comissao(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    ativar(owner_engine, time_a, portal)
    coletar(owner_engine, time_a, portal, "200.00")
    r = time_a.cliente("lia").get("/justos/renda").json()
    assert r["comissao_visivel"] is False and r["oficial"]
    meses = [*r["vigente"]["pacote"]["months"], *(o["mes"] for o in r["oficial"])]
    assert all(m["commission_panel_cents"] is None for m in meses)
    assert r["vigente"]["pacote"]["financial_snapshot_sha256"] is None
    assert time_a.cliente("lia").get("/justos/coleta").status_code == 403


def test_app_nao_executa_a_publicacao_interna(
    time_a: Time, app_engine: Engine, owner_engine: Engine, portal: Any
) -> None:
    p = ativar(owner_engine, time_a, portal)
    token = criar_sessao(owner_engine, time_a.tenant, time_a.ids["editor"])
    with pytest.raises(DBAPIError, match="permission denied"), app_engine.begin() as conn:
        contexto(conn, time_a.tenant, token)
        conn.execute(
            text("SELECT justos_renda_publicar_meses(:t,:u,:i,true)"),
            {"t": time_a.tenant, "u": time_a.ids["editor"], "i": p.id},
        )


def test_migracao_desce_e_sobe(
    time_a: Time, app_engine: Engine, owner_engine: Engine, portal: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")  # a 0088 tem detalhe gravado

    def alembic(*args: str) -> None:
        raiz = Path(__file__).resolve().parents[1]
        r = subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    def funcoes() -> list[Any]:
        return sql(
            owner_engine,
            "SELECT proname,md5(prosrc),prosecdef,proacl::text FROM pg_proc"
            " WHERE proname LIKE 'justos%' ORDER BY 1",
        )

    p = ativar(owner_engine, time_a, portal)
    novas = funcoes()
    try:
        sql(owner_engine, "DELETE FROM justos_provas")  # senão a 0102 recusa
        alembic("downgrade", "0084")
        antigas = funcoes()
        assert (
            sql(owner_engine, "SELECT 1 FROM justos_coleta_config WHERE publicar_automatico") == []
        )
        # as funções restauradas funcionam; a API desta versão precisa do banco na 0091
        token = criar_sessao(owner_engine, time_a.tenant, time_a.ids["editor"])
        for funcao in ("justos_renda_despublicar", "justos_renda_publicar"):
            with app_engine.begin() as conn:
                contexto(conn, time_a.tenant, token)
                conn.execute(text(f"SELECT {funcao}(:i)"), {"i": p.id})
    finally:
        alembic("upgrade", "head")
    assert len(antigas) == len(novas) - 6  # as da 0091, publicar_meses e a da 0116
    assert funcoes() == novas
    assert oficiais(owner_engine, time_a)[ABERTA] == p.id
    assert estado(time_a)["publicar_automatico"] is False
