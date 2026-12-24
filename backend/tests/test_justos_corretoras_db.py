# ruff: noqa: F811, E402
"""Produção da Justos por corretora gravada e consultada (spec 051): portal falso, só dados
fictícios, PostgreSQL com RLS."""

import os
import subprocess
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app.justos import coleta
from app.justos.coletor import FUSO, extrato, meses_ate
from app.justos.corretoras import detalhar
from app.robos import avisos
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto, gerar_cnpj, inserir_corretor
from tests.test_justos_apolices_db import CANCELADA, VIGENTE
from tests.test_justos_apolices_db import coletar as coletar_anual
from tests.test_justos_automatica_db import publicar
from tests.test_justos_coleta_db import (
    APOLICE,
    configurar,
    outro_dia,
    portal,  # noqa: F401
    posicoes,
)
from tests.test_justos_coletor import bruto, pagas
from tests.test_justos_coletor import linha as linha_portal
from tests.test_justos_db import ABERTA, FECHADA, importar, montar, oficializar, publicada, sql
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401

A, B, C, D = (gerar_cnpj(f"{n}0000000000{n}"[:12]) for n in (1, 2, 3, 4))
PROVISORIO = (ABERTA,)


def emissao(
    corretora: str | None, premio: str, comissao: str | None = None, mes: date = ABERTA
) -> dict[str, Any]:
    nome = f"{APOLICE}-{corretora}-{premio}-{mes}"
    return linha_portal(nome, premio, str(mes), (1, 1), comissao, corretora)


def coletar(
    engine: Engine, time: Time, portal: Any, por_mes: dict[date, list[dict[str, Any]]],
    provisorios: tuple[date, ...] = PROVISORIO, resumo: dict[date, dict[str, Any]] | None = None,
) -> None:  # fmt: skip
    """Uma coleta em um dia novo, que precisa terminar bem."""
    outro_dia(engine)
    # a posição também envelhece: o relógio do WSL recua ~1 s e a coleta nova pareceria mais antiga
    sql(engine, "UPDATE justos_renda_importacoes SET gerado_em=gerado_em-interval '2 days'")
    portal(
        [
            extrato(
                m,
                bruto(
                    f"{m:%Y-%m}",
                    por_mes.get(m, []),
                    provisorio=m in provisorios,
                    **(resumo or {}).get(m, {}),
                ),
            )
            for m in meses_ate(datetime.now(FUSO).date())
        ]
    )
    assert coleta.rodar(engine, time.tenant) is True


def guardado(
    engine: Engine, time: Time, mes: date
) -> dict[str | None, tuple[int, int, int | None]]:
    linhas = sql(
        engine,
        "SELECT documento,premio_centavos,quantidade,comissao_centavos FROM justos_corretoras"
        " WHERE tenant_id=:t AND competencia=:m",
        t=time.tenant,
        m=mes,
    )
    dados = {r[0]: (r[1], r[2], r[3]) for r in linhas}
    assert len(dados) == len(linhas)
    return dados


def cadastrar(engine: Engine, time: Time, documento: str, quem: str = "davi") -> UUID:
    with engine.begin() as conn:
        return inserir_corretor(
            conn, time.tenant, time.ids[quem], documento, tipo="pj", documento=documento
        )


def ler(time: Time, quem: str, rota: str = "", mes: date = ABERTA, periodo: str = "mes") -> Any:
    return time.cliente(quem).get(
        f"/justos/corretoras{rota}", params={"competencia": str(mes), "periodo": periodo}
    )


def test_ranking_nao_vinculadas_e_religacao(
    time_a: Time, owner_engine: Engine, portal: Any, capsys: Any
) -> None:
    configurar(time_a)
    a, b = (cadastrar(owner_engine, time_a, d) for d in (A, B))
    coletar(
        owner_engine,
        time_a,
        portal,
        {
            ABERTA: [emissao(A, "10.00"), emissao(B, "30.00"), emissao(C, "20.00"),
                     emissao("pf", "5.00")],
            FECHADA: [emissao(A, "100.00", "5.00", FECHADA)],
        },
    )  # fmt: skip
    r = ler(time_a, "editor").json()
    assert [(i["posicao"], i["corretor_id"], i["premio_centavos"]) for i in r["itens"]] == [
        (1, str(b), 3000),
        (2, str(a), 1000),
    ]
    assert r["comissao_visivel"] is True and r["competencias_sem_detalhe"] == []
    assert r["comissao_vazia"] == [{"competencia": str(ABERTA), "motivo": "provisoria"}]
    soltas = ler(time_a, "editor", "/nao-vinculadas").json()["itens"]
    assert [(i["documento"], i["premio_centavos"], i["quantidade"]) for i in soltas] == [
        (C, 2000, 1),
        (None, 500, 1),
    ]
    if FECHADA.year == ABERTA.year:
        ano = ler(time_a, "editor", periodo="ano").json()["itens"]
        assert [(i["corretor_id"], i["premio_centavos"], i["comissao_centavos"]) for i in ano] == [
            (str(a), 11000, 500),
            (str(b), 3000, None),
        ]
    # cadastro novo religa na leitura, sem nova coleta
    c = cadastrar(owner_engine, time_a, C)
    assert str(c) in [i["corretor_id"] for i in ler(time_a, "editor").json()["itens"]]
    restantes = ler(time_a, "editor", "/nao-vinculadas").json()["itens"]
    assert [i["documento"] for i in restantes] == [None]
    banco = str(sql(owner_engine, "SELECT to_jsonb(j) FROM justos_corretoras j"))
    saida = capsys.readouterr()
    for texto in (banco, saida.out, saida.err):
        assert APOLICE not in texto
    assert A not in saida.out + saida.err


