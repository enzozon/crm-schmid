# ruff: noqa: F811, E402
"""Cancelamentos da Justos no banco, nas Metas e na API (spec 052): portal falso, só dados
fictícios, PostgreSQL com RLS."""

import os
import subprocess
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos import coleta
from app.justos.apolices import SEGREDO
from app.justos.coletor import FUSO, extrato, meses_ate
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_justos_automatica_db import estado, publicar, realizado
from tests.test_justos_coleta_db import (
    APOLICE,
    configurar,
    outro_dia,
    portal,  # noqa: F401
    posicoes,
)
from tests.test_justos_coletor import bruto, pagas
from tests.test_justos_coletor import linha as linha_portal
from tests.test_justos_db import ABERTA, FECHADA, oficializar, sql
from tests.test_metas_c1 import HOJE, Time, time_a, time_b  # noqa: F401

VIGENTE, CANCELADA = {APOLICE: "vigente"}, {APOLICE: "cancelada"}


def coletar(
    engine: Engine, time: Time, portal: Any, parcelas: int, lista: Any = VIGENTE,
    mes: date = FECHADA, linhas: Any = None,
) -> Any:  # fmt: skip
    """Coleta em um dia novo de uma anual de 100,00 por parcela, com todas as parcelas pagas se está
    cancelada; devolve a posição vigente."""
    outro_dia(engine)
    # o relógio do WSL recua ~1 s: envelhece junto o que é comparado com a coleta nova
    sql(engine, "UPDATE justos_renda_importacoes SET gerado_em=gerado_em-interval '2 days'")
    sql(engine, "UPDATE justos_apolices SET vista_em=vista_em-interval '2 days'")
    if linhas is None:
        linhas = pagas(APOLICE, "100.00", str(mes), parcelas)
        if lista is not CANCELADA:  # só a parcela 1 foi cobrada
            linhas = linhas[:1]
    portal(
        [
            extrato(m, bruto(f"{m:%Y-%m}", linhas if m == mes else [], provisorio=m == ABERTA))
            for m in meses_ate(datetime.now(FUSO).date())
        ],
        lista,
    )
    assert coleta.rodar(engine, time.tenant) is True
    return next(p for p in posicoes(engine, time.tenant) if p.ativa)


def cancelamentos(time: Time, quem: str = "editor", ano: int = ABERTA.year) -> Any:
    r = time.cliente(quem).get("/justos/cancelamentos", params={"ano": ano})
    assert r.status_code == 200, r.text
    return r.json()


def contada(engine: Engine, time: Time, portal: Any) -> Any:
    """A apólice contou em FECHADA, publicada e fechada, e ABERTA está publicada."""
    configurar(time)
    p = coletar(engine, time, portal, 10)
    publicar(time, p)
    oficializar(engine, time, p.id, FECHADA)
    return p


def test_desconta_no_mes_em_que_aparece_sem_mexer_no_fechado(
    time_a: Time, owner_engine: Engine, portal: Any, capsys: Any
) -> None:
    contada(owner_engine, time_a, portal)
    assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (100000, 0)
    for _ in range(2):  # repetir a coleta não desconta de novo
        p = coletar(owner_engine, time_a, portal, 3, CANCELADA)
        assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (100000, -70000)
    [mes] = [m for m in p.payload["months"] if m["month"] == str(FECHADA)]
    assert (mes["premium_cents"], mes["adjustment_cents"]) == (100000, 0)  # a emitida não encolhe
    if FECHADA.year == ABERTA.year:
        r = cancelamentos(time_a)
        assert [tuple(m.values()) for m in r["meses"]] == [
            (str(FECHADA), 100000, 0, 100000, 0),
            (str(ABERTA), 0, 70000, -70000, 0),
        ]
        assert (r["emitida_centavos"], r["cancelada_centavos"], r["liquida_centavos"]) == (
            100000, 70000, 30000,
        )  # fmt: skip
        assert r["atualizado_em"]
    # reativada: o desconto volta
    coletar(owner_engine, time_a, portal, 10)
    assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (100000, 0)
    guardado = str(sql(owner_engine, "SELECT to_jsonb(a) FROM justos_apolices a"))
    saida = capsys.readouterr()
    [codigo] = [r.codigo for r in sql(owner_engine, "SELECT codigo FROM justos_apolices")]
    for texto in (guardado, saida.out, saida.err, str(portal.avisos)):
        assert APOLICE not in texto
    assert codigo not in saida.out + saida.err + str(portal.avisos)
    assert portal.avisos == []


