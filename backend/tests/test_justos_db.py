# ruff: noqa: F811, E402
"""Renda Justos (spec 045): só valores e pessoas fictícios, PostgreSQL com RLS.

ABERTA é a competência corrente; FECHADA fica dois meses atrás, porque no dia 1 o mês anterior
ainda está "Em fechamento".
"""

import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as Esgotado
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_justos_contract import pacote
from tests.test_metas_c1 import HOJE, Time, time_a, time_b, vincular  # noqa: F401

ABERTA = HOJE.replace(day=1)
ANTERIOR = (ABERTA - timedelta(days=1)).replace(day=1)
FECHADA = (ANTERIOR - timedelta(days=1)).replace(day=1)
AGORA = datetime.now(UTC).replace(microsecond=0)


def montar(
    valores: dict[date, int], *, homologado: bool = True, idade: int = 60, fim: date = HOJE
) -> dict[str, Any]:
    """Pacote de um dia por mês, de min(valores) até `fim`; `idade` em minutos da coleta."""
    p = pacote()
    modelo = p["months"][0]
    meses = []
    mes = min(valores)
    while mes <= fim:
        meses.append(mes)
        mes = (mes + timedelta(days=32)).replace(day=1)
    comum = {"adjustment_cents": 0, "documents": 1}
    p["start"], p["end"] = str(min(valores)), str(fim)
    p["generated_at"] = (AGORA - timedelta(minutes=idade)).isoformat()
    p["days"] = [{"date": str(m), "premium_cents": valores.get(m, 0)} | comum for m in meses]
    p["months"] = [
        modelo | {"month": str(m), "premium_cents": valores.get(m, 0)} | comum for m in meses
    ]
    if homologado:
        p["blockers"]["documents"] = 0
        p.update(state="homologado", coverage="homologada")
    return p


def importar(cliente: Any, time: Time, p: dict[str, Any], titular: str = "lia") -> Any:
    return cliente.post("/justos/renda", json={"usuario_id": str(time.ids[titular]), "pacote": p})


def publicada(cliente: Any, time: Time, p: dict[str, Any], titular: str = "lia") -> str:
    pos = importar(cliente, time, p, titular)
    assert pos.status_code == 200, pos.text
    ident: str = pos.json()["id"]
    r = cliente.post(f"/justos/renda/{ident}/publicar")
    assert r.status_code == 200, r.text
    return ident


def linha(cliente: Any, time: Time, titular: str = "lia", mes: date = ABERTA) -> Any:
    r = cliente.get("/metas/equipe", params={"competencia": str(mes)})
    assert r.status_code == 200, r.text
    return next(x for x in r.json()["linhas"] if x["usuario_id"] == str(time.ids[titular]))


def sql(engine: Engine, consulta: str, **params: Any) -> list[Any]:
    with engine.begin() as conn:
        r = conn.execute(text(consulta), params)
        return list(r) if r.returns_rows else []


VENDA = """INSERT INTO metas_vendas(tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)
    VALUES(:t,:u,'justos',:i,:d,1000)"""


def vender(engine: Engine, time: Time, titular: str, dia: date, ident: str = "ficticia") -> None:
    sql(engine, VENDA, t=time.tenant, u=time.ids[titular], d=dia, i=ident)


def oficializar(owner_engine: Engine, time: Time, ident: str, mes: date) -> None:
    """Simula o mês publicado quando ainda estava aberto."""
    sql(
        owner_engine,
        "INSERT INTO justos_renda_competencias(tenant_id,competencia,importacao_id,publicado_por)"
        " VALUES(:t,:m,:i,:e)",
        t=time.tenant,
        m=mes,
        i=ident,
        e=time.ids["editor"],
    )


def previa_csv(cliente: Any, codigo: str = "lia", dia: date = HOJE) -> Any:
    csv = f"data;seguradora;comercial;id_venda;valor\n{dia};justos;{codigo};manual-1;10\n"
    return cliente.post("/metas/importacoes", files={"arquivo": ("v.csv", csv)})