def test_comercial_so_a_propria_carteira_e_sem_comissao(
    time_a: Time, app_engine: Engine, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    propria = cadastrar(owner_engine, time_a, A)
    alheia = cadastrar(owner_engine, time_a, B, "lia")
    linhas = [emissao(A, "10.00", "1.00"), emissao(B, "30.00", "3.00"), emissao(C, "9.00", "1.00"),
              emissao("pf", "5.00", "1.00")]  # fmt: skip
    coletar(owner_engine, time_a, portal, {ABERTA: linhas}, ())
    r = ler(time_a, "davi")
    assert [(i["posicao"], i["corretor_id"]) for i in r.json()["itens"]] == [(1, str(propria))]
    assert r.json()["comissao_visivel"] is False and r.json()["comissao_vazia"] == []
    assert "total_centavos" not in r.json() and "total_quantidade" not in r.json()
    assert "participacao_bp" not in r.json()["itens"][0]
    assert "comissao_centavos" not in r.json()["itens"][0]
    assert {i["regra"] for i in r.json()["insights"]} <= {"a", "e"}
    for revelador in (B, C, str(alheia), "3000"):
        assert revelador not in r.text
    assert ler(time_a, "davi", "/nao-vinculadas").status_code == 403
    # a gestão sem edição de Metas vê todas, sem comissão; sem acesso às Metas, nada
    lia = ler(time_a, "lia").json()["itens"]
    assert [i["premio_centavos"] for i in lia] == [3000, 1000]
    assert all("comissao_centavos" not in i for i in lia)
    soltas = ler(time_a, "lia", "/nao-vinculadas").json()["itens"]
    assert all("comissao_centavos" not in i for i in soltas)
    assert ler(time_a, "gestor").status_code == 403
    assert [i["comissao_centavos"] for i in ler(time_a, "editor").json()["itens"]] == [300, 100]
    # a RLS segura a consulta direta
    token = criar_sessao(owner_engine, time_a.tenant, time_a.ids["davi"])
    with app_engine.begin() as conn:
        contexto(conn, time_a.tenant, token)
        vistos = conn.execute(text("SELECT documento FROM justos_corretoras")).scalars()
        assert list(vistos) == [A]


def test_isolamento_e_grants(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine, portal: Any
) -> None:
    for time, premio in ((time_a, "10.00"), (time_b, "20.00")):
        configurar(time)
        cadastrar(owner_engine, time, A)
        coletar(owner_engine, time, portal, {ABERTA: [emissao(A, premio)]})
    assert guardado(owner_engine, time_a, ABERTA) == {A: (1000, 1, None)}
    for time, centavos in ((time_a, 1000), (time_b, 2000)):
        itens = ler(time, "editor").json()["itens"]
        assert [i["premio_centavos"] for i in itens] == [centavos]
        token = criar_sessao(owner_engine, time.tenant, time.ids["editor"])
        with app_engine.begin() as conn:
            contexto(conn, time.tenant, token)
            for tabela in ("justos_corretoras", "justos_corretoras_meses"):
                donos = conn.execute(text(f"SELECT DISTINCT tenant_id FROM {tabela}")).scalars()
                assert list(donos) == [time.tenant]
    grants = sql(
        owner_engine,
        """SELECT t,p FROM unnest(ARRAY['justos_corretoras','justos_corretoras_meses']) t,
        unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) p
        WHERE has_table_privilege('crm_app',t,p)""",
    )
    assert {g.p for g in grants} == {"SELECT"}
    with pytest.raises(DBAPIError, match="permission denied"), app_engine.begin() as conn:
        conn.execute(text("DELETE FROM justos_corretoras"))


def test_coleta_repetida_e_mes_aberto_atualiza(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    for _ in range(2):
        coletar(owner_engine, time_a, portal, {ABERTA: [emissao(A, "10.00")]})
        assert guardado(owner_engine, time_a, ABERTA) == {A: (1000, 1, None)}
    coletar(owner_engine, time_a, portal, {ABERTA: [emissao(B, "20.00")]})
    assert guardado(owner_engine, time_a, ABERTA) == {B: (2000, 1, None)}


def test_divergencia_nao_grava_corretora_e_a_total_segue(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    configurar(time_a)
    coletar(owner_engine, time_a, portal, {ABERTA: [emissao(A, "10.00")]})

    def com_diferenca(extratos: Any, apuracao: Any) -> Any:
        """Um centavo a mais em uma emissão da divisão; o total conferido fica certo."""
        primeira, *resto = apuracao.emissoes
        errada = replace(primeira, centavos=primeira.centavos + 1)
        return detalhar(extratos, replace(apuracao, emissoes=[errada, *resto]))

    monkeypatch.setattr(coleta, "detalhar", com_diferenca)
    duas = {ABERTA: [emissao(A, "10.00"), emissao(B, "20.00")]}
    coletar(owner_engine, time_a, portal, duas)
    monkeypatch.setattr(coleta, "detalhar", detalhar)
    assert guardado(owner_engine, time_a, ABERTA) == {A: (1000, 1, None)}  # fica o anterior
    motivo = f"A soma das corretoras não bate com o total conferido em {ABERTA:%Y-%m}."
    estado = time_a.cliente("editor").get("/justos/coleta").json()
    assert estado["corretoras_falha"] == motivo and estado["falha"] is None
    assert portal.avisos == [("justos_corretoras", motivo)]
    [vigente] = [p for p in posicoes(owner_engine, time_a.tenant) if p.ativa]
    assert vigente.payload["months"][-1]["premium_cents"] == 3000
    # linha sem corretora: mesma regra
    coletar(owner_engine, time_a, portal, {ABERTA: [emissao(None, "30.00")]})
    assert guardado(owner_engine, time_a, ABERTA) == {A: (1000, 1, None)}
    coletar(owner_engine, time_a, portal, {ABERTA: [emissao(B, "20.00")]})
    estado = time_a.cliente("editor").get("/justos/coleta").json()
    assert estado["corretoras_falha"] is None


def test_erro_de_banco_no_detalhe_nao_derruba_a_total(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    configurar(time_a)

    def quebrar(db: Any, *_: Any) -> None:
        db.execute(text("SELECT 1/0"))

    monkeypatch.setattr(coleta, "gravar_detalhes", quebrar)
    coletar(owner_engine, time_a, portal, {ABERTA: [emissao(A, "10.00")]})
    assert len(posicoes(owner_engine, time_a.tenant)) == 1
    assert guardado(owner_engine, time_a, ABERTA) == {}
    assert sql(owner_engine, "SELECT corretoras_falha FROM justos_coleta_config")[0][0] == (
        "falha_banco"
    )


def test_mes_fechado_sem_oficial_grava_uma_vez(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    # o portal ainda não tinha a comissão: ela entra depois, uma vez, com a mesma produção
    coletar(
        owner_engine,
        time_a,
        portal,
        {FECHADA: [emissao(A, "10.00", None, FECHADA)]},
        (FECHADA, ABERTA),
    )
    assert guardado(owner_engine, time_a, FECHADA) == {A: (1000, 1, None)}
    for premio, comissao, esperado in (
        ("99.00", "9.00", None),
        ("10.00", "1.00", 100),
        ("10.00", "2.00", 100),
    ):
        coletar(owner_engine, time_a, portal, {FECHADA: [emissao(A, premio, comissao, FECHADA)]})
        assert guardado(owner_engine, time_a, FECHADA) == {A: (1000, 1, esperado)}


def test_mes_fechado_sem_oficial_troca_o_gravado_ainda_aberto(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    configurar(time_a)
    with monkeypatch.context() as antes:
        antes.setattr(coleta, "abertura_justos", lambda *_: FECHADA)  # o mês ainda estava aberto
        coletar(owner_engine, time_a, portal, {FECHADA: [emissao(A, "10.00", "1.00", FECHADA)]})
    assert guardado(owner_engine, time_a, FECHADA) == {A: (1000, 1, 100)}
    for premio in ("30.00", "99.00"):  # a primeira com o mês fechado vale; a segunda não muda
        coletar(owner_engine, time_a, portal, {FECHADA: [emissao(B, premio, "3.00", FECHADA)]})
        assert guardado(owner_engine, time_a, FECHADA) == {B: (3000, 1, 300)}


def oficial_fechada(engine: Engine, time: Time, comissao: int = 250) -> None:
    """FECHADA oficial com prêmio 50,00 e a comissão dada; coleta configurada."""
    pacote = montar({FECHADA: 5000, ABERTA: 100})
    pacote["months"][0]["commission_panel_cents"] = comissao
    ident = publicada(time.cliente("editor"), time, pacote)
    oficializar(engine, time, ident, FECHADA)
    configurar(time)


def motivo_comissao(time: Time) -> list[str]:
    r = ler(time, "editor", mes=FECHADA).json()
    return [c["motivo"] for c in r["comissao_vazia"]]


def test_comissao_que_fecha_diferente_da_oficial_vira_diverge(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    oficial_fechada(owner_engine, time_a)
    for comissao, provisorios, motivos, gravada in (
        (None, (FECHADA, ABERTA), ["provisoria"], None),
        ("3.00", PROVISORIO, ["diverge"], None),
        (None, (FECHADA, ABERTA), ["diverge"], None),
        ("2.50", PROVISORIO, [], 250),
    ):
        linhas = {FECHADA: [emissao(A, "50.00", comissao, FECHADA)]}
        coletar(owner_engine, time_a, portal, linhas, provisorios)
        assert motivo_comissao(time_a) == motivos
        assert guardado(owner_engine, time_a, FECHADA) == {A: (5000, 1, gravada)}


@pytest.mark.parametrize(("nova", "gravada"), [("2.50", 250), ("3.00", None)])
def test_comissao_gravada_diferente_da_oficial_sai(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch,
    nova: str, gravada: int | None,
) -> None:  # fmt: skip
    oficial_fechada(owner_engine, time_a)
    with monkeypatch.context() as antes:
        antes.setattr(coleta, "abertura_justos", lambda *_: FECHADA)
        coletar(owner_engine, time_a, portal, {FECHADA: [emissao(A, "50.00", "1.00", FECHADA)]})
    assert guardado(owner_engine, time_a, FECHADA) == {A: (5000, 1, 100)}
    coletar(owner_engine, time_a, portal, {FECHADA: [emissao(A, "50.00", nova, FECHADA)]})
    assert guardado(owner_engine, time_a, FECHADA) == {A: (5000, 1, gravada)}
    assert motivo_comissao(time_a) == ([] if gravada else ["diverge"])


def test_mes_que_nao_soma_o_oficial_fica_registrado_e_avisa_uma_vez(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    oficial_fechada(owner_engine, time_a)
    enviados: list[str] = []
    monkeypatch.setattr(coleta, "avisar", avisos.avisar)
    monkeypatch.setattr(avisos, "configuracao", lambda: ("ficticio", "ficticio"))

    def enviar(texto: str, _: Any = None) -> bool:
        enviados.append(texto)
        return True

    monkeypatch.setattr(avisos, "enviar", enviar)
    texto = f"A soma das corretoras não bate com o total oficial do mês fechado em {FECHADA:%Y-%m}."
    for _ in range(2):
        coletar(owner_engine, time_a, portal, {FECHADA: [emissao(A, "60.00", "3.00", FECHADA)]})
        assert guardado(owner_engine, time_a, FECHADA) == {}
        estado = time_a.cliente("editor").get("/justos/coleta").json()
        assert estado["corretoras_falha"] == texto and estado["falha"] is None
        sql(owner_engine, "UPDATE robo_avisos SET enviado_em=enviado_em-interval '2 days'")
    assert len(enviados) == 1 and texto in enviados[0]
    # outro titular começa sem o motivo do anterior
    assert configurar(time_a, "davi").json()["corretoras_falha"] is None


def test_mais_de_um_mes_fora_do_oficial_cabe_no_motivo(time_a: Time, owner_engine: Engine) -> None:
    configurar(time_a)
    sql(
        owner_engine,
        "UPDATE justos_coleta_config SET corretoras_falha=:f",
        f=" ".join(["corretoras_fora_do_oficial", *(f"2026-{m:02}" for m in range(1, 12))]),
    )
    estado = time_a.cliente("editor").get("/justos/coleta").json()
    assert estado["corretoras_falha"].endswith(
        "em 2026-01, 2026-02, 2026-03, 2026-04, 2026-05,"
        " 2026-06, 2026-07, 2026-08, 2026-09, 2026-10, 2026-11."
    )


def test_mes_fechado_segue_o_total_oficial(time_a: Time, owner_engine: Engine, portal: Any) -> None:
    oficial_fechada(owner_engine, time_a)
    # sobra de quando estava aberto, que não soma o oficial
    sql(
        owner_engine,
        "INSERT INTO justos_corretoras_meses(tenant_id,competencia) VALUES(:t,:m)",
        t=time_a.tenant,
        m=FECHADA,
    )

    def fechado(premio: str, comissao: str) -> Any:
        coletar(owner_engine, time_a, portal, {FECHADA: [emissao(A, premio, comissao, FECHADA)]})
        return guardado(owner_engine, time_a, FECHADA)

    assert fechado("60.00", "3.00") == {}
    r = ler(time_a, "editor", mes=FECHADA).json()
    assert r["competencias_sem_detalhe"] == [str(FECHADA)]
    assert fechado("50.00", "3.00") == {A: (5000, 1, None)}  # comissão não é a oficial
    r = ler(time_a, "editor", mes=FECHADA).json()
    assert r["comissao_vazia"] == [{"competencia": str(FECHADA), "motivo": "diverge"}]
    assert fechado("50.00", "2.50") == {A: (5000, 1, 250)}
    assert fechado("60.00", "3.00") == {A: (5000, 1, 250)}


def test_migracao_desce_e_sobe(
    time_a: Time, owner_engine: Engine, portal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def alembic(*args: str, recusa: str = "") -> None:
        raiz = Path(__file__).resolve().parents[1]
        r = subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)
        assert (r.returncode != 0) is bool(recusa) and recusa in r.stderr, r.stderr

    def configurar_sql() -> str:
        consulta = "SELECT prosrc FROM pg_proc WHERE proname='justos_coleta_configurar'"
        return str(sql(owner_engine, consulta)[0][0])

    configurar(time_a)
    coletar(owner_engine, time_a, portal, {ABERTA: [emissao(A, "10.00")]})
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    sql(owner_engine, "DELETE FROM justos_apolices")  # senão a 0090 recusa antes
    sql(owner_engine, "DELETE FROM justos_provas")  # e a 0102 antes dela
    alembic("downgrade", "0087", recusa="0088 recusado")
    assert guardado(owner_engine, time_a, ABERTA) == {A: (1000, 1, None)}
    nova = configurar_sql()
    monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
    try:
        alembic("downgrade", "0087")
        assert configurar_sql() == nova.replace(", corretoras_falha = NULL", "") != nova
        assert sql(owner_engine, "SELECT to_regclass('justos_corretoras')")[0][0] is None
        assert len(posicoes(owner_engine, time_a.tenant)) == 1
    finally:
        alembic("upgrade", "head")
    assert guardado(owner_engine, time_a, ABERTA) == {}
    coletar(owner_engine, time_a, portal, {ABERTA: [emissao(A, "10.00")]})
    assert guardado(owner_engine, time_a, ABERTA) == {A: (1000, 1, None)}


JAN, FEV, MAR, ABR = (date(2026, mes, 1) for mes in range(1, 5))


def gravar_ranking(
    engine: Engine, time: Time, abertura: date, meses: dict[date, list[tuple[str | None, int]]]
) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO justos_fechamentos(tenant_id,aberta_desde) VALUES(:t,:m)"),
            {"t": time.tenant, "m": abertura},
        )
        for mes, linhas in meses.items():
            conn.execute(
                text("INSERT INTO justos_corretoras_meses(tenant_id,competencia) VALUES(:t,:m)"),
                {"t": time.tenant, "m": mes},
            )
            for documento, premio in linhas:
                conn.execute(
                    text("""INSERT INTO justos_corretoras
                        (tenant_id,competencia,documento,premio_centavos,quantidade,comissao_centavos)
                        VALUES(:t,:m,:doc,:p,:q,100)"""),
                    {
                        "t": time.tenant,
                        "m": mes,
                        "doc": documento,
                        "p": premio,
                        "q": int(premio > 0),
                    },
                )


def test_ranking_participacao_e_total_do_mes_e_ano(time_a: Time, owner_engine: Engine) -> None:
    cadastrar(owner_engine, time_a, A)
    cadastrar(owner_engine, time_a, B)
    gravar_ranking(
        owner_engine,
        time_a,
        ABR,
        {JAN: [(A, 100), (B, 200)], FEV: [(C, 300), (None, 400), (A, 100)]},
    )
    janeiro = ler(time_a, "editor", mes=JAN).json()
    assert [i["participacao_bp"] for i in janeiro["itens"]] == [6667, 3333]
    assert all(i.get("situacao") is None for i in janeiro["itens"])
    for periodo, esperado, quantidade in (("mes", 800, 3), ("ano", 1100, 5)):
        ranking = ler(time_a, "editor", mes=FEV, periodo=periodo).json()
        soltas = ler(time_a, "editor", "/nao-vinculadas", mes=FEV, periodo=periodo).json()
        itens = ranking["itens"] + soltas["itens"]
        assert ranking["total_centavos"] == sum(i["premio_centavos"] for i in itens) == esperado
        assert ranking["total_quantidade"] == sum(i["quantidade"] for i in itens) == quantidade
        assert {i["situacao"] for i in ranking["itens"]} == {"cresceu", "parou"}
        assert ranking["mes_atual"] == str(FEV) and ranking["mes_base"] == str(JAN)


def test_ranking_mes_anterior_aberto_e_ano_com_lacuna(time_a: Time, owner_engine: Engine) -> None:
    cadastrar(owner_engine, time_a, A)
    cadastrar(owner_engine, time_a, B)
    gravar_ranking(owner_engine, time_a, MAR, {FEV: [(A, 200)], MAR: [(B, 100)], ABR: [(B, 300)]})
    fevereiro = ler(time_a, "editor", mes=FEV).json()
    assert fevereiro["itens"][0]["situacao"] == "indisponivel"
    assert fevereiro["itens"][0]["variacao_bp"] is None
    assert "e" in {i["regra"] for i in fevereiro["insights"]}
    for escolhido in (MAR, ABR):
        aberto = ler(time_a, "editor", mes=escolhido).json()
        assert aberto["fechado"] is False
        assert aberto["mes_atual"] == str(FEV) and aberto["mes_base"] == str(JAN)
        assert all(i.get("situacao") is None for i in aberto["itens"])
    ano = ler(time_a, "editor", mes=ABR, periodo="ano").json()
    assert ano["competencias_sem_detalhe"] == [str(JAN)]
    assert not ano["insights"]
    assert all(i.get("situacao") is None for i in ano["itens"])


def test_ranking_comercial_so_compara_e_lista_a_carteira(
    time_a: Time, owner_engine: Engine
) -> None:
    propria = cadastrar(owner_engine, time_a, A)
    alheia = cadastrar(owner_engine, time_a, B, "lia")
    sem_producao = cadastrar(owner_engine, time_a, C)
    gravar_ranking(owner_engine, time_a, MAR, {JAN: [(A, 10), (B, 900000)], FEV: [(A, 20)]})
    comercial = ler(time_a, "davi", mes=FEV)
    assert comercial.status_code == 200
    ranking = comercial.json()
    assert [i["corretor_id"] for i in ranking["itens"]] == [str(propria)]
    assert ranking["itens"][0]["anterior_premio_centavos"] == 10
    assert ranking["itens"][0]["variacao_bp"] == 10000
    assert [i["corretor_id"] for i in ranking["sem_producao"]] == [str(sem_producao)]
    assert str(JAN) not in ranking["sem_producao_meses_faltantes"]
    assert str(MAR) in ranking["sem_producao_meses_faltantes"]
    assert [i["regra"] for i in ranking["insights"]] == ["a"]
    assert str(alheia) not in comercial.text and "900000" not in comercial.text


def test_ranking_sem_nenhum_detalhe_omite_a_lista_sem_producao(
    time_a: Time, owner_engine: Engine
) -> None:
    cadastrar(owner_engine, time_a, A)
    for quem in ("davi", "lia"):
        resposta = ler(time_a, quem, mes=FEV)
        assert resposta.status_code == 200
        assert "sem_producao" not in resposta.json()


def test_ficha_mensal_com_lacuna_comissao_e_isolamento(
    time_a: Time, time_b: Time, owner_engine: Engine
) -> None:
    propria = cadastrar(owner_engine, time_a, A)
    alheia = cadastrar(owner_engine, time_a, B, "lia")
    outro_tenant = cadastrar(owner_engine, time_b, A)
    gravar_ranking(owner_engine, time_a, MAR, {JAN: [(A, 200)], MAR: [(B, 500)]})
    gravar_ranking(owner_engine, time_b, ABR, {JAN: [(A, 600)], MAR: [(A, 800)]})

    resposta = ler(time_a, "editor", f"/{propria}/meses", mes=MAR)
    assert resposta.status_code == 200
    assert resposta.json() == [
        dict(
            competencia=str(JAN),
            premio_centavos=200,
            quantidade=1,
            situacao_mes="ok",
            fechado=True,
            comissao_centavos=100,
        ),
        dict(
            competencia=str(FEV),
            premio_centavos=None,
            quantidade=None,
            situacao_mes="sem_detalhe",
            fechado=True,
            comissao_centavos=None,
        ),
        dict(
            competencia=str(MAR),
            premio_centavos=0,
            quantidade=0,
            situacao_mes="ok",
            fechado=False,
            comissao_centavos=None,
        ),
    ]
    for quem in ("lia", "davi"):
        ficha = ler(time_a, quem, f"/{propria}/meses", mes=MAR).json()
        assert [i["premio_centavos"] for i in ficha] == [200, None, 0]
        assert all("comissao_centavos" not in i for i in ficha)

    terceiro = ler(time_b, "editor", f"/{outro_tenant}/meses", mes=MAR).json()
    assert [i["premio_centavos"] for i in terceiro] == [600, None, 800]
    assert terceiro[-1]["fechado"] is True
    assert ler(time_a, "editor", "/nao-vinculadas", mes=MAR).status_code == 200
    for corretor in (UUID(int=0), alheia, outro_tenant):
        resposta = ler(time_a, "davi", f"/{corretor}/meses", mes=MAR)
        assert resposta.status_code == 404
        assert resposta.json() == {"detail": "Corretora não encontrada"}


def test_quem_so_tem_parcela_antiga_parou_tambem_para_gestor_sem_metas(
    time_a: Time, owner_engine: Engine
) -> None:
    cadastrar(owner_engine, time_a, A)
    cadastrar(owner_engine, time_a, B)
    gravar_ranking(owner_engine, time_a, MAR, {JAN: [(A, 200), (B, 100)], FEV: [(A, 0), (B, 100)]})
    r = ler(time_a, "lia", mes=FEV).json()
    assert [(i["premio_centavos"], i["situacao"]) for i in r["itens"]] == [
        (100, "cresceu"),
        (0, "parou"),
    ]
    assert "1 corretora parou" in {i["regra"]: i["texto"] for i in r["insights"]}["b"]
    assert all("comissao_centavos" not in i for i in r["itens"])


def gravar_apolices(
    engine: Engine, time: Time, linhas: list[tuple[str | None, date, int, dict[date, int]]],
    situacao: str | None = None,
) -> None:  # fmt: skip
    """Uma apólice por linha: corretora, emissão, emitida e o que foi cancelado em cada dia."""
    with engine.begin() as conn:
        for corretora, dia, emitida, movimentos in linhas:
            chave = {"t": time.tenant, "c": uuid4().hex * 2}
            conn.execute(
                text("""INSERT INTO justos_apolices(tenant_id,codigo,anual,emissao,
                    parcelas_originais,emitido_centavos,vista_em,conferida_em,a_conferir,corretora)
                    VALUES(:t,:c,true,:d,10,:e,now(),now(),:s,:co)"""),
                chave | {"d": dia, "e": emitida, "s": situacao, "co": corretora},
            )
            for quando, centavos in movimentos.items():
                conn.execute(
                    text("INSERT INTO justos_apolices_movimentos VALUES(:t,:c,:d,:v)"),
                    chave | {"d": quando, "v": centavos},
                )


def tres(valores: dict[str, Any]) -> tuple[int, int, int]:
    emitida, cancelada, liquida = (
        valores[f"{n}_centavos"] for n in ("emitida", "cancelada", "liquida")
    )
    assert emitida - cancelada == liquida
    return emitida, cancelada, liquida


def test_soma_das_corretoras_fecha_com_os_cancelamentos(time_a: Time, owner_engine: Engine) -> None:
    a, b, anonima = (cadastrar(owner_engine, time_a, d) for d in (A, B, D))
    sql(owner_engine, "UPDATE corretores SET anonimizado_em=now() WHERE id=:i", i=anonima)
    gravar_ranking(owner_engine, time_a, ABR, {JAN: [(A, 999)], FEV: [(A, 1)], MAR: []})
    gravar_apolices(
        owner_engine,
        time_a,
        [
            (A, JAN, 10001, {MAR: 3333}),
            (B, JAN, 20003, {FEV: 5000, MAR: -5000}),
            (B, FEV, 700, {FEV: 101}),
            (C, JAN, 407, {FEV: 7}),
            (D, FEV, 509, {FEV: 509}),
            ("pf", MAR, 611, {MAR: 11}),
            (None, FEV, 713, {MAR: 13}),
        ],
    )
    gravar_apolices(owner_engine, time_a, [(A, FEV, 5000, {MAR: 5000})], "fora_do_extrato")
    r = time_a.cliente("editor").get("/justos/cancelamentos", params={"ano": 2026}).json()
    oficial = {m["competencia"]: tres(m) for m in r["meses"]}
    for mes, periodo, esperado in (
        *((m, "mes", oficial[str(m)]) for m in (JAN, FEV, MAR)),
        (MAR, "ano", tres(r)),
    ):
        ranking = ler(time_a, "editor", mes=mes, periodo=periodo).json()
        partes = [tres(i["apolices"]) for i in ranking["itens"]]
        partes.append(tres(ranking["apolices_sem_corretora"]))
        assert tuple(map(sum, zip(*partes, strict=True))) == esperado
        assert tres(ranking["apolices_total"]) == esperado
    itens = {i["corretor_id"]: i for i in ler(time_a, "editor", mes=MAR).json()["itens"]}
    # cancelou em março o que emitiu em janeiro: sem emitida não há percentual, e a líquida é menor
    assert itens[str(a)]["apolices"] == {
        "emitida_centavos": 0,
        "cancelada_centavos": 3333,
        "liquida_centavos": -3333,
        "cancelado_bp": None,
    }
    assert itens[str(a)]["premio_centavos"] == 0
    assert tres(itens[str(b)]["apolices"]) == (0, -5000, 5000)  # reativada
    fevereiro = ler(time_a, "editor", mes=FEV).json()
    assert tres(fevereiro["apolices_sem_corretora"]) == (1222, 516, 706)
    # a ficha repete o ranking, no mês e no ano
    ficha = ler(time_a, "editor", f"/{b}/meses", mes=MAR).json()
    assert [tres(m["apolices"]) for m in ficha] == [
        (20003, 0, 20003), (700, 5101, -4401), (0, -5000, 5000)
    ]  # fmt: skip
    ano = ler(time_a, "editor", mes=MAR, periodo="ano").json()["itens"]
    [do_ano] = [i["apolices"] for i in ano if i["corretor_id"] == str(b)]
    assert ficha[-1]["apolices_ano"] == do_ano and do_ano["cancelado_bp"] == 49
    assert ficha[1]["apolices"]["cancelado_bp"] == 72871  # passa de 100%
    textos = {i["regra"]: i["texto"] for i in ler(time_a, "editor", mes=MAR).json()["insights"]}
    assert "02/2026 a 03/2026: o cancelamento aumentou em 1 corretora" in textos["g"]


def test_so_quem_ve_cancelamento_recebe_os_valores(
    time_a: Time, time_b: Time, owner_engine: Engine
) -> None:
    a = cadastrar(owner_engine, time_a, A)
    b = cadastrar(owner_engine, time_b, A)
    gravar_ranking(owner_engine, time_a, MAR, {JAN: [(A, 100)], FEV: [(A, 100)]})
    gravar_ranking(owner_engine, time_b, MAR, {JAN: [(A, 100)], FEV: [(A, 100)]})
    gravar_apolices(
        owner_engine, time_a, [(A, FEV, 81234, {FEV: 71234}), (None, FEV, 61234, {FEV: 1})]
    )

    def recebe(time: Time, quem: str, corretor: UUID) -> bool:
        respostas = [
            ler(time, quem, mes=FEV),
            ler(time, quem, mes=FEV, periodo="ano"),
            ler(time, quem, f"/{corretor}/meses", mes=FEV),
        ]
        assert all(r.status_code == 200 for r in respostas)
        tem = {"apolices" in r.text for r in respostas}
        assert len(tem) == 1
        if tem == {False}:
            for r in respostas:
                assert all(v not in r.text for v in ("81234", "71234", "61234", "ancelamento"))
        return tem.pop()

    def titular(quem: str) -> None:
        pacote = montar({ABERTA: 100})
        r = importar(time_a.cliente("editor"), time_a, pacote, quem)
        assert r.status_code == 200, r.text

    assert recebe(time_a, "editor", a) is True
    # gestor sem edição de Metas, comercial da carteira e outro inquilino
    assert [recebe(time_a, q, a) for q in ("lia", "davi")] == [False, False]
    assert recebe(time_b, "editor", b) is False
    assert ler(time_a, "gestor", mes=FEV).status_code == 403
    titular("lia")
    assert recebe(time_a, "lia", a) is True
    assert "comissao_centavos" not in ler(time_a, "lia", mes=FEV).text


def test_comercial_titular_nao_recebe_por_corretora(time_a: Time, owner_engine: Engine) -> None:
    a = cadastrar(owner_engine, time_a, A)
    gravar_ranking(owner_engine, time_a, MAR, {FEV: [(A, 100)]})
    gravar_apolices(owner_engine, time_a, [(A, FEV, 81234, {FEV: 71234})])
    r = importar(time_a.cliente("editor"), time_a, montar({ABERTA: 100}), "davi")
    assert r.status_code == 200, r.text
    assert "71234" in time_a.cliente("davi").get("/justos/cancelamentos?ano=2026").text
    for rota in ("", f"/{a}/meses"):
        r = ler(time_a, "davi", rota, mes=FEV)
        assert r.status_code == 200
        assert "apolices" not in r.text and "71234" not in r.text


def test_mes_fechado_mantem_a_corretora_e_nao_mistura_com_o_premio(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    a, b = (cadastrar(owner_engine, time_a, d) for d in (A, B))

    def anual(corretora: str, parcelas: int, lista: Any = VIGENTE) -> Any:
        linhas = pagas(APOLICE, "100.00", str(FECHADA), parcelas, corretora=corretora)
        if lista is VIGENTE:
            linhas = linhas[:1]
        return coletar_anual(owner_engine, time_a, portal, parcelas, lista, FECHADA, linhas)

    def valores(mes: date) -> dict[str, tuple[int, int, int]]:
        r = ler(time_a, "editor", mes=mes).json()
        assert tres(r["apolices_sem_corretora"]) == (0, 0, 0)
        return {i["corretor_id"]: tres(i["apolices"]) for i in r["itens"]}

    def corretoras() -> list[str | None]:
        return [r[0] for r in sql(owner_engine, "SELECT corretora FROM justos_apolices")]

    configurar(time_a)
    p = anual(A, 10)
    publicar(time_a, p)
    oficializar(owner_engine, time_a, p.id, FECHADA)
    assert valores(FECHADA) == {str(a): (100000, 0, 100000)}
    premio = ler(time_a, "editor", mes=FECHADA).json()["itens"][0]["premio_centavos"]
    # cancelou depois do fechamento, e o portal ainda trocou a corretora
    anual(B, 3, CANCELADA)
    assert corretoras() == [A]
    assert valores(FECHADA)[str(a)] == (100000, 0, 100000)
    assert valores(ABERTA)[str(a)] == (0, 70000, -70000)
    for mes in (FECHADA, ABERTA):
        assert valores(mes).get(str(b), (0, 0, 0)) == (0, 0, 0)
    [item] = [
        i for i in ler(time_a, "editor", mes=FECHADA).json()["itens"] if i["corretor_id"] == str(a)
    ]
    assert item["premio_centavos"] == premio  # o prêmio congelado não muda com a apólice
    anual(B, 10)  # reativada: zera
    assert valores(ABERTA).get(str(a), (0, 0, 0)) == (0, 0, 0)
    # guardada antes da coluna: a coleta seguinte preenche, também em mês fechado
    sql(owner_engine, "UPDATE justos_apolices SET corretora=NULL")
    anual(B, 10)
    assert corretoras() == [B]


def test_mes_aberto_usa_a_ultima_corretora_lida(
    time_a: Time, owner_engine: Engine, portal: Any
) -> None:
    configurar(time_a)
    # sem corretora no portal, fica a última que ele informou
    for lida, guardada in ((A, A), (B, B), (None, B), ("pf", "pf")):
        linhas = [linha_portal(APOLICE, "100.00", str(ABERTA), (1, 10), None, lida)]
        coletar_anual(owner_engine, time_a, portal, 10, VIGENTE, ABERTA, linhas)
        [(corretora,)] = sql(owner_engine, "SELECT corretora FROM justos_apolices")
        assert corretora == guardada


@pytest.mark.parametrize("errada", ["123", "PF", "12345678901", "1234567890123x"])
def test_corretora_da_apolice_so_aceita_cnpj_ou_pf(
    time_a: Time, owner_engine: Engine, errada: str
) -> None:
    with pytest.raises(DBAPIError, match="corretora_check"):
        gravar_apolices(owner_engine, time_a, [(errada, JAN, 1, {})])
