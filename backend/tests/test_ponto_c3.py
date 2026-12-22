"""Spec 021c (C3): batidas com teto de 16 h, correção do editor, banco encadeado, espelho com
semana entre meses, ex-participantes, XLSX sanitizado, projeção legada e anonimização.
Só dados fictícios (@exemplo.test; nomes inventados)."""

import io
import json
import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app import cli
from app.base_corretores.dias_uteis import feriados_nacionais
from app.metas.ponto import celula_segura, projecao
from tests.conftest import criar_inquilino, criar_sessao, criar_usuario, logar, novo_cliente
from tests.test_carteira_db import contexto

FUSO = ZoneInfo("America/Sao_Paulo")


def local(dia: date, hora: str) -> datetime:
    h, m = (int(p) for p in hora.split(":"))
    return datetime(dia.year, dia.month, dia.day, h, m, tzinfo=FUSO)


def sql(owner: Engine, consulta: str, **params: Any) -> list[Any]:
    with owner.begin() as conn:
        resultado = conn.execute(text(consulta), params)
        return list(resultado.mappings()) if resultado.returns_rows else []


class Equipe:
    """Por inquilino: editor (gestor), dois gestores comerciais sem editor (lia, rui), um
    comercial (davi) e um ex-participante (eva)."""

    def __init__(self, owner: Engine, tenant: uuid.UUID, sufixo: str) -> None:
        self.owner = owner
        self.tenant = tenant
        papeis = {
            "editor": "gestor",
            "lia": "gestor",
            "rui": "gestor",
            "davi": "comercial",
            "eva": "comercial",
        }
        self.emails = {n: f"{n}{sufixo}@exemplo.test" for n in papeis}
        self.ids = {
            n: criar_usuario(owner, tenant, self.emails[n], p, codigo_comercial=f"{n}{sufixo}x")
            for n, p in papeis.items()
        }
        assert (
            cli.main(["metas-vincular-usuario", "--email", self.emails["editor"], "--editor", "on"])
            == 0
        )
        self.hoje: date = sql(owner, "SELECT (now() AT TIME ZONE 'America/Sao_Paulo')::date h")[0][
            "h"
        ]
        self.mes_passado = (self.hoje.replace(day=1) - timedelta(days=1)).replace(day=1)

    def vigencia(self, nome: str, de: date, ate: date | None = None) -> None:
        sql(
            self.owner,
            "INSERT INTO metas_vigencias (tenant_id, tipo, usuario_id, active_from, active_until,"
            " criado_por) VALUES (:t, 'ponto', :u, :de, :ate, :e)",
            t=self.tenant,
            u=self.ids[nome],
            de=de,
            ate=ate,
            e=self.ids["editor"],
        )

    def jornada(
        self,
        nome: str,
        entrada: datetime,
        saida: datetime | None = None,
        almoco: tuple[datetime, datetime] | None = None,
        origem: str = "batida",
        justificativa: str | None = None,
    ) -> uuid.UUID:
        [linha] = sql(
            self.owner,
            "INSERT INTO ponto_jornadas (tenant_id, usuario_id, data_trabalho, entrada_em,"
            " almoco_saida_em, almoco_volta_em, saida_em, origem, justificativa, criado_por)"
            " VALUES (:t, :u, :d, :e, :as, :av, :s, :o, :j, :u) RETURNING id",
            t=self.tenant,
            u=self.ids[nome],
            d=entrada.astimezone(FUSO).date(),
            e=entrada,
            s=saida,
            o=origem,
            j=justificativa,
            **{"as": almoco[0] if almoco else None, "av": almoco[1] if almoco else None},
        )
        return uuid.UUID(str(linha["id"]))

    def aberta_ha(self, nome: str, intervalo: str) -> uuid.UUID:
        [linha] = sql(
            self.owner,
            "INSERT INTO ponto_jornadas (tenant_id, usuario_id, data_trabalho, entrada_em, origem,"
            " criado_por) VALUES (:t, :u, ((now() - CAST(:i AS interval))"
            " AT TIME ZONE 'America/Sao_Paulo')::date, now() - CAST(:i AS interval), 'batida',"
            " :u) RETURNING id",
            t=self.tenant,
            u=self.ids[nome],
            i=intervalo,
        )
        return uuid.UUID(str(linha["id"]))

    def decisao(self, nome: str, *dias: date, decisao: str = "falta") -> None:
        for dia in dias:
            sql(
                self.owner,
                "INSERT INTO ponto_dias_decisoes (tenant_id, usuario_id, data, decisao, motivo,"
                " decidido_por) VALUES (:t, :u, :d, :x, 'Motivo de teste', :e)",
                t=self.tenant,
                u=self.ids[nome],
                d=dia,
                x=decisao,
                e=self.ids["editor"],
            )

    def cliente(self, nome: str) -> TestClient:
        return logar(novo_cliente(), self.emails[nome])


@pytest.fixture
def eq(owner_engine: Engine, tenant: uuid.UUID) -> Equipe:
    return Equipe(owner_engine, tenant, "")