def test_importar_repetir_permissoes_e_isolamento(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine
) -> None:
    editor = time_a.cliente("editor")
    p = montar({ABERTA: 10000}, homologado=False)
    primeira = importar(editor, time_a, p)
    assert primeira.status_code == 200, primeira.text
    ident = primeira.json()["id"]
    assert importar(editor, time_a, p).json()["id"] == ident
    assert editor.post(f"/justos/renda/{ident}/publicar").status_code == 409  # em conferência

    davi = time_a.cliente("davi")
    dono = {"usuario_id": str(time_a.ids["lia"])}
    assert importar(davi, time_a, p).status_code == 403
    assert davi.get("/justos/renda", params=dono).status_code == 403
    for acao in ("publicar", "despublicar"):
        assert davi.post(f"/justos/renda/{ident}/{acao}").status_code == 403

    outro = time_b.cliente("editor")
    assert outro.get("/justos/renda", params=dono).status_code == 404
    for acao in ("publicar", "despublicar"):
        assert outro.post(f"/justos/renda/{ident}/{acao}").status_code == 404

    lia = linha(time_a.cliente("lia"), time_a)
    assert lia["realizado"] == 0
    assert lia["justos_conferencia"]["valor_centavos"] == 10000


def test_isolamento_entre_tenants_com_publicacao(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine
) -> None:
    publicada(time_a.cliente("editor"), time_a, montar({ABERTA: 10000}))
    token = criar_sessao(owner_engine, time_b.tenant, time_b.ids["editor"])
    with app_engine.begin() as conn:
        contexto(conn, time_b.tenant, token)
        for tabela in ("justos_renda_importacoes", "justos_renda_competencias"):
            assert conn.scalar(text(f"SELECT count(*) FROM {tabela}")) == 0
        eventos = "SELECT count(*) FROM justos_renda_eventos(:u,'2026-01-01',CURRENT_DATE)"
        assert conn.scalar(text(eventos), {"u": time_a.ids["lia"]}) == 0
    # o mês publicado em A não trava o manual nem a publicação em B
    vender(owner_engine, time_b, "davi", ABERTA)
    sql(owner_engine, "DELETE FROM metas_vendas WHERE tenant_id=:t", t=time_b.tenant)
    publicada(time_b.cliente("editor"), time_b, montar({ABERTA: 700}))
    assert linha(time_a.cliente("editor"), time_a)["realizado"] == 10000
    assert linha(time_b.cliente("editor"), time_b)["realizado"] == 700


def test_nova_conferencia_preserva_a_oficial(time_a: Time) -> None:
    editor = time_a.cliente("editor")
    primeira = montar({ABERTA: 10000})
    ident = publicada(editor, time_a, primeira)
    assert editor.post(f"/justos/renda/{ident}/publicar").status_code == 200  # repetir é inócuo
    nova = importar(editor, time_a, montar({ABERTA: 20000}, homologado=False, idade=30)).json()
    assert nova["competencias_pendentes"] == [str(ABERTA)]
    lia = linha(time_a.cliente("lia"), time_a)
    assert lia["realizado"] == 10000 and lia["comissao"] == 15
    assert lia["justos_conferencia"]["valor_centavos"] == 20000
    vista_do_colega = linha(time_a.cliente("davi"), time_a)
    assert vista_do_colega["realizado"] == 10000 and vista_do_colega["comissao"] is None
    # a tela recebe as duas posições
    r = editor.get("/justos/renda", params={"usuario_id": str(time_a.ids["lia"])}).json()
    assert r["vigente"]["id"] == nova["id"]
    [oficial] = r["oficial"]
    assert oficial["importacao_id"] == ident and oficial["aberta"] is True
    assert oficial["mes"]["premium_cents"] == 10000
    # reenviar o arquivo substituído não o reativa
    assert importar(editor, time_a, primeira).json()["ativa"] is False
    assert editor.post(f"/justos/renda/{ident}/publicar").status_code == 409


