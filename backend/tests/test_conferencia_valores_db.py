# ruff: noqa: F811, E402
"""Conferência de valores (spec 062): estado por seguradora, diferença por corretora e o botão das
Metas. Só dados fictícios, PostgreSQL com RLS."""

import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as Esgotado
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.producao.conferencia import percentual
from app.producao.fechamento import POSICAO_JUSTOS
from app.producao.segunda_fonte import ItemSegundaFonte, gravar
from tests.conftest import criar_usuario, logar, novo_cliente
from tests.test_bradesco_conferencia_db import COMPETENCIA, MARCA, bi
from tests.test_carteira_db import gerar_cnpj
from tests.test_fechamento_db import acumular, com_justos, conferir
from tests.test_justos_db import ABERTA, ANTERIOR, FECHADA, importar, montar, oficializar, sql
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


def corretora(engine: Engine, time: Time, raiz: str = "500000050001") -> uuid.UUID:
    [r] = sql(
        engine,
        "INSERT INTO corretores (tenant_id,tipo,documento,nome,responsavel_id)"
        " VALUES (:t,'pj',:d,'Corretora Fictícia',:u) RETURNING id",
        d=gerar_cnpj(raiz),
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


def test_justos_sem_prova_e_a_diferenca_nas_metas(time_a: Time, owner_engine: Engine) -> None:
    ident = com_justos(owner_engine, time_a)
    editor = time_a.cliente("editor")
    corpo = ler(editor, FECHADA)
    s = da(corpo, "justos")
    assert estado(s) == ("falta_conferir", "sem_segunda_fonte") and s["nao_enviado_metas"] is False
    assert lados(s) == [100, 100, 100, None]
    assert (corpo["percentual"], corpo["valor_total"], corpo["valor_batendo"]) == (
        "0.0",
        "100.00",
        "0",
    )
    assert corpo["conferido_em"] == s["dados_de"] is not None
    assert detalhe(editor, "justos", FECHADA)["corretoras"] is None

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


def test_justos_nao_publicado_e_sem_segunda_fonte(time_a: Time, owner_engine: Engine) -> None:
    com_justos(owner_engine, time_a)
    sql(owner_engine, "DELETE FROM justos_renda_competencias")
    corpo = ler(time_a.cliente("editor"), FECHADA)
    s = da(corpo, "justos")
    assert estado(s) == ("falta_conferir", "sem_segunda_fonte") and s["nao_enviado_metas"] is True
    assert (s["metas"], s["motivo_metas"]) == (None, "sem_valor_nas_metas")
    assert corpo["percentual"] == "0.0"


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


def test_bradesco_origem_repetida_nao_troca_a_corretora(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID
) -> None:
    editor = time_a.cliente("editor")
    ident = bi_do_dia_seguinte(owner_engine, time_a)
    # as duas linhas com o mesmo nome na origem, cada uma de uma corretora
    donas = [corretora(owner_engine, time_a, f"50000005000{n}") for n in (1, 2)]
    for linha, dona in enumerate(donas):
        sql(
            owner_engine,
            "UPDATE producao_corretor SET nome_origem='REPETIDA', corretor_id=:c"
            " WHERE importacao_id IN (:i,:j) AND linha_origem=:l",
            c=dona,
            i=ident,
            j=bradesco,
            l=linha,
        )
    d = detalhe(editor, "bradesco", COMPETENCIA)
    [c] = d["corretoras"]
    assert (c["corretor_id"], c["crm"], c["metas"]) == (str(donas[1]), "67.55", "60.00")
    assert d["corretoras_batem"] == 1

    # o vínculo mudou entre as importações: não dá para saber de quem é a diferença
    sql(
        owner_engine,
        "UPDATE producao_corretor SET corretor_id=NULL WHERE importacao_id=:i AND linha_origem=1",
        i=bradesco,
    )
    d = detalhe(editor, "bradesco", COMPETENCIA)
    assert (d["corretoras"], d["motivo_sem_corretoras"]) == (None, "origem_sem_corretora")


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


def test_youse_sem_segunda_fonte_diaria_e_sem_metas(time_a: Time) -> None:
    editor = time_a.cliente("editor")
    arquivo = {"arquivo": ("youse.zip", pacote(mes_youse(NOV, 2000)))}
    assert editor.post("/producao/youse/coletas", files=arquivo).status_code == 200
    corpo = ler(editor, NOV)
    s = da(corpo, "youse")
    assert estado(s) == ("falta_conferir", "segunda_fonte_ausente")
    assert lados(s) == [1800, 1800, None, None]  # líquido, sem o IOF
    assert (s["motivo_metas"], s["nao_enviado_metas"]) == ("fora_das_metas", False)
    assert Decimal(corpo["valor_total"]) == 1800
    assert corpo["percentual"] == "0.0"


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


# --- botão das Metas ---


def justos_aberto(engine: Engine, time: Time, valor: int = 10000) -> str:
    """Posição da lia no mês corrente, conferida e ainda fora das Metas."""
    r = importar(time.cliente("editor"), time, montar({ABERTA: valor}))
    assert r.status_code == 200, r.text
    ident: str = r.json()["id"]
    abrir(engine, time, ABERTA)
    conferir_mes(engine, time, ident, valor)
    return ident


def abrir(engine: Engine, time: Time, mes: date) -> None:
    """Fixa a primeira competência aberta: o teste não depende do dia em que roda."""
    sql(
        engine,
        "UPDATE justos_fechamentos SET aberta_desde=:m,importacao_id=NULL WHERE tenant_id=:t",
        m=mes,
        t=time.tenant,
    )


def conferir_mes(engine: Engine, time: Time, ident: str, valor: int, mes: date = ABERTA) -> None:
    conferir(engine, time, ident, mes)
    [m] = sql(
        engine,
        "SELECT m FROM justos_renda_importacoes, jsonb_array_elements(payload->'months') m"
        " WHERE id=:i AND m->>'month'=:m",
        i=ident,
        m=str(mes),
    )
    valores = {"movimento": m.m["movement_cents"], "linhas": m.m["movement_rows"]}
    for nome, v in (valores | {"emitida": valor, "liquida": valor}).items():
        sql(
            engine,
            "UPDATE conferencias SET portal=:v,arquivo=:v,banco=:v WHERE importacao_id=:i"
            " AND medida=:n AND mes=:m",
            v=v,
            i=ident,
            n=nome,
            m=mes,
        )


def prever(cliente: Any, mes: date = ABERTA, seguradora: str = "justos") -> Any:
    return cliente.get(f"{ROTA}/{seguradora}/metas", params={"mes": str(mes)})


def enviar(cliente: Any, versao: str, mes: date = ABERTA, seguradora: str = "justos") -> Any:
    corpo = {"mes": str(mes), "versao": versao}
    return cliente.post(f"{ROTA}/{seguradora}/metas", json=corpo)


def nas_metas(engine: Engine) -> list[tuple[date, str]]:
    return [
        (r.competencia, str(r.importacao_id))
        for r in sql(engine, "SELECT * FROM justos_renda_competencias ORDER BY competencia")
    ]


def auditorias(engine: Engine) -> int:
    return int(sql(engine, "SELECT count(*) AS n FROM auditoria_metas")[0].n)


def gravar_diferenca_justos(engine: Engine, time: Time, ident: str, mes: date) -> None:
    with Session(engine) as db, db.begin():
        posicao = db.execute(text(POSICAO_JUSTOS), {"t": time.tenant, "m": mes}).one()
        gravar(
            db,
            tenant=time.tenant,
            seguradora="justos",
            fonte="lista",
            mes=mes,
            corte=min(posicao.fim, posicao.lida),
            base=ident,
            lida_em=datetime.now(UTC),
            itens=[
                ItemSegundaFonte(
                    item_tipo="apolice",
                    item="a" * 64,
                    dia=mes,
                    medida="quantidade",
                    valor_crm=1,
                    situacao="sem_explicacao",
                    motivo="diferente",
                )
            ],
        )


def test_previa_nao_grava_e_o_envio_usa_a_publicacao(time_a: Time, owner_engine: Engine) -> None:
    ident = justos_aberto(owner_engine, time_a)
    editor = time_a.cliente("editor")
    s = da(ler(editor, ABERTA), "justos")
    assert (*estado(s), s["nao_enviado_metas"], s["acao"]) == (
        "falta_conferir",
        "sem_segunda_fonte",
        True,
        "atualizar_metas",
    )
    antes = auditorias(owner_engine)
    r = prever(editor)
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["antes"], p["depois"]) == (None, "100.00")
    assert {"mes": str(ABERTA), "antes": None, "depois": "100.00", "fecha": False} in p["meses"]
    assert (p["corretoras"], p["motivo_sem_corretoras"]) == (None, "origem_sem_corretora")
    gravar_diferenca_justos(owner_engine, time_a, ident, ABERTA)
    d = detalhe(editor, "justos", ABERTA)
    assert estado(d) == ("nao_bate", "diferente")
    [diferenca] = d["diferencas"]
    assert (diferenca["dia"], diferenca["quantidade"]) == (str(ABERTA), 1)
    assert "a" * 64 not in json.dumps(d)
    assert prever(editor).json() == p
    assert nas_metas(owner_engine) == [] and auditorias(owner_engine) == antes

    r = enviar(editor, p["versao"])
    assert r.status_code == 200, r.text
    assert estado(r.json()) == ("nao_bate", "diferente")
    assert (r.json()["metas"], r.json()["acao"], r.json()["nao_enviado_metas"]) == (
        "100.00",
        None,
        False,
    )
    assert (ABERTA, ident) in nas_metas(owner_engine)
    [aud] = sql(
        owner_engine,
        "SELECT operador FROM auditoria_metas WHERE operador LIKE 'editor:%'"
        " AND depois::text LIKE :i",
        i=f"%{ident}%",
    )
    assert aud.operador == f"editor:{time_a.ids['editor']}"
    # já enviado: não há o que fazer, e repetir não grava
    assert prever(editor).status_code == 409
    assert enviar(editor, p["versao"]).status_code == 409


