"""Aceite C5 (spec 021e): acumulado Bradesco pela coleta bi_xlsx. Só dados fictícios."""

# ruff: noqa: F811
import json
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from openpyxl import Workbook
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app import cli
from app.metas.motor import movimentos
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_metas_c1 import HOJE, Time, time_a, time_b  # noqa: F401

SEGMENTOS = ("auto", "residencial", "demais_re")


def sql(engine: Engine, consulta: str, **params: Any) -> list[Any]:
    with engine.begin() as conn:
        resultado = conn.execute(text(consulta), params)
        return list(resultado) if resultado.returns_rows else []


def vigencia(owner_engine: Engine, time: Time, desde: str = "2026-01-01") -> None:
    sql(
        owner_engine,
        """INSERT INTO metas_vigencias(tenant_id,tipo,usuario_id,seguradora_codigo,active_from,
        criado_por) VALUES (:t,'acumulado',:u,'bradesco',:d,:e)""",
        t=time.tenant,
        u=time.ids["lia"],
        d=date.fromisoformat(desde),
        e=time.ids["editor"],
    )


def vincular(time: Time, *args: str) -> int:
    return cli.main(
        ["metas-vinculo-bradesco", "--tenant", str(time.tenant), "--email", time.emails["lia"]]
        + list(args)
    )


def publicar(
    owner_engine: Engine,
    time: Time,
    referencia: str,
    valores: tuple[str, ...] = ("100", "50", "0"),
    total: str | None = None,
    confirmado: datetime | None = None,
) -> uuid.UUID:
    """Publicação bi_xlsx fictícia: substitui a ativa do mesmo corte, como producao_publicar."""
    ref = date.fromisoformat(referencia)
    with owner_engine.begin() as conn:
        conn.execute(
            text("""UPDATE importacoes_producao SET situacao='substituido'
            WHERE tenant_id=:t AND fonte='bi_xlsx' AND referencia=:r AND situacao='ativo'"""),
            {"t": time.tenant, "r": ref},
        )
        ident: uuid.UUID = conn.execute(
            text("""INSERT INTO importacoes_producao
            (tenant_id,fonte,referencia,situacao,importado_por,confirmado_em)
            VALUES (:t,'bi_xlsx',:r,'ativo',:u,coalesce(:c,clock_timestamp())) RETURNING id"""),
            {"t": time.tenant, "r": ref, "u": time.ids["gestor"], "c": confirmado},
        ).scalar_one()
        linhas = dict(zip(SEGMENTOS, valores, strict=False))
        linhas["total"] = total or str(sum(Decimal(v) for v in valores))
        for produto, valor in linhas.items():
            conn.execute(
                text("""INSERT INTO producao_grupo
                (tenant_id,importacao_id,produto,periodo,realizado)
                VALUES (:t,:i,CAST(:p AS produto_producao),'mes',CAST(:v AS numeric))"""),
                {"t": time.tenant, "i": ident, "p": produto, "v": valor},
            )
    return ident


def sinc(owner_engine: Engine, time: Time, ident: uuid.UUID, hoje: str) -> str:
    with owner_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(time.tenant)})
        return str(
            conn.scalar(
                text("SELECT metas_sincronizar_bradesco_em(:i, :h)"),
                {"i": ident, "h": date.fromisoformat(hoje)},
            )
        )


def acumulados(owner_engine: Engine, time: Time) -> dict[str, dict[str, int]]:
    return {
        str(r.data): r.produtos
        for r in sql(
            owner_engine,
            "SELECT data,produtos FROM metas_acumulados WHERE tenant_id=:t ORDER BY data",
            t=time.tenant,
        )
    }


def leitura(owner_engine: Engine, ident: uuid.UUID) -> tuple[str, str | None]:
    [r] = sql(
        owner_engine,
        "SELECT situacao,motivo FROM metas_leituras_coleta WHERE importacao_producao_id=:i",
        i=ident,
    )
    return r.situacao, r.motivo


@pytest.fixture
def automatico(owner_engine: Engine, time_a: Time) -> Time:
    vigencia(owner_engine, time_a)
    assert vincular(time_a, "--automatico", "on") == 0
    return time_a


def test_modo_conferencia_reprocessamento_e_upload_manual(
    time_a: Time, owner_engine: Engine
) -> None:
    vigencia(owner_engine, time_a)
    assert vincular(time_a) == 0
    [vinc] = sql(owner_engine, "SELECT automatico FROM metas_coleta_vinculos")
    assert vinc.automatico is False  # começa em conferência
    imp = publicar(owner_engine, time_a, "2027-03-10", ("100.10", "50", "0.35"), "150.45")
    assert sinc(owner_engine, time_a, imp, "2027-03-10") == "conferencia"
    assert acumulados(owner_engine, time_a) == {}  # não conta no acumulado
    [conf] = sql(owner_engine, "SELECT produtos FROM metas_leituras_coleta")
    assert conf.produtos == {"auto": 10010, "residencial": 5000, "demais re": 35}

    assert vincular(time_a, "--automatico", "on") == 0
    for _ in range(2):  # reprocessamento idêntico não cria movimento
        assert sinc(owner_engine, time_a, imp, "2027-03-10") == "aplicada"
    assert acumulados(owner_engine, time_a) == {"2027-03-10": conf.produtos}
    assert len(sql(owner_engine, "SELECT 1 FROM metas_leituras_coleta")) == 1
    [acc] = sql(owner_engine, "SELECT origem,importacao_producao_id FROM metas_acumulados")
    assert (acc.origem, acc.importacao_producao_id) == ("coleta_bradesco", imp)
    auditoria = sql(
        owner_engine, "SELECT depois FROM auditoria_metas WHERE depois ? 'coleta_bradesco'"
    )
    assert [a.depois["coleta_bradesco"]["automatico"] for a in auditoria] == [False, True]

    # com a coleta automática ligada, o upload manual do Bradesco fica desligado
    lia = time_a.cliente("lia")
    corte = dict(seguradora="bradesco", data=str(HOJE), produtos={"Auto": "1"})
    assert lia.post("/metas/acumulados", json=corte).status_code == 409
    assert vincular(time_a, "--automatico", "off") == 0  # volta ao manual
    assert lia.post("/metas/acumulados", json=corte).status_code == 200