def test_uma_publicacao_por_competencia_no_tenant(time_a: Time, owner_engine: Engine) -> None:
    editor = time_a.cliente("editor")
    publicada(editor, time_a, montar({ABERTA: 10000}))
    outro = importar(editor, time_a, montar({ABERTA: 9000}, idade=30), "davi").json()
    r = editor.post(f"/justos/renda/{outro['id']}/publicar")
    assert r.status_code == 409 and "outro titular" in r.json()["detail"]
    assert linha(editor, time_a, "davi")["realizado"] == 0
    assert linha(editor, time_a)["realizado"] == 10000


def test_publicacoes_simultaneas_de_dois_titulares(time_a: Time, owner_engine: Engine) -> None:
    editor = time_a.cliente("editor")
    ids = [
        importar(editor, time_a, montar({ABERTA: v}), nome).json()["id"]
        for nome, v in (("lia", 10000), ("davi", 9000))
    ]
    clientes = [time_a.cliente("editor") for _ in ids]
    with ThreadPoolExecutor(2) as pool:
        r = pool.map(
            lambda par: par[0].post(f"/justos/renda/{par[1]}/publicar").status_code,
            zip(clientes, ids, strict=True),
        )
        assert sorted(r) == [200, 409]
    assert len(sql(owner_engine, "SELECT 1 FROM justos_renda_competencias")) == 1


def test_mes_fechado_nunca_muda(time_a: Time, owner_engine: Engine) -> None:
    editor = time_a.cliente("editor")
    sql(
        owner_engine,
        """INSERT INTO metas_desafios(tenant_id,usuario_id,tipo,starts_on,ends_on,alvo)
        VALUES(:t,:u,'sale',:a,:b,100)""",
        t=time_a.tenant,
        u=time_a.ids["lia"],
        a=FECHADA,
        b=ANTERIOR - timedelta(days=1),
    )
    antes = linha(editor, time_a, mes=FECHADA)
    p = montar({FECHADA: 50000, ABERTA: 10000})
    ident = publicada(editor, time_a, p)
    depois = linha(editor, time_a, mes=FECHADA)
    assert depois == antes
    assert depois["realizado"] == depois["comissao"] == depois["desafios"][0]["realizado"] == 0
    assert linha(editor, time_a)["realizado"] == 10000
    # o pacote segue consultável e diz o que ficou de fora
    r = editor.get("/justos/renda", params={"usuario_id": str(time_a.ids["lia"])}).json()
    assert str(FECHADA) in r["vigente"]["competencias_fora"]
    assert str(ABERTA) in r["vigente"]["competencias_publicadas"]
    assert r["vigente"]["pacote"]["months"][0]["premium_cents"] == 50000

    # mês publicado enquanto aberto: nem nova versão nem despublicação mexem depois de fechado
    oficializar(owner_engine, time_a, ident, FECHADA)
    fechado = linha(editor, time_a, mes=FECHADA)
    assert fechado["realizado"] == 50000 and fechado["desafios"][0]["realizado"] == 50000
    novo = publicada(editor, time_a, montar({FECHADA: 1, ABERTA: 20000}, idade=30))
    assert linha(editor, time_a, mes=FECHADA) == fechado
    assert linha(editor, time_a)["realizado"] == 20000
    assert editor.post(f"/justos/renda/{ident}/despublicar").status_code == 409
    assert editor.post(f"/justos/renda/{novo}/despublicar").status_code == 200
    assert linha(editor, time_a, mes=FECHADA) == fechado
    assert linha(editor, time_a)["realizado"] == 0


def test_posicao_so_com_meses_fechados_nao_publica(time_a: Time) -> None:
    editor = time_a.cliente("editor")
    fim = ANTERIOR - timedelta(days=1)
    pos = importar(editor, time_a, montar({FECHADA: 500}, fim=fim)).json()
    assert pos["competencias_pendentes"] == [] and pos["competencias_fora"] == [str(FECHADA)]
    r = editor.post(f"/justos/renda/{pos['id']}/publicar")
    assert r.status_code == 409 and "fechadas" in r.json()["detail"]