@pytest.fixture
def eq_b(owner_engine: Engine, eq: Equipe) -> Equipe:
    return Equipe(owner_engine, criar_inquilino(owner_engine, "Outra assessoria"), "b")


def bater(c: TestClient, acao: str, versao: int | None = None, rid: str | None = None) -> Any:
    corpo = {"acao": acao, "request_id": rid or uuid.uuid4().hex, "versao_esperada": versao}
    return c.post("/ponto/marcacoes", json=corpo)


def corrigir(
    c: TestClient,
    membro: uuid.UUID,
    entrada: datetime,
    saida: datetime,
    motivo: str = "Esqueceu de bater",
    **extra: Any,
) -> Any:
    corpo = {
        "request_id": uuid.uuid4().hex,
        "membro_id": str(membro),
        "entrada_em": entrada.isoformat(),
        "saida_em": saida.isoformat(),
        "justificativa": motivo,
        **extra,
    }
    return c.post("/ponto/correcoes", json=corpo)


def fechar(c: TestClient, membro: uuid.UUID, competencia: date) -> Any:
    return c.post(
        "/ponto/fechamentos",
        json={"membro_id": str(membro), "competencia": competencia.strftime("%Y-%m")},
    )


# --- batidas, teto de 16 h, deduplicação ---


def test_batidas_em_sequencia_com_dedupe_e_versao(eq: Equipe) -> None:
    eq.vigencia("lia", eq.hoje - timedelta(days=30))
    lia = eq.cliente("lia")
    r = bater(lia, "entrada", rid="req-entrada-1")
    assert r.status_code == 200, r.text
    assert r.json()["versao"] == 1 and r.json()["data_trabalho"] == eq.hoje.isoformat()
    # retry idêntico devolve o mesmo resultado; payload divergente com o mesmo id é 409
    assert bater(lia, "entrada", rid="req-entrada-1").json() == r.json()
    assert bater(lia, "saida", versao=1, rid="req-entrada-1").status_code == 409
    assert bater(lia, "entrada").status_code == 409  # já aberta
    assert bater(lia, "saida_almoco", versao=7).status_code == 409  # versão obsoleta
    assert bater(lia, "volta_almoco", versao=1).status_code == 409  # fora de sequência
    assert bater(lia, "saida_almoco", versao=1).status_code == 200
    assert bater(lia, "saida", versao=2).status_code == 409  # almoço sem volta
    assert bater(lia, "volta_almoco", versao=2).status_code == 200
    final = bater(lia, "saida", versao=3)
    assert final.status_code == 200 and final.json()["aberta"] is False
    assert bater(lia, "entrada").status_code == 409  # uma jornada por data
    eventos = lia.get("/ponto/eventos").json()
    assert [e["acao"] for e in eventos] == ["saida", "volta_almoco", "saida_almoco", "entrada"]
    assert eventos[0]["ator_id"] == str(eq.ids["lia"]) and eventos[0]["antes"]["versao"] == 3


def test_jornada_aberta_15h59_fecha_e_16h01_bloqueia(eq: Equipe) -> None:
    for nome in ("lia", "rui"):
        eq.vigencia(nome, eq.hoje - timedelta(days=400))
    eq.aberta_ha("lia", "15 hours 59 minutes")
    eq.aberta_ha("rui", "16 hours 1 minute")
    assert bater(eq.cliente("lia"), "saida", versao=1).status_code == 200
    rui = eq.cliente("rui")
    assert bater(rui, "saida", versao=1).status_code == 409
    assert bater(rui, "saida_almoco", versao=1).status_code == 409
    presenca = rui.get("/ponto/presenca", params={"de": (eq.hoje - timedelta(days=1)).isoformat()})
    assert presenca.json()["pendentes"] == 1
    assert presenca.json()["jornadas"][0]["estourada"] is True
    alerta = {
        p["nome"]: p["pendentes"] for p in eq.cliente("editor").get("/ponto/participantes").json()
    }
    assert alerta == {"Lia": 0, "Rui": 1}


def test_estouro_libera_entrada_do_dia_seguinte_e_bloqueia_espelho(eq: Equipe) -> None:
    eq.vigencia("rui", eq.hoje - timedelta(days=400))
    ontem = eq.hoje - timedelta(days=1)
    eq.jornada("rui", local(ontem, "08:00"))  # aberta desde ontem 08:00: > 16 h
    assert bater(eq.cliente("rui"), "entrada").status_code == 200

    m = eq.mes_passado
    jid = eq.jornada("rui", local(m + timedelta(days=9), "09:00"))  # estourada no mês M
    editor = eq.cliente("editor")
    assert fechar(editor, eq.ids["rui"], m).status_code == 409
    r = corrigir(
        editor,
        eq.ids["rui"],
        local(m + timedelta(days=9), "09:00"),
        local(m + timedelta(days=9), "18:00"),
        jornada_id=str(jid),
        versao_esperada=1,
    )
    assert r.status_code == 200, r.text
    assert r.json()["origem"] == "correcao" and r.json()["versao"] == 2
    assert fechar(editor, eq.ids["rui"], m).status_code == 200


