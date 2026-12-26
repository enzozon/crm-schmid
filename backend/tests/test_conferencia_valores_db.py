# ruff: noqa: F811, E402
"""Conferência de valores (spec 062): estado por seguradora, diferença por corretora e o botão das
Metas. Só dados fictícios, PostgreSQL com RLS."""

import os
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.producao.conferencia import percentual
from tests.conftest import criar_usuario, logar, novo_cliente
from tests.test_bradesco_conferencia_db import COMPETENCIA, MARCA, bi
from tests.test_carteira_db import gerar_cnpj
from tests.test_fechamento_db import acumular, com_justos, conferir
from tests.test_justos_db import ABERTA, FECHADA, importar, montar, sql
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401
from tests.test_metas_c5 import sinc, vigencia
from tests.test_metas_c5 import vincular as vincular_bradesco
from tests.youse_ficticio import NOV, pacote
from tests.youse_ficticio import mes as mes_youse

ROTA = "/producao/conferencia"
SEM_DADO = ("fora", "sem_dado")


def ler(cliente: Any, mes: date) -> dict[str, Any]:
    r = cliente.get(ROTA, params={"mes": str(mes)})
    assert r.status_code == 200, r.text
    assert MARCA not in r.text
    corpo: dict[str, Any] = r.json()
    return corpo


def da(corpo: dict[str, Any], seguradora: str) -> dict[str, Any]:
    [achada] = [s for s in corpo["seguradoras"] if s["seguradora"] == seguradora]
    return dict(achada)


def detalhe(cliente: Any, seguradora: str, mes: date) -> dict[str, Any]:
    r = cliente.get(f"{ROTA}/{seguradora}", params={"mes": str(mes)})
    assert r.status_code == 200, r.text
    assert MARCA not in r.text
    corpo: dict[str, Any] = r.json()
    return corpo


def estado(s: dict[str, Any]) -> tuple[str, str | None]:
    return s["estado"], s["motivo"]


def lados(s: dict[str, Any]) -> list[Decimal | None]:
    return [None if s[c] is None else Decimal(s[c]) for c in ("portal", "crm", "metas", "falta")]


def hoje_e(monkeypatch: pytest.MonkeyPatch, dia: date) -> None:
    monkeypatch.setattr("app.producao.conferencia.hoje_sp", lambda: dia)