@pytest.mark.parametrize("quem", ["lia", "davi"])
def test_manual_no_tenant_impede_publicar(time_a: Time, owner_engine: Engine, quem: str) -> None:
    vender(owner_engine, time_a, quem, ABERTA)
    editor = time_a.cliente("editor")
    pos = importar(editor, time_a, montar({ABERTA: 10000})).json()
    r = editor.post(f"/justos/renda/{pos['id']}/publicar")
    assert r.status_code == 409 and "lançamento manual" in r.json()["detail"]


def test_manual_em_mes_fechado_nao_impede_o_aberto(time_a: Time, owner_engine: Engine) -> None:
    vender(owner_engine, time_a, "davi", FECHADA)
    publicada(time_a.cliente("editor"), time_a, montar({FECHADA: 5, ABERTA: 10000}))


@pytest.mark.parametrize("quem", ["lia", "davi"])
def test_publicada_impede_manual_no_tenant(time_a: Time, owner_engine: Engine, quem: str) -> None:
    publicada(time_a.cliente("editor"), time_a, montar({ABERTA: 10000}))
    with pytest.raises(DBAPIError) as erro:
        vender(owner_engine, time_a, quem, ABERTA)
    assert getattr(erro.value.orig, "sqlstate", None) == "CR409"
    r = previa_csv(time_a.cliente(quem), quem)
    assert r.status_code == 409 and "coleta publicada" in r.json()["detail"]


def test_confirmar_csv_e_acumulado_depois_de_publicar_da_409(
    time_a: Time, owner_engine: Engine
) -> None:
    sql(
        owner_engine,
        """INSERT INTO metas_vigencias(tenant_id,tipo,usuario_id,seguradora_codigo,active_from,
        criado_por) VALUES (:t,'acumulado',:u,'justos','2026-01-01',:e)""",
        t=time_a.tenant,
        u=time_a.ids["davi"],
        e=time_a.ids["editor"],
    )
    lia, davi = time_a.cliente("lia"), time_a.cliente("davi")
    corte = {"data": str(HOJE), "seguradora": "justos", "produtos": {"Auto": "10"}}
    csv, acumulado = previa_csv(lia), davi.post("/metas/acumulados", json=corte)
    assert csv.status_code == acumulado.status_code == 200, acumulado.text
    publicada(time_a.cliente("editor"), time_a, montar({ABERTA: 10000}))
    for cliente, previa in ((lia, csv), (davi, acumulado)):
        r = cliente.post(f"/metas/importacoes/{previa.json()['id']}/confirmar")
        assert r.status_code == 409 and "coleta publicada" in r.json()["detail"]
    r = davi.post("/metas/acumulados", json=corte)
    assert r.status_code == 409 and "coleta publicada" in r.json()["detail"]


def test_gatilho_vira_409_quando_a_checagem_da_api_perde_a_corrida(
    time_a: Time, monkeypatch: pytest.MonkeyPatch
) -> None:
    lia = time_a.cliente("lia")
    previa = previa_csv(lia).json()["id"]
    publicada(time_a.cliente("editor"), time_a, montar({ABERTA: 10000}))
    monkeypatch.setattr("app.metas.importar._sem_coleta_justos", lambda *_: None)
    r = lia.post(f"/metas/importacoes/{previa}/confirmar")
    assert r.status_code == 409 and "coleta publicada" in r.json()["detail"]


def test_publicacao_concorrente_com_lancamento_manual(time_a: Time, owner_engine: Engine) -> None:
    editor = time_a.cliente("editor")
    ident = importar(editor, time_a, montar({ABERTA: 10000})).json()["id"]
    with ThreadPoolExecutor(1) as pool:
        with owner_engine.begin() as conn:
            conn.execute(
                text(VENDA),
                {"t": time_a.tenant, "u": time_a.ids["davi"], "d": ABERTA, "i": "corrida"},
            )
            futuro = pool.submit(editor.post, f"/justos/renda/{ident}/publicar")
            with pytest.raises(Esgotado):  # espera a trava do tenant
                futuro.result(timeout=1)
        assert futuro.result(timeout=20).status_code == 409