def test_valor_muda_entre_a_previa_e_o_envio(time_a: Time, owner_engine: Engine) -> None:
    ident = justos_aberto(owner_engine, time_a)
    editor = time_a.cliente("editor")
    assert enviar(editor, prever(editor).json()["versao"]).status_code == 200
    r = importar(editor, time_a, montar({ABERTA: 13000}, idade=30))
    novo = r.json()["id"]
    # posição nova ainda sem conferência: diferença à vista, sem botão
    s = da(ler(editor, ABERTA), "justos")
    assert (s["estado"], s["acao"], s["falta"]) == ("nao_bate", None, "30.00")
    assert prever(editor).status_code == 409
    conferir_mes(owner_engine, time_a, novo, 13000)
    s = da(ler(editor, ABERTA), "justos")
    assert (s["onde"], s["acao"]) == ("metas", "atualizar_metas")
    p = prever(editor).json()
    assert (p["antes"], p["depois"]) == ("100.00", "130.00")

    ultimo = importar(editor, time_a, montar({ABERTA: 15000}, idade=1)).json()["id"]
    conferir_mes(owner_engine, time_a, ultimo, 15000)
    r = enviar(editor, p["versao"])
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "O valor mudou desde a prévia. Confira de novo",
    )
    assert (ABERTA, ident) in nas_metas(owner_engine)
    assert enviar(editor, prever(editor).json()["versao"]).json()["metas"] == "150.00"