@pytest.mark.parametrize(
    ("parcelas", "cancelado", "motivo"),
    [
        (["100.00", "100.00", "100.00"], 70000, None),
        (["100.00", "150.00", "150.00"], 60000, None),
        (["100.00", "80.00", "80.00"], 74000, None),
        (["100.00", "100.00"], 0, "pagamento_sem_prova"),
    ],
    ids=["iguais", "maiores", "menores", "sem_comprovacao"],
)
def test_desconta_o_emitido_menos_o_que_o_extrato_prova_que_foi_pago(
    time_a: Time, owner_engine: Engine, portal: Any,
    parcelas: list[str], cancelado: int, motivo: str | None,
) -> None:  # fmt: skip
    contada(owner_engine, time_a, portal)
    linhas = [
        linha_portal(APOLICE, v, str(FECHADA), (n, 3)) for n, v in enumerate(parcelas, start=1)
    ]
    for _ in range(2):
        coletar(owner_engine, time_a, portal, 3, CANCELADA, linhas=linhas)
        assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (100000, -cancelado)
    [(guardado,)] = sql(owner_engine, "SELECT a_conferir FROM justos_apolices")
    assert guardado == motivo
    if motivo:  # a parcela que faltava apareceu: passa a descontar
        coletar(owner_engine, time_a, portal, 3, CANCELADA)
        assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (100000, -70000)