def test_titular_nao_grava_instante_fora_do_relogio(
    eq: Equipe, app_engine: Engine, owner_engine: Engine
) -> None:
    eq.vigencia("lia", eq.hoje - timedelta(days=30))
    token = criar_sessao(owner_engine, eq.tenant, eq.ids["lia"])
    with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
        contexto(conn, eq.tenant, token)
        conn.execute(
            text(
                "INSERT INTO ponto_jornadas (tenant_id, usuario_id, data_trabalho, entrada_em,"
                " origem, criado_por) VALUES (:t, :u, :d, :e, 'batida', :u)"
            ),
            {
                "t": eq.tenant,
                "u": eq.ids["lia"],
                "d": eq.hoje - timedelta(days=2),
                "e": local(eq.hoje - timedelta(days=2), "08:00"),
            },
        )
    assert getattr(erro.value.orig, "sqlstate", None) == "CR403"


# --- correção pelo editor ---


def test_correcao_valida_e_exige_editor(eq: Equipe) -> None:
    eq.vigencia("lia", eq.hoje - timedelta(days=400))
    dia = eq.hoje - timedelta(days=20)
    editor, lia = eq.cliente("editor"), eq.cliente("lia")
    ok = (local(dia, "08:00"), local(dia, "17:00"))
    assert corrigir(lia, eq.ids["lia"], *ok).status_code == 403
    assert corrigir(eq.cliente("davi"), eq.ids["lia"], *ok).status_code == 403
    assert corrigir(editor, eq.ids["lia"], *ok, motivo="").status_code == 422
    assert corrigir(editor, eq.ids["lia"], *ok, motivo="x" * 501).status_code == 422
    amanha = eq.hoje + timedelta(days=1)
    assert (
        corrigir(editor, eq.ids["lia"], local(amanha, "08:00"), local(amanha, "09:00")).status_code
        == 422
    )
    assert corrigir(editor, eq.ids["lia"], ok[1], ok[0]).status_code == 422
    assert (
        corrigir(
            editor,
            eq.ids["lia"],
            local(dia, "06:00"),
            local(dia, "06:00") + timedelta(hours=16, minutes=1),
        ).status_code
        == 422
    )
    assert (
        corrigir(
            editor, eq.ids["lia"], *ok, almoco_saida_em=local(dia, "12:00").isoformat()
        ).status_code
        == 422
    )
    r = corrigir(editor, eq.ids["lia"], *ok)
    assert r.status_code == 200 and r.json()["origem"] == "manual", r.text
    assert corrigir(editor, eq.ids["lia"], *ok).status_code == 409  # duplicidade
    # saída no dia seguinte preservada (jornada noturna dentro de 16 h)
    noite = dia - timedelta(days=1)
    r2 = corrigir(
        editor, eq.ids["lia"], local(noite, "22:00"), local(noite + timedelta(days=1), "06:00")
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["data_trabalho"] == noite.isoformat()
    assert datetime.fromisoformat(r2.json()["saida_em"]).astimezone(FUSO).date() == dia
    assert (
        corrigir(editor, eq.ids["lia"], local(dia, "05:00"), local(dia, "09:00")).status_code == 409
    )  # sobreposta
    jid = r.json()["id"]
    assert (
        corrigir(editor, eq.ids["lia"], *ok, jornada_id=jid, versao_esperada=1).status_code == 422
    )
    assert (
        corrigir(
            editor, eq.ids["lia"], ok[0], local(dia, "18:00"), jornada_id=jid, versao_esperada=9
        ).status_code
        == 409
    )
    assert (
        corrigir(
            editor,
            eq.ids["lia"],
            ok[0],
            local(dia, "18:00"),
            jornada_id=str(uuid.uuid4()),
            versao_esperada=1,
        ).status_code
        == 404
    )


# --- banco de horas ---


def test_banco_proporcional_almoco_e_encadeado(eq: Equipe) -> None:
    eq.vigencia("lia", date(2026, 12, 1), date(2026, 12, 9))  # terça 01/12 a quarta 09/12
    # semana 30/11: 4 dias úteis vigentes = 33h36; ter 8h-17h sem almoço (fallback 1 h) = 8h;
    # qua 8h-17h com almoço 12h-13h30 = 7h30; sábado 9h-11h sem almoço = 1h (fallback)
    eq.jornada("lia", local(date(2026, 12, 1), "08:00"), local(date(2026, 12, 1), "17:00"))
    eq.jornada(
        "lia",
        local(date(2026, 12, 2), "08:00"),
        local(date(2026, 12, 2), "17:00"),
        (local(date(2026, 12, 2), "12:00"), local(date(2026, 12, 2), "13:30")),
    )
    eq.jornada("lia", local(date(2026, 12, 5), "09:00"), local(date(2026, 12, 5), "11:00"))
    eq.decisao("lia", *(date(2026, 12, d) for d in (3, 4, 7, 8, 9)))  # sem batida: faltas
    semanas = sql(
        eq.owner, "SELECT * FROM ponto_semanas(:t, :u, '2026-12-13')", t=eq.tenant, u=eq.ids["lia"]
    )
    assert [s["semana"] for s in semanas] == [date(2026, 11, 30), date(2026, 12, 7)]
    s1, s2 = semanas
    assert s1["esperado"] == 4 * 30240 == 33 * 3600 + 36 * 60
    assert s1["trabalhado"] == 8 * 3600 + 7 * 3600 + 1800 + 3600
    assert s2["esperado"] == 3 * 30240  # vigência termina na quarta 09/12: sem débito depois
    assert s2["saldo_abertura"] == s1["saldo_final"] == s1["delta"]
    assert s2["saldo_final"] == s1["delta"] + s2["delta"]
    banco = (
        eq.cliente("lia")
        .get("/ponto/banco", params={"de": "2026-11-30", "ate": "2026-12-06"})
        .json()
    )
    [semana] = banco["semanas"]
    assert [d["segundos"] for d in semana["dias"]][:3] == [0, 8 * 3600, 7 * 3600 + 1800]
    assert semana["dias"][0] == {
        "data": "2026-11-30",
        "util": True,
        "vigente": False,
        "segundos": 0,
    }


def decidir(c: TestClient, membro: uuid.UUID, dia: date, decisao: str, motivo: str = "Ok") -> Any:
    corpo = {"membro_id": str(membro), "data": dia.isoformat(), "decisao": decisao}
    return c.post("/ponto/dias-sem-batida", json={**corpo, "motivo": motivo})


def test_catalogo_de_feriados_igual_ao_do_codigo(eq: Equipe, app_engine: Engine) -> None:
    banco = {f["data"] for f in sql(eq.owner, "SELECT data FROM feriados_nacionais")}
    assert banco == {d for ano in range(2015, 2101) for d in feriados_nacionais(ano)}
    with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
        conn.execute(text("DELETE FROM feriados_nacionais"))
    assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_feriado_nacional_nao_gera_hora_devida(eq: Equipe) -> None:
    # semana de 07/09/2026 (segunda, feriado); 08/09 é feriado só em Vitória: dia devido
    eq.vigencia("lia", date(2026, 9, 7), date(2026, 9, 11))
    eq.decisao("lia", *(date(2026, 9, d) for d in (7, 8, 9, 10)))
    [s] = sql(
        eq.owner, "SELECT * FROM ponto_semanas(:t, :u, '2026-09-13')", t=eq.tenant, u=eq.ids["lia"]
    )
    assert s["esperado"] == 3 * 30240
    # trabalhar no feriado é crédito inteiro
    eq.jornada("lia", local(date(2026, 9, 7), "08:00"), local(date(2026, 9, 7), "12:00"))
    banco = eq.cliente("lia").get("/ponto/banco", params={"ate": "2026-09-13"}).json()
    [semana] = banco["semanas"]
    assert semana["esperado"] == 3 * 30240 and semana["trabalhado"] == 3 * 3600
    assert [d["util"] for d in semana["dias"]] == [False, True, True, True, True, False, False]
    assert banco["a_justificar"] == 1  # só 11/09


def test_dia_sem_batida_fica_a_justificar_ate_o_editor_decidir(eq: Equipe) -> None:
    eq.vigencia("lia", date(2026, 9, 14), date(2026, 9, 18))
    eq.jornada("lia", local(date(2026, 9, 14), "08:00"), local(date(2026, 9, 14), "17:24"))
    editor, lia, lia_id = eq.cliente("editor"), eq.cliente("lia"), eq.ids["lia"]

    def banco() -> dict[str, Any]:
        r = lia.get("/ponto/banco", params={"ate": "2026-10-31"})
        assert r.status_code == 200, r.text
        return dict(r.json())

    assert (banco()["saldo_atual"], banco()["a_justificar"]) == (0, 4)
    equipe = {p["nome"]: p["a_justificar"] for p in editor.get("/ponto/participantes").json()}
    assert equipe == {"Lia": 4}
    terca, quarta = date(2026, 9, 15), date(2026, 9, 16)
    for sem_editor in (lia, eq.cliente("davi"), eq.cliente("rui")):
        assert decidir(sem_editor, lia_id, terca, "abonado").status_code == 403
    assert decidir(editor, lia_id, terca, "falta", motivo=" ").status_code == 422
    for fora in (date(2026, 9, 14), date(2026, 9, 19), date(2026, 9, 21), eq.hoje):
        assert decidir(editor, lia_id, fora, "falta").status_code == 422, fora

    fech = fechar(editor, lia_id, date(2026, 9, 1)).json()
    assert lia.post(f"/ponto/fechamentos/{fech['id']}/aceite").status_code == 200
    # abonar não muda horas: o recibo aceito continua vigente
    assert decidir(editor, lia_id, terca, "abonado").status_code == 200
    assert (banco()["saldo_atual"], banco()["a_justificar"]) == (0, 3)
    assert lia.get("/ponto/fechamentos").json()[0]["vigente"] is True
    # falta desconta 8h24 e reabre o espelho; repetir o pedido não grava de novo
    for _ in range(2):
        assert decidir(editor, lia_id, quarta, "falta").status_code == 200
    assert (banco()["saldo_atual"], banco()["a_justificar"]) == (-30240, 2)
    assert lia.get("/ponto/fechamentos").json()[0]["vigente"] is False
    # o editor muda de ideia: vale a última e as anteriores ficam na trilha
    assert decidir(editor, lia_id, quarta, "abonado", "Atestado").status_code == 200
    assert banco()["saldo_atual"] == 0
    assert banco()["sem_batida"][1] == {
        "data": "2026-09-16",
        "decisao": "abonado",
        "motivo": "Atestado",
    }
    trilha = sql(eq.owner, "SELECT * FROM ponto_dias_decisoes ORDER BY id")
    assert [t["decisao"] for t in trilha] == ["abonado", "falta", "abonado"]
    assert {t["decidido_por"] for t in trilha} == {eq.ids["editor"]}
    # lançar o dia tira da lista e volta a valer a hora devida
    quinta = date(2026, 9, 17)
    assert (
        corrigir(editor, lia_id, local(quinta, "08:00"), local(quinta, "12:00")).status_code == 200
    )
    assert (banco()["saldo_atual"], banco()["a_justificar"]) == (3 * 3600 - 30240, 1)


def test_hoje_sem_batida_ainda_nao_e_pendencia(eq: Equipe) -> None:
    eq.vigencia("lia", eq.hoje)
    banco = eq.cliente("lia").get("/ponto/banco").json()
    assert (banco["saldo_atual"], banco["a_justificar"]) == (0, 0)


def test_decisao_de_dia_rls_no_banco(eq: Equipe, eq_b: Equipe, app_engine: Engine) -> None:
    eq.decisao("rui", date(2026, 9, 15))
    inserir = text(
        "INSERT INTO ponto_dias_decisoes (tenant_id, usuario_id, data, decisao, motivo,"
        " decidido_por) VALUES (:t, :u, '2026-09-16', 'abonado', 'x', :por)"
    )

    def visto(equipe: Equipe, nome: str) -> int:
        with app_engine.begin() as conn:
            contexto(conn, equipe.tenant, criar_sessao(eq.owner, equipe.tenant, equipe.ids[nome]))
            return int(conn.execute(text("SELECT count(*) FROM ponto_dias_decisoes")).scalar_one())

    assert [visto(eq, n) for n in ("editor", "rui", "lia", "davi")] == [1, 1, 0, 0]
    assert visto(eq_b, "editor") == 0
    # titular, gestor sem editor e autoria de outro: recusados no banco
    for quem, por in (("davi", "davi"), ("lia", "lia"), ("lia", "editor"), ("editor", "lia")):
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, eq.tenant, criar_sessao(eq.owner, eq.tenant, eq.ids[quem]))
            conn.execute(inserir, {"t": eq.tenant, "u": eq.ids["davi"], "por": eq.ids[por]})
        assert getattr(erro.value.orig, "sqlstate", None) == "42501", (quem, por)
    # a trilha não é editável nem pelo editor
    for comando in (
        "UPDATE ponto_dias_decisoes SET motivo = 'y'",
        "DELETE FROM ponto_dias_decisoes",
    ):
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, eq.tenant, criar_sessao(eq.owner, eq.tenant, eq.ids["editor"]))
            conn.execute(text(comando.format("ponto_dias_decisoes")))
        assert getattr(erro.value.orig, "sqlstate", None) == "42501"