def test_despublicar_republicar_e_trocar_titular(time_a: Time, owner_engine: Engine) -> None:
    editor = time_a.cliente("editor")
    p = montar({ABERTA: 10000})
    ident = publicada(editor, time_a, p)
    r = importar(editor, time_a, p, "davi")
    assert r.status_code == 409 and "despublique" in r.json()["detail"]
    r = editor.post(f"/justos/renda/{ident}/despublicar")
    assert r.status_code == 200 and r.json()["competencias_pendentes"] == [str(ABERTA)]
    assert linha(editor, time_a)["realizado"] == 0
    assert editor.post(f"/justos/renda/{ident}/despublicar").status_code == 409
    # o mesmo arquivo volta a valer
    assert publicada(editor, time_a, p) == ident
    assert linha(editor, time_a)["realizado"] == 10000
    # titular errado: despublica e passa o mesmo arquivo ao certo, e de volta
    assert editor.post(f"/justos/renda/{ident}/despublicar").status_code == 200
    do_davi = publicada(editor, time_a, p, "davi")
    assert linha(editor, time_a)["realizado"] == 0
    assert linha(editor, time_a, "davi")["realizado"] == 10000
    assert editor.post(f"/justos/renda/{do_davi}/despublicar").status_code == 200
    assert publicada(editor, time_a, p) == ident

    trilha = sql(
        owner_engine,
        "SELECT alvo_id,operador,depois FROM auditoria_metas"
        " WHERE depois ?| ARRAY['justos_publicada','justos_despublicada'] ORDER BY id",
    )
    lia, davi = time_a.ids["lia"], time_a.ids["davi"]
    assert [(a, next(iter(d))) for a, _, d in trilha] == [
        (lia, "justos_publicada"),
        (lia, "justos_despublicada"),
        (lia, "justos_publicada"),
        (lia, "justos_despublicada"),
        (davi, "justos_publicada"),
        (davi, "justos_despublicada"),
        (lia, "justos_publicada"),
    ]
    assert {o for _, o, _ in trilha} == {f"editor:{time_a.ids['editor']}"}
    assert trilha[0][2]["justos_publicada"]["competencias"] == [str(ABERTA)]


def test_coleta_antiga_cobertura_menor_e_corte_futuro(time_a: Time) -> None:
    editor = time_a.cliente("editor")
    assert importar(editor, time_a, montar({FECHADA: 1, ABERTA: 10000})).status_code == 200
    casos = [
        (montar({FECHADA: 1, ABERTA: 9000}, idade=61), "lia", 409, "mais antiga"),
        (montar({ABERTA: 9000}, idade=61), "davi", 409, "mais antiga"),  # a conta é a mesma
        (montar({ABERTA: 10000}, idade=30), "lia", 409, "cobertura reduzida"),
        (montar({ABERTA: 1}, idade=-60), "lia", 422, "data futura"),
        (montar({ABERTA: 1}, fim=HOJE + timedelta(days=1)), "lia", 422, "Corte posterior"),
    ]
    for p, titular, status, trecho in casos:
        r = importar(editor, time_a, p, titular)
        assert r.status_code == status and trecho in r.json()["detail"], trecho
    # mesma cobertura e valor menor, porém coleta mais nova: vale
    menor = montar({FECHADA: 1, ABERTA: 10}, idade=30)
    assert importar(editor, time_a, menor).json()["ativa"] is True


def test_limite_de_2_mib(time_a: Time) -> None:
    p = montar({ABERTA: 1}) | {"lixo": "x" * (2 * 1024 * 1024)}
    assert importar(time_a.cliente("editor"), time_a, p).status_code == 413