def test_revisao_fora_de_ordem_e_queda(automatico: Time, owner_engine: Engine) -> None:
    t = automatico
    a = publicar(owner_engine, t, "2027-03-10", ("100", "50", "0"))
    assert sinc(owner_engine, t, a, "2027-03-10") == "aplicada"
    b = publicar(owner_engine, t, "2027-03-10", ("80", "50", "0"))  # revisão do mesmo corte
    assert sinc(owner_engine, t, b, "2027-03-11") == "aplicada"
    # importação substituída (situacao <> 'ativo'): ignorada antes de qualquer regra, sem gravar
    assert sinc(owner_engine, t, a, "2027-03-11") == "ignorada"
    assert leitura(owner_engine, a) == ("aplicada", None)
    # revisão ativa com confirmado_em mais antigo que a aplicada: regra do confirmado_em
    [b_em] = sql(owner_engine, "SELECT confirmado_em FROM importacoes_producao WHERE id=:i", i=b)
    antiga = publicar(
        owner_engine, t, "2027-03-10", ("1", "1", "1"), confirmado=b_em.confirmado_em - timedelta(1)
    )
    assert sinc(owner_engine, t, antiga, "2027-03-11") == "ignorada"
    assert leitura(owner_engine, antiga) == ("ignorada", "revisao_antiga")
    assert acumulados(owner_engine, t)["2027-03-10"]["auto"] == 8000

    # queda do acumulado (estorno): o corte seguinte menor gera delta negativo visível
    c = publicar(owner_engine, t, "2027-03-12", ("-20", "50", "0"))
    assert sinc(owner_engine, t, c, "2027-03-12") == "aplicada"
    cortes = [(date.fromisoformat(d), p) for d, p in acumulados(owner_engine, t).items()]
    assert (date(2027, 3, 12), "auto", -10000, False) in movimentos(cortes)


def test_leitura_tardia_mes_fechado_e_virada(automatico: Time, owner_engine: Engine) -> None:
    t = automatico
    tardia = publicar(owner_engine, t, "2027-03-31", ("100", "0", "0"))
    assert sinc(owner_engine, t, tardia, "2027-04-01") == "aplicada"  # dia 1 aceita ontem
    abril = publicar(owner_engine, t, "2027-04-01", ("30", "0", "0"))
    assert sinc(owner_engine, t, abril, "2027-04-02") == "aplicada"
    # republicação retroativa de mês fechado: Produção publica, Metas só registra pendência
    retro = publicar(owner_engine, t, "2027-03-31", ("999", "0", "0"))
    assert sinc(owner_engine, t, retro, "2027-04-02") == "pendente"
    assert leitura(owner_engine, retro) == ("pendente", "competencia_fechada")
    assert acumulados(owner_engine, t) == {
        "2027-03-31": {"auto": 10000, "residencial": 0, "demais re": 0},
        "2027-04-01": {"auto": 3000, "residencial": 0, "demais re": 0},
    }
    # virada de mês: abril começa do próprio corte, sem herdar março
    abril_mov = movimentos([(date(2027, 4, 1), acumulados(owner_engine, t)["2027-04-01"])])
    assert (date(2027, 4, 1), "auto", 3000, False) in abril_mov
    futura = publicar(owner_engine, t, "2027-04-05", ("1", "0", "0"))
    assert sinc(owner_engine, t, futura, "2027-04-02") == "pendente"
    assert leitura(owner_engine, futura) == ("pendente", "referencia_futura")