def test_jornada_fechada_acima_de_16h_so_aparece_para_o_editor(eq: Equipe, eq_b: Equipe) -> None:
    dia = date(2026, 9, 15)
    eq.jornada("rui", local(dia, "06:00"), local(dia, "22:00"))  # 16 h exatas: não avisa
    longa = eq.jornada("lia", local(dia, "06:00"), local(dia, "22:01"), origem="legado_migrado")
    eq.aberta_ha("davi", "17 hours")  # aberta: já tem o alerta de pendente
    r = eq.cliente("editor").get("/ponto/jornadas-longas")
    assert r.status_code == 200, r.text
    assert [(j["id"], j["nome"]) for j in r.json()] == [(str(longa), "Lia")]
    assert eq_b.cliente("editor").get("/ponto/jornadas-longas").json() == []
    for nome in ("lia", "davi"):
        assert eq.cliente(nome).get("/ponto/jornadas-longas").status_code == 403


# --- espelho, semana entre meses e reabertura ---


def test_correcao_retroativa_reabre_m_batida_e_m_domingo(eq: Equipe) -> None:
    eq.vigencia("lia", date(2026, 8, 3))
    for d in (date(2026, 8, 28), date(2026, 8, 31), date(2026, 9, 4), date(2026, 10, 5)):
        eq.jornada("lia", local(d, "08:00"), local(d, "17:00"))
    editor, lia = eq.cliente("editor"), eq.cliente("lia")
    meses = [date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1)]
    emitidos = []
    for m in meses:
        r = fechar(editor, eq.ids["lia"], m)
        assert r.status_code == 200, r.text
        emitidos.append(r.json())
        assert lia.post(f"/ponto/fechamentos/{r.json()['id']}/aceite").status_code == 200
    # a semana 31/08-06/09 é de setembro (domingo em setembro); agosto tem só os registros
    assert [w["semana"] for w in emitidos[0]["documento"]["weeks"]][-1] == "2026-08-24"
    assert emitidos[1]["documento"]["weeks"][0]["semana"] == "2026-08-31"
    saldo_antes = lia.get("/ponto/banco", params={"ate": "2026-10-31"}).json()["saldo_atual"]

    jid = sql(eq.owner, "SELECT id FROM ponto_jornadas WHERE data_trabalho = '2026-08-31'")[0]
    r = corrigir(
        editor,
        eq.ids["lia"],
        local(date(2026, 8, 31), "08:00"),
        local(date(2026, 8, 31), "19:00"),
        jornada_id=str(jid["id"]),
        versao_esperada=1,
    )
    assert r.status_code == 200, r.text
    saldo_depois = lia.get("/ponto/banco", params={"ate": "2026-10-31"}).json()["saldo_atual"]
    assert saldo_depois == saldo_antes + 2 * 3600  # cascata até o saldo atual

    lista = {f["competencia"]: f for f in lia.get("/ponto/fechamentos").json()}
    assert lista["2026-08"]["vigente"] is False and lista["2026-09"]["vigente"] is False
    assert lista["2026-10"]["vigente"] is True and lista["2026-10"]["assinado_em"]
    # nova revisão só onde mudou; outubro (posterior) segue o mesmo recibo
    for m, revisao in zip(meses, (2, 2, 1), strict=True):
        r = fechar(editor, eq.ids["lia"], m)
        assert r.json()["revisao"] == revisao, (m, r.text)
    revisoes = lia.get("/ponto/fechamentos", params={"competencia": "2026-08"}).json()
    assert [(f["revisao"], bool(f["assinado_em"])) for f in revisoes] == [(2, False), (1, True)]