def test_comissao_da_assessoria_so_para_editor(time_a: Time) -> None:
    editor = time_a.cliente("editor")
    p = montar({ABERTA: 10000})
    p["months"][-1] |= {"commission_csv_cents": 4321, "commission_panel_cents": 1234}
    publicada(editor, time_a, p)
    dono = {"usuario_id": str(time_a.ids["lia"])}
    do_editor = editor.get("/justos/renda", params=dono)
    assert ":1234" in do_editor.text
    r = do_editor.json()
    assert r["comissao_visivel"] is True
    assert r["oficial"][0]["mes"]["commission_panel_cents"] == 1234
    resposta = time_a.cliente("lia").get("/justos/renda")
    r = resposta.json()
    assert r["comissao_visivel"] is False
    for mes in (r["oficial"][0]["mes"], r["vigente"]["pacote"]["months"][-1]):
        assert mes["premium_cents"] == 10000 and mes["movement_cents"] == 1000
        assert mes["commission_csv_cents"] is mes["commission_panel_cents"] is None
        assert mes["commission_provisional"] is False
    # com ":" para não casar com horário nem com id
    assert ":1234" not in resposta.text


def test_editor_consulta_e_despublica_titular_desativado(time_a: Time, time_b: Time) -> None:
    editor = time_a.cliente("editor")
    ident = publicada(editor, time_a, montar({ABERTA: 10000}))
    assert vincular(time_a.emails["lia"], "--comercial", "off") == 0
    assert vincular(time_a.emails["davi"], "--comercial", "off") == 0  # sem posição: não aparece
    [lia] = editor.get("/justos/renda/titulares").json()
    assert lia["id"] == str(time_a.ids["lia"]) and lia["ativo"] is False
    dono = {"usuario_id": lia["id"]}
    r = editor.get("/justos/renda", params=dono)
    assert r.status_code == 200 and r.json()["oficial"][0]["importacao_id"] == ident
    sem_posicao = {"usuario_id": str(time_a.ids["davi"])}
    assert editor.get("/justos/renda", params=sem_posicao).status_code == 404
    assert editor.post(f"/justos/renda/{ident}/despublicar").status_code == 200
    # comercial continua só com o próprio; outro tenant não vê nada
    davi_b = time_b.cliente("davi")
    assert davi_b.get("/justos/renda/titulares").status_code == 403
    lia_b = {"usuario_id": str(time_b.ids["lia"])}
    assert davi_b.get("/justos/renda", params=lia_b).status_code == 403
    editor_b = time_b.cliente("editor")
    assert editor_b.get("/justos/renda", params=dono).status_code == 404
    assert lia["id"] not in {t["id"] for t in editor_b.get("/justos/renda/titulares").json()}


def test_mes_oficial_de_outro_titular_nao_fica_em_conferencia(time_a: Time) -> None:
    editor = time_a.cliente("editor")
    assert importar(editor, time_a, montar({ABERTA: 9000}), "davi").status_code == 200
    leitores = [editor, time_a.cliente("davi")]  # a RLS esconde do Davi a posição da Lia
    for leitor in leitores:
        assert linha(leitor, time_a, "davi")["justos_conferencia"]["valor_centavos"] == 9000
    publicada(editor, time_a, montar({ABERTA: 10000}, idade=30))
    for leitor in leitores:
        assert linha(leitor, time_a, "davi")["justos_conferencia"] is None


def test_so_o_corte_mudou_nao_volta_a_conferencia(time_a: Time) -> None:
    ontem = HOJE - timedelta(days=1)
    mes = ontem.replace(day=1)
    editor, lia = time_a.cliente("editor"), time_a.cliente("lia")
    publicada(editor, time_a, montar({mes: 10000}, fim=ontem))
    nova = importar(editor, time_a, montar({mes: 10000}, idade=30)).json()
    assert nova["competencias_publicadas"] == []  # versão nova, não publicada
    for leitor in (editor, lia):
        vista = linha(leitor, time_a, mes=mes)
        assert vista["realizado"] == 10000 and vista["justos_conferencia"] is None
    dono = {"usuario_id": str(time_a.ids["lia"])}
    r = editor.get("/justos/renda", params=dono).json()
    assert r["vigente"]["pacote"]["end"] == str(HOJE)
    assert r["oficial"][0]["corte"] == str(ontem)
    # valor diferente continua em conferência
    importar(editor, time_a, montar({mes: 12000}, idade=20))
    vista = linha(lia, time_a, mes=mes)
    assert vista["realizado"] == 10000
    assert vista["justos_conferencia"]["valor_centavos"] == 12000


