# ruff: noqa: F811, E402
"""Fechamento mensal (spec 053, #577): portal, CRM e Metas e a marca de conferido. Só dados
fictícios, PostgreSQL com RLS."""

import os
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos.conferencia import MEDIDAS
from tests.conftest import criar_sessao, criar_usuario, logar, novo_cliente
from tests.test_bradesco_conferencia_db import COMPETENCIA, MARCA, bi, premio
from tests.test_carteira_db import contexto, sqlstate
from tests.test_justos_db import (
    ABERTA,
    ANTERIOR,
    FECHADA,
    importar,
    montar,
    oficializar,
    sql,
)
from tests.test_metas_c1 import Time, time_a, time_b, vincular  # noqa: F401
from tests.test_metas_c5 import sinc, vigencia
from tests.test_metas_c5 import vincular as vincular_bradesco
from tests.youse_ficticio import NOV, pacote
from tests.youse_ficticio import mes as mes_youse

ROTA = "/producao/fechamento"
# Números que não aparecem em mais nada da resposta.
COMISSAO = 7654321
VALORES = {
    "emitida": 10000,
    "cancelada": 0,
    "liquida": 10000,
    "emissoes": 1,
    "movimento": 30300,
    "linhas": 3,
    "comissao": COMISSAO,
}


def ler(cliente: Any, mes: date | None = None) -> dict[str, Any]:
    r = cliente.get(ROTA, params={"mes": str(mes)} if mes else {})
    assert r.status_code == 200, r.text
    corpo: dict[str, Any] = r.json()
    return corpo


def da(corpo: dict[str, Any], seguradora: str) -> dict[str, Any]:
    [achada] = [s for s in corpo["seguradoras"] if s["seguradora"] == seguradora]
    return dict(achada)


def nomes(corpo: dict[str, Any]) -> list[str]:
    return [s["seguradora"] for s in corpo["seguradoras"]]


def medida(seguradora: dict[str, Any], nome: str, *chave: str | None) -> dict[str, Any]:
    [achada] = [
        m
        for m in seguradora["medidas"]
        if m["medida"] == nome and (not chave or (m["periodo"], m["produto"]) == chave)
    ]
    return dict(achada)


def estado(m: dict[str, Any]) -> tuple[str, str | None]:
    return m["situacao"], m["motivo"]


def marcar(cliente: Any, mes: date, seguradora: dict[str, Any]) -> Any:
    corpo = {"mes": str(mes), "seguradora": seguradora["seguradora"]}
    return cliente.post(f"{ROTA}/marcas", json=corpo | {"versao": seguradora["versao"]})


def marcas(engine: Engine) -> int:
    return int(sql(engine, "SELECT count(*) AS n FROM conferencia_marcas")[0].n)


def conferir(engine: Engine, time: Time, ident: str, mes: date = FECHADA, **situacoes: Any) -> None:
    """A conferência que a coleta gravaria; `situacoes` troca a de uma medida."""
    sql(engine, "DELETE FROM conferencias WHERE tenant_id=:t AND mes=:m", t=time.tenant, m=mes)
    for nome, valor in VALORES.items():
        situacao, motivo = situacoes.get(nome, ("confere", None))
        sql(
            engine,
            """INSERT INTO conferencias (tenant_id,seguradora,mes,medida,situacao,motivo,portal,
            arquivo,banco,regra,versao,sha256,importacao_id,conferida_em)
            VALUES (:t,'justos',:m,:n,:s,:mo,:v,:v,:v,'ficticia',1,repeat('a',64),:i,now())""",
            t=time.tenant,
            m=mes,
            n=nome,
            s=situacao,
            mo=motivo,
            v=valor,
            i=ident,
        )


def com_justos(engine: Engine, time: Time, mes: date = FECHADA) -> str:
    """Posição da lia publicada em `mes` e conferida, com tudo igual."""
    p = montar({mes: 10000})
    for m in p["months"]:
        m.update(movement_cents=30300, movement_rows=3, commission_panel_cents=COMISSAO)
    r = importar(time.cliente("editor"), time, p)
    assert r.status_code == 200, r.text
    ident: str = r.json()["id"]
    oficializar(engine, time, ident, mes)
    conferir(engine, time, ident, mes)
    return ident


@pytest.fixture
def justos(owner_engine: Engine, time_a: Time) -> str:
    return com_justos(owner_engine, time_a)