def test_dois_envios_ao_mesmo_tempo(time_a: Time, owner_engine: Engine) -> None:
    justos_aberto(owner_engine, time_a)
    clientes = [time_a.cliente("editor"), time_a.cliente("editor")]
    versao = prever(clientes[0]).json()["versao"]
    antes = auditorias(owner_engine)
    with ThreadPoolExecutor(2) as pool:
        # os dois chegam com a trava ocupada: nenhum decide antes do outro começar
        with owner_engine.begin() as conn:
            conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"),
                {"k": f"justos:{time_a.tenant}"},
            )
            envios = [pool.submit(enviar, c, versao) for c in clientes]
            with pytest.raises(Esgotado):
                envios[0].result(timeout=1)
            assert not envios[1].done()
        respostas = [e.result(timeout=20) for e in envios]
    assert sorted(r.status_code for r in respostas) == [200, 409]
    assert auditorias(owner_engine) > antes


def test_mes_fechado_nao_tem_botao(time_a: Time, owner_engine: Engine) -> None:
    com_justos(owner_engine, time_a)
    sql(owner_engine, "DELETE FROM justos_renda_competencias")
    editor = time_a.cliente("editor")
    s = da(ler(editor, FECHADA), "justos")
    assert (s["nao_enviado_metas"], s["acao"]) == (True, None)
    r = prever(editor, FECHADA)
    assert (r.status_code, r.json()["detail"]) == (409, "Mês fechado")
    assert enviar(editor, "0" * 64, FECHADA).status_code == 409
    assert nas_metas(owner_engine) == []