def test_participante_sem_batidas_e_ex_participante(eq: Equipe) -> None:
    m = eq.mes_passado
    eq.vigencia("davi", m - timedelta(days=40))
    eq.vigencia("rui", eq.hoje.replace(day=1))  # nenhum dia vigente em M
    eq.vigencia("eva", m - timedelta(days=40), eq.hoje - timedelta(days=1))
    editor = eq.cliente("editor")
    davi = fechar(editor, eq.ids["davi"], m)
    assert davi.status_code == 200, davi.text
    # dias sem batida ficam a justificar: sem débito até o editor decidir
    assert davi.json()["segundos_trabalhados"] == 0 and davi.json()["saldo_semanal_segundos"] == 0
    assert fechar(editor, eq.ids["rui"], m).status_code == 422
    assert fechar(eq.cliente("davi"), eq.ids["davi"], m).status_code == 403
    assert fechar(editor, eq.ids["davi"], eq.hoje.replace(day=1)).status_code == 409  # mês aberto

    eva_fech = fechar(editor, eq.ids["eva"], m).json()
    eva = eq.cliente("eva")
    assert bater(eva, "entrada").status_code == 403
    assert eva.get("/ponto/presenca").status_code == 200
    xlsx = eva.get("/ponto/exportacao", params={"ano": m.year, "mes": m.month})
    assert xlsx.status_code == 200 and xlsx.headers["cache-control"] == "no-store"
    # editor não aceita por outro; a ex-participante aceita o próprio histórico
    assert editor.post(f"/ponto/fechamentos/{eva_fech['id']}/aceite").status_code == 403
    aceite = eva.post(f"/ponto/fechamentos/{eva_fech['id']}/aceite")
    assert aceite.status_code == 200 and aceite.json()["assinado_em"]
    assert {p["nome"]: p["ativo"] for p in editor.get("/ponto/participantes").json()} == {
        "Davi": True,
        "Rui": True,
        "Eva": False,
    }