def test_o_que_nao_contou_em_mes_publicado_nao_desconta(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    publicar(time_a, coletar(owner_engine, time_a, portal, 10))  # FECHADA nunca foi publicada
    p = coletar(owner_engine, time_a, portal, 3, CANCELADA)
    assert realizado(time_a) == 0
    assert all(m["adjustment_cents"] == 0 for m in p.payload["months"])
    [mes] = [m for m in cancelamentos(time_a)["meses"] if m["competencia"] == str(ABERTA)]
    assert mes["cancelada_centavos"] == 70000


def test_mes_publicado_antes_desta_versao_tambem_desconta(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    contada(owner_engine, time_a, portal)
    sql(owner_engine, "UPDATE justos_renda_importacoes SET com_apolices=false")
    # a primeira conferência das apólices veio depois da publicação
    sql(owner_engine, "UPDATE justos_apolices SET vista_em=now()+interval '3 days'")
    coletar(owner_engine, time_a, portal, 3, CANCELADA)
    assert (realizado(time_a, mes=FECHADA), realizado(time_a)) == (100000, -70000)


def test_mes_que_fechou_ja_encolhido_nao_desconta_de_novo(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    p = contada(owner_engine, time_a, portal)
    coletar(owner_engine, time_a, portal, 3, CANCELADA)
    assert realizado(time_a) == -70000
    # como se FECHADA tivesse fechado por uma coleta sem o segredo, depois do cancelamento
    sql(
        owner_engine,
        "UPDATE justos_renda_importacoes SET com_apolices=false,gerado_em=now()+interval '4 days'"
        " WHERE id=:i",
        i=p.id,
    )
    coletar(owner_engine, time_a, portal, 3, CANCELADA)
    assert realizado(time_a) == 0


def test_outro_titular_nao_recebe_o_desconto(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    contada(owner_engine, time_a, portal)
    configurar(time_a, "davi")
    p = coletar(owner_engine, time_a, portal, 3, CANCELADA)
    assert p.usuario_id == time_a.ids["davi"]
    assert all(m["adjustment_cents"] == 0 for m in p.payload["months"])


def test_cancelada_no_mes_da_emissao(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    configurar(time_a)
    publicar(time_a, coletar(owner_engine, time_a, portal, 10, mes=ABERTA))
    p = coletar(owner_engine, time_a, portal, 3, CANCELADA, mes=ABERTA)
    mes = p.payload["months"][-1]
    assert (mes["premium_cents"], mes["adjustment_cents"]) == (100000, -70000)
    assert realizado(time_a) == 30000


def test_ja_encolhida_na_primeira_vista_fica_a_conferir(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    publicar(time_a, coletar(owner_engine, time_a, portal, 3, CANCELADA, mes=ABERTA))
    assert realizado(time_a) == 30000
    [guardada] = sql(owner_engine, "SELECT parcelas_originais,a_conferir FROM justos_apolices")
    assert tuple(guardada) == (None, "original_desconhecido")
    r = cancelamentos(time_a)
    assert (r["emitida_centavos"], r["cancelada_centavos"], r["a_conferir"]) == (30000, 0, 1)


@pytest.mark.parametrize("valor", ["", "outro-segredo-ficticio-bem-comprido-123"])
def test_sem_o_segredo_a_coleta_segue_sem_descontar_duas_vezes(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch, valor: str
) -> None:
    contada(owner_engine, time_a, portal)
    coletar(owner_engine, time_a, portal, 3, CANCELADA)
    monkeypatch.setenv(SEGREDO, valor)
    coletar(owner_engine, time_a, portal, 3, CANCELADA)
    assert realizado(time_a) == -70000  # o desconto já provado continua
    aviso = estado(time_a)["apolices_falha"]
    assert "segredo" in aviso and portal.avisos[0] == ("justos_apolices", aviso)
    # com outro segredo também não há prova: os códigos não cruzariam com os guardados
    assert [m for m, _ in portal.avisos] == ["justos_apolices", "justos_prova"]
    assert estado(time_a)["falha"] is None
    assert len(sql(owner_engine, "SELECT 1 FROM justos_apolices")) == 1


def test_sem_o_segredo_no_mes_da_emissao_vale_o_que_o_portal_mostra(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    configurar(time_a)
    publicar(time_a, coletar(owner_engine, time_a, portal, 10, mes=ABERTA))
    coletar(owner_engine, time_a, portal, 3, CANCELADA, mes=ABERTA)
    monkeypatch.delenv(SEGREDO)
    p = coletar(owner_engine, time_a, portal, 3, CANCELADA, mes=ABERTA)
    assert p.payload["months"][-1]["premium_cents"] == 30000
    assert realizado(time_a) == 30000


def mensal(*valores: str, mes: date = ABERTA) -> list[Any]:
    """Cobranças e estornos de uma mensal, uma hora depois da outra, no primeiro dia do mês."""
    return [linha_portal(APOLICE, v, f"{mes}T{12 + i}:00:00-03:00") for i, v in enumerate(valores)]


@pytest.mark.parametrize(
    "depois,mes,liquida",
    [
        (mensal("100.00", "-100.00"), (10000, -10000), 0),
        (mensal("100.00", "-100.00", "100.00"), (10000, 0), 10000),
        ([], (0, 0), 0),
    ],
    ids=["devolvida", "cobrada_de_novo", "fora_do_extrato"],
)
def test_sem_o_segredo_a_mensal_vale_pelo_extrato(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch,
    depois: Any, mes: Any, liquida: int,
) -> None:  # fmt: skip
    configurar(time_a)
    devolvida = mensal("100.00", "-100.00")
    publicar(time_a, coletar(owner_engine, time_a, portal, 0, {}, ABERTA, devolvida))
    assert realizado(time_a) == 0
    monkeypatch.delenv(SEGREDO)
    p = coletar(owner_engine, time_a, portal, 0, {}, ABERTA, depois)
    lido = p.payload["months"][-1]
    assert (lido["premium_cents"], lido["adjustment_cents"]) == mes
    assert estado(time_a)["apolices_falha"]
    assert realizado(time_a) == liquida


def test_mensal_devolvida_depois_do_mes_publicado_sem_conferencia_desconta(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """O portal não encolhe a mensal: a posição crua contou inteira, mesmo lida após o estorno."""
    segredo = os.environ[SEGREDO]
    configurar(time_a)
    monkeypatch.delenv(SEGREDO)
    cobrada = mensal("100.00", mes=FECHADA)
    p = coletar(owner_engine, time_a, portal, 0, {}, FECHADA, cobrada)
    publicar(time_a, p)
    oficializar(owner_engine, time_a, p.id, FECHADA)
    monkeypatch.setenv(SEGREDO, segredo)
    estorno = linha_portal(APOLICE, "-100.00", str(ABERTA))
    coletar(owner_engine, time_a, portal, 0, {}, FECHADA, [*cobrada, estorno])
    assert realizado(time_a) == -10000


def test_lista_fora_do_ar_mantem_os_originais_e_avisa(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    publicar(time_a, coletar(owner_engine, time_a, portal, 10, mes=ABERTA))
    coletar(owner_engine, time_a, portal, 3, None, mes=ABERTA)
    assert realizado(time_a) == 100000  # o cancelamento entra na próxima lista
    assert [m for m, _ in portal.avisos] == ["justos_apolices"]
    coletar(owner_engine, time_a, portal, 3, CANCELADA, mes=ABERTA)
    assert realizado(time_a) == 30000
    assert estado(time_a)["apolices_falha"] is None


def test_anual_ativa_sem_nenhuma_linha_no_extrato_vira_pendencia(
    time_a: Time, owner_engine: Engine, portal: Any, capsys: Any
) -> None:
    def sem_linha() -> Any:
        return estado(time_a)["pendencias"]["anuais_sem_linha"]

    configurar(time_a)
    # suspensa, encerrada no fim do contrato e cancelada sem linha não são ativas
    lista = {APOLICE: "ativa", "sem-linha": "ativa", "suspensa": "vigente", "fim": "cancelada"}
    publicar(time_a, coletar(owner_engine, time_a, portal, 10, lista, ABERTA))
    assert sem_linha() == 1
    assert realizado(time_a) == 100000  # não soma nada
    r = cancelamentos(time_a)
    assert (r["emitida_centavos"], r["a_conferir"]) == (100000, 0)
    assert len(sql(owner_engine, "SELECT 1 FROM justos_apolices")) == 1
    coletar(owner_engine, time_a, portal, 10, None, ABERTA)  # sem a lista, vale a última contagem
    assert sem_linha() == 1
    linhas = [linha_portal(a, "100.00", str(ABERTA), (1, 10), None) for a in (APOLICE, "sem-linha")]
    coletar(owner_engine, time_a, portal, 10, lista, ABERTA, linhas)
    assert sem_linha() == 0
    assert realizado(time_a) == 200000
    saida = capsys.readouterr().out
    assert "justos_renda: concluida" in saida and "anuais_sem_linha" not in saida


def test_isolamento_e_permissoes(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine, portal: Any
) -> None:
    contada(owner_engine, time_a, portal)
    coletar(owner_engine, time_a, portal, 3, CANCELADA)
    tabelas = ("justos_apolices", "justos_apolices_movimentos")
    for time, quem, esperado in (
        (time_a, "editor", 1), (time_a, "lia", 1), (time_a, "davi", 0),
        (time_a, "gestor", 0), (time_b, "editor", 0), (time_b, "lia", 0),
    ):  # fmt: skip
        token = criar_sessao(owner_engine, time.tenant, time.ids[quem])
        with app_engine.begin() as conn:
            contexto(conn, time.tenant, token)
            for tabela in tabelas:
                assert conn.scalar(text(f"SELECT count(*) FROM {tabela}")) == esperado
    assert cancelamentos(time_a, "lia")["cancelada_centavos"] == 70000
    for time, quem in ((time_a, "davi"), (time_b, "editor")):
        r = cancelamentos(time, quem)
        assert r["meses"] == [] and r["atualizado_em"] is None
    for tabela in tabelas:
        grants = sql(
            owner_engine,
            """SELECT p FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) p
            WHERE has_table_privilege('crm_app',:t,p)""",
            t=tabela,
        )
        assert [g.p for g in grants] == ["SELECT"]
    coluna = "SELECT 1 WHERE has_column_privilege('crm_app',:t,'com_apolices','INSERT,UPDATE')"
    assert sql(owner_engine, coluna, t="justos_renda_importacoes") == []


def test_migracao_recusa_descer_com_dados(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def alembic(*args: str, recusa: str = "") -> None:
        raiz = Path(__file__).resolve().parents[1]
        r = subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)
        assert (r.returncode != 0) is bool(recusa) and recusa in r.stderr, r.stderr

    configurar(time_a)
    coletar(owner_engine, time_a, portal, 10, mes=ABERTA)
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    sql(owner_engine, "DELETE FROM justos_provas")  # senão a 0102 recusa antes
    alembic("downgrade", "0093", recusa="0096 recusado")
    sql(owner_engine, "UPDATE justos_apolices SET corretora=NULL")
    alembic("downgrade", "0089", recusa="0090 recusado")
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    try:
        alembic("downgrade", "0089")
        assert sql(owner_engine, "SELECT to_regclass('justos_apolices')")[0][0] is None
        assert len(posicoes(owner_engine, time_a.tenant)) == 1
    finally:
        alembic("upgrade", "head")
    coletar(owner_engine, time_a, portal, 10, mes=ABERTA)
    assert len(sql(owner_engine, "SELECT 1 FROM justos_apolices")) == 1