def test_diferente_do_portal_nao_vai_as_metas(time_a: Time, owner_engine: Engine) -> None:
    justos_aberto(owner_engine, time_a)
    sql(
        owner_engine,
        "UPDATE conferencias SET situacao='diverge',motivo='calculo' WHERE medida='liquida'",
    )
    editor = time_a.cliente("editor")
    assert da(ler(editor, ABERTA), "justos")["acao"] is None
    assert prever(editor).status_code == 409
    assert enviar(editor, "0" * 64).status_code == 409
    assert nas_metas(owner_engine) == []


def meses_abertos(engine: Engine, time: Time, *, idade: int = 60, **valores: int) -> str:
    """Posição da lia com três meses abertos e conferidos: 200, zero e 100. Publicar fecha ao
    menos o primeiro, em qualquer dia do mês."""
    por_mes = {FECHADA: 20000, ANTERIOR: 0, ABERTA: valores.get("aberta", 10000)}
    r = importar(time.cliente("editor"), time, montar(por_mes, idade=idade))
    assert r.status_code == 200, r.text
    ident: str = r.json()["id"]
    abrir(engine, time, FECHADA)
    for mes, valor in por_mes.items():
        conferir_mes(engine, time, ident, valor, mes)
    return ident


def aberta_desde(engine: Engine) -> date:
    dia: date = sql(engine, "SELECT aberta_desde FROM justos_fechamentos")[0].aberta_desde
    return dia


def recusa(cliente: Any, mes: date = ABERTA) -> str:
    """Lista, prévia e envio recusam juntos. Devolve o motivo, que é o mesmo nos dois últimos."""
    assert da(ler(cliente, mes), "justos")["acao"] is None
    r, envio = prever(cliente, mes), enviar(cliente, "0" * 64, mes)
    assert (r.status_code, envio.status_code) == (409, 409), r.text
    motivo: str = r.json()["detail"]
    assert envio.json()["detail"] == motivo
    return motivo


def test_envio_leva_e_fecha_os_outros_meses_provados(time_a: Time, owner_engine: Engine) -> None:
    ident = meses_abertos(owner_engine, time_a)
    editor = time_a.cliente("editor")
    assert da(ler(editor, ABERTA), "justos")["acao"] == "atualizar_metas"
    p = prever(editor).json()
    assert p["meses"][0] == {
        "mes": str(FECHADA),
        "antes": None,
        "depois": "200.00",
        "fecha": True,
    }
    assert p["meses"][-1] == {
        "mes": str(ABERTA),
        "antes": None,
        "depois": "100.00",
        "fecha": False,
    }
    gravar_diferenca_justos(owner_engine, time_a, ident, FECHADA)
    assert prever(editor).json() == p
    assert aberta_desde(owner_engine) == FECHADA  # a prévia não fechou
    assert enviar(editor, p["versao"]).status_code == 200
    assert nas_metas(owner_engine) == [(m, ident) for m in (FECHADA, ANTERIOR, ABERTA)]
    assert aberta_desde(owner_engine) > FECHADA


@pytest.mark.parametrize(
    ("situacao", "motivo", "falta"),
    [
        ("diverge", "calculo", "diferente do portal"),
        ("parcial", "historico_incompleto", "Falta ler um mês do histórico"),
    ],
)
def test_outro_mes_sem_prova_trava_o_envio(
    time_a: Time, owner_engine: Engine, situacao: str, motivo: str, falta: str
) -> None:
    meses_abertos(owner_engine, time_a)
    sql(
        owner_engine,
        "UPDATE conferencias SET situacao=:s,motivo=:mo,arquivo=5000"
        " WHERE medida='liquida' AND mes=:m",
        s=situacao,
        mo=motivo,
        m=FECHADA,
    )
    detalhe_409 = recusa(time_a.cliente("editor"))
    assert f"{FECHADA:%m/%Y}" in detalhe_409 and falta in detalhe_409
    assert nas_metas(owner_engine) == [] and aberta_desde(owner_engine) == FECHADA


