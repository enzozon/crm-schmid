# ruff: noqa: F811, E402
"""Segundo cálculo da Justos (spec 053): portal falso, só dados fictícios, PostgreSQL com RLS e
disco temporário (CRM_RAIZ do conftest)."""

import ast
import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos import apolices, coleta, conferencia, prova
from app.justos.apolices import SEGREDO
from app.justos.coletor import FUSO, extrato, meses_ate
from app.justos.configuracao import texto_falha
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_justos_automatica_db import publicar, realizado
from tests.test_justos_coleta_db import (
    configurar,
    outro_dia,
    portal,  # noqa: F401
    posicoes,
)
from tests.test_justos_coletor import bruto, linha, pagas
from tests.test_justos_db import ABERTA, FECHADA, oficializar, sql
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401

RAIZ = Path(__file__).resolve().parents[1]
ANUAL = linha("anual", "100.00", str(FECHADA), (1, 10), "7.77")
MENSAL = linha("mensal", "30.10", str(FECHADA), None, "3.00")
NOVA = linha("nova", "20.00", str(ABERTA), (1, 2), None)
BOA = {FECHADA: [ANUAL, MENSAL], ABERTA: [NOVA, linha("mensal", "30.10", str(ABERTA), None, None)]}
VIGENTES = "vigentes"
CERTO = ("confere", None)
NAO_INTEGRO = ("diverge", "arquivo_diverge_do_portal")
MES_CERTO = dict.fromkeys(conferencia.MEDIDAS, CERTO)
PROVISORIO = MES_CERTO | {"comissao": ("parcial", "comissao_provisoria")}
COM_BURACO = dict.fromkeys(("cancelada", "liquida"), ("parcial", "historico_incompleto"))


def coletar(
    engine: Engine, time: Time, portal: Any, por_mes: dict[date, list[dict[str, Any]]] = BOA,
    lista: Any = VIGENTES, resumo: dict[str, Any] | None = None,
) -> Any:  # fmt: skip
    """Coleta em um dia novo; `resumo` troca o resumo do portal em FECHADA. Devolve a vigente."""
    outro_dia(engine)
    # o relógio do WSL recua ~1 s: envelhece junto o que é comparado com a coleta nova
    sql(engine, "UPDATE justos_renda_importacoes SET gerado_em=gerado_em-interval '2 days'")
    sql(engine, "UPDATE justos_apolices SET vista_em=vista_em-interval '2 days'")
    sql(engine, "UPDATE justos_provas SET lida_em=lida_em-interval '2 days'")
    lidos = []
    for m in meses_ate(datetime.now(FUSO).date()):
        muda = {"provisorio": m == ABERTA} | ((resumo or {}) if m == FECHADA else {})
        lidos.append(extrato(m, bruto(f"{m:%Y-%m}", por_mes.get(m, []), **muda)))
    portal(lidos, lista)
    assert coleta.rodar(engine, time.tenant) is True
    return next(p for p in posicoes(engine, time.tenant) if p.ativa)


def conferido(engine: Engine, time: Time, mes: date) -> dict[str, tuple[str, str | None]]:
    return {
        r.medida: (r.situacao, r.motivo)
        for r in sql(
            engine,
            "SELECT * FROM conferencias WHERE tenant_id=:t AND mes=:m",
            t=time.tenant,
            m=mes,
        )
    }


def faltas(engine: Engine) -> list[Any]:
    return sql(engine, "SELECT * FROM conferencia_faltas ORDER BY codigo")


def mudar_arquivo(monkeypatch: Any, mudar: Callable[[dict[str, Any]], None]) -> None:
    """O arquivo de FECHADA nasce diferente do que foi lido, com o SHA-256 do que foi gravado."""
    original = prova.conteudo

    def conteudo(e: Any, *resto: Any) -> bytes:
        dados = original(e, *resto)
        if e.mes != FECHADA:
            return dados
        doc = json.loads(dados)
        mudar(doc)
        return json.dumps(doc).encode()

    monkeypatch.setattr(prova, "conteudo", conteudo)


def depois_de_guardar(
    monkeypatch: Any, fazer: Callable[[Path], object], mes: date = FECHADA
) -> None:
    original = prova.guardar

    def guardar(db: Any, tenant: Any, importacao: Any, *resto: Any) -> list[str]:
        falhas = original(db, tenant, importacao, *resto)
        sha256 = db.scalar(
            text("SELECT sha256 FROM justos_provas WHERE mes=:m ORDER BY lida_em DESC LIMIT 1"),
            {"m": mes},
        )
        fazer(prova.raiz_provas() / str(tenant) / f"{sha256}.json")
        return falhas

    monkeypatch.setattr(prova, "guardar", guardar)


def test_nao_usa_nada_do_primeiro_calculo() -> None:
    fonte = (RAIZ / "app/justos/conferencia.py").read_text()
    modulos = {n.module for n in ast.walk(ast.parse(fonte)) if isinstance(n, ast.ImportFrom)}
    assert {m for m in modulos if m and m.startswith("app")} == {"app.robos.previa"}
    codigo = (
        "import sys, app.justos.conferencia as c;"
        "print([m for m in sys.modules if m.startswith('app.justos.') and m != c.__name__])"
    )
    r = subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, capture_output=True, text=True)
    assert r.stdout.strip() == "[]", r.stderr