def test_padrao_e_o_mes_anterior_e_tudo_igual_confere(time_a: Time, owner_engine: Engine) -> None:
    com_justos(owner_engine, time_a, ANTERIOR)
    corpo = ler(time_a.cliente("editor"))
    assert (corpo["mes"], corpo["pode_marcar"]) == (str(ANTERIOR), True)
    assert nomes(corpo) == ["justos", "bradesco", "youse"]
    s = da(corpo, "justos")
    assert [m["medida"] for m in s["medidas"]] == list(MEDIDAS)
    assert {estado(m) for m in s["medidas"]} == {("confere", None)}
    comissao, linhas = medida(s, "comissao"), medida(s, "linhas")
    assert [comissao[c] for c in ("portal", "crm", "metas")] == ["76543.21"] * 3
    assert (linhas["unidade"], linhas["metas"]) == ("quantidade", "3")
    assert comissao["dados_de"] and s["marca"] is None


def test_metas_lidas_na_hora(time_a: Time, owner_engine: Engine, justos: str) -> None:
    editor = time_a.cliente("editor")
    sql(
        owner_engine,
        "UPDATE justos_renda_importacoes SET payload=jsonb_set(payload,'{months,0,premium_cents}',"
        "'10001') WHERE id=:i",
        i=justos,
    )
    s = da(ler(editor, FECHADA), "justos")
    for nome in ("emitida", "liquida"):
        assert estado(medida(s, nome)) == ("diverge", "metas_diferente")
        assert (medida(s, nome)["crm"], medida(s, nome)["metas"]) == ("100.00", "100.01")
    assert estado(medida(s, "cancelada")) == ("confere", None)

    sql(owner_engine, "DELETE FROM justos_renda_competencias")
    s = da(ler(editor, FECHADA), "justos")
    assert {estado(m) for m in s["medidas"]} == {("sem_prova", "sem_valor_nas_metas")}
    assert {m["metas"] for m in s["medidas"]} == {None}  # nunca zero


def test_sem_conferencia_sem_arquivo_e_sem_prova(
    time_a: Time, owner_engine: Engine, justos: str
) -> None:
    editor = time_a.cliente("editor")
    conferir(owner_engine, time_a, justos, emitida=("sem_prova", "sem_arquivo"))
    s = da(ler(editor, FECHADA), "justos")
    assert estado(medida(s, "emitida")) == ("sem_prova", "sem_arquivo")
    assert estado(medida(s, "cancelada")) == ("confere", None)
    vazio = ler(editor, date(2020, 1, 1))
    for s in vazio["seguradoras"]:
        assert s["medidas"]
        assert {m["situacao"] for m in s["medidas"]} == {"sem_prova"}
        assert all(m["motivo"] for m in s["medidas"])
        assert {m[c] for m in s["medidas"] for c in ("portal", "crm", "metas")} == {None}
    assert estado(medida(da(vazio, "justos"), "emitida")) == ("sem_prova", "sem_conferencia")


def test_conferencia_de_outra_coleta_nao_prova(
    time_a: Time, owner_engine: Engine, justos: str
) -> None:
    """A gravação da conferência falhou, ou a posição trocou: a de antes não vale verde."""
    editor = time_a.cliente("editor")
    sql(
        owner_engine,
        "INSERT INTO justos_provas (tenant_id,mes,lida_em,importacao_id,sha256,tamanho,regra,"
        "versao) VALUES (:t,:m,now()+interval '1 minute',:i,repeat('b',64),1,'ficticia',1)",
        t=time_a.tenant,
        m=FECHADA,
        i=justos,
    )
    antiga = {("sem_prova", "conferencia_antiga")}
    assert {estado(m) for m in da(ler(editor, FECHADA), "justos")["medidas"]} == antiga
    sql(owner_engine, "DELETE FROM justos_provas")
    assert estado(medida(da(ler(editor, FECHADA), "justos"), "emitida")) == ("confere", None)
    sql(owner_engine, "UPDATE justos_renda_importacoes SET ativa=false")
    assert {estado(m) for m in da(ler(editor, FECHADA), "justos")["medidas"]} == antiga