def test_mes_que_fecha_sem_mudar_aparece(time_a: Time, owner_engine: Engine) -> None:
    antiga = meses_abertos(owner_engine, time_a)
    for mes in (FECHADA, ANTERIOR, ABERTA):
        oficializar(owner_engine, time_a, antiga, mes)
    meses_abertos(owner_engine, time_a, idade=5, aberta=13000)
    editor = time_a.cliente("editor")
    p = prever(editor).json()
    assert p["meses"][0] == {
        "mes": str(FECHADA),
        "antes": "200.00",
        "depois": "200.00",
        "fecha": True,
    }
    assert (p["antes"], p["depois"]) == ("100.00", "130.00")
    # o mês que só fecha também precisa de prova
    sql(
        owner_engine,
        "UPDATE conferencias SET situacao='parcial',motivo='so_o_crm_prova'"
        " WHERE medida='liquida' AND mes=:m",
        m=FECHADA,
    )
    assert f"{FECHADA:%m/%Y}" in recusa(editor)


def test_mes_que_fecha_fora_da_posicao_trava(time_a: Time, owner_engine: Engine) -> None:
    justos_aberto(owner_engine, time_a)
    abrir(owner_engine, time_a, FECHADA)
    assert f"{FECHADA:%m/%Y}" in recusa(time_a.cliente("editor"))
    assert aberta_desde(owner_engine) == FECHADA


def test_parcial_nao_vai_as_metas(time_a: Time, owner_engine: Engine) -> None:
    justos_aberto(owner_engine, time_a)
    editor = time_a.cliente("editor")
    parcial = (
        "UPDATE conferencias SET situacao='parcial',motivo='so_o_crm_prova',portal=NULL,"
        "arquivo=5000 WHERE medida IN ('emitida','liquida')"
    )
    sql(owner_engine, parcial)
    assert estado(da(ler(editor, ABERTA), "justos")) == ("falta_conferir", "so_o_crm_prova")
    motivo = recusa(editor)
    assert f"{ABERTA:%m/%Y}" in motivo and "Só o CRM tem parte do valor" in motivo
    assert nas_metas(owner_engine) == []

    # com valor antigo nas Metas a tela diz "nao_bate", mas a prova segue faltando
    sql(owner_engine, "UPDATE conferencias SET situacao='confere',motivo=NULL,arquivo=10000")
    assert enviar(editor, prever(editor).json()["versao"]).status_code == 200
    novo = importar(editor, time_a, montar({ABERTA: 13000}, idade=5)).json()["id"]
    conferir_mes(owner_engine, time_a, novo, 13000)
    sql(owner_engine, parcial)
    assert da(ler(editor, ABERTA), "justos")["onde"] == "metas"
    assert "Só o CRM tem parte do valor" in recusa(editor)


def test_posicao_de_outro_titular_nao_e_a_conferida(time_a: Time, owner_engine: Engine) -> None:
    justos_aberto(owner_engine, time_a)
    editor = time_a.cliente("editor")
    r = importar(editor, time_a, montar({ABERTA: 77700}, idade=1), "davi")
    assert r.status_code == 200, r.text
    item = da(ler(editor, ABERTA), "justos")
    assert estado(item) == ("falta_conferir", "conferencia_antiga")
    assert (item["valor"], item["portal"], item["acao"]) == ("777.00", None, None)
    assert "Houve coleta depois da última conferência" in recusa(editor)
    assert nas_metas(owner_engine) == []


def test_sem_posicao_visivel_a_conferencia_antiga_nao_vale(
    time_a: Time, owner_engine: Engine
) -> None:
    """A única posição ativa é de outro titular, que a lia não vê; ou já não há nenhuma."""
    editor = time_a.cliente("editor")
    r = importar(editor, time_a, montar({ANTERIOR: 100}, fim=ANTERIOR))
    assert r.status_code == 200, r.text
    r = importar(editor, time_a, montar({ABERTA: 77700}, idade=1), "davi")
    assert r.status_code == 200, r.text
    abrir(owner_engine, time_a, ABERTA)
    conferir_mes(owner_engine, time_a, r.json()["id"], 77700)
    assert estado(da(ler(editor, ABERTA), "justos")) == ("falta_conferir", "sem_segunda_fonte")
    item = da(ler(time_a.cliente("lia"), ABERTA), "justos")
    assert (estado(item), lados(item)) == (("fora", "sem_dado"), [None] * 4)

    sql(owner_engine, "UPDATE justos_renda_importacoes SET ativa=false")
    item = da(ler(editor, ABERTA), "justos")
    assert (estado(item), lados(item)) == (("fora", "sem_dado"), [None] * 4)