def test_mes_igual_confere_e_provisorio_trava_so_a_comissao(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    p = coletar(owner_engine, time_a, portal)
    assert conferido(owner_engine, time_a, FECHADA) == MES_CERTO
    assert conferido(owner_engine, time_a, ABERTA) == PROVISORIO
    valores = {
        r.medida: (r.portal, r.arquivo, r.banco)
        for r in sql(owner_engine, "SELECT * FROM conferencias WHERE mes=:m", m=FECHADA)
    }
    assert valores == {
        "emitida": (None, 103010, 103010),
        "emissoes": (None, 2, 2),
        "movimento": (13010, 13010, 13010),
        "linhas": (2, 2, 2),
        "comissao": (1077, 1077, 1077),
        "cancelada": (None, 0, 0),
        "liquida": (None, 103010, 103010),
    }
    linhas = sql(owner_engine, "SELECT * FROM conferencias")
    assert {(r.importacao_id, r.conferida_em, r.regra, r.versao) for r in linhas} == {
        (p.id, p.gerado_em, conferencia.REGRA, conferencia.VERSAO)
    }
    assert {r.mes for r in linhas} == {date.fromisoformat(m["month"]) for m in p.payload["months"]}
    shas = {r.mes: r.sha256 for r in sql(owner_engine, "SELECT mes,sha256 FROM justos_provas")}
    assert all(r.sha256 == shas[r.mes] for r in linhas)
    assert faltas(owner_engine) == [] and portal.avisos == []


def test_coleta_repetida_nao_duplica(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    configurar(time_a)
    lista = {"anual": "ativa", "sem-linha": "ativa"}
    coletar(owner_engine, time_a, portal, lista=lista)
    antes = sql(owner_engine, "SELECT mes,medida,situacao,arquivo FROM conferencias ORDER BY 1,2")
    [falta] = faltas(owner_engine)
    coletar(owner_engine, time_a, portal, lista=lista)
    agora = sql(owner_engine, "SELECT mes,medida,situacao,arquivo FROM conferencias ORDER BY 1,2")
    assert agora == antes
    [de_novo] = faltas(owner_engine)
    assert (de_novo.codigo, de_novo.desde) == (falta.codigo, falta.desde)
    assert de_novo.vista_em > falta.vista_em


@pytest.mark.parametrize("com_resumo", [False, True], ids=["so_a_linha", "linha_e_resumo"])
def test_valor_alterado_no_arquivo_diverge(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any, com_resumo: bool
) -> None:
    def mudar(doc: dict[str, Any]) -> None:
        [li] = [li for li in doc["linhas"] if li["premio"] == "100"]
        li["premio"] = "101"
        if com_resumo:
            doc["resumo"]["premio"] = "131.1"

    mudar_arquivo(monkeypatch, mudar)
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    motivo = "calculo" if com_resumo else "arquivo_diverge_do_portal"
    r = conferido(owner_engine, time_a, FECHADA)
    assert (r["emitida"], r["movimento"]) == (("diverge", motivo), ("diverge", "soma_das_linhas"))
    assert (r["comissao"], r["linhas"]) == (CERTO, CERTO)


def test_comissao_ou_linha_a_menos_no_arquivo_diverge(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    configurar(time_a)
    with monkeypatch.context() as mp:
        mudar_arquivo(mp, lambda doc: doc["linhas"][0].update(comissao="9.99"))
        coletar(owner_engine, time_a, portal)
    r = conferido(owner_engine, time_a, FECHADA)
    assert r == MES_CERTO | {"comissao": ("diverge", "soma_das_comissoes")}
    mudar_arquivo(monkeypatch, lambda doc: doc["linhas"].pop())
    coletar(owner_engine, time_a, portal)
    r = conferido(owner_engine, time_a, FECHADA)
    assert {r[m][0] for m in ("emitida", "emissoes", "linhas", "movimento")} == {"diverge"}


def test_erro_do_primeiro_calculo_diverge_so_na_medida(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    """O CRM vai publicar R$ 5,00 a mais em FECHADA: o arquivo e o portal dizem outra coisa."""
    original = coleta.montar_pacote

    def errado(apuracao: Any, *resto: Any) -> Any:
        mais = [
            [
                x.model_copy(update={"premium_cents": x.premium_cents + 500})
                if getattr(x, campo) == FECHADA
                else x
                for x in itens
            ]
            for itens, campo in ((apuracao.dias, "date"), (apuracao.meses, "month"))
        ]
        return original(replace(apuracao, dias=mais[0], meses=mais[1]), *resto)

    monkeypatch.setattr(coleta, "montar_pacote", errado)
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    r = conferido(owner_engine, time_a, FECHADA)
    errada = ("diverge", "calculo")
    assert r == MES_CERTO | {"emitida": errada, "liquida": errada}
    assert conferido(owner_engine, time_a, ABERTA) == PROVISORIO


@pytest.mark.parametrize(
    ("caso", "motivo"),
    [
        ("sem_arquivo", "sem_arquivo"),
        ("sha_trocado", "arquivo_alterado"),
        ("sem_resumo", "sem_resumo"),
        ("invalido", "arquivo_invalido"),
        ("de_outro_mes", "arquivo_invalido"),
    ],
)
def test_sem_prova_nunca_confere(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any, caso: str, motivo: str
) -> None:
    if caso == "sem_arquivo":
        depois_de_guardar(monkeypatch, Path.unlink)
    elif caso == "sha_trocado":
        depois_de_guardar(
            monkeypatch,
            lambda a: a.write_bytes(a.read_bytes().replace(b'"100"', b'"200"')),
        )
    elif caso == "sem_resumo":
        mudar_arquivo(monkeypatch, lambda doc: doc.update(resumo=None))
    elif caso == "de_outro_mes":
        mudar_arquivo(monkeypatch, lambda doc: doc.update(mes="2025-04"))
    else:
        mudar_arquivo(monkeypatch, lambda doc: doc["linhas"][0].update(premio="abc"))
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    r = conferido(owner_engine, time_a, FECHADA)
    assert set(r) == set(conferencia.MEDIDAS) and set(r.values()) == {("sem_prova", motivo)}
    # a mensal do mês seguinte pode ter nascido no que faltou ler; a comissão segue provisória
    assert conferido(owner_engine, time_a, ABERTA)["movimento"] == CERTO


def test_sem_o_segredo_tudo_sem_prova(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    configurar(time_a)
    monkeypatch.delenv(SEGREDO)
    coletar(owner_engine, time_a, portal)
    linhas = sql(owner_engine, "SELECT situacao,motivo FROM conferencias")
    assert set(map(tuple, linhas)) == {("sem_prova", "sem_arquivo")}


def test_apolices_sem_conferir_deixam_o_premio_parcial(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    def quebra(*_: Any) -> None:
        raise RuntimeError

    configurar(time_a)
    monkeypatch.setattr(apolices, "_conciliar", quebra)
    coletar(owner_engine, time_a, portal)
    parcial = ("parcial", "cancelamentos_sem_conferir")
    r = conferido(owner_engine, time_a, FECHADA)
    assert r == MES_CERTO | dict.fromkeys(("emitida", "emissoes", "cancelada", "liquida"), parcial)


def test_cancelada_usa_o_original_que_uma_coleta_anterior_prova(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    # o portal encolheu de 10 para 3 parcelas; o CRM segue publicando as 10
    encolhida = BOA | {FECHADA: [*pagas("anual", "100.00", str(FECHADA), 3), MENSAL]}
    lista = {"anual": "cancelada", "nova": "vigente"}
    p = coletar(owner_engine, time_a, portal, encolhida, lista)
    [mes] = [m for m in p.payload["months"] if m["month"] == str(FECHADA)]
    assert mes["premium_cents"] == 103010
    assert conferido(owner_engine, time_a, FECHADA) == MES_CERTO
    # sem o arquivo antigo, só o CRM sabe o original
    [atual] = sql(
        owner_engine,
        "SELECT sha256 FROM justos_provas WHERE mes=:m ORDER BY lida_em DESC LIMIT 1",
        m=FECHADA,
    )
    for r in sql(owner_engine, "SELECT DISTINCT sha256 FROM justos_provas WHERE mes=:m", m=FECHADA):
        if r.sha256 != atual.sha256:
            (prova.raiz_provas() / str(time_a.tenant) / f"{r.sha256}.json").unlink()
    coletar(owner_engine, time_a, portal, encolhida, lista)
    r = conferido(owner_engine, time_a, FECHADA)
    assert r == MES_CERTO | dict.fromkeys(("emitida", "liquida"), ("parcial", "so_o_crm_prova"))


ENCOLHIDA = BOA | {FECHADA: [*pagas("anual", "100.00", str(FECHADA), 3), MENSAL]}
CANCELADA = {"anual": "cancelada", "nova": "vigente"}


def emitida(engine: Engine, time: Time, mes: date = FECHADA) -> tuple[Any, ...]:
    """Situação, motivo, arquivo e banco da emitida do mês."""
    [r] = sql(
        engine,
        "SELECT situacao,motivo,arquivo,banco FROM conferencias"
        " WHERE tenant_id=:t AND mes=:m AND medida='emitida'",
        t=time.tenant,
        m=mes,
    )
    return tuple(r)


def test_cancelada_na_primeira_vista_nunca_confere(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal, ENCOLHIDA, CANCELADA)
    esperado = ("parcial", "original_desconhecido", 33010, 33010)
    assert emitida(owner_engine, time_a) == esperado
    # o arquivo de antes também encolhido não prova o número original
    coletar(owner_engine, time_a, portal, ENCOLHIDA, CANCELADA)
    assert emitida(owner_engine, time_a) == esperado


def test_arquivo_anterior_com_mais_parcelas_que_o_publicado_diverge(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    # o CRM perde o que sabia: publica as 3 de hoje, e só o arquivo de antes mostra as 10
    sql(owner_engine, "DELETE FROM justos_apolices")
    coletar(owner_engine, time_a, portal, ENCOLHIDA, CANCELADA)
    assert emitida(owner_engine, time_a) == ("diverge", "calculo", 103010, 33010)


def test_original_do_crm_maior_que_o_dos_arquivos_e_parcial(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    for r in sql(owner_engine, "SELECT sha256 FROM justos_provas WHERE mes=:m", m=FECHADA):
        (prova.raiz_provas() / str(time_a.tenant) / f"{r.sha256}.json").unlink()
    com_5 = BOA | {FECHADA: [*pagas("anual", "100.00", str(FECHADA), 5), MENSAL]}
    coletar(owner_engine, time_a, portal, com_5, CANCELADA)
    coletar(owner_engine, time_a, portal, ENCOLHIDA, CANCELADA)
    assert emitida(owner_engine, time_a) == ("parcial", "so_o_crm_prova", 33010, 103010)


def test_sem_a_lista_a_anual_nova_e_parcial(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal, ENCOLHIDA, None)
    r = conferido(owner_engine, time_a, FECHADA)
    sem_lista = ("sem_prova", "lista_nao_lida")
    assert r == MES_CERTO | {
        "emitida": ("parcial", "original_desconhecido"), "cancelada": sem_lista,
        "liquida": sem_lista,
    }  # fmt: skip


@pytest.mark.parametrize("hoje", [12, 7], ids=["aumentou", "diminuiu"])
def test_parcelas_que_mudaram_sem_cancelar_sao_parciais(
    time_a: Time, owner_engine: Engine, portal: Any, hoje: int
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    mudou = BOA | {FECHADA: [linha("anual", "100.00", str(FECHADA), (1, hoje), "7.77"), MENSAL]}
    for _ in range(2):  # na segunda, o arquivo de antes já mostra o número novo
        coletar(owner_engine, time_a, portal, mudou)
        assert emitida(owner_engine, time_a) == (
            "parcial", "so_o_crm_prova", hoje * 10000 + 3010, 103010,
        )  # fmt: skip


@pytest.mark.parametrize("meio", [7, 12, 5])
def test_cancelada_com_mais_de_um_numero_anterior_e_parcial(
    time_a: Time, owner_engine: Engine, portal: Any, meio: int
) -> None:
    """10, depois outro número, depois 3: nenhum arquivo diz qual dos dois vale."""
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    mudou = BOA | {FECHADA: [linha("anual", "100.00", str(FECHADA), (1, meio), "7.77"), MENSAL]}
    coletar(owner_engine, time_a, portal, mudou)
    for _ in range(2):
        coletar(owner_engine, time_a, portal, ENCOLHIDA, CANCELADA)
        assert emitida(owner_engine, time_a) == ("parcial", "so_o_crm_prova", 33010, 103010)
    # nem quando o CRM guarda como original o número de hoje
    sql(owner_engine, "UPDATE justos_apolices SET parcelas_originais=3,emitido_centavos=30000"
        " WHERE anual AND emitido_centavos=100000")  # fmt: skip
    coletar(owner_engine, time_a, portal, ENCOLHIDA, CANCELADA)
    assert emitida(owner_engine, time_a) == ("parcial", "parcelas_mudaram", 33010, 33010)


@pytest.mark.parametrize(
    ("parcelas", "premio", "arquivo"),
    [(12, "90.00", 108000), (12, "83.33", 99996), (5, "210.00", 105000)],
)
def test_premio_que_mudou_junto_com_as_parcelas_e_parcial(
    time_a: Time, owner_engine: Engine, portal: Any, parcelas: int, premio: str, arquivo: int
) -> None:
    """O CRM segue com a emitida de antes, 10 x 100,00: o prêmio de hoje não a refaz."""
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    mudou = [linha("anual", premio, str(FECHADA), (1, parcelas), "7.77"), MENSAL]
    coletar(owner_engine, time_a, portal, BOA | {FECHADA: mudou})
    esperado = ("parcial", "so_o_crm_prova", arquivo + 3010, 103010)
    assert emitida(owner_engine, time_a) == esperado


def test_cancelada_com_outro_premio_e_sem_os_arquivos_antigos_e_parcial(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    menor = BOA | {FECHADA: [*pagas("anual", "90.00", str(FECHADA), 3), MENSAL]}
    coletar(owner_engine, time_a, portal, menor, CANCELADA)
    assert emitida(owner_engine, time_a) == ("confere", None, 103010, 103010)  # 10 x 100,00
    [atual] = sql(
        owner_engine,
        "SELECT sha256 FROM justos_provas WHERE mes=:m ORDER BY lida_em DESC LIMIT 1",
        m=FECHADA,
    )
    for r in sql(owner_engine, "SELECT DISTINCT sha256 FROM justos_provas WHERE mes=:m", m=FECHADA):
        if r.sha256 != atual.sha256:
            (prova.raiz_provas() / str(time_a.tenant) / f"{r.sha256}.json").unlink()
    coletar(owner_engine, time_a, portal, menor, CANCELADA)
    assert emitida(owner_engine, time_a) == ("parcial", "so_o_crm_prova", 30010, 103010)


def test_parcelas_mudaram_ainda_a_conferir_e_parcial(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    """O número voltou, mas sem a lista o CRM mantém a dúvida."""
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    mudou = BOA | {FECHADA: [linha("anual", "100.00", str(FECHADA), (1, 12), "7.77"), MENSAL]}
    coletar(owner_engine, time_a, portal, mudou)
    coletar(owner_engine, time_a, portal, lista=None)
    assert emitida(owner_engine, time_a) == ("parcial", "parcelas_mudaram", 103010, 103010)


def test_emissao_em_extrato_de_outro_mes_que_faltou_ler_e_parcial(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    """A parcela 1 está no extrato de FECHADA com o dia no mês anterior a ele."""
    antes = (FECHADA - timedelta(days=1)).replace(day=1)
    por_mes = BOA | {
        antes: [linha("mensal", "30.10", str(antes), None, "3.00")],
        FECHADA: [linha("anual", "100.00", str(antes), (1, 10), "7.77"), MENSAL],
    }
    configurar(time_a)
    coletar(owner_engine, time_a, portal, por_mes)
    assert emitida(owner_engine, time_a, antes) == ("confere", None, 103010, 103010)
    for r in sql(owner_engine, "SELECT sha256 FROM justos_provas WHERE mes=:m", m=FECHADA):
        (prova.raiz_provas() / str(time_a.tenant) / f"{r.sha256}.json").unlink()
    depois_de_guardar(monkeypatch, Path.unlink)
    coletar(owner_engine, time_a, portal, por_mes)
    assert emitida(owner_engine, time_a, antes) == ("parcial", "so_o_crm_prova", 3010, 103010)
    r = conferido(owner_engine, time_a, antes)
    assert r["emissoes"] == ("parcial", "so_o_crm_prova")


@pytest.mark.parametrize("falta_um_mes", [False, True])
@pytest.mark.parametrize("meses_antes", [1, 10])
def test_dia_errado_no_crm_diverge_mesmo_com_outro_mes_sem_ler(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any,
    meses_antes: int, falta_um_mes: bool,
) -> None:  # fmt: skip
    """A prova diz que a anual saiu em outro mês: ela não falta, então o CRM não a completa."""
    real = FECHADA
    for _ in range(meses_antes):
        real = (real - timedelta(days=1)).replace(day=1)

    def mudar(doc: dict[str, Any]) -> None:
        [li] = [li for li in doc["linhas"] if li["premio"] == "100"]
        li["movido_em"] = f"{real}T12:00:00-03:00"

    mudar_arquivo(monkeypatch, mudar)
    if falta_um_mes:
        depois_de_guardar(monkeypatch, Path.unlink, conferencia.HISTORICO)
    configurar(time_a)
    p = coletar(owner_engine, time_a, portal)
    assert emitida(owner_engine, time_a) == ("diverge", "calculo", 3010, 103010)
    assert conferido(owner_engine, time_a, FECHADA)["emissoes"] == ("diverge", "calculo")
    if str(real) in {m["month"] for m in p.payload["months"]}:
        assert emitida(owner_engine, time_a, real) == ("diverge", "calculo", 100000, 0)


def test_falha_ao_montar_as_ativas_nao_derruba_a_coleta(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any, capsys: Any
) -> None:
    def quebra(*_: Any) -> None:
        raise RuntimeError("apolice anual")

    monkeypatch.setattr(coleta, "_ativas", quebra)
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    r = conferido(owner_engine, time_a, FECHADA)
    assert set(r.values()) == {("sem_prova", "conferencia_falhou")}
    saida = capsys.readouterr().out
    assert "prova falha conferencia_falhou" in saida and "apolice anual" not in saida


def linha_repetida(doc: dict[str, Any]) -> None:
    """A parcela 2 duas vezes e a 3 nenhuma: total, somas e emitida continuam certos."""
    [segunda] = [li for li in doc["linhas"] if li["parcela"] == [2, 3]]
    [terceira] = [li for li in doc["linhas"] if li["parcela"] == [3, 3]]
    terceira["parcela"] = segunda["parcela"]


def sem_comissao(doc: dict[str, Any]) -> None:
    doc["linhas"][0]["comissao"] = None


def em_utc(doc: dict[str, Any]) -> None:
    for li in doc["linhas"]:
        li["movido_em"] = datetime.fromisoformat(li["movido_em"]).astimezone(UTC).isoformat()


@pytest.mark.parametrize(
    ("mudar", "muda"),
    [
        (
            linha_repetida,
            dict.fromkeys(("emitida", "emissoes", "cancelada", "liquida"), NAO_INTEGRO),
        ),
        (sem_comissao, {"comissao": ("parcial", "comissao_vazia")}),
    ],
)
def test_arquivo_com_somas_certas_e_linhas_erradas_nao_confere(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any,
    mudar: Callable[[dict[str, Any]], None], muda: dict[str, Any],
) -> None:  # fmt: skip
    mudar_arquivo(monkeypatch, mudar)
    configurar(time_a)
    coletar(owner_engine, time_a, portal, ENCOLHIDA)
    assert conferido(owner_engine, time_a, FECHADA) == MES_CERTO | muda


ULTIMO_DIA = (FECHADA + timedelta(days=31)).replace(day=1) - timedelta(days=1)
ESTORNO = linha("mensal", "-30.10", str(FECHADA), None, "-3.00")
SEGUNDA = linha("mensal", "45.00", str(FECHADA + timedelta(days=1)), None, "4.00")


@pytest.mark.parametrize(
    ("de_fechada", "emitida_centavos"),
    [
        pytest.param([ANUAL, ESTORNO], 100000, id="mensal_so_com_estorno_no_primeiro_mes"),
        pytest.param([ANUAL, MENSAL, ESTORNO], 103010, id="estorno_nao_e_venda"),
        pytest.param([ANUAL, MENSAL, SEGUNDA], 103010, id="primeira_cobranca"),
        pytest.param(
            [linha("anual", "100.00", f"{ULTIMO_DIA}T23:30:00-03:00", (1, 10), "7.77"), MENSAL],
            103010,
            id="dia_de_sao_paulo",
        ),
        pytest.param(
            [linha("anual", "100.00", str(ABERTA), (1, 10), "7.77"), MENSAL],
            3010,
            id="mes_do_dia_e_nao_do_extrato",
        ),
        pytest.param(
            [linha("anual", "33.335", str(FECHADA), (1, 1), "7.777"), MENSAL],
            6344,
            id="meio_centavo_arredonda_para_cima",
        ),
    ],
)
def test_regras_da_emitida(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any,
    de_fechada: list[dict[str, Any]], emitida_centavos: int,
) -> None:  # fmt: skip
    mudar_arquivo(monkeypatch, em_utc)
    configurar(time_a)
    coletar(owner_engine, time_a, portal, BOA | {FECHADA: de_fechada})
    esperado = ("confere", None, emitida_centavos, emitida_centavos)
    assert emitida(owner_engine, time_a) == esperado
    # cobrada em FECHADA, devolvida e cobrada de novo em ABERTA: fica a conferir (spec 052)
    de_novo = dict.fromkeys(("cancelada", "liquida"), ("parcial", "cobrada_de_novo"))
    esperado_do_mes = MES_CERTO | (de_novo if de_fechada == [ANUAL, MENSAL, ESTORNO] else {})
    assert conferido(owner_engine, time_a, FECHADA) == esperado_do_mes
    assert conferido(owner_engine, time_a, ABERTA) == PROVISORIO


@pytest.mark.parametrize("lista", [{"anual": "ativa", "nova": "ativa"}, VIGENTES])
def test_anual_que_subiu_e_voltou_as_parcelas_de_antes_e_parcial(
    time_a: Time, owner_engine: Engine, portal: Any, lista: Any
) -> None:
    """10, 12 e 10 de novo, sem cancelar (#545): o 12 não é o original."""
    configurar(time_a)
    coletar(owner_engine, time_a, portal, lista=lista)
    mudou = BOA | {FECHADA: [linha("anual", "100.00", str(FECHADA), (1, 12), "7.77"), MENSAL]}
    coletar(owner_engine, time_a, portal, mudou, lista)
    for _ in range(3):  # o arquivo de hoje repete o conteúdo do primeiro
        coletar(owner_engine, time_a, portal, lista=lista)
        assert emitida(owner_engine, time_a) == ("parcial", "parcelas_mudaram", 103010, 103010)


@pytest.mark.parametrize(
    ("bilhetes", "situacao"),
    [("2", CERTO), ("3", ("diverge", "emissoes_do_portal")), (None, CERTO)],
)
def test_emissoes_tem_a_coluna_do_portal(
    time_a: Time, owner_engine: Engine, portal: Any, bilhetes: str | None, situacao: Any
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal, resumo={"emissoes": bilhetes})
    assert conferido(owner_engine, time_a, FECHADA) == MES_CERTO | {"emissoes": situacao}
    [r] = sql(
        owner_engine,
        "SELECT portal,arquivo,banco FROM conferencias WHERE mes=:m AND medida='emissoes'",
        m=FECHADA,
    )
    assert tuple(r) == (bilhetes and int(bilhetes), 2, 2)


def test_arquivo_anterior_que_nao_bate_com_o_portal_nao_e_prova(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    configurar(time_a)
    with monkeypatch.context() as mp:
        mudar_arquivo(mp, lambda doc: doc["resumo"].update(linhas=9))
        coletar(owner_engine, time_a, portal)
    coletar(owner_engine, time_a, portal, ENCOLHIDA, CANCELADA)
    assert emitida(owner_engine, time_a) == ("parcial", "so_o_crm_prova", 33010, 103010)


def test_indice_de_outro_inquilino_nao_entra(
    time_a: Time, time_b: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    """A ficou sem o índice de FECHADA; B tem o dele, lido na mesma hora."""
    for time in (time_b, time_a):
        configurar(time)
    coletar(owner_engine, time_b, portal)
    original = prova.guardar

    def guardar(db: Any, *resto: Any) -> list[str]:
        falhas = original(db, *resto)
        db.execute(
            text(
                "UPDATE justos_provas SET lida_em=(SELECT max(lida_em) FROM justos_provas"
                " WHERE tenant_id=:a) WHERE tenant_id=:b"
            ),
            {"a": time_a.tenant, "b": time_b.tenant},
        )
        db.execute(
            text("DELETE FROM justos_provas WHERE tenant_id=:a AND mes=:m"),
            {"a": time_a.tenant, "m": FECHADA},
        )
        return falhas

    monkeypatch.setattr(prova, "guardar", guardar)
    coletar(owner_engine, time_a, portal)
    linhas = sql(
        owner_engine,
        "SELECT DISTINCT motivo,sha256 FROM conferencias WHERE tenant_id=:t AND mes=:m",
        t=time_a.tenant,
        m=FECHADA,
    )
    assert [tuple(li) for li in linhas] == [("sem_arquivo", None)]


def test_erro_de_banco_no_calculo_nao_derruba_a_coleta(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(
        conferencia, "_calcular", lambda db, *_: db.execute(text("SELECT 1/0")).all()
    )
    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    r = conferido(owner_engine, time_a, FECHADA)
    assert set(r.values()) == {("sem_prova", "conferencia_falhou")}


def test_mes_com_defeito_nunca_confere_e_nao_estraga_os_outros(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    p = coletar(owner_engine, time_a, portal)
    publicar(time_a, p)
    oficializar(owner_engine, time_a, p.id, FECHADA)
    coletar(owner_engine, time_a, portal, resumo={"premio": "999.00"})
    r = conferido(owner_engine, time_a, FECHADA)
    assert set(r.values()) == {("sem_prova", "mes_com_defeito")}
    # a coleta anterior prova que a mensal já existia; um estorno pode ter se perdido
    assert conferido(owner_engine, time_a, ABERTA) == PROVISORIO | COM_BURACO
    # uma mensal que o CRM nunca viu fica fora das Metas, a conferir: não é divergência
    desconhecida = linha("quem", "40.00", str(ABERTA), None, None)
    com_outra = BOA | {ABERTA: [*BOA[ABERTA], desconhecida]}
    coletar(owner_engine, time_a, portal, com_outra, resumo={"premio": "999.00"})
    parcial = ("parcial", "so_o_crm_prova")
    r = conferido(owner_engine, time_a, ABERTA)
    assert r == PROVISORIO | COM_BURACO | dict.fromkeys(("emitida", "emissoes", "liquida"), parcial)


def test_sem_leitura_boa_do_mes_com_defeito_a_mensal_nova_e_parcial(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    por_mes = BOA | {ABERTA: [NOVA, linha("de-agora", "40.00", str(ABERTA), None, None)]}
    p = coletar(owner_engine, time_a, portal, por_mes)
    publicar(time_a, p)
    oficializar(owner_engine, time_a, p.id, FECHADA)
    for r in sql(owner_engine, "SELECT sha256 FROM justos_provas WHERE mes=:m", m=FECHADA):
        (prova.raiz_provas() / str(time_a.tenant) / f"{r.sha256}.json").unlink()
    coletar(owner_engine, time_a, portal, por_mes, resumo={"premio": "999.00"})
    parcial = ("parcial", "historico_incompleto")
    r = conferido(owner_engine, time_a, ABERTA)
    assert r == PROVISORIO | COM_BURACO | {"emitida": parcial, "emissoes": parcial}


def test_o_que_o_portal_nao_trouxe_fica_a_parte_ate_aparecer(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: Any, capsys: Any
) -> None:
    configurar(time_a)
    lista = {"anual": "ativa", "sem-linha": "ativa", "suspensa": "vigente", "fim": "cancelada"}
    coletar(owner_engine, time_a, portal, lista=lista)
    [falta] = faltas(owner_engine)
    assert conferido(owner_engine, time_a, FECHADA) == MES_CERTO  # não é divergência
    saida = capsys.readouterr().out + str(portal.avisos)
    assert falta.codigo not in saida and "sem-linha" not in saida + str(tuple(falta))
    # sem a lista, ou com mês sem ler, vale o que já se sabia
    coletar(owner_engine, time_a, portal, lista=None)
    assert [f.codigo for f in faltas(owner_engine)] == [falta.codigo]
    with monkeypatch.context() as mp:
        depois_de_guardar(mp, Path.unlink)
        coletar(owner_engine, time_a, portal, lista=lista | {"outra": "ativa"})
    assert [f.codigo for f in faltas(owner_engine)] == [falta.codigo]
    apareceu = BOA | {ABERTA: [*BOA[ABERTA], linha("sem-linha", "5.00", str(ABERTA), (1, 1), None)]}
    coletar(owner_engine, time_a, portal, apareceu, lista)
    assert faltas(owner_engine) == []


@pytest.mark.parametrize("caso", ["diverge", "calculo_falha", "gravacao_falha"])
def test_nada_do_que_e_publicado_muda(
    time_a: Time, time_b: Time, owner_engine: Engine, portal: Any, monkeypatch: Any, capsys: Any,
    caso: str,
) -> None:  # fmt: skip
    """O mesmo portal, em A sem conferência e em B com ela divergindo ou falhando."""
    maior = BOA | {ABERTA: [*BOA[ABERTA], linha("b", "50.00", str(ABERTA), (1, 4), None)]}
    vistos = []
    for time in (time_a, time_b):
        configurar(time)
        with monkeypatch.context() as mp:
            if time is time_a:
                mp.setattr(conferencia, "conferir", lambda *_: [])
            elif caso == "diverge":
                mudar_arquivo(mp, lambda doc: doc["linhas"][0].update(premio="555"))
            else:

                def quebra(*_: Any) -> None:
                    raise RuntimeError("R$ 1.030,10 da apolice anual")

                mp.setattr(
                    conferencia, "_calcular" if caso == "calculo_falha" else "_gravar", quebra
                )
            publicar(time, coletar(owner_engine, time, portal))
            p = coletar(owner_engine, time, portal, maior)
        publicadas = "SELECT competencia FROM justos_renda_competencias WHERE tenant_id=:t"
        vistos.append(
            (
                p.payload["days"],
                p.payload["months"],
                p.com_apolices,
                realizado(time),
                sql(owner_engine, publicadas, t=time.tenant),
            )
        )
    assert vistos[0] == vistos[1] and vistos[1][3] == 24000
    assert conferido(owner_engine, time_a, FECHADA) == {}
    do_b = conferido(owner_engine, time_b, FECHADA)
    saida = capsys.readouterr().out
    if caso == "diverge":
        assert do_b["emitida"][0] == "diverge" and portal.avisos == []
        return
    assert "prova falha conferencia_falhou" in saida and "1.030,10" not in saida
    aviso = ("justos_prova", texto_falha("conferencia_falhou"))
    assert portal.avisos == [aviso, aviso] and "não previsto" in aviso[1]
    if caso == "calculo_falha":
        assert set(do_b.values()) == {("sem_prova", "conferencia_falhou")}
    else:
        assert do_b == {}


def test_rls_entre_inquilinos_papeis_e_comissao(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine, portal: Any
) -> None:
    lista = {"anual": "ativa", "sem-linha": "ativa"}
    for time in (time_a, time_b):
        configurar(time)
        coletar(owner_engine, time, portal, lista=lista)
    for tabela, colunas in (
        (
            "conferencias",
            "mes,medida,situacao,motivo,banco,regra,versao,importacao_id,conferida_em",
        ),
        ("conferencia_faltas", "codigo,desde,vista_em"),
    ):  # outra seguradora, com as mesmas linhas
        sql(
            owner_engine,
            f"INSERT INTO {tabela} (tenant_id,seguradora,{colunas})"
            f" SELECT tenant_id,'outra',"
            + colunas.replace("situacao,motivo", "'sem_prova','sem_arquivo'")
            + f" FROM {tabela}"
            + (" WHERE medida IN ('cancelada','liquida')" if tabela == "conferencias" else ""),
        )
    sql(
        owner_engine,
        "UPDATE conferencias SET medida='comissao' WHERE seguradora='outra' AND medida='liquida'",
    )
    todas = set(conferencia.MEDIDAS)
    sem_comissao = todas - {"comissao"}
    da_outra = {"cancelada", "comissao"}
    for time, quem, da_justos, das_outras in (
        (time_a, "editor", todas, da_outra),
        (time_a, "lia", sem_comissao, {"cancelada"}),  # titular
        (time_a, "gestor", set(), {"cancelada"}),  # não edita Metas
        (time_a, "davi", set(), set()),
        (time_b, "editor", todas, da_outra),
        (time_b, "gestor", set(), {"cancelada"}),
    ):
        token = criar_sessao(owner_engine, time.tenant, time.ids[quem])
        with app_engine.begin() as conn:
            contexto(conn, time.tenant, token)
            vistas = conn.execute(
                text("SELECT DISTINCT tenant_id,seguradora,medida FROM conferencias")
            ).all()
            das_faltas = conn.execute(
                text("SELECT tenant_id,seguradora FROM conferencia_faltas ORDER BY 2")
            ).all()
        assert {tuple(v) for v in vistas} == {
            (time.tenant, seguradora, medida)
            for seguradora, medidas in (("justos", da_justos), ("outra", das_outras))
            for medida in medidas
        }
        assert [tuple(f) for f in das_faltas] == [
            (time.tenant, seguradora)
            for seguradora, medidas in (("justos", da_justos), ("outra", das_outras))
            if medidas
        ]
    for tabela in ("conferencias", "conferencia_faltas"):
        grants = sql(
            owner_engine,
            """SELECT p FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) p
            WHERE has_table_privilege('crm_app',:tab,p)""",
            tab=tabela,
        )
        assert [g.p for g in grants] == ["SELECT"]


def test_migracao_sobe_desce_sobe(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    def alembic(*args: str) -> None:
        r = subprocess.run(["alembic", *args], cwd=RAIZ, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    configurar(time_a)
    coletar(owner_engine, time_a, portal)
    try:
        alembic("downgrade", "0102")
        assert sql(owner_engine, "SELECT to_regclass('conferencias')")[0][0] is None
        assert sql(owner_engine, "SELECT to_regclass('conferencia_faltas')")[0][0] is None
    finally:
        alembic("upgrade", "head")
    coletar(owner_engine, time_a, portal)
    assert conferido(owner_engine, time_a, FECHADA) == MES_CERTO