def test_hash_financeiro_so_para_editor(time_a: Time) -> None:
    editor = time_a.cliente("editor")
    p = montar({ABERTA: 10000})
    publicada(editor, time_a, p)
    dono = {"usuario_id": str(time_a.ids["lia"])}
    do_editor = editor.get("/justos/renda", params=dono).json()["vigente"]["pacote"]
    assert do_editor["financial_snapshot_sha256"] == p["financial_snapshot_sha256"]
    r = time_a.cliente("lia").get("/justos/renda")
    assert r.json()["vigente"]["pacote"]["financial_snapshot_sha256"] is None
    assert p["financial_snapshot_sha256"] not in r.text
    # o arquivo v1 continua exigindo o campo
    sem_hash = {k: v for k, v in p.items() if k != "financial_snapshot_sha256"}
    assert importar(editor, time_a, sem_hash).status_code == 422
    assert importar(editor, time_a, p | {"financial_snapshot_sha256": None}).status_code == 422


def test_privilegios_e_funcoes(owner_engine: Engine) -> None:
    grants = sql(
        owner_engine,
        """SELECT t,p FROM unnest(ARRAY['justos_renda_importacoes','justos_renda_competencias']) t,
        unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) p
        WHERE has_table_privilege('crm_app',t,p)""",
    )
    assert {tuple(g) for g in grants} == {
        ("justos_renda_importacoes", "SELECT"),
        ("justos_renda_competencias", "SELECT"),
    }
    assert (
        sql(
            owner_engine,
            "SELECT 1 WHERE has_any_column_privilege('crm_app','justos_renda_competencias',"
            "'INSERT,UPDATE')",
        )
        == []
    )
    funcoes = {
        f.proname: f
        for f in sql(
            owner_engine,
            """SELECT proname,prosecdef,proconfig,
            has_function_privilege('crm_app',oid,'EXECUTE') AS app,
            has_function_privilege('crm_auth',oid,'EXECUTE')
              OR has_function_privilege('crm_publico',oid,'EXECUTE') AS outros
            FROM pg_proc WHERE proname LIKE 'justos\\_%'""",
        )
    }
    chamadas = {
        "justos_renda_publicar",
        "justos_renda_despublicar",
        "justos_renda_eventos",
        "justos_manual_excluir",
        "justos_coleta_configurar",
        "justos_conferencia_antiga",
    }
    leituras = {"justos_abertura", "justos_primeiro_dia_util"}  # valem a RLS de quem chama
    gatilho = {"justos_guardar_abertura"}
    assert set(funcoes) == chamadas | leituras | gatilho | {
        "justos_renda_sem_mistura",
        "justos_renda_publicar_meses",
        "justos_fechar",
    }
    for nome, f in funcoes.items():
        assert f.proconfig == ["search_path=pg_catalog, public, pg_temp"], nome
        assert f.prosecdef is (nome in chamadas | gatilho), nome
        assert f.app is (nome in chamadas | leituras), nome
        assert f.outros is False, nome


def test_migracao_recusa_downgrade_com_dados(time_a: Time, monkeypatch: pytest.MonkeyPatch) -> None:
    def alembic(*args: str) -> subprocess.CompletedProcess[str]:
        raiz = Path(__file__).resolve().parents[1]
        return subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)

    publicada(time_a.cliente("editor"), time_a, montar({ABERTA: 10000}))
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    recusa = alembic("downgrade", "0081")
    assert recusa.returncode != 0 and "0082 recusado" in recusa.stderr
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    desce = alembic("downgrade", "0081")
    assert desce.returncode == 0, desce.stderr
    sobe = alembic("upgrade", "head")
    assert sobe.returncode == 0, sobe.stderr