def test_valor_da_posicao_diferente_do_conferido(time_a: Time, owner_engine: Engine) -> None:
    """A mesma posição, mas o valor que iria não é o que a tela mostra."""
    justos_aberto(owner_engine, time_a)
    sql(
        owner_engine,
        "UPDATE conferencias SET portal=10001,arquivo=10001,banco=10001 WHERE medida='liquida'",
    )
    assert f"{ABERTA:%m/%Y}" in recusa(time_a.cliente("editor"))


def mudar_payload(engine: Engine, ident: str, mes: date, valor: int) -> None:
    """Outro valor na mesma posição. Em `montar`, o dia e o mês têm o mesmo índice."""
    [r] = sql(engine, "SELECT payload FROM justos_renda_importacoes WHERE id=:i", i=ident)
    indice = [m["month"] for m in r.payload["months"]].index(str(mes))
    for lista in ("days", "months"):
        r.payload[lista][indice]["premium_cents"] = valor
    sql(
        engine,
        "UPDATE justos_renda_importacoes SET payload=CAST(:p AS jsonb) WHERE id=:i",
        i=ident,
        p=json.dumps(r.payload),
    )


def automatica(engine: Engine, time: Time, ligada: bool) -> None:
    """A coleta do portal está ligada; a publicação automática, conforme `ligada`."""
    sql(engine, "UPDATE justos_renda_importacoes SET origem='portal'")
    sql(engine, "DELETE FROM justos_coleta_config")
    sql(
        engine,
        "INSERT INTO justos_coleta_config(tenant_id,titular_id,ligada,publicar_automatico,"
        "suspensa_por,atualizado_por) VALUES (:t,:u,true,:l,:s,:u)",
        t=time.tenant,
        u=time.ids["lia"],
        l=ligada,
        s=None if ligada else "despublicada",
    )


def test_previa_avisa_que_religa_a_automatica(time_a: Time, owner_engine: Engine) -> None:
    justos_aberto(owner_engine, time_a)
    editor = time_a.cliente("editor")
    assert prever(editor).json()["reativa_automatica"] is False  # sem coleta configurada
    automatica(owner_engine, time_a, True)
    ligada = prever(editor).json()
    assert ligada["reativa_automatica"] is False
    automatica(owner_engine, time_a, False)
    suspensa = prever(editor).json()
    assert suspensa["reativa_automatica"] is True
    assert suspensa["meses"] == ligada["meses"] and suspensa["versao"] != ligada["versao"]

    consulta = "SELECT publicar_automatico,suspensa_por FROM justos_coleta_config"
    assert [tuple(r) for r in sql(owner_engine, consulta)] == [(False, "despublicada")]
    assert "mudou desde a prévia" in enviar(editor, ligada["versao"]).json()["detail"]
    assert enviar(editor, suspensa["versao"]).status_code == 200
    assert [tuple(r) for r in sql(owner_engine, consulta)] == [(True, None)]


def test_versao_muda_com_outro_mes_e_com_a_abertura(time_a: Time, owner_engine: Engine) -> None:
    ident = meses_abertos(owner_engine, time_a)
    editor = time_a.cliente("editor")
    primeira = prever(editor).json()
    mudar_payload(owner_engine, ident, FECHADA, 21000)
    conferir_mes(owner_engine, time_a, ident, 21000, FECHADA)
    outro_mes = prever(editor).json()
    assert (outro_mes["antes"], outro_mes["depois"]) == (primeira["antes"], primeira["depois"])
    assert outro_mes["versao"] != primeira["versao"]
    assert "mudou desde a prévia" in enviar(editor, primeira["versao"]).json()["detail"]

    # FECHADA já nas Metas com o mesmo valor: a abertura só muda o que fecha
    oficializar(owner_engine, time_a, ident, FECHADA)
    antes = prever(editor).json()
    abrir(owner_engine, time_a, ANTERIOR)
    depois = prever(editor).json()
    assert [m for m in antes["meses"] if m["mes"] != str(FECHADA)] == depois["meses"]
    assert antes["versao"] != depois["versao"]
    assert "mudou desde a prévia" in enviar(editor, antes["versao"]).json()["detail"]
    assert nas_metas(owner_engine) == [(FECHADA, ident)]