def test_falhas_mantem_ultima_leitura(automatico: Time, owner_engine: Engine) -> None:
    t = automatico
    ok = publicar(owner_engine, t, "2027-03-10", ("100", "50", "0"))
    assert sinc(owner_engine, t, ok, "2027-03-10") == "aplicada"
    antes = acumulados(owner_engine, t)
    incompleta = publicar(owner_engine, t, "2027-03-11", ("100", "50"), total="150")
    divergente = publicar(owner_engine, t, "2027-03-12", ("100", "50", "0"), total="150.01")
    for ident, motivo in [
        (incompleta, "segmentos_incompletos"),
        (divergente, "total_divergente"),
    ]:
        assert sinc(owner_engine, t, ident, "2027-03-12") == "pendente"
        assert leitura(owner_engine, ident) == ("pendente", motivo)
    # falha de coleta: prévia não publicada não move nada nem grava leitura
    previa = sql(
        owner_engine,
        """INSERT INTO importacoes_producao(tenant_id,fonte,importado_por)
        VALUES (:t,'bi_xlsx',:u) RETURNING id""",
        t=t.tenant,
        u=t.ids["gestor"],
    )[0].id
    assert sinc(owner_engine, t, previa, "2027-03-12") == "ignorada"
    assert acumulados(owner_engine, t) == antes
    assert len(sql(owner_engine, "SELECT 1 FROM metas_leituras_coleta")) == 3
    # vínculo encerrado (sem vigência no dia) também vira pendência
    sql(owner_engine, "UPDATE metas_vigencias SET active_until='2027-03-12'")
    tarde = publicar(owner_engine, t, "2027-03-13", ("1", "0", "0"))
    assert sinc(owner_engine, t, tarde, "2027-03-13") == "pendente"
    assert leitura(owner_engine, tarde) == ("pendente", "vinculo_desabilitado")
    assert acumulados(owner_engine, t) == antes


def test_sem_vinculo_gera_pendencia(time_a: Time, owner_engine: Engine) -> None:
    imp = publicar(owner_engine, time_a, "2027-03-10")
    assert sinc(owner_engine, time_a, imp, "2027-03-10") == "pendente"
    assert leitura(owner_engine, imp) == ("pendente", "sem_vinculo")


def bi_xlsx(
    auto: int,
    residencial: int,
    demais: int,
    *,
    segmentos_do_grupo: bool = True,
    ajuste_total_grupo: Decimal = Decimal(0),
) -> bytes:
    """Export do BI com uma corretora fictícia; o "layout atual" só traz o Total do grupo."""
    livro = Workbook()
    aba = livro.create_sheet("Export")
    aba.append(
        [
            "Grupo ou Assessoria",
            "IPSSOA",
            "DESC_SGMTO_PROD",
            "Realizado",
            "% Real Obj",
            "Itens",
            "Realizado",
            "% Real Obj",
            "Itens",
        ]
    )
    total = auto + residencial + demais
    for corretor in ("Total", "Corretora Ficticia Alfa"):
        for i, (rotulo, valor) in enumerate(
            [("Total", total), ("Auto", auto), ("Residencial", residencial), ("Demais RE", demais)]
        ):
            if corretor == "Total" and i and not segmentos_do_grupo:
                continue
            nome = corretor if i == 0 else None
            grupo = "Grupo Ficticio" if i == 0 else None
            produto = None if corretor == "Total" and i == 0 else rotulo
            realizado = valor + ajuste_total_grupo if produto is None else valor
            aba.append([grupo, nome, produto, realizado, 90, 1, realizado, 80, 1])
    saida = BytesIO()
    livro.save(saida)
    return saida.getvalue()