def test_marca_guarda_quem_e_quando_e_avisa_a_mudanca(
    time_a: Time, owner_engine: Engine, justos: str
) -> None:
    editor, lia = time_a.cliente("editor"), time_a.cliente("lia")
    publicadas = "SELECT * FROM justos_renda_competencias"
    antes = sql(owner_engine, publicadas)
    r = marcar(editor, FECHADA, da(ler(editor, FECHADA), "justos"))
    assert r.status_code == 200, r.text
    assert r.json()["marca"]["mudou"] is False and r.json()["marca"]["em"]
    [quem] = sql(owner_engine, "SELECT DISTINCT usuario_id FROM conferencia_marcas")
    assert quem.usuario_id == time_a.ids["editor"]
    [nome] = sql(owner_engine, "SELECT nome FROM usuarios WHERE id=:u", u=quem.usuario_id)
    assert r.json()["marca"]["por"] == nome.nome
    assert da(ler(lia, FECHADA), "justos")["marca"]["mudou"] is False
    # conferir de novo com o mesmo resultado não é mudança
    conferir(owner_engine, time_a, justos)
    assert da(ler(editor, FECHADA), "justos")["marca"]["mudou"] is False
    assert sql(owner_engine, publicadas) == antes

    # só a comissão mudou: o editor vê, e o titular não fica sabendo dela
    conferir(owner_engine, time_a, justos, comissao=("parcial", "comissao_provisoria"))
    assert da(ler(editor, FECHADA), "justos")["marca"]["mudou"] is True
    assert da(ler(lia, FECHADA), "justos")["marca"]["mudou"] is False

    conferir(owner_engine, time_a, justos, linhas=("diverge", "soma_das_linhas"))
    for cliente in (editor, lia):
        assert da(ler(cliente, FECHADA), "justos")["marca"]["mudou"] is True

    # marcar de novo depois de resolvido vale a última, e a primeira fica no histórico
    conferir(owner_engine, time_a, justos, linhas=("parcial", "historico_incompleto"))
    r = marcar(editor, FECHADA, da(ler(editor, FECHADA), "justos"))
    assert r.status_code == 200 and r.json()["marca"]["mudou"] is False
    assert marcas(owner_engine) == 6

    # as Metas também contam
    sql(owner_engine, "DELETE FROM justos_renda_competencias")
    for cliente in (editor, lia):
        assert da(ler(cliente, FECHADA), "justos")["marca"]["mudou"] is True


def test_servidor_recusa_divergencia_e_tela_velha(
    time_a: Time, owner_engine: Engine, justos: str
) -> None:
    editor = time_a.cliente("editor")
    velha = da(ler(editor, FECHADA), "justos")
    conferir(owner_engine, time_a, justos, comissao=("diverge", "soma_das_comissoes"))
    for tela in (velha, da(ler(editor, FECHADA), "justos")):
        r = marcar(editor, FECHADA, tela)
        assert r.status_code == 409 and "diverge" in r.json()["detail"]
    conferir(owner_engine, time_a, justos, comissao=("parcial", "comissao_provisoria"))
    r = marcar(editor, FECHADA, velha)
    assert r.status_code == 409 and "mudaram" in r.json()["detail"]
    assert marcas(owner_engine) == 0
    # parcial e sem prova não travam
    sql(owner_engine, "DELETE FROM justos_renda_competencias")
    assert marcar(editor, FECHADA, da(ler(editor, FECHADA), "justos")).status_code == 200


def test_cada_papel_so_recebe_o_que_pode(time_a: Time, owner_engine: Engine, justos: str) -> None:
    tudo = ler(time_a.cliente("editor"), FECHADA)
    # lia é gestora e titular; davi, comercial sem posição; gestor não edita as Metas
    adm = criar_usuario(owner_engine, time_a.tenant, "adm@exemplo.test", "administrativo")
    clientes = {quem: time_a.cliente(quem) for quem in ("lia", "davi", "gestor")}
    clientes["adm"] = logar(novo_cliente(), "adm@exemplo.test")
    vistas = {
        "lia": ["justos", "bradesco", "youse"],
        "davi": [],
        "gestor": ["bradesco", "youse"],
        "adm": [],
    }
    for quem, cliente in clientes.items():
        r = cliente.get(ROTA, params={"mes": str(FECHADA)})
        assert nomes(r.json()) == vistas[quem], quem
        assert r.json()["pode_marcar"] is False
        assert "comissao" not in r.text and "76543.21" not in r.text
        for s in tudo["seguradoras"]:
            assert marcar(cliente, FECHADA, s).status_code == 403
    # titular comercial: só a Justos
    sql(owner_engine, "UPDATE usuarios SET papel='comercial' WHERE id=:u", u=time_a.ids["lia"])
    assert nomes(ler(time_a.cliente("lia"), FECHADA)) == ["justos"]
    # editor administrativo: Justos com comissão, e nada do que é só do gestor
    assert adm and vincular("adm@exemplo.test", "--editor", "on") == 0
    cliente = logar(novo_cliente(), "adm@exemplo.test")
    corpo = ler(cliente, FECHADA)
    assert nomes(corpo) == ["justos"] and medida(da(corpo, "justos"), "comissao")
    assert marcar(cliente, FECHADA, da(tudo, "youse")).status_code == 403
    assert marcas(owner_engine) == 0
    assert novo_cliente().get(ROTA).status_code == 401


