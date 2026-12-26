# ruff: noqa: F811, E402
"""Fechamento mensal (spec 053, #577): portal, CRM e Metas e a marca de conferido. Só dados
fictícios, PostgreSQL com RLS."""

import json
import os
import subprocess
import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos.conferencia import MEDIDAS
from app.producao.fechamento import _Linha
from tests.conftest import criar_sessao, criar_usuario, logar, novo_cliente
from tests.test_bradesco_conferencia_db import COMPETENCIA, MARCA, bi, premio
from tests.test_carteira_db import contexto, sqlstate
from tests.test_justos_db import (
    ABERTA,
    ANTERIOR,
    FECHADA,
    importar,
    linha,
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
    coleta(owner_engine, time_a, justos)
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


def test_bradesco_pelo_que_a_conferencia_concluiu(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID
) -> None:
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
        i=bradesco,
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
    assert premio_emitido["motivo_conferencia"] is None
    parcial = _Linha("premio_emitido", "parcial", "linhas_fora_do_indicador").final()
    assert (parcial.motivo, parcial.motivo_conferencia) == (
        "fora_das_metas",
        "linhas_fora_do_indicador",
    )
    assert marcar(editor, NOV, s).status_code == 200
    sql(
        owner_engine,
        "UPDATE producao_youse_mensal SET premio_emitido = premio_emitido + 1",
    )
    s = da(ler(editor, NOV), "youse")
    assert estado(medida(s, "premio_emitido")) == ("diverge", "diferente")
    assert s["marca"]["mudou"] is True
    assert marcar(editor, NOV, s).status_code == 409


def coleta(engine: Engine, time: Time, ident: str, depois: str = "1 minute") -> None:
    """Uma coleta que a conferência ainda não leu."""
    sql(
        engine,
        "INSERT INTO justos_provas (tenant_id,mes,lida_em,importacao_id,sha256,tamanho,regra,"
        "versao) VALUES (:t,:m,now()+CAST(:d AS interval),:i,repeat('b',64),1,'ficticia',1)",
        t=time.tenant,
        m=FECHADA,
        d=depois,
        i=ident,
    )


def test_conferencia_antiga_igual_para_quem_ve_a_linha(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine, justos: str
) -> None:
    sql(owner_engine, "UPDATE usuarios SET papel='comercial' WHERE id=:u", u=time_a.ids["lia"])
    com_justos(owner_engine, time_b)
    coleta(owner_engine, time_a, justos)
    antiga = ("sem_prova", "conferencia_antiga")
    for quem in ("editor", "lia"):  # lia: titular comercial, que não lê justos_provas
        s = da(ler(time_a.cliente(quem), FECHADA), "justos")
        assert {estado(m) for m in s["medidas"]} == {antiga}, quem
    # a coleta de um tenant não envelhece a conferência do outro
    s = da(ler(time_b.cliente("editor"), FECHADA), "justos")
    assert {estado(m) for m in s["medidas"]} == {("confere", None)}

    def perguntar(time: Time, quem: str, nome: str = "emitida") -> Any:
        token = criar_sessao(owner_engine, time.tenant, time.ids[quem])
        with app_engine.begin() as conn:
            contexto(conn, time.tenant, token)
            pergunta = text("SELECT justos_conferencia_antiga(:m, :n)")
            return conn.scalar(pergunta, {"m": FECHADA, "n": nome})

    assert perguntar(time_a, "editor") is True and perguntar(time_a, "lia") is True
    assert perguntar(time_a, "editor", "comissao") is True
    assert perguntar(time_a, "lia", "comissao") is None
    assert perguntar(time_a, "davi") is None  # comercial sem posição
    assert perguntar(time_a, "gestor") is None
    assert perguntar(time_b, "editor") is False
    with app_engine.begin() as conn:
        assert conn.scalar(text("SELECT justos_conferencia_antiga('2026-01-01','emitida')")) is None
    with owner_engine.connect() as conn:
        [f] = conn.execute(
            text(
                "SELECT oid, prosecdef, proconfig, pg_get_userbyid(proowner) AS dono FROM pg_proc"
                " WHERE proname='justos_conferencia_antiga'"
            )
        )
        assert f.prosecdef and f.dono == "crm_owner"
        assert f.proconfig == ["search_path=pg_catalog, public, pg_temp"]
        pode = {
            papel: conn.scalar(
                text("SELECT has_function_privilege(:p, CAST(:f AS oid), 'EXECUTE')"),
                {"p": papel, "f": f.oid},
            )
            for papel in ("crm_app", "crm_auth", "crm_publico")
        }
    assert pode == {"crm_app": True, "crm_auth": False, "crm_publico": False}


def test_coleta_depois_da_marca(time_a: Time, owner_engine: Engine, justos: str) -> None:
    editor, lia = time_a.cliente("editor"), time_a.cliente("lia")
    assert marcar(editor, FECHADA, da(ler(editor, FECHADA), "justos")).status_code == 200
    for cliente in (editor, lia):
        assert da(ler(cliente, FECHADA), "justos")["marca"]["coleta_nova"] is None
    coleta(owner_engine, time_a, justos)
    for cliente in (editor, lia):
        marca = da(ler(cliente, FECHADA), "justos")["marca"]
        # não entra na impressão: os números conferidos são os mesmos
        assert (marca["coleta_nova"], marca["mudou"]) == ("depois_da_marca", False)
    # motivo pior na linha não esconde a coleta nova
    piores: dict[str, Any] = dict.fromkeys(VALORES, ("sem_prova", "sem_resumo"))
    conferir(owner_engine, time_a, justos, **piores)
    marca = da(ler(editor, FECHADA), "justos")["marca"]
    assert (marca["coleta_nova"], marca["mudou"]) == ("depois_da_marca", True)
    # marcado com a conferência já antiga: a coleta não é posterior à marca
    sql(owner_engine, "DELETE FROM justos_provas")
    sql(owner_engine, "UPDATE conferencias SET conferida_em = now() - interval '2 hours'")
    coleta(owner_engine, time_a, justos, "-1 hour")
    r = marcar(editor, FECHADA, da(ler(editor, FECHADA), "justos"))
    assert r.status_code == 200 and r.json()["marca"]["coleta_nova"] == "antes_da_marca"


def test_posicao_nova_depois_da_marca(time_a: Time, owner_engine: Engine, justos: str) -> None:
    editor = time_a.cliente("editor")
    assert marcar(editor, FECHADA, da(ler(editor, FECHADA), "justos")).status_code == 200
    assert importar(editor, time_a, montar({FECHADA: 20000}, idade=1)).status_code == 200
    assert da(ler(editor, FECHADA), "justos")["marca"]["coleta_nova"] == "depois_da_marca"


def test_titular_fora_das_metas_nao_ve_mudanca_falsa(
    time_a: Time, owner_engine: Engine, justos: str
) -> None:
    editor = time_a.cliente("editor")
    assert marcar(editor, FECHADA, da(ler(editor, FECHADA), "justos")).status_code == 200
    assert vincular(time_a.emails["lia"], "--comercial", "off") == 0
    lia = time_a.cliente("lia")
    s = da(ler(lia, FECHADA), "justos")
    assert {estado(m) for m in s["medidas"]} == {("sem_prova", "sem_leitura_das_metas")}
    assert s["marca"]["mudou"] is False
    assert da(ler(editor, FECHADA), "justos")["marca"]["mudou"] is False
    conferir(owner_engine, time_a, justos, linhas=("diverge", "soma_das_linhas"))
    assert da(ler(lia, FECHADA), "justos")["marca"]["mudou"] is True


def test_motivo_da_conferencia_nao_some_sem_as_metas(
    time_a: Time, owner_engine: Engine, justos: str
) -> None:
    conferir(
        owner_engine,
        time_a,
        justos,
        comissao=("parcial", "comissao_provisoria"),
        emitida=("parcial", "historico_incompleto"),
    )
    editor = time_a.cliente("editor")
    s = da(ler(editor, FECHADA), "justos")
    assert medida(s, "comissao")["motivo"] == "comissao_provisoria"
    assert medida(s, "comissao")["motivo_conferencia"] is None  # já é o motivo mostrado
    sql(owner_engine, "DELETE FROM justos_renda_competencias")
    r = editor.get(ROTA, params={"mes": str(FECHADA)})
    s = da(r.json(), "justos")
    for nome, motivo in (
        ("comissao", "comissao_provisoria"),
        ("emitida", "historico_incompleto"),
        ("linhas", None),
    ):
        assert estado(medida(s, nome)) == ("sem_prova", "sem_valor_nas_metas")
        assert medida(s, nome)["motivo_conferencia"] == motivo
    r = time_a.cliente("lia").get(ROTA, params={"mes": str(FECHADA)})
    assert "historico_incompleto" in r.text and "comissao" not in r.text


def test_posicao_publicada_sem_o_mes(time_a: Time, owner_engine: Engine, justos: str) -> None:
    editor = time_a.cliente("editor")
    assert marcar(editor, FECHADA, da(ler(editor, FECHADA), "justos")).status_code == 200
    sql(
        owner_engine,
        "UPDATE justos_renda_importacoes SET payload=jsonb_set(payload,'{months}','[]')"
        " WHERE id=:i",
        i=justos,
    )
    for quem in ("editor", "lia"):
        s = da(ler(time_a.cliente(quem), FECHADA), "justos")
        assert {estado(m) for m in s["medidas"]} == {("sem_prova", "mes_fora_da_posicao")}
        assert s["marca"]["mudou"] is True  # todos leem que o valor saiu das Metas


def test_so_marca_mes_encerrado(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = time_a.cliente("editor")
    futuro = (ABERTA + timedelta(days=32)).replace(day=1)
    for mes in (ABERTA, futuro):
        r = marcar(editor, mes, da(ler(editor, mes), "justos"))
        assert r.status_code == 409 and "não terminou" in r.json()["detail"]
    assert marcas(owner_engine) == 0
    s = da(ler(editor, FECHADA), "justos")
    hoje_e(monkeypatch, FECHADA + timedelta(days=27))
    assert marcar(editor, FECHADA, s).status_code == 409
    hoje_e(monkeypatch, ANTERIOR)  # o primeiro dia seguinte já vale
    assert marcar(editor, FECHADA, s).status_code == 200


def hoje_e(monkeypatch: pytest.MonkeyPatch, dia: date) -> None:
    monkeypatch.setattr("app.producao.fechamento.hoje_sp", lambda: dia)


ABRIL = date(2027, 4, 1)  # COMPETENCIA já encerrada


def acumular(engine: Engine, time: Time, dia: date, quem: str = "lia", **centavos: int) -> None:
    """Acumulado lançado à mão pelo comercial."""
    produtos = {"auto": 10010, "residencial": 5000, "demais re": 35} | {
        nome.replace("_", " "): valor for nome, valor in centavos.items()
    }
    sql(
        engine,
        "INSERT INTO metas_acumulados (tenant_id,usuario_id,seguradora_codigo,data,produtos)"
        " VALUES (:t,:u,'bradesco',:d,CAST(:p AS jsonb))"
        " ON CONFLICT (tenant_id,usuario_id,seguradora_codigo,data)"
        " DO UPDATE SET produtos=excluded.produtos,origem='manual',importacao_producao_id=NULL,"
        " confirmado_em_origem=NULL",
        t=time.tenant,
        u=time.ids[quem],
        d=dia,
        p=json.dumps(produtos),
    )


@pytest.fixture
def bradesco(time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> uuid.UUID:
    hoje_e(monkeypatch, ABRIL)
    vigencia(owner_engine, time_a)
    assert vincular_bradesco(time_a, "--automatico", "on") == 0
    ident = bi(owner_engine, time_a)
    assert sinc(owner_engine, time_a, ident, "2027-03-10") == "aplicada"
    return ident


def test_bradesco_usa_o_ultimo_acumulado_do_mes(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID
) -> None:
    editor = time_a.cliente("editor")
    s = da(ler(editor, COMPETENCIA), "bradesco")
    assert estado(medida(s, *AUTO)) == ("parcial", "resumo_nao_cobre")
    assert marcar(editor, COMPETENCIA, s).status_code == 200
    # mesmo valor em dia posterior, e acumulado de outro mês, até de outra pessoa: nada muda
    acumular(owner_engine, time_a, date(2027, 3, 11))
    acumular(owner_engine, time_a, ABRIL, auto=1)
    acumular(owner_engine, time_a, ABRIL, quem="davi", auto=1)
    s = da(ler(editor, COMPETENCIA), "bradesco")
    assert estado(medida(s, *AUTO)) == ("parcial", "resumo_nao_cobre")
    assert s["marca"]["mudou"] is False

    acumular(owner_engine, time_a, date(2027, 3, 31), auto=20010)
    s = da(ler(editor, COMPETENCIA), "bradesco")
    auto = medida(s, *AUTO)
    assert estado(auto) == ("diverge", "metas_diferente")
    assert (Decimal(auto["crm"]), Decimal(auto["metas"])) == (Decimal("100.10"), Decimal("200.10"))
    assert auto["motivo_conferencia"] == "resumo_nao_cobre"
    assert estado(medida(s, "producao", "mes", "residencial")) == ("parcial", "resumo_nao_cobre")
    assert s["marca"]["mudou"] is True
    assert marcar(editor, COMPETENCIA, s).status_code == 409


def trocar_vinculo(engine: Engine, time: Time, automatico: bool) -> None:
    """O Bradesco passa da lia para o davi."""
    sql(
        engine,
        "INSERT INTO metas_vigencias(tenant_id,tipo,usuario_id,seguradora_codigo,active_from,"
        "criado_por) VALUES (:t,'acumulado',:u,'bradesco','2026-01-01',:e)",
        t=time.tenant,
        u=time.ids["davi"],
        e=time.ids["editor"],
    )
    sql(
        engine,
        "UPDATE metas_coleta_vinculos SET usuario_id=:u, automatico=:a WHERE tenant_id=:t",
        t=time.tenant,
        u=time.ids["davi"],
        a=automatico,
    )


def vender(engine: Engine, time: Time, quem: str) -> None:
    sql(
        engine,
        "INSERT INTO metas_vendas(tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)"
        " VALUES(:t,:u,'bradesco','ficticia','2027-03-05',1000)",
        t=time.tenant,
        u=time.ids[quem],
    )


@pytest.mark.parametrize("caso", ["troca", "manual", "conferencia", "venda"])
def test_bradesco_com_mais_de_um_comercial_so_avisa(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID, caso: str
) -> None:
    """O relatório das Metas mostra todos; somar contaria duas vezes a leitura que trocou de mão."""
    editor = time_a.cliente("editor")
    assert marcar(editor, COMPETENCIA, da(ler(editor, COMPETENCIA), "bradesco")).status_code == 200
    if caso == "manual":
        acumular(owner_engine, time_a, date(2027, 3, 12), quem="davi", auto=55035)
    elif caso == "venda":
        vender(owner_engine, time_a, "davi")
    else:
        trocar_vinculo(owner_engine, time_a, automatico=caso == "troca")
        outra = bi(owner_engine, time_a, referencia=date(2027, 3, 11))
        esperada = "aplicada" if caso == "troca" else "conferencia"
        assert sinc(owner_engine, time_a, outra, "2027-03-11") == esperada
    if caso == "conferencia":
        acumular(owner_engine, time_a, date(2027, 3, 20), quem="davi", auto=99999)

    r = editor.get(ROTA, params={"mes": str(COMPETENCIA)})
    s = da(r.json(), "bradesco")
    for produto in ("auto", "residencial", "demais_re"):
        m = medida(s, "producao", "mes", produto)
        assert estado(m) == ("sem_prova", "mais_de_um_comercial")
        assert m["metas"] is None and m["crm"] is not None
        assert m["motivo_conferencia"] == "resumo_nao_cobre"
    assert estado(medida(s, "producao", "ano", "total")) == ("sem_prova", "fora_das_metas")
    assert s["marca"]["mudou"] is True
    # o aviso não diz quem nem quanto
    for segredo in (*(str(time_a.ids[q]) for q in ("lia", "davi")), "550.35", "999.99"):
        assert segredo not in r.text
    nome = sql(owner_engine, "SELECT nome FROM usuarios WHERE id=:u", u=time_a.ids["davi"])[0].nome
    assert nome not in r.text
    assert marcar(editor, COMPETENCIA, s).status_code == 200  # só avisa, não trava


def test_mais_de_um_comercial_so_aparece_para_quem_edita(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID, justos: str
) -> None:
    acumular(owner_engine, time_a, date(2027, 3, 12), quem="davi", auto=55035)
    editor = time_a.cliente("editor").get(ROTA, params={"mes": str(COMPETENCIA)})
    assert "mais_de_um_comercial" in editor.text
    # lia é a titular do acumulado e da Justos; como comercial, não recebe o Bradesco
    sql(owner_engine, "UPDATE usuarios SET papel='comercial' WHERE id=:u", u=time_a.ids["lia"])
    for quem, vistas in (("lia", ["justos"]), ("davi", []), ("gestor", ["bradesco", "youse"])):
        r = time_a.cliente(quem).get(ROTA, params={"mes": str(COMPETENCIA)})
        assert nomes(r.json()) == vistas, quem
        assert "mais_de_um_comercial" not in r.text and "550.35" not in r.text


def test_mais_de_um_comercial_nao_esconde_o_que_a_conferencia_apontou(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID
) -> None:
    editor = time_a.cliente("editor")
    acumular(owner_engine, time_a, date(2027, 3, 12), quem="davi")
    sql(
        owner_engine,
        "UPDATE producao_grupo SET realizado=realizado+1000"
        " WHERE importacao_id=:i AND periodo='mes' AND produto='auto'",
        i=bradesco,
    )
    s = da(ler(editor, COMPETENCIA), "bradesco")
    auto = medida(s, *AUTO)
    # o valor do CRM mudou: diverge do arquivo e também das Metas
    assert estado(auto) == ("diverge", "metas_diferente_e_mais_de_um_comercial")
    assert auto["motivo_conferencia"] == "diferente"
    assert marcar(editor, COMPETENCIA, s).status_code == 409
    # mês sem arquivo: os dois motivos também
    for quem in ("lia", "davi"):
        acumular(owner_engine, time_a, FECHADA + timedelta(days=9), quem=quem)
    auto = medida(da(ler(editor, FECHADA), "bradesco"), *AUTO)
    assert estado(auto) == ("sem_prova", "mais_de_um_comercial")
    assert (auto["metas"], auto["motivo_conferencia"]) == (None, "sem_arquivo")


@pytest.mark.parametrize("caso", ["acumulado", "leitura"])
def test_mais_de_um_comercial_nao_destrava_o_que_diverge(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch, caso: str
) -> None:
    hoje_e(monkeypatch, ABRIL)
    vigencia(owner_engine, time_a)
    assert vincular_bradesco(time_a, "--automatico", "on" if caso == "acumulado" else "off") == 0
    ident = bi(owner_engine, time_a)
    esperada = "aplicada" if caso == "acumulado" else "conferencia"
    assert sinc(owner_engine, time_a, ident, "2027-03-10") == esperada
    if caso == "acumulado":
        acumular(owner_engine, time_a, date(2027, 3, 11), auto=20010)
    else:
        sql(
            owner_engine,
            "UPDATE metas_leituras_coleta SET produtos=jsonb_set(produtos,'{auto}','20010')"
            " WHERE importacao_producao_id=:i",
            i=ident,
        )
    editor = time_a.cliente("editor")
    s = da(ler(editor, COMPETENCIA), "bradesco")
    assert medida(s, *AUTO)["situacao"] == "diverge"
    assert marcar(editor, COMPETENCIA, s).status_code == 409

    # basta o outro ter um acumulado, mesmo zerado
    zerado = {"auto": 0, "residencial": 0, "demais_re": 0} if caso == "acumulado" else {}
    acumular(owner_engine, time_a, date(2027, 3, 12), quem="davi", **zerado)
    r = editor.get(ROTA, params={"mes": str(COMPETENCIA)})
    s = da(r.json(), "bradesco")
    auto = medida(s, *AUTO)
    assert estado(auto) == ("diverge", "metas_diferente_e_mais_de_um_comercial")
    assert (auto["metas"], auto["motivo_conferencia"]) == (None, "resumo_nao_cobre")
    assert "200.1" not in r.text
    # o produto que não diverge só avisa
    residencial = medida(s, "producao", "mes", "residencial")
    assert estado(residencial) == ("sem_prova", "mais_de_um_comercial")
    recusa = marcar(editor, COMPETENCIA, s)
    assert recusa.status_code == 409 and "diverge" in recusa.json()["detail"]
    assert marcas(owner_engine) == 0


def test_outro_comercial_depois_da_marca_acende_mudou(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID
) -> None:
    sql(owner_engine, "DELETE FROM metas_acumulados")  # a dona não tem valor: só o motivo troca
    editor, gestor = time_a.cliente("editor"), time_a.cliente("gestor")
    s = da(ler(editor, COMPETENCIA), "bradesco")
    assert estado(medida(s, *AUTO)) == ("sem_prova", "acumulado_ausente")
    assert marcar(editor, COMPETENCIA, s).json()["marca"]["mudou"] is False
    antes = gestor.get(ROTA, params={"mes": str(COMPETENCIA)}).json()
    assert da(antes, "bradesco")["marca"]["mudou"] is False

    acumular(owner_engine, time_a, date(2027, 3, 12), quem="davi")
    s = da(ler(editor, COMPETENCIA), "bradesco")
    assert estado(medida(s, *AUTO)) == ("sem_prova", "mais_de_um_comercial")
    assert s["marca"]["mudou"] is True
    # quem não edita as Metas não percebe nada
    assert gestor.get(ROTA, params={"mes": str(COMPETENCIA)}).json() == antes


def test_bradesco_sem_dono_e_sem_vinculo(
    time_a: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    hoje_e(monkeypatch, ABRIL)
    bi(owner_engine, time_a, "mapa_pdf")
    editor = time_a.cliente("editor")
    for _ in range(2):  # sem acumulado nenhum, e com o manual de alguém
        auto = medida(da(ler(editor, COMPETENCIA), "bradesco"), *AUTO)
        assert estado(auto) == ("sem_prova", "sem_vinculo") and auto["metas"] is None
        acumular(owner_engine, time_a, date(2027, 3, 12), quem="davi")


def test_bradesco_mapa_mais_novo_que_o_bi(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID
) -> None:
    editor = time_a.cliente("editor")
    mapa = bi(owner_engine, time_a, "mapa_pdf", referencia=date(2027, 3, 20))
    s = da(ler(editor, COMPETENCIA), "bradesco")
    assert s["dados_ate"] == "2027-03-20"
    auto = medida(s, *AUTO)  # o mesmo número nos dois dias: dá para comparar
    assert estado(auto) == ("parcial", "resumo_nao_cobre")
    assert Decimal(auto["metas"]) == Decimal("100.10")
    # o CRM andou e as Metas ainda não: não é divergência nem medida que elas não recebem
    for tabela in ("producao_grupo", "producao_corretor"):
        sql(
            owner_engine,
            f"UPDATE {tabela} SET realizado=realizado*2 WHERE importacao_id=:i AND periodo='mes'",
            i=mapa,
        )
    s = da(ler(editor, COMPETENCIA), "bradesco")
    auto = medida(s, *AUTO)
    assert estado(auto) == ("sem_prova", "acumulado_de_dia_anterior")
    assert (Decimal(auto["crm"]), Decimal(auto["metas"])) == (Decimal("200.20"), Decimal("100.10"))
    assert auto["motivo_conferencia"] == "resumo_nao_cobre"
    sql(owner_engine, "DELETE FROM metas_acumulados")
    s = da(ler(editor, COMPETENCIA), "bradesco")
    assert estado(medida(s, *AUTO)) == ("sem_prova", "acumulado_ausente")


def test_bradesco_sem_como_comparar_tem_motivo_proprio(
    time_a: Time, owner_engine: Engine, bradesco: uuid.UUID
) -> None:
    editor = time_a.cliente("editor")
    acumular(owner_engine, time_a, date(2027, 3, 31))
    sql(
        owner_engine,
        "UPDATE metas_acumulados SET produtos = produtos - 'auto' WHERE data='2027-03-31'",
    )
    s = da(ler(editor, COMPETENCIA), "bradesco")
    assert estado(medida(s, *AUTO)) == ("sem_prova", "produto_fora_do_acumulado")
    # venda lançada uma a uma entra na soma das Metas: o acumulado sozinho não é o valor delas
    vender(owner_engine, time_a, "lia")
    s = da(ler(editor, COMPETENCIA), "bradesco")
    assert estado(medida(s, *AUTO)) == ("sem_prova", "vendas_individuais")
    assert medida(s, *AUTO)["metas"] is None


def test_bradesco_sem_arquivo_mostra_o_mesmo_valor_do_relatorio_das_metas(
    time_a: Time, owner_engine: Engine
) -> None:
    vigencia(owner_engine, time_a)
    assert vincular_bradesco(time_a) == 0
    acumular(owner_engine, time_a, FECHADA + timedelta(days=9))
    acumular(owner_engine, time_a, FECHADA + timedelta(days=19), auto=20010)
    editor = time_a.cliente("editor")
    [b] = [
        x for x in linha(editor, time_a, mes=FECHADA)["seguradoras"]
        if x["seguradora_codigo"] == "bradesco"
    ]  # fmt: skip
    s = da(ler(editor, FECHADA), "bradesco")
    for produto, nome in (("auto", "auto"), ("demais_re", "demais re")):
        m = medida(s, "producao", "mes", produto)
        assert estado(m) == ("sem_prova", "sem_arquivo")
        assert Decimal(m["metas"]) * 100 == b["produtos"][nome]
    assert medida(s, *AUTO)["metas"] == "200.10"
    # o gestor que não edita as Metas tem as mesmas linhas, senão veria mudança que não houve
    assert marcar(editor, FECHADA, s).status_code == 200
    s = da(ler(time_a.cliente("gestor"), FECHADA), "bradesco")
    assert medida(s, *AUTO)["metas"] is None and s["marca"]["mudou"] is False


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

    existe = (
        "SELECT to_regclass('public.conferencia_marcas') IS NOT NULL AS e,"
        " to_regproc('public.justos_conferencia_antiga') IS NOT NULL AS f"
    )
    editor = time_a.cliente("editor")
    assert marcar(editor, FECHADA, da(ler(editor, FECHADA), "justos")).status_code == 200
    try:
        assert alembic("downgrade", "0116-1") != 0  # apagaria a marca
        assert tuple(sql(owner_engine, existe)[0]) == (True, True)
        assert alembic("downgrade", "0116-1", CRM_PERMITIR_DOWNGRADE_COM_DADOS="1") == 0
        assert tuple(sql(owner_engine, existe)[0]) == (False, False)
    finally:
        assert alembic("upgrade", "head") == 0
    assert tuple(sql(owner_engine, existe)[0]) == (True, True)