@pytest.fixture
def bradesco(time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> uuid.UUID:
    """BI de 10/03 nas Metas, com março ainda em andamento."""
    hoje_e(monkeypatch, date(2027, 3, 12))
    vigencia(owner_engine, time_a)
    assert vincular_bradesco(time_a, "--automatico", "on") == 0
    ident = bi(owner_engine, time_a)
    assert sinc(owner_engine, time_a, ident, "2027-03-10") == "aplicada"
    return ident


def bi_do_dia_seguinte(engine: Engine, time: Time) -> uuid.UUID:
    """O CRM andou 7,55 em uma corretora; as Metas ainda não."""
    ident = bi(engine, time, referencia=date(2027, 3, 11))
    for tabela, so in (("producao_grupo", ""), ("producao_corretor", " AND linha_origem = 1")):
        sql(
            engine,
            f"UPDATE {tabela} SET realizado = realizado + 7.55 WHERE importacao_id = :i"
            f" AND periodo = 'mes' AND produto IN ('auto', 'total'){so}",
            i=ident,
        )
    return ident


def corretora(engine: Engine, time: Time) -> uuid.UUID:
    [r] = sql(
        engine,
        "INSERT INTO corretores (tenant_id,tipo,documento,nome,responsavel_id)"
        " VALUES (:t,'pj',:d,'Corretora Fictícia',:u) RETURNING id",
        d=gerar_cnpj("500000050001"),
        t=time.tenant,
        u=time.ids["davi"],
    )
    ident: uuid.UUID = r.id
    return ident


def test_percentual_so_com_valor_a_dividir() -> None:
    assert percentual(Decimal(1), Decimal(3)) == Decimal("33.3")
    assert percentual(Decimal("99999.99"), Decimal(100000)) == Decimal("99.9")  # nunca vira 100
    assert percentual(Decimal(5), Decimal(5)) == 100
    assert percentual(Decimal(0), Decimal(5)) == 0
    assert percentual(Decimal(0), Decimal(0)) is None
    assert percentual(Decimal(5), Decimal(-5)) is None
    assert percentual(Decimal(-5), Decimal(5)) is None
    assert percentual(Decimal(9), Decimal(5)) is None


def test_sem_valor_o_percentual_e_nulo(time_a: Time, owner_engine: Engine) -> None:
    vigencia(owner_engine, time_a)
    sql(
        owner_engine,
        "INSERT INTO metas_vigencias(tenant_id,tipo,usuario_id,seguradora_codigo,active_from,"
        "criado_por) VALUES (:t,'acumulado',:u,'mapfre','2026-01-01',:e)",
        t=time_a.tenant,
        u=time_a.ids["lia"],
        e=time_a.ids["editor"],
    )
    corpo = ler(time_a.cliente("editor"), FECHADA)
    assert {s["seguradora"]: estado(s) for s in corpo["seguradoras"]} == {
        nome: SEM_DADO for nome in ("justos", "bradesco", "youse", "mapfre")
    }
    for campo in ("percentual", "valor_total", "valor_batendo", "conferido_em"):
        assert corpo[campo] is None
    d = detalhe(time_a.cliente("editor"), "mapfre", FECHADA)
    assert (d["corretoras"], d["motivo_sem_corretoras"]) == (None, "sem_dado")
    # a meta que começa depois do mês não põe a seguradora nele
    assert len(ler(time_a.cliente("editor"), date(2025, 12, 1))["seguradoras"]) == 3


def test_justos_bate_e_a_diferenca_nas_metas_tira_ela_inteira(
    time_a: Time, owner_engine: Engine
) -> None:
    ident = com_justos(owner_engine, time_a)
    editor = time_a.cliente("editor")
    corpo = ler(editor, FECHADA)
    s = da(corpo, "justos")
    assert estado(s) == ("bate", None) and s["nao_enviado_metas"] is False
    assert lados(s) == [100, 100, 100, None]
    assert (corpo["percentual"], corpo["valor_total"], corpo["valor_batendo"]) == (
        "100.0",
        "100.00",
        "100.00",
    )
    assert corpo["conferido_em"] == s["dados_de"] is not None
    assert detalhe(editor, "justos", FECHADA)["corretoras"] == []

    # as Metas ficaram com uma posição antiga, 30 reais menor
    sql(
        owner_engine,
        "UPDATE conferencias SET portal=portal+3000,arquivo=arquivo+3000,banco=banco+3000"
        " WHERE importacao_id=:i AND medida IN ('emitida','liquida')",
        i=ident,
    )
    corpo = ler(editor, FECHADA)
    s = da(corpo, "justos")
    assert (*estado(s), s["onde"]) == ("nao_bate", "metas_diferente", "metas")
    assert lados(s) == [130, 130, 100, 30]
    assert (corpo["percentual"], corpo["valor_batendo"]) == ("0.0", "0")
    d = detalhe(editor, "justos", FECHADA)
    assert (d["corretoras"], d["motivo_sem_corretoras"]) == (None, "origem_sem_corretora")


def test_justos_diferente_do_portal(time_a: Time, owner_engine: Engine) -> None:
    ident = com_justos(owner_engine, time_a)
    conferir(owner_engine, time_a, ident, liquida=("diverge", "calculo"))
    sql(owner_engine, "UPDATE conferencias SET arquivo=12550 WHERE medida='liquida'")
    s = da(ler(time_a.cliente("editor"), FECHADA), "justos")
    assert (*estado(s), s["onde"], s["valor"]) == ("nao_bate", "calculo", "crm", "125.50")
    assert lados(s) == [Decimal("125.5"), 100, 100, Decimal("25.5")]


def test_justos_nao_publicado_bate(time_a: Time, owner_engine: Engine) -> None:
    com_justos(owner_engine, time_a)
    sql(owner_engine, "DELETE FROM justos_renda_competencias")
    corpo = ler(time_a.cliente("editor"), FECHADA)
    s = da(corpo, "justos")
    assert estado(s) == ("bate", None) and s["nao_enviado_metas"] is True
    assert (s["metas"], s["motivo_metas"]) == (None, "sem_valor_nas_metas")
    assert corpo["percentual"] == "100.0"


def test_justos_sem_conferencia_da_posicao_atual(time_a: Time, owner_engine: Engine) -> None:
    """Coleta nova ainda não conferida: vale o que o CRM mostra agora, e falta conferir."""
    com_justos(owner_engine, time_a)
    editor = time_a.cliente("editor")
    r = importar(editor, time_a, montar({FECHADA: 17000}, idade=1))
    assert r.status_code == 200, r.text
    s = da(ler(editor, FECHADA), "justos")
    assert (*estado(s), s["onde"]) == ("nao_bate", "metas_diferente", "metas")
    assert lados(s) == [None, 170, 100, 70]
    sql(owner_engine, "DELETE FROM justos_renda_competencias")
    s = da(ler(editor, FECHADA), "justos")
    assert estado(s) == ("falta_conferir", "conferencia_antiga")
    assert lados(s) == [None, 170, None, None]
    # posição que não cobre o mês todo: o valor aparece, mas não entra na conta
    sql(owner_engine, "UPDATE justos_renda_importacoes SET fim=:d", d=FECHADA.replace(day=20))
    corpo = ler(editor, FECHADA)
    assert estado(da(corpo, "justos")) == ("fora", "mes_incompleto")
    assert da(corpo, "justos")["dados_ate"] == str(FECHADA.replace(day=20))
    assert corpo["percentual"] is None


def test_bradesco_falta_segunda_leitura(time_a: Time, bradesco: uuid.UUID) -> None:
    corpo = ler(time_a.cliente("editor"), COMPETENCIA)
    s = da(corpo, "bradesco")
    assert estado(s) == ("falta_conferir", "resumo_nao_cobre")
    assert lados(s) == [None, Decimal("150.45"), Decimal("150.45"), None]
    assert (corpo["percentual"], corpo["valor_total"]) == ("0.0", "150.45")


def test_bradesco_soma_das_corretoras_e_a_diferenca(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID
) -> None:
    editor = time_a.cliente("editor")
    ident = bi_do_dia_seguinte(owner_engine, time_a)
    s = da(ler(editor, COMPETENCIA), "bradesco")
    assert (*estado(s), s["onde"]) == ("nao_bate", "acumulado_de_dia_anterior", "metas")
    assert lados(s) == [None, 158, Decimal("150.45"), Decimal("7.55")]
    d = detalhe(editor, "bradesco", COMPETENCIA)
    assert d["corretoras_batem"] == 0 and d["motivo_sem_corretoras"] is None
    [c] = d["corretoras"]  # sem cadastro, as duas da origem viram uma linha só
    assert (c["corretor_id"], c["nome"]) == (None, "Corretora não vinculada")
    assert sum(Decimal(c["falta"]) for c in d["corretoras"]) == Decimal(d["falta"])

    # com cadastro, só a que mudou aparece; o vínculo de um lado só basta
    cadastro = corretora(owner_engine, time_a)
    sql(
        owner_engine,
        "UPDATE producao_corretor SET corretor_id=:c WHERE importacao_id=:i AND linha_origem=1",
        c=cadastro,
        i=ident,
    )
    d = detalhe(editor, "bradesco", COMPETENCIA)
    [c] = d["corretoras"]
    assert (c["corretor_id"], c["nome"], c["falta"], c["portal"]) == (
        str(cadastro),
        "Corretora Fictícia",
        "7.55",
        None,
    )
    assert (c["crm"], c["metas"], d["corretoras_batem"]) == ("67.55", "60.00", 1)

    # um centavo fora e a lista some, com motivo
    sql(
        owner_engine,
        "UPDATE producao_corretor SET realizado=realizado+0.01 WHERE importacao_id=:i"
        " AND linha_origem=0 AND periodo='mes' AND produto='total'",
        i=ident,
    )
    d = detalhe(editor, "bradesco", COMPETENCIA)
    assert (d["corretoras"], d["motivo_sem_corretoras"]) == (None, "soma_nao_fecha")


def test_bradesco_acumulado_a_mao_nao_tem_corretora(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID
) -> None:
    acumular(owner_engine, time_a, date(2027, 3, 10), auto=20010)
    d = detalhe(time_a.cliente("editor"), "bradesco", COMPETENCIA)
    assert (*estado(d), d["falta"]) == ("nao_bate", "metas_diferente", "-100.00")
    assert (d["corretoras"], d["motivo_sem_corretoras"]) == (None, "soma_nao_fecha")


def test_bradesco_mes_incompleto_fica_fora(
    time_a: Time, bradesco: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    hoje_e(monkeypatch, date(2027, 4, 1))
    corpo = ler(time_a.cliente("editor"), COMPETENCIA)
    s = da(corpo, "bradesco")
    assert (*estado(s), s["valor"], s["dados_ate"]) == (
        "fora",
        "mes_incompleto",
        "150.45",
        "2027-03-10",
    )
    assert corpo["percentual"] is None and corpo["valor_total"] is None


def test_quem_nao_edita_metas_recebe_o_motivo(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID
) -> None:
    bi_do_dia_seguinte(owner_engine, time_a)
    s = da(ler(time_a.cliente("gestor"), COMPETENCIA), "bradesco")
    assert (s["metas"], s["motivo_metas"], s["onde"]) == (None, "sem_acesso_metas", None)


def test_youse_bate_sem_metas(time_a: Time) -> None:
    editor = time_a.cliente("editor")
    arquivo = {"arquivo": ("youse.zip", pacote(mes_youse(NOV, 2000)))}
    assert editor.post("/producao/youse/coletas", files=arquivo).status_code == 200
    corpo = ler(editor, NOV)
    s = da(corpo, "youse")
    assert estado(s) == ("bate", None)
    assert lados(s) == [2000, 2000, None, None]
    assert (s["motivo_metas"], s["nao_enviado_metas"]) == ("fora_das_metas", False)
    assert corpo["percentual"] == "100.0"


def test_papeis(time_a: Time, owner_engine: Engine, tenant: uuid.UUID) -> None:
    com_justos(owner_engine, time_a)
    params = {"mes": str(FECHADA)}

    def nomes(quem: str) -> list[str]:
        return [s["seguradora"] for s in ler(time_a.cliente(quem), FECHADA)["seguradoras"]]

    assert nomes("editor") == nomes("lia") == ["justos", "bradesco", "youse"]
    assert nomes("gestor") == ["bradesco", "youse"]  # não edita nem é titular
    assert nomes("davi") == []
    for quem in ("davi", "gestor"):
        r = time_a.cliente(quem).get(f"{ROTA}/justos", params=params)
        assert r.status_code == 403, quem
    assert novo_cliente().get(ROTA, params=params).status_code == 401
    criar_usuario(owner_engine, tenant, "adm@exemplo.test", "administrativo")
    assert ler(logar(novo_cliente(), "adm@exemplo.test"), FECHADA)["seguradoras"] == []
    editor = time_a.cliente("editor")
    assert editor.get(f"{ROTA}/inexistente", params=params).status_code == 404
    assert editor.get(ROTA, params={"mes": str(ABERTA.replace(day=2))}).status_code == 422


def test_isolamento_entre_inquilinos(
    time_a: Time, time_b: Time, owner_engine: Engine, bradesco: uuid.UUID
) -> None:
    com_justos(owner_engine, time_a)
    for mes in (FECHADA, COMPETENCIA):
        corpo = ler(time_b.cliente("editor"), mes)
        assert {estado(s) for s in corpo["seguradoras"]} == {SEM_DADO}
        assert corpo["valor_total"] is None