def test_posicao_publicada_de_outro_titular(
    time_a: Time, owner_engine: Engine, justos: str
) -> None:
    """O titular vigente não lê o pacote de quem foi publicado antes: sem prova, sem o valor."""
    editor = time_a.cliente("editor")
    assert marcar(editor, FECHADA, da(ler(editor, FECHADA), "justos")).status_code == 200
    davi = importar(editor, time_a, montar({FECHADA: 10000}, idade=1), "davi")
    assert davi.status_code == 200, davi.text
    conferir(owner_engine, time_a, davi.json()["id"])
    s = da(ler(time_a.cliente("davi"), FECHADA), "justos")
    assert estado(medida(s, "emitida")) == ("sem_prova", "metas_de_outro_titular")
    assert {m["metas"] for m in s["medidas"]} == {None}
    assert s["marca"]["mudou"] is False


def ler_marcas(app_engine: Engine, owner_engine: Engine, time: Time, quem: str) -> Any:
    token = criar_sessao(owner_engine, time.tenant, time.ids[quem])
    with app_engine.begin() as conn:
        contexto(conn, time.tenant, token)
        return {
            (r.seguradora, r.parte)
            for r in conn.execute(text("SELECT seguradora,parte FROM conferencia_marcas"))
        }


def test_rls_das_marcas(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine, justos: str
) -> None:
    editor = time_a.cliente("editor")
    for s in ler(editor, FECHADA)["seguradoras"]:
        assert marcar(editor, FECHADA, s).status_code == 200

    def ve(quem: str, time: Time = time_a) -> Any:
        return ler_marcas(app_engine, owner_engine, time, quem)

    crm = {("bradesco", "crm"), ("youse", "crm")}
    assert len(ve("editor")) == 9
    assert ve("lia") == crm | {("justos", "crm"), ("justos", "metas")}
    assert ve("gestor") == crm
    assert ve("davi") == set()
    # outro inquilino não lê nem herda a marca
    assert ve("editor", time_b) == set()
    outro = ler(time_b.cliente("editor"), FECHADA)
    assert {s["marca"] is None for s in outro["seguradoras"]} == {True}
    assert {m["situacao"] for s in outro["seguradoras"] for m in s["medidas"]} == {"sem_prova"}

    gravar = (
        "INSERT INTO conferencia_marcas (seguradora,mes,parte,impressao)"
        " VALUES ('justos','2026-01-01','crm',repeat('a',64))"
    )
    com_tenant = (
        "INSERT INTO conferencia_marcas (tenant_id,seguradora,mes,parte,impressao)"
        f" VALUES ('{time_b.tenant}','justos','2026-01-01','crm',repeat('a',64))"
    )
    for quem, comando in (
        ("gestor", gravar),
        ("lia", gravar),
        ("editor", com_tenant),
        ("editor", "UPDATE conferencia_marcas SET impressao=repeat('b',64)"),
        ("editor", "DELETE FROM conferencia_marcas"),
    ):
        token = criar_sessao(owner_engine, time_a.tenant, time_a.ids[quem])
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, time_a.tenant, token)
            conn.execute(text(comando))
        assert sqlstate(erro) == "42501", comando