# --- RLS e permissões ---


def test_rls_entre_gestores_comerciais_e_inquilinos(
    eq: Equipe, eq_b: Equipe, app_engine: Engine, owner_engine: Engine
) -> None:
    m = eq.mes_passado
    for nome in ("lia", "rui"):
        eq.vigencia(nome, m - timedelta(days=10))
    eq.jornada("rui", local(m + timedelta(days=3), "08:00"), local(m + timedelta(days=3), "17:00"))
    fech = fechar(eq.cliente("editor"), eq.ids["rui"], m).json()

    token = criar_sessao(owner_engine, eq.tenant, eq.ids["lia"])
    with app_engine.begin() as conn:
        contexto(conn, eq.tenant, token)
        for tabela in ("ponto_jornadas", "ponto_eventos", "ponto_fechamentos"):
            assert conn.execute(text(f"SELECT count(*) FROM {tabela}")).scalar() == 0
        assert (
            conn.execute(
                text("SELECT count(*) FROM ponto_semanas(:t, :u, CURRENT_DATE)"),
                {"t": eq.tenant, "u": eq.ids["rui"]},
            ).scalar()
            == 0
        )  # sem vigência visível nem jornadas: banco vazio
    lia = eq.cliente("lia")
    rui_id = str(eq.ids["rui"])
    for rota in ("/ponto/presenca", "/ponto/banco", "/ponto/fechamentos", "/ponto/eventos"):
        assert lia.get(rota, params={"membro_id": rui_id}).status_code == 403, rota
    assert (
        lia.get(
            "/ponto/exportacao", params={"ano": m.year, "mes": m.month, "membro_id": rui_id}
        ).status_code
        == 403
    )
    assert lia.post(f"/ponto/fechamentos/{fech['id']}/aceite").status_code == 404
    # outro inquilino: nem o editor enxerga
    editor_b = eq_b.cliente("editor")
    assert editor_b.get("/ponto/presenca", params={"membro_id": rui_id}).status_code == 404
    assert eq_b.cliente("rui").post(f"/ponto/fechamentos/{fech['id']}/aceite").status_code == 404
    assert fechar(editor_b, eq.ids["rui"], m).status_code == 404
    token_b = criar_sessao(owner_engine, eq_b.tenant, eq_b.ids["editor"])
    with app_engine.begin() as conn:
        contexto(conn, eq_b.tenant, token_b)
        assert conn.execute(text("SELECT count(*) FROM ponto_jornadas")).scalar() == 0
    # o editor do próprio inquilino vê a equipe
    assert (
        len(
            eq.cliente("editor")
            .get("/ponto/presenca", params={"membro_id": rui_id, "de": m.isoformat()})
            .json()["jornadas"]
        )
        == 1
    )