def test_envio_so_do_editor_e_do_inquilino(
    time_a: Time, time_b: Time, owner_engine: Engine
) -> None:
    justos_aberto(owner_engine, time_a)
    versao = prever(time_a.cliente("editor")).json()["versao"]
    for quem in ("lia", "davi", "gestor"):
        cliente = time_a.cliente(quem)
        assert prever(cliente).status_code == 403, quem
        assert enviar(cliente, versao).status_code == 403, quem
    assert da(ler(time_a.cliente("lia"), ABERTA), "justos")["acao"] is None
    assert enviar(time_b.cliente("editor"), versao).status_code == 409
    assert nas_metas(owner_engine) == []


def test_bradesco_nao_tem_envio(time_a: Time, owner_engine: Engine, bradesco: uuid.UUID) -> None:
    bi_do_dia_seguinte(owner_engine, time_a)
    editor = time_a.cliente("editor")
    assert da(ler(editor, COMPETENCIA), "bradesco")["acao"] is None
    assert prever(editor, COMPETENCIA, "bradesco").status_code == 409
    assert enviar(editor, "0" * 64, COMPETENCIA, "bradesco").status_code == 409


# --- leitura do portal ---


def test_leitura_so_onde_ha_coleta_sob_pedido(
    time_a: Time, time_b: Time, owner_engine: Engine
) -> None:
    com_justos(owner_engine, time_a)
    editor = time_a.cliente("editor")

    def acoes(cliente: Any, mes: date) -> dict[str, str | None]:
        return {s["seguradora"]: s["acao"] for s in ler(cliente, mes)["seguradoras"]}

    assert acoes(editor, ABERTA)["bradesco"] == "ler_portal"  # mês corrente ainda sem dado
    assert acoes(editor, ABERTA)["youse"] is None
    assert set(acoes(editor, FECHADA).values()) == {None}
    for outra in ("justos", "youse", "ezze"):
        assert editor.post(f"{ROTA}/{outra}/leitura").status_code == 409, outra
    assert time_a.cliente("davi").post(f"{ROTA}/bradesco/leitura").status_code == 403
    assert sql(owner_engine, "SELECT count(*) AS n FROM coletas_bradesco")[0].n == 0

    r = editor.post(f"{ROTA}/bradesco/leitura")
    assert (r.status_code, r.json()["situacao"]) == (201, "pendente")
    assert editor.post(f"{ROTA}/bradesco/leitura").status_code == 409
    assert acoes(editor, ABERTA)["bradesco"] is None
    [pedido] = sql(owner_engine, "SELECT tenant_id,pedido_por FROM coletas_bradesco")
    assert tuple(pedido) == (time_a.tenant, time_a.ids["editor"])
    # a fila de um inquilino não trava a do outro
    assert acoes(time_b.cliente("editor"), ABERTA)["bradesco"] == "ler_portal"


def test_leitura_nao_aparece_com_o_portal_em_manutencao(time_a: Time, owner_engine: Engine) -> None:
    sql(
        owner_engine,
        "INSERT INTO coletas_bradesco (tenant_id,situacao,iniciado_em,concluido_em)"
        " VALUES (:t,'manutencao',now(),now())",
        t=time_a.tenant,
    )
    editor = time_a.cliente("editor")
    assert da(ler(editor, ABERTA), "bradesco")["acao"] is None
    sql(
        owner_engine,
        "INSERT INTO robo_batimentos (robo,etapa,resultado,ultimo_em)"
        " VALUES ('bradesco','sessao','ok',now()+interval '1 second')"
        " ON CONFLICT (robo,etapa) DO UPDATE SET resultado='ok',ultimo_em=EXCLUDED.ultimo_em",
    )
    assert da(ler(editor, ABERTA), "bradesco")["acao"] == "ler_portal"