def test_bradesco_pelo_que_a_conferencia_concluiu(time_a: Time, owner_engine: Engine) -> None:
    vigencia(owner_engine, time_a)
    assert vincular_bradesco(time_a, "--automatico", "on") == 0
    ident = bi(owner_engine, time_a)
    assert sinc(owner_engine, time_a, ident, "2027-03-10") == "aplicada"
    premio(owner_engine, time_a)
    bi(owner_engine, time_a, referencia=date(2027, 3, 9))  # a última posição do mês é que vale
    editor = time_a.cliente("editor")
    r = editor.get(ROTA, params={"mes": str(COMPETENCIA)})
    assert MARCA not in r.text
    s = da(r.json(), "bradesco")
    assert s["dados_ate"] == "2027-03-10"
    auto = medida(s, "producao", "mes", "auto")
    assert estado(auto) == ("parcial", "resumo_nao_cobre")
    assert (auto["portal"], auto["crm"], auto["segundo_calculo"]) == (None, "100.10", "100.10")
    assert Decimal(auto["metas"]) == Decimal("100.10")
    ano = medida(s, "producao", "ano", "total")
    assert (ano["portal"], ano["metas"]) == ("1500.45", None)
    assert estado(ano) == ("sem_prova", "fora_das_metas")
    assert medida(s, "premio_aceito")["crm"] == "25.25"
    for nome in ("comissao", "cancelamento"):
        assert estado(medida(s, nome)) == ("sem_prova", "fora_do_arquivo")
    # sem editar as Metas, o valor delas não vem
    do_gestor = medida(da(ler(time_a.cliente("gestor"), COMPETENCIA), "bradesco"), *AUTO)
    assert estado(do_gestor) == ("sem_prova", "sem_acesso_metas") and do_gestor["metas"] is None

    assert marcar(editor, COMPETENCIA, s).status_code == 200
    sql(
        owner_engine,
        "UPDATE metas_acumulados SET produtos = produtos || '{\"auto\": 10110}'"
        " WHERE importacao_producao_id = :i",
        i=ident,
    )
    s = da(ler(editor, COMPETENCIA), "bradesco")
    assert estado(medida(s, *AUTO)) == ("diverge", "metas_diferente")
    assert s["marca"]["mudou"] is True
    assert marcar(editor, COMPETENCIA, s).status_code == 409


AUTO = ("producao", "mes", "auto")


def test_youse_fica_sem_prova_e_divergencia_trava(time_a: Time, owner_engine: Engine) -> None:
    editor = time_a.cliente("editor")
    arquivo = {"arquivo": ("youse.zip", pacote(mes_youse(NOV, 2000)))}
    assert editor.post("/producao/youse/coletas", files=arquivo).status_code == 200
    s = da(ler(editor, NOV), "youse")
    assert s["dados_ate"] == "2026-11-30"
    premio_emitido = medida(s, "premio_emitido")
    assert (premio_emitido["portal"], premio_emitido["metas"]) == ("2000.00", None)
    assert estado(premio_emitido) == ("sem_prova", "fora_das_metas")
    assert marcar(editor, NOV, s).status_code == 200
    sql(
        owner_engine,
        "UPDATE producao_youse_mensal SET premio_emitido = premio_emitido + 1",
    )
    s = da(ler(editor, NOV), "youse")
    assert estado(medida(s, "premio_emitido")) == ("diverge", "diferente")
    assert s["marca"]["mudou"] is True
    assert marcar(editor, NOV, s).status_code == 409


def test_pedido_invalido(time_a: Time) -> None:
    editor = time_a.cliente("editor")
    assert editor.get(ROTA, params={"mes": "2026-11-02"}).status_code == 422
    s = da(ler(editor, ABERTA), "justos")
    assert marcar(editor, ABERTA, s | {"seguradora": "outra"}).status_code == 422
    assert marcar(editor, ABERTA, s | {"versao": "x"}).status_code == 422


def test_migracao_desce_e_sobe(time_a: Time, owner_engine: Engine, justos: str) -> None:
    def alembic(*args: str, **ambiente: str) -> int:
        return subprocess.run(
            ["alembic", *args],
            cwd=Path(__file__).resolve().parents[1],
            env=os.environ | ambiente,
            capture_output=True,
        ).returncode

    existe = "SELECT to_regclass('public.conferencia_marcas') IS NOT NULL AS e"
    editor = time_a.cliente("editor")
    assert marcar(editor, FECHADA, da(ler(editor, FECHADA), "justos")).status_code == 200
    try:
        assert alembic("downgrade", "0116-1") != 0  # apagaria a marca
        assert sql(owner_engine, existe)[0].e is True
        assert alembic("downgrade", "0116-1", CRM_PERMITIR_DOWNGRADE_COM_DADOS="1") == 0
        assert sql(owner_engine, existe)[0].e is False
    finally:
        assert alembic("upgrade", "head") == 0
    assert sql(owner_engine, existe)[0].e is True