def test_sem_sessao_401() -> None:
    assert novo_cliente().get("/ponto/presenca").status_code == 401


# --- XLSX ---


def test_exportacao_sanitiza_formulas(eq: Equipe) -> None:
    m = eq.mes_passado
    eq.vigencia("lia", m - timedelta(days=10))
    perigosos = ["=1+1", "+soma", "-2", "@hoje", "\tcampo", "\rlinha", "  =A1", "comum"]
    editor = eq.cliente("editor")
    # a API apara espaços/tabs da justificativa; legado (C4) pode trazê-los intactos
    for k, motivo in enumerate(perigosos):
        dia = m + timedelta(days=k + 1)
        eq.jornada(
            "lia", local(dia, "08:00"), local(dia, "12:00"), origem="manual", justificativa=motivo
        )
    r = corrigir(
        editor,
        eq.ids["lia"],
        local(m + timedelta(days=15), "08:00"),
        local(m + timedelta(days=15), "12:00"),
        "  -via API",
    )
    assert r.status_code == 200 and r.json()["justificativa"] == "-via API", r.text
    sql(
        eq.owner,
        "INSERT INTO ponto_jornadas_referencia (tenant_id, usuario_id, data, entrada,"
        " saida) VALUES (:t, :u, :d, '08:00', '17:00')",
        t=eq.tenant,
        u=eq.ids["lia"],
        d=m + timedelta(days=20),
    )
    r = editor.get("/ponto/exportacao", params={"ano": m.year, "mes": m.month})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    folha = load_workbook(io.BytesIO(r.content)).active
    assert folha is not None
    linhas = list(folha.iter_rows(min_row=2))
    justificativas = [linha[10] for linha in linhas if linha[3].value == "Carga administrativa"]
    assert all(c.data_type == "s" for linha in linhas for c in linha if c.value is not None)
    valores = [c.value for c in justificativas]
    # o XML normaliza \r em \n na leitura; o prefixo literal é o que importa
    assert valores[:7] == ["'" + p.replace("\r", "\n") for p in perigosos[:7]]
    assert valores[7:] == ["comum", "'-via API"]
    assert [linha[3].value for linha in linhas].count("Jornada de referência") == 1


def test_celula_segura() -> None:
    assert celula_segura(" @x") == "' @x"
    assert celula_segura("a=b") == "a=b"


# --- projeção compatível com o legado (C4) ---