def test_producao_publica_mesmo_com_falha_no_metas(
    automatico: Time, owner_engine: Engine, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    t = automatico
    arquivo = tmp_path / "bi.xlsx"
    arquivo.write_bytes(bi_xlsx(100, 50, 25))
    importar = ["importar-producao", str(arquivo), "--tenant", str(t.tenant)]

    # exclusão mútua: venda individual Bradesco na competência recusa no Metas
    sql(
        owner_engine,
        """INSERT INTO metas_vendas(tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)
        VALUES (:t,:u,'bradesco','0001',:d,1)""",
        t=t.tenant,
        u=t.ids["lia"],
        d=HOJE,
    )
    assert cli.main([*importar, "--referencia", str(HOJE)]) == 0
    [imp] = sql(owner_engine, "SELECT id, situacao FROM importacoes_producao")
    assert imp.situacao == "ativo"
    assert leitura(owner_engine, imp.id) == ("pendente", "vendas_individuais")
    assert acumulados(owner_engine, t) == {}

    # falha inesperada (função ausente): Produção segue com exit 0 e o Metas registra pendência
    arquivo.write_bytes(bi_xlsx(110, 50, 25))
    sql(owner_engine, "ALTER FUNCTION metas_sincronizar_acumulado_bradesco(uuid) RENAME TO x_c5")
    try:
        capsys.readouterr()
        assert cli.main([*importar, "--referencia", str(HOJE)]) == 0
        assert "Metas:" in capsys.readouterr().err
    finally:
        sql(
            owner_engine, "ALTER FUNCTION x_c5(uuid) RENAME TO metas_sincronizar_acumulado_bradesco"
        )
    [nova] = sql(owner_engine, "SELECT id FROM importacoes_producao WHERE situacao='ativo'")
    assert nova.id != imp.id
    assert leitura(owner_engine, nova.id) == ("pendente", "falha")

    # o comando idempotente reaplica a janela aberta depois de resolvida a exclusão mútua
    sql(owner_engine, "DELETE FROM metas_vendas")
    comando = ["metas-sincronizar-bradesco", "--tenant", str(t.tenant)]
    assert cli.main(comando) == 0
    assert '"aplicada": 1' in capsys.readouterr().out
    assert acumulados(owner_engine, t) == {
        str(HOJE): {"auto": 11000, "residencial": 5000, "demais re": 2500}
    }
    assert cli.main(comando) == 0
    assert len(acumulados(owner_engine, t)) == 1


def test_export_so_com_total_do_grupo_aplica_o_acumulado(
    automatico: Time, owner_engine: Engine, tmp_path: Path
) -> None:
    t = automatico
    arquivo = tmp_path / "bi.xlsx"
    arquivo.write_bytes(bi_xlsx(100, 50, 25, segmentos_do_grupo=False))
    comando = ["importar-producao", str(arquivo), "--tenant", str(t.tenant)]
    assert cli.main([*comando, "--referencia", str(HOJE)]) == 0

    [imp] = sql(owner_engine, "SELECT id FROM importacoes_producao")
    gravados = sql(
        owner_engine, "SELECT produto::text, realizado FROM producao_grupo WHERE periodo = 'mes'"
    )
    assert {g.produto: g.realizado for g in gravados} == {
        "total": 175,
        "auto": 100,
        "residencial": 50,
        "demais_re": 25,
    }
    assert leitura(owner_engine, imp.id) == ("aplicada", None)
    assert acumulados(owner_engine, t) == {
        str(HOJE): {"auto": 10000, "residencial": 5000, "demais re": 2500}
    }


def test_export_total_diverge_um_centavo_dos_segmentos_derivados(
    automatico: Time, owner_engine: Engine, tmp_path: Path
) -> None:
    t = automatico
    anterior = publicar(owner_engine, t, str(HOJE))
    assert sinc(owner_engine, t, anterior, str(HOJE)) == "aplicada"
    antes = acumulados(owner_engine, t)

    arquivo = tmp_path / "bi.xlsx"
    arquivo.write_bytes(
        bi_xlsx(110, 50, 25, segmentos_do_grupo=False, ajuste_total_grupo=Decimal("0.01"))
    )
    assert (
        cli.main(
            [
                "importar-producao",
                str(arquivo),
                "--tenant",
                str(t.tenant),
                "--referencia",
                str(HOJE),
            ]
        )
        == 0
    )

    [imp] = sql(owner_engine, "SELECT id FROM importacoes_producao WHERE situacao='ativo'")
    assert imp.id != anterior
    assert leitura(owner_engine, imp.id) == ("pendente", "total_divergente")
    assert acumulados(owner_engine, t) == antes


def test_rls_e_isolamento(
    automatico: Time, time_b: Time, owner_engine: Engine, app_engine: Engine
) -> None:
    imp = publicar(owner_engine, automatico, "2027-03-10")
    assert sinc(owner_engine, automatico, imp, "2027-03-10") == "aplicada"
    # outro tenant não enxerga nem sincroniza a importação alheia
    with pytest.raises(DBAPIError) as erro:
        sinc(owner_engine, time_b, imp, "2027-03-10")
    assert getattr(erro.value.orig, "sqlstate", None) == "CR404"
    for time, nome, vinculos, leituras in [
        (automatico, "editor", 1, 1),
        (automatico, "lia", 1, 0),
        (automatico, "davi", 0, 0),
        (time_b, "editor", 0, 0),
    ]:
        token = criar_sessao(owner_engine, time.tenant, time.ids[nome])
        with app_engine.begin() as conn:
            contexto(conn, time.tenant, token)
            assert conn.scalar(text("SELECT count(*) FROM metas_coleta_vinculos")) == vinculos
            assert conn.scalar(text("SELECT count(*) FROM metas_leituras_coleta")) == leituras
    token = criar_sessao(owner_engine, automatico.tenant, automatico.ids["editor"])
    for funcao in [
        "metas_sincronizar_acumulado_bradesco(:i)",
        "metas_sincronizar_bradesco_em(:i, current_date)",
    ]:
        with pytest.raises(DBAPIError) as erro, app_engine.begin() as conn:
            contexto(conn, automatico.tenant, token)
            conn.execute(text(f"SELECT {funcao}"), {"i": imp})
        assert getattr(erro.value.orig, "sqlstate", None) == "42501"
    with pytest.raises(DBAPIError), app_engine.begin() as conn:
        contexto(conn, automatico.tenant, token)
        conn.execute(text("UPDATE metas_coleta_vinculos SET automatico=false"))


def test_manual_do_mesmo_corte_prevalece(automatico: Time, owner_engine: Engine) -> None:
    t = automatico
    manual = {"auto": 777}
    sql(
        owner_engine,
        """INSERT INTO metas_acumulados(tenant_id,usuario_id,seguradora_codigo,data,produtos)
        VALUES (:t,:u,'bradesco','2027-03-10',CAST(:p AS jsonb))""",
        t=t.tenant,
        u=t.ids["lia"],
        p=json.dumps(manual),
    )
    imp = publicar(owner_engine, t, "2027-03-10")
    assert sinc(owner_engine, t, imp, "2027-03-10") == "pendente"
    assert leitura(owner_engine, imp) == ("pendente", "manual_existente")
    [linha] = sql(
        owner_engine, "SELECT origem,produtos,importacao_producao_id FROM metas_acumulados"
    )
    assert (linha.origem, linha.produtos, linha.importacao_producao_id) == ("manual", manual, None)


def test_downgrade_recusa_com_acumulado_da_coleta(automatico: Time, owner_engine: Engine) -> None:
    from tests.test_cadastro_db import _alembic

    imp = publicar(owner_engine, automatico, "2027-03-10")
    assert sinc(owner_engine, automatico, imp, "2027-03-10") == "aplicada"
    try:
        recusa = _alembic("downgrade", "0043")
        assert recusa.returncode != 0
        assert "CR409" in recusa.stderr  # o log da migração só expõe o SQLSTATE
        assert len(acumulados(owner_engine, automatico)) == 1  # nada apagado
        sql(owner_engine, "DELETE FROM metas_acumulados WHERE origem='coleta_bradesco'")
        desce = _alembic("downgrade", "0043")
        assert desce.returncode == 0, desce.stderr
        assert sql(owner_engine, "SELECT to_regclass('metas_leituras_coleta') r")[0].r is None
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    assert sql(owner_engine, "SELECT to_regclass('metas_leituras_coleta') r")[0].r is not None


def test_pendencias_rls_resolver_e_auditoria(
    time_a: Time, time_b: Time, owner_engine: Engine, app_engine: Engine
) -> None:
    imp = publicar(owner_engine, time_a, "2027-03-10")
    assert sinc(owner_engine, time_a, imp, "2027-03-10") == "pendente"
    [leit] = sql(
        owner_engine, "SELECT id FROM metas_leituras_coleta WHERE importacao_producao_id=:i", i=imp
    )
    editor, lia = time_a.cliente("editor"), time_a.cliente("lia")

    lista = editor.get("/metas/coleta-bradesco", params={"competencia": "2027-03-01"})
    assert lista.status_code == 200
    assert [(x["situacao"], x["motivo"]) for x in lista.json()] == [("pendente", "sem_vinculo")]
    assert lia.get("/metas/coleta-bradesco").status_code == 403  # comercial: nenhuma
    assert time_b.cliente("editor").get("/metas/coleta-bradesco").json() == []  # outro tenant
    url = f"/metas/coleta-bradesco/{leit.id}/resolver"
    assert lia.post(url, json={"observacao": "tentei"}).status_code == 403
    assert editor.post(url, json={"observacao": "   "}).status_code == 422
    assert editor.post(url, json={}).status_code == 422
    assert time_b.cliente("editor").post(url, json={"observacao": "x"}).status_code == 404

    ok = editor.post(url, json={"observacao": "  vinculei a Lia  "})
    assert ok.status_code == 200 and ok.json()["resolucao"] == "vinculei a Lia"
    [aud] = sql(
        owner_engine,
        "SELECT alvo_id, depois FROM auditoria_metas WHERE depois ? 'coleta_bradesco_resolvida'",
    )
    assert aud.depois["coleta_bradesco_resolvida"]["observacao"] == "vinculei a Lia"
    assert editor.post(url, json={"observacao": "de novo"}).status_code == 409
    # sem vínculo: o alvo da auditoria cai no próprio editor (alvo_id é FK de usuário)
    assert aud.alvo_id == time_a.ids["editor"]
    # não-editor nunca lê a observação (RLS, direto no banco como crm_app)
    token = criar_sessao(owner_engine, time_a.tenant, time_a.ids["lia"])
    with app_engine.begin() as conn:
        contexto(conn, time_a.tenant, token)
        assert conn.scalar(text("SELECT count(resolucao) FROM metas_leituras_coleta")) == 0


def test_downgrade_recusa_com_pendencia_resolvida(
    time_a: Time, owner_engine: Engine, app_engine: Engine
) -> None:
    from tests.test_cadastro_db import _alembic

    imp = publicar(owner_engine, time_a, "2027-03-10")
    assert sinc(owner_engine, time_a, imp, "2027-03-10") == "pendente"
    token = criar_sessao(owner_engine, time_a.tenant, time_a.ids["editor"])
    with app_engine.begin() as conn:
        contexto(conn, time_a.tenant, token)
        conn.execute(text("SELECT metas_resolver_pendencia(id, 'ok') FROM metas_leituras_coleta"))
    try:
        recusa = _alembic("downgrade", "0044")
        assert recusa.returncode != 0
        assert "CR409" in recusa.stderr
        assert (
            sql(
                owner_engine,
                "SELECT count(*) c FROM metas_leituras_coleta WHERE resolucao IS NOT NULL",
            )[0].c
            == 1
        )
        sql(
            owner_engine,
            "UPDATE metas_leituras_coleta SET resolvida_em=NULL,resolvida_por=NULL,resolucao=NULL",
        )
        desce = _alembic("downgrade", "0044")
        assert desce.returncode == 0, desce.stderr
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr


def _publicar_bi_sem_segmentos(
    owner_engine: Engine,
    time: Time,
    referencia: date,
    total_mes: Decimal,
    corretoras: list[tuple[str, Decimal, Decimal, Decimal, int]],
    *,
    total_ano: Decimal | None = None,
    com_total_corretor: bool = True,
    segmentos_grupo_existentes: dict[str, Decimal] | None = None,
) -> uuid.UUID:
    """Publica BI fictício com total do grupo e linhas em producao_corretor."""
    with owner_engine.begin() as conn:
        conn.execute(
            text("""UPDATE importacoes_producao SET situacao='substituido'
                WHERE tenant_id=:t AND fonte='bi_xlsx' AND referencia=:r AND situacao='ativo'"""),
            {"t": time.tenant, "r": referencia},
        )
        ident: uuid.UUID = conn.execute(
            text("""INSERT INTO importacoes_producao
                (tenant_id, fonte, referencia, situacao, importado_por, confirmado_em)
                VALUES (:t, 'bi_xlsx', :r, 'ativo', :u, clock_timestamp()) RETURNING id"""),
            {"t": time.tenant, "r": referencia, "u": time.ids["gestor"]},
        ).scalar_one()
        conn.execute(
            text("""INSERT INTO producao_grupo
                (tenant_id, importacao_id, produto, periodo, realizado)
                VALUES (:t, :i, 'total', 'mes', :v)"""),
            {"t": time.tenant, "i": ident, "v": total_mes},
        )
        if total_ano is not None:
            conn.execute(
                text("""INSERT INTO producao_grupo
                    (tenant_id, importacao_id, produto, periodo, realizado)
                    VALUES (:t, :i, 'total', 'ano', :v)"""),
                {"t": time.tenant, "i": ident, "v": total_ano},
            )
        for produto, valor in (segmentos_grupo_existentes or {}).items():
            conn.execute(
                text("""INSERT INTO producao_grupo
                    (tenant_id, importacao_id, produto, periodo, realizado)
                    VALUES (:t, :i, CAST(:p AS produto_producao), 'mes', :v)"""),
                {"t": time.tenant, "i": ident, "p": produto, "v": valor},
            )
        linha = 2
        for nome, auto, res, demais, itens in corretoras:
            linha_corretor = linha
            pares: list[tuple[str, Decimal]] = [
                ("auto", auto),
                ("residencial", res),
                ("demais_re", demais),
            ]
            if com_total_corretor:
                pares.insert(0, ("total", auto + res + demais))
            for produto, valor in pares:
                conn.execute(
                    text("""INSERT INTO producao_corretor
                        (tenant_id, importacao_id, linha_origem, linha_origem_corretor,
                         nome_origem, produto, periodo, realizado, itens)
                        VALUES (:t, :i, :lo, :lc, :n, CAST(:p AS produto_producao),
                                'mes', :v, :it)"""),
                    {
                        "t": time.tenant,
                        "i": ident,
                        "lo": linha,
                        "lc": linha_corretor,
                        "n": nome,
                        "p": produto,
                        "v": valor,
                        "it": itens,
                    },
                )
                if total_ano is not None:
                    conn.execute(
                        text("""INSERT INTO producao_corretor
                            (tenant_id, importacao_id, linha_origem, linha_origem_corretor,
                             nome_origem, produto, periodo, realizado, itens)
                            VALUES (:t, :i, :lo, :lc, :n, CAST(:p AS produto_producao),
                                    'ano', :v, :it)"""),
                        {
                            "t": time.tenant,
                            "i": ident,
                            "lo": linha,
                            "lc": linha_corretor,
                            "n": nome,
                            "p": produto,
                            "v": valor * 10,
                            "it": itens * 10,
                        },
                    )
                linha += 1
    return ident


def test_completar_segmentos_completa_sincroniza_e_idempotente(
    automatico: Time, owner_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    t = automatico
    corretoras = [
        ("Corretora Ficticia Alfa", Decimal("60.50"), Decimal("30.00"), Decimal("10.00"), 2),
        ("Corretora Ficticia Beta", Decimal("39.50"), Decimal("20.00"), Decimal("15.00"), 3),
    ]
    imp = _publicar_bi_sem_segmentos(
        owner_engine,
        t,
        HOJE,
        Decimal("175.00"),
        corretoras,
        total_ano=Decimal("1750.00"),
    )
    assert sinc(owner_engine, t, imp, str(HOJE)) == "pendente"
    assert leitura(owner_engine, imp) == ("pendente", "segmentos_incompletos")
    assert acumulados(owner_engine, t) == {}

    capsys.readouterr()
    assert cli.main(["producao-completar-segmentos", "--tenant", str(t.tenant)]) == 0
    saida = capsys.readouterr()
    assert saida.err == ""
    assert "Corretora Ficticia" not in saida.out
    assert str(HOJE) in saida.out

    grupo = {
        (r.periodo, r.produto): (r.realizado, r.itens)
        for r in sql(
            owner_engine,
            "SELECT periodo::text, produto::text, realizado, itens"
            " FROM producao_grupo WHERE importacao_id = :i",
            i=imp,
        )
    }
    assert grupo == {
        ("mes", "total"): (Decimal("175.00"), None),
        ("mes", "auto"): (Decimal("100.00"), 5),
        ("mes", "residencial"): (Decimal("50.00"), 5),
        ("mes", "demais_re"): (Decimal("25.00"), 5),
        ("ano", "total"): (Decimal("1750.00"), None),
        ("ano", "auto"): (Decimal("1000.00"), 50),
        ("ano", "residencial"): (Decimal("500.00"), 50),
        ("ano", "demais_re"): (Decimal("250.00"), 50),
    }
    assert leitura(owner_engine, imp) == ("aplicada", None)
    assert acumulados(owner_engine, t) == {
        str(HOJE): {"auto": 10000, "residencial": 5000, "demais re": 2500}
    }

    # Segunda execução é idempotente: não muda nada no banco nem no acumulado.
    relatorio = json.loads(saida.out)
    assert relatorio["completadas"] == 1
    assert relatorio["segmentos_gravados"] == 6
    assert relatorio["sincronizacao"]["resultados"] == {"aplicada": 1}

    assert cli.main(["producao-completar-segmentos", "--tenant", str(t.tenant)]) == 0
    segunda = json.loads(capsys.readouterr().out)
    assert segunda["analisadas"] == 0
    assert segunda["completadas"] == 0
    assert segunda["segmentos_gravados"] == 0
    assert segunda["sincronizacao"]["pendentes_encontradas"] == 0
    contagem = sql(owner_engine, "SELECT 1 FROM producao_grupo WHERE importacao_id = :i", i=imp)
    assert len(contagem) == 8
    assert acumulados(owner_engine, t) == {
        str(HOJE): {"auto": 10000, "residencial": 5000, "demais re": 2500}
    }


def test_completar_segmentos_retoma_leitura_que_falhou(
    automatico: Time,
    owner_engine: Engine,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = automatico
    corretoras = [
        ("Corretora Ficticia Alfa", Decimal("60.00"), Decimal("30.00"), Decimal("10.00"), 2)
    ]
    imp = _publicar_bi_sem_segmentos(owner_engine, t, HOJE, Decimal("100.00"), corretoras)
    assert sinc(owner_engine, t, imp, str(HOJE)) == "pendente"
    comando = ["producao-completar-segmentos", "--tenant", str(t.tenant)]
    with monkeypatch.context() as m:
        m.setattr("app.metas.coleta.sincronizar", lambda *_: "falha")
        assert cli.main(comando) == 1
    sql(
        owner_engine,
        "UPDATE metas_leituras_coleta SET motivo = 'falha'"
        " WHERE importacao_producao_id = :i RETURNING 1",
        i=imp,
    )
    assert cli.main(comando) == 0
    assert leitura(owner_engine, imp) == ("aplicada", None)


def test_completar_segmentos_dry_run_nao_grava_e_pula_divergente(
    automatico: Time, owner_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    t = automatico
    ontem = HOJE - timedelta(days=1)
    # Importação 1 (ontem): soma dos segmentos (175.00) bate com total (175.00).
    imp_ok = _publicar_bi_sem_segmentos(
        owner_engine,
        t,
        ontem,
        Decimal("175.00"),
        [("Corretora Ficticia Gama", Decimal("100"), Decimal("50"), Decimal("25"), 1)],
        com_total_corretor=False,
    )
    assert sinc(owner_engine, t, imp_ok, str(HOJE)) == "pendente"
    assert leitura(owner_engine, imp_ok) == ("pendente", "segmentos_incompletos")

    # Importação 2 (hoje): soma dos segmentos (175.00) diverge do total (180.00 > tolerância 1.00).
    imp_div = _publicar_bi_sem_segmentos(
        owner_engine,
        t,
        HOJE,
        Decimal("180.00"),
        [("Corretora Ficticia Delta", Decimal("100"), Decimal("50"), Decimal("25"), 1)],
    )
    assert sinc(owner_engine, t, imp_div, str(HOJE)) == "pendente"
    assert leitura(owner_engine, imp_div) == ("pendente", "segmentos_incompletos")

    capsys.readouterr()
    assert cli.main(["producao-completar-segmentos", "--tenant", str(t.tenant), "--dry-run"]) == 0
    ensaio = json.loads(capsys.readouterr().out)
    assert ensaio["dry_run"] is True
    assert ensaio["analisadas"] == 2
    assert ensaio["completadas"] == 1
    assert ensaio["puladas"] == 1
    assert "Corretora Ficticia" not in json.dumps(ensaio)
    # Dry-run não grava segmentos nem sincroniza.
    assert sql(owner_engine, "SELECT count(*) c FROM producao_grupo")[0].c == 2
    assert leitura(owner_engine, imp_ok) == ("pendente", "segmentos_incompletos")
    assert leitura(owner_engine, imp_div) == ("pendente", "segmentos_incompletos")
    assert acumulados(owner_engine, t) == {}

    # Execução real grava só a que bate; a divergente é pulada com motivo.
    assert cli.main(["producao-completar-segmentos", "--tenant", str(t.tenant)]) == 0
    real = json.loads(capsys.readouterr().out)
    assert real["dry_run"] is False
    assert real["completadas"] == 1
    assert real["puladas"] == 1
    pulada = next(item for item in real["importacoes"] if item["situacao"] == "pulada")
    assert pulada["referencia"] == str(HOJE)
    assert "diverg" in pulada["motivo"]

    assert (
        sql(owner_engine, "SELECT count(*) c FROM producao_grupo WHERE importacao_id=:i", i=imp_ok)[
            0
        ].c
        == 4
    )
    assert (
        sql(
            owner_engine, "SELECT count(*) c FROM producao_grupo WHERE importacao_id=:i", i=imp_div
        )[0].c
        == 1
    )
    assert leitura(owner_engine, imp_ok) == ("aplicada", None)
    assert leitura(owner_engine, imp_div) == ("pendente", "segmentos_incompletos")
    assert acumulados(owner_engine, t) == {
        str(ontem): {"auto": 10000, "residencial": 5000, "demais re": 2500}
    }


def test_completar_segmentos_mantem_importacao_que_ja_tem_segmentos_intacta(
    automatico: Time, time_b: Time, owner_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    t = automatico
    ontem = HOJE - timedelta(days=1)
    # Importação já tem segmentos gravados no grupo (ex: auto=999 oficial diferente do corretor).
    imp_completa = _publicar_bi_sem_segmentos(
        owner_engine,
        t,
        ontem,
        Decimal("1074.00"),
        [("Corretora Ficticia Epsilon", Decimal("100"), Decimal("50"), Decimal("25"), 1)],
        segmentos_grupo_existentes={
            "auto": Decimal("999.00"),
            "residencial": Decimal("50.00"),
            "demais_re": Decimal("25.00"),
        },
    )
    # Outra importação com só um segmento parcial no grupo também não deve ser alterada.
    imp_parcial = _publicar_bi_sem_segmentos(
        owner_engine,
        t,
        HOJE,
        Decimal("175.00"),
        [("Corretora Ficticia Zeta", Decimal("100"), Decimal("50"), Decimal("25"), 1)],
        segmentos_grupo_existentes={"auto": Decimal("100.00")},
    )
    # Tenant B tem importação só com total, mas --tenant A não deve mexer no tenant B.
    imp_b = _publicar_bi_sem_segmentos(
        owner_engine,
        time_b,
        HOJE,
        Decimal("175.00"),
        [("Corretora Ficticia B", Decimal("100"), Decimal("50"), Decimal("25"), 1)],
    )

    capsys.readouterr()
    assert cli.main(["producao-completar-segmentos", "--tenant", str(t.tenant)]) == 0
    saida = json.loads(capsys.readouterr().out)
    assert saida["analisadas"] == 0
    assert saida["completadas"] == 0
    assert [
        (r.produto, r.realizado)
        for r in sql(
            owner_engine,
            "SELECT produto::text, realizado FROM producao_grupo"
            " WHERE importacao_id = :i ORDER BY produto::text",
            i=imp_completa,
        )
    ] == [
        ("auto", Decimal("999.00")),
        ("demais_re", Decimal("25.00")),
        ("residencial", Decimal("50.00")),
        ("total", Decimal("1074.00")),
    ]
    assert (
        sql(
            owner_engine,
            "SELECT count(*) c FROM producao_grupo WHERE importacao_id = :i",
            i=imp_parcial,
        )[0].c
        == 2
    )
    contagem_b = sql(
        owner_engine, "SELECT count(*) c FROM producao_grupo WHERE importacao_id = :i", i=imp_b
    )
    assert contagem_b[0].c == 1

    # Sem --tenant processa o tenant B pendente.
    assert cli.main(["producao-completar-segmentos"]) == 0
    saida_geral = json.loads(capsys.readouterr().out)
    assert saida_geral["analisadas"] == 1
    assert saida_geral["completadas"] == 1
    contagem_b2 = sql(
        owner_engine, "SELECT count(*) c FROM producao_grupo WHERE importacao_id = :i", i=imp_b
    )
    assert contagem_b2[0].c == 4


def test_completar_segmentos_respeita_tolerancia_do_importador(
    automatico: Time, owner_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    t = automatico
    ontem = HOJE - timedelta(days=1)
    # Total 2000.00 -> tolerância 0.1% = 2.00: soma 2001.50 cabe na tolerância; 2002.01 não.
    imp_dentro = _publicar_bi_sem_segmentos(
        owner_engine,
        t,
        ontem,
        Decimal("2000.00"),
        [("Corretora Ficticia Tol A", Decimal("1001.50"), Decimal("500"), Decimal("500"), 1)],
    )
    imp_fora = _publicar_bi_sem_segmentos(
        owner_engine,
        t,
        HOJE,
        Decimal("2000.00"),
        [("Corretora Ficticia Tol B", Decimal("1002.01"), Decimal("500"), Decimal("500"), 1)],
    )
    assert sinc(owner_engine, t, imp_dentro, str(HOJE)) == "pendente"
    assert sinc(owner_engine, t, imp_fora, str(HOJE)) == "pendente"

    capsys.readouterr()
    assert cli.main(["producao-completar-segmentos", "--tenant", str(t.tenant)]) == 0
    saida = json.loads(capsys.readouterr().out)
    assert saida["completadas"] == 1
    assert saida["puladas"] == 1
    assert (
        sql(
            owner_engine,
            "SELECT count(*) c FROM producao_grupo WHERE importacao_id = :i",
            i=imp_dentro,
        )[0].c
        == 4
    )
    # Metas continua exigindo centavos exatos na sincronização (total_divergente).
    assert leitura(owner_engine, imp_dentro) == ("pendente", "total_divergente")
    assert (
        sql(
            owner_engine,
            "SELECT count(*) c FROM producao_grupo WHERE importacao_id = :i",
            i=imp_fora,
        )[0].c
        == 1
    )
    assert leitura(owner_engine, imp_fora) == ("pendente", "segmentos_incompletos")