def test_projecao_aceita_snapshot_legado_sem_invalidar_recibo(eq: Equipe) -> None:
    m = eq.mes_passado
    eq.vigencia("lia", m)
    dia = m + timedelta(days=2)
    entrada, saida = local(dia, "08:00"), local(dia, "17:00")
    eq.jornada("lia", entrada, saida)
    fim = (m + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    semanas = sql(
        eq.owner, "SELECT * FROM ponto_semanas(:t, :u, :f)", t=eq.tenant, u=eq.ids["lia"], f=fim
    )
    domingo_em_m = [s for s in semanas if (s["semana"] + timedelta(days=6)).month == m.month]
    snapshot = {
        "snapshot": {
            "weekly_balance": 0,
            "legacy_hash": "abc",
            "weeks": [
                {
                    "week_start": s["semana"].isoformat(),
                    "worked_seconds": s["trabalhado"],
                    "expected_seconds": s["esperado"],
                }
                for s in reversed(domingo_em_m)
            ],
            "records": [
                {
                    "work_date": dia.isoformat(),
                    "entry_at": entrada.isoformat(),
                    "exit_at": saida.isoformat(),
                    "notes": "campo técnico",
                }
            ],
        }
    }
    [legado] = sql(
        eq.owner,
        "INSERT INTO ponto_fechamentos (tenant_id, usuario_id, competencia, revisao, origem,"
        " documento, segundos_trabalhados, saldo_semanal_segundos, assinado_por, assinado_em)"
        " VALUES (:t, :u, :c, 1, 'legado_migrado', CAST(:d AS jsonb), 28800, 0, :u, now())"
        " RETURNING id",
        t=eq.tenant,
        u=eq.ids["lia"],
        c=m,
        d=json.dumps(snapshot),
    )
    r = fechar(eq.cliente("editor"), eq.ids["lia"], m)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == str(legado["id"]) and r.json()["origem"] == "legado_migrado"
    assert r.json()["vigente"] is True and r.json()["assinado_em"]
    nativo = {
        "versao_projecao": 1,
        "records": [
            {
                "data_trabalho": dia.isoformat(),
                "entrada_em": entrada.isoformat(),
                "almoco_saida_em": None,
                "almoco_volta_em": None,
                "saida_em": saida.isoformat(),
                "origem": "batida",
                "segundos": 28800,
            }
        ],
        "weeks": [
            {
                "semana": s["semana"].isoformat(),
                "trabalhado": s["trabalhado"],
                "esperado": s["esperado"],
                "delta": s["delta"],
            }
            for s in domingo_em_m
        ],
    }
    assert projecao(nativo) == projecao(snapshot)
    assert projecao({**nativo, "records": []}) != projecao(snapshot)


# --- anonimização (CLI) ---


def test_anonimizar_na_fronteira_de_5_anos_preserva_saldo(eq: Equipe) -> None:
    eq.vigencia("lia", date(2021, 5, 3))
    for d in (date(2021, 5, 4), date(2021, 6, 15), date(2021, 7, 6), eq.hoje - timedelta(days=3)):
        eq.jornada(
            "lia", local(d, "08:00"), local(d, "18:30"), origem="manual", justificativa=f"=PII {d}"
        )
    for comp in (date(2021, 5, 1), date(2021, 6, 1)):
        sql(
            eq.owner,
            "INSERT INTO ponto_fechamentos (tenant_id, usuario_id, competencia, revisao,"
            " documento, segundos_trabalhados, saldo_semanal_segundos, solicitado_por,"
            ' assinado_por, assinado_em) VALUES (:t, :u, :c, 1, \'{"nome": "Lia"}\', 1, -1,'
            " :e, :u, now())",
            t=eq.tenant,
            u=eq.ids["lia"],
            c=comp,
            e=eq.ids["editor"],
        )

    def saldo() -> int:
        return int(
            sql(
                eq.owner,
                "SELECT saldo_final FROM ponto_semanas(:t, :u, :h) ORDER BY semana DESC LIMIT 1",
                t=eq.tenant,
                u=eq.ids["lia"],
                h=eq.hoje,
            )[0]["saldo_final"]
        )

    eq.decisao("lia", date(2021, 5, 5), date(2021, 7, 7))
    antes = saldo()
    # 30/06/2026: junho/2021 ainda não completou 5 anos fechado; só maio/2021 vence
    sql(eq.owner, "SELECT ponto_anonimizar_vencidos('2026-06-30 12:00-03')")
    assert saldo() == antes
    fech = {f["competencia"]: f for f in sql(eq.owner, "SELECT * FROM ponto_fechamentos")}
    assert (
        fech[date(2021, 5, 1)]["documento"] == {} and fech[date(2021, 5, 1)]["usuario_id"] is None
    )
    assert fech[date(2021, 6, 1)]["usuario_id"] == eq.ids["lia"]
    # 01/07/2026: junho/2021 vence; julho/2021 não
    sql(eq.owner, "SELECT ponto_anonimizar_vencidos('2026-07-01 12:00-03')")
    assert saldo() == antes
    [ancora] = sql(eq.owner, "SELECT * FROM ponto_saldo_ancora")
    assert ancora["desde"] == date(2021, 6, 28) and ancora["saldo_segundos"] != 0
    jornadas = {j["data_trabalho"]: j for j in sql(eq.owner, "SELECT * FROM ponto_jornadas")}
    assert jornadas[date(2021, 6, 15)]["justificativa"] is None
    assert jornadas[date(2021, 6, 15)]["criado_por"] is None
    assert jornadas[date(2021, 7, 6)]["justificativa"] == "=PII 2021-07-06"
    d1, d2 = sql(eq.owner, "SELECT * FROM ponto_dias_decisoes ORDER BY data")
    assert (d1["decisao"], d1["motivo"], d1["decidido_por"]) == ("falta", None, None)
    assert d2["motivo"] == "Motivo de teste"
    fech = {f["competencia"]: f for f in sql(eq.owner, "SELECT * FROM ponto_fechamentos")}
    assert fech[date(2021, 6, 1)]["assinado_por"] is None
    assert fech[date(2021, 6, 1)]["saldo_semanal_segundos"] == -1  # agregado anônimo mantido
    # idempotente e pela CLI (relógio real)
    assert cli.main(["anonimizar-ponto"]) == 0
    assert saldo() == antes
