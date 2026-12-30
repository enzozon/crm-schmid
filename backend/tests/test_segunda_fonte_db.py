# ruff: noqa: F811
"""Persistência, visibilidade e estado da segunda fonte (spec 066)."""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.producao import segunda_fonte
from app.producao.segunda_fonte import (
    ItemSegundaFonte,
    Situacao,
    TipoItem,
    _cobre_periodo,
    detalhar_itens,
    gravar,
    sem_explicacao,
)
from app.robos import avisos
from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_fechamento_db import com_justos
from tests.test_justos_db import FECHADA
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401
from tests.youse_ficticio import NOV, mes, pacote

CORTE = NOV.replace(day=30)


def gravar_youse(
    db: Session,
    time: Time,
    base: str,
    itens: list[ItemSegundaFonte],
    corte: date = CORTE,
    *,
    lida_em: datetime | None = None,
) -> None:
    gravar(
        db,
        tenant=time.tenant,
        seguradora="youse",
        fonte="relatorios",
        mes=NOV,
        corte=corte,
        base=base,
        lida_em=lida_em or datetime.now(UTC),
        itens=itens,
    )


@pytest.mark.parametrize(
    ("caso", "estado", "motivo"),
    [
        ("igual", "bate", None),
        ("explicada", "bate", None),
        ("so_total", "falta_conferir", "periodo_incompleto"),
        ("sem_medida", "falta_conferir", "periodo_incompleto"),
        ("sem_medida_no_dia", "falta_conferir", "periodo_incompleto"),
        ("sem_dia", "falta_conferir", "periodo_incompleto"),
        ("total", "nao_bate", "diferente"),
        ("compensa", "nao_bate", "itens_se_compensam"),
        ("compensa_em_reais", "nao_bate", "itens_se_compensam"),
        ("sem_item", "falta_conferir", "periodo_incompleto"),
        ("sem_principal", "nao_bate", "diferente"),
        ("antiga", "falta_conferir", "conferencia_antiga"),
        ("crm_antigo", "falta_conferir", "conferencia_antiga"),
        ("quantidade_antiga", "falta_conferir", "conferencia_antiga"),
        ("outro_corte", "falta_conferir", "corte_diferente"),
        ("ausente", "falta_conferir", "segunda_fonte_ausente"),
    ],
)
def test_estado_nas_duas_rotas(
    time_a: Time, owner_engine: Engine, caso: str, estado: str, motivo: str | None
) -> None:
    editor = time_a.cliente("editor")
    resp = editor.post(
        "/producao/youse/coletas", files={"arquivo": ("youse.zip", pacote(mes(NOV)))}
    )
    assert resp.status_code == 200, resp.text
    with Session(owner_engine) as db, db.begin():
        base = db.execute(
            text("SELECT coleta_id::text FROM producao_youse_mensal WHERE competencia=:m"),
            {"m": NOV},
        ).scalar_one()
        total = ItemSegundaFonte(
            item_tipo="mes",
            item=str(NOV),
            medida="premio_liquido",
            valor_crm=90000,
            valor_fonte=90000,
            situacao="confere",
        )
        itens = [total]
        if caso == "sem_principal":
            total.medida, total.valor_fonte = "premio_emitido", 110000
            total.valor_crm = 100000
            total.situacao, total.motivo = "sem_explicacao", "diferente"
        if caso == "total":
            total.valor_fonte = 90100
            total.situacao, total.motivo = "sem_explicacao", "diferente"
        if caso == "compensa_em_reais":
            total.valor_fonte, total.precisao_reais = 90040, True
        if caso in ("compensa", "compensa_em_reais", "sem_item", "explicada"):
            detalhe = total.model_copy(update={"item_tipo": "dia"})
            resultados: dict[str, tuple[Situacao, str]] = {
                "compensa": ("sem_explicacao", "diferente"),
                "compensa_em_reais": ("sem_explicacao", "diferente"),
                "sem_item": ("sem_prova", "periodo_incompleto"),
                "explicada": ("explicada", "linhas_fora_do_indicador"),
            }
            detalhe.situacao, detalhe.motivo = resultados[caso]
            detalhe.valor_fonte = 90100
            itens.append(detalhe)
            if caso.startswith("compensa"):
                itens.append(
                    detalhe.model_copy(
                        update={
                            "item": str(NOV + timedelta(days=1)),
                            "valor_fonte": 89900,
                        }
                    )
                )
        if caso in (
            "igual",
            "explicada",
            "so_total",
            "sem_medida",
            "sem_medida_no_dia",
            "sem_dia",
            "crm_antigo",
            "quantidade_antiga",
        ):
            totais = {
                "vendas_novas": 10000,
                "premio_emitido": 100000,
                "vendas_realizadas": 1,
                "renovacoes": 0,
                "cancelamento_valor": 0,
                "cancelamentos_qtd": 0,
            }
            if caso == "crm_antigo":
                total.valor_crm = total.valor_fonte = 90001
            if caso == "quantidade_antiga":
                totais["vendas_realizadas"] = 2
            if caso == "sem_medida":
                del totais["cancelamentos_qtd"]
            itens.extend(
                total.model_copy(
                    update={"medida": medida, "valor_crm": valor, "valor_fonte": valor}
                )
                for medida, valor in totais.items()
            )
            if caso != "so_total":
                diarias = {"premio_liquido": 90000, **totais}
                for dia in range(1, 30 if caso == "sem_dia" else 31):
                    data_dia = str(CORTE.replace(day=dia))
                    for medida, valor in diarias.items():
                        if caso == "explicada" and dia == 1 and medida == "premio_liquido":
                            continue
                        if caso == "sem_medida_no_dia" and dia == 15 and medida == "renovacoes":
                            continue
                        itens.append(
                            total.model_copy(
                                update={
                                    "item_tipo": "dia",
                                    "item": data_dia,
                                    "medida": medida,
                                    "valor_crm": valor,
                                    "valor_fonte": valor,
                                }
                            )
                        )
        if caso != "ausente":
            gravar_youse(
                db,
                time_a,
                "anterior" if caso == "antiga" else base,
                itens,
                CORTE - timedelta(1) if caso == "outro_corte" else CORTE,
            )
    params = {"mes": str(NOV)}
    detalhe = editor.get("/producao/conferencia/youse", params=params).json()
    fechamento = editor.get("/producao/fechamento", params=params).json()
    youse = next(s for s in fechamento["seguradoras"] if s["seguradora"] == "youse")
    assert (detalhe["estado"], detalhe["motivo"]) == (estado, motivo)
    assert (youse["estado"], youse["motivo"]) == (estado, motivo)
    assert detalhe["segunda_fonte"] == youse["segunda_fonte"]
    assert detalhe["segunda_fonte"]["decidiu"] is (estado == "nao_bate")
    assert Decimal(detalhe["crm"]) == 900
    # O portal é sempre a primeira fonte; a segunda vem no total dela, e só quando lido.
    assert Decimal(detalhe["portal"]) == 900
    lido = detalhe["segunda_fonte"]["total"]
    if caso in ("sem_principal", "antiga", "crm_antigo", "quantidade_antiga", "outro_corte"):
        assert lido is None
    if caso in ("ausente", "sem_item", "so_total"):
        assert lido is None
    if caso in ("igual", "explicada", "compensa"):
        assert Decimal(lido) == 900
    if caso == "total":
        assert Decimal(lido) == 901
    if caso == "explicada":
        assert [d["situacao"] for d in detalhe["diferencas"]] == ["explicada"]
    if caso == "total":
        assert Decimal(detalhe["falta"]) == 1
    if caso.startswith("compensa"):
        assert detalhe["falta"] is None
        assert len(detalhe["diferencas"]) == 2
    marca = editor.post(
        "/producao/fechamento/marcas",
        json={"mes": str(NOV), "seguradora": "youse", "versao": youse["versao"]},
    )
    assert marca.status_code == (409 if estado == "nao_bate" else 200), marca.text


def test_portal_divergente_decide_antes_da_segunda_fonte(
    time_a: Time, owner_engine: Engine
) -> None:
    editor = time_a.cliente("editor")
    resp = editor.post(
        "/producao/youse/coletas", files={"arquivo": ("youse.zip", pacote(mes(NOV)))}
    )
    assert resp.status_code == 200, resp.text
    with Session(owner_engine) as db, db.begin():
        # Portal e segunda fonte em R$ 900, CRM em R$ 800.
        base = db.execute(
            text(
                "UPDATE producao_youse_mensal SET premio_liquido = 800 WHERE competencia = :m"
                " RETURNING coleta_id::text"
            ),
            {"m": NOV},
        ).scalar_one()
        total = ItemSegundaFonte(
            item_tipo="mes",
            item=str(NOV),
            medida="premio_liquido",
            valor_crm=80000,
            valor_fonte=90000,
            situacao="sem_explicacao",
            motivo="diferente",
        )
        gravar_youse(db, time_a, base, [total])
    detalhe = editor.get("/producao/conferencia/youse", params={"mes": str(NOV)}).json()
    assert (detalhe["estado"], detalhe["onde"]) == ("nao_bate", "crm")
    assert Decimal(detalhe["portal"]) == 900
    assert Decimal(detalhe["falta"]) == 100
    lido = detalhe["segunda_fonte"]
    assert (lido["situacao"], lido["decidiu"], Decimal(lido["total"])) == (
        "sem_explicacao",
        False,
        Decimal(900),
    )


@pytest.mark.parametrize(
    ("seguradora", "nivel", "medidas"),
    [
        ("bradesco", "corretora", ["producao", "itens"]),
        ("justos", "apolice", ["liquida", "emissoes"]),
    ],
)
def test_cobertura_exige_totais_e_o_nivel_da_seguradora(
    seguradora: str, nivel: TipoItem, medidas: list[str]
) -> None:
    def item(tipo: TipoItem, medida: str) -> ItemSegundaFonte:
        return ItemSegundaFonte(item_tipo=tipo, item="x", medida=medida, situacao="confere")

    totais = [item("mes", m) for m in medidas]
    detalhe = item(nivel, medidas[0])
    assert _cobre_periodo(seguradora, NOV, CORTE, [*totais, detalhe])
    assert not _cobre_periodo(seguradora, NOV, CORTE, totais)
    assert not _cobre_periodo(seguradora, NOV, CORTE, [*totais, item("dia", medidas[0])])
    assert not _cobre_periodo(seguradora, NOV, CORTE, [totais[0], detalhe])


def test_youse_exige_todas_as_medidas_em_cada_dia() -> None:
    from app.producao.segunda_fonte import COBERTURA

    medidas = sorted(COBERTURA["youse"][1])
    totais = [
        ItemSegundaFonte(item_tipo="mes", item=str(NOV), medida=m, situacao="confere")
        for m in medidas
    ]
    completos = [
        ItemSegundaFonte(
            item_tipo="dia", item=str(NOV.replace(day=dia)), medida=m, situacao="confere"
        )
        for dia in range(1, 31)
        for m in medidas
    ]
    assert _cobre_periodo("youse", NOV, CORTE, [*totais, *completos])
    # Falta uma medida no dia 15: não cobre o período.
    incompletos = [i for i in completos if not (i.item == "2026-11-15" and i.medida == medidas[0])]
    assert not _cobre_periodo("youse", NOV, CORTE, [*totais, *incompletos])


def test_rls_e_troca_atomica(
    owner_engine: Engine,
    app_engine: Engine,
    time_a: Time,
    time_b: Time,
) -> None:
    item = ItemSegundaFonte(
        item_tipo="mes",
        item=str(NOV),
        medida="valor",
        situacao="confere",
        valor_crm=1,
        valor_fonte=1,
    )
    with Session(owner_engine) as db, db.begin():
        gravar_youse(db, time_a, "primeira", [item])
    with Session(owner_engine) as db:
        gravar_youse(db, time_a, "segunda", [item.model_copy(update={"medida": "quantidade"})])
        db.rollback()
    with Session(owner_engine) as db:
        assert db.execute(text("SELECT base, medida FROM conferencia_segunda_fonte")).one() == (
            "primeira",
            "valor",
        )

    for time, papel, esperado in (
        (time_a, "gestor", 1),
        (time_a, "davi", 0),
        (time_b, "gestor", 0),
    ):
        token = criar_sessao(owner_engine, time.tenant, time.ids[papel])
        with app_engine.begin() as conn:
            contexto(conn, time.tenant, token)
            assert (
                conn.execute(text("SELECT count(*) FROM conferencia_segunda_fonte")).scalar_one()
                == esperado
            )


def test_administrativo_so_grava_bradesco_do_proprio_tenant(
    owner_engine: Engine,
    app_engine: Engine,
    time_a: Time,
    time_b: Time,
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE usuarios SET papel = 'administrativo' WHERE id = :u"),
            {"u": time_a.ids["davi"]},
        )
    token = criar_sessao(owner_engine, time_a.tenant, time_a.ids["davi"])

    def trocar(tenant: UUID, seguradora: str) -> None:
        with Session(app_engine) as db, db.begin():
            contexto(db.connection(), time_a.tenant, token)
            gravar(
                db,
                tenant=tenant,
                seguradora=seguradora,
                fonte="mapa_pdf",
                mes=NOV,
                corte=CORTE,
                base="pdf_ficticio",
                lida_em=datetime.now(UTC),
                itens=[
                    ItemSegundaFonte(
                        item_tipo="mes",
                        item=str(NOV),
                        medida="valor",
                        situacao="confere",
                        valor_crm=1,
                        valor_fonte=1,
                    )
                ],
            )
            assert (
                db.execute(text("SELECT count(*) FROM conferencia_segunda_fonte")).scalar_one() == 0
            )

    trocar(time_a.tenant, "bradesco")
    with pytest.raises(DBAPIError, match="Sem acesso"):
        trocar(time_b.tenant, "bradesco")
    with pytest.raises(DBAPIError, match="Sem acesso"):
        trocar(time_a.tenant, "youse")
    with owner_engine.connect() as conn:
        assert (
            conn.execute(text("SELECT tenant_id FROM conferencia_segunda_fonte")).scalar_one()
            == time_a.tenant
        )


def test_leitura_do_pdf_para_recomparar_nao_abre_o_resultado(
    owner_engine: Engine,
    app_engine: Engine,
    time_a: Time,
    time_b: Time,
) -> None:
    with Session(owner_engine) as db, db.begin():
        gravar(
            db,
            tenant=time_a.tenant,
            seguradora="bradesco",
            fonte="mapa_pdf",
            mes=NOV,
            corte=CORTE,
            base="pdf_ficticio",
            lida_em=datetime.now(UTC),
            itens=[
                ItemSegundaFonte(
                    item_tipo="mes",
                    item=str(NOV),
                    medida="itens",
                    situacao="confere",
                    valor_crm=1,
                    valor_fonte=1,
                )
            ],
        )

    def ler_pdf(quem: str, tenant: UUID) -> list[str]:
        token = criar_sessao(owner_engine, time_a.tenant, time_a.ids[quem])
        with app_engine.begin() as conn:
            contexto(conn, time_a.tenant, token)
            resultado = conn.execute(
                text("SELECT * FROM ler_pdf_segunda_fonte_bradesco(:t, :m, :c)"),
                {"t": tenant, "m": NOV, "c": CORTE},
            )
            colunas = list(resultado.keys()) if resultado.all() else []
            if quem == "davi":
                tabela = text("SELECT count(*) FROM conferencia_segunda_fonte")
                assert conn.execute(tabela).scalar_one() == 0
            return colunas

    with pytest.raises(DBAPIError, match="Sem acesso"):
        ler_pdf("davi", time_a.tenant)  # ainda não é administrativo
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE usuarios SET papel = 'administrativo' WHERE id = :u"),
            {"u": time_a.ids["davi"]},
        )
    # só o que o PDF disse: nada do resultado (valor do CRM, situação, motivo)
    so_pdf = [
        "item_tipo",
        "item",
        "medida",
        "valor_fonte",
        "ambigua_no_pdf",
        "fonte_tem_centavos",
        "lida_em",
    ]
    assert ler_pdf("davi", time_a.tenant) == so_pdf
    assert ler_pdf("gestor", time_a.tenant) == so_pdf
    with pytest.raises(DBAPIError, match="Sem acesso"):
        ler_pdf("davi", time_b.tenant)


def test_leitura_do_pdf_nao_devolve_corretora_so_do_bi(
    owner_engine: Engine,
    app_engine: Engine,
    time_a: Time,
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE usuarios SET papel = 'administrativo' WHERE id = :u"),
            {"u": time_a.ids["davi"]},
        )
    with Session(owner_engine) as db, db.begin():
        gravar(
            db,
            tenant=time_a.tenant,
            seguradora="bradesco",
            fonte="mapa_pdf",
            mes=NOV,
            corte=CORTE,
            base="pdf_ficticio",
            lida_em=datetime.now(UTC),
            itens=[
                ItemSegundaFonte(
                    item_tipo="mes",
                    item=str(NOV),
                    medida="producao",
                    situacao="confere",
                    valor_crm=100,
                    valor_fonte=100,
                ),
                ItemSegundaFonte(
                    item_tipo="corretora",
                    item="AMBIGUA · auto",
                    medida="producao",
                    situacao="sem_prova",
                    motivo="nome_ambiguo",
                    ambigua_no_pdf=True,
                ),
                ItemSegundaFonte(
                    item_tipo="corretora",
                    item="SO NO BI · auto",
                    medida="producao",
                    situacao="sem_explicacao",
                    motivo="diferente",
                    valor_crm=500,
                ),
            ],
        )
    token = criar_sessao(owner_engine, time_a.tenant, time_a.ids["davi"])
    with app_engine.begin() as conn:
        contexto(conn, time_a.tenant, token)
        itens = {
            r.item
            for r in conn.execute(
                text("SELECT * FROM ler_pdf_segunda_fonte_bradesco(:t, :m, :c)"),
                {"t": time_a.tenant, "m": NOV, "c": CORTE},
            ).all()
        }
    assert itens == {str(NOV), "AMBIGUA · auto"}


@pytest.mark.parametrize(
    ("medida", "crm", "fonte", "precisao", "aceita"),
    [
        ("valor", None, None, False, False),
        ("valor", None, 100, False, False),
        ("valor", 100, None, False, False),
        ("valor", 100, 101, False, False),
        ("valor", 150, 249, True, True),
        ("valor", -150, -249, True, True),
        ("valor", 149, 150, True, False),
        ("valor", -149, -150, True, False),
        ("quantidade", 100, 100, True, False),
        ("itens", 100, 101, True, False),
        ("renovacoes", 100, 100, True, False),
        ("quantidade", 1, 1, False, True),
    ],
)
def test_confere_exige_valores_iguais_e_quantidade_exata(
    owner_engine: Engine,
    time_a: Time,
    medida: str,
    crm: int | None,
    fonte: int | None,
    precisao: bool,
    aceita: bool,
) -> None:
    item = ItemSegundaFonte(
        item_tipo="mes",
        item=str(NOV),
        medida=medida,
        situacao="confere",
        valor_crm=crm,
        valor_fonte=fonte,
        precisao_reais=precisao,
    )
    with Session(owner_engine) as db, db.begin():
        if aceita:
            gravar_youse(db, time_a, "base", [item])
        else:
            with pytest.raises(DBAPIError) as erro, db.begin_nested():
                gravar_youse(db, time_a, "base", [item])
            assert getattr(erro.value.orig, "sqlstate", None) == "23514"


@pytest.mark.parametrize(
    ("caso", "mensagem"),
    [
        ("vazia", "lista vazia"),
        ("leitura_antiga", "leitura anterior"),
        ("corte_antigo", "corte anterior"),
    ],
)
def test_troca_recusa_leitura_invalida_e_preserva_anterior(
    owner_engine: Engine, time_a: Time, caso: str, mensagem: str
) -> None:
    lida_em = datetime.now(UTC)
    item = ItemSegundaFonte(
        item_tipo="mes",
        item=str(NOV),
        medida="valor",
        situacao="sem_explicacao",
        motivo="diferente",
        valor_crm=1,
        valor_fonte=2,
    )
    with Session(owner_engine) as db, db.begin():
        gravar_youse(db, time_a, "primeira", [item], lida_em=lida_em)
    ajustado = item.model_copy(update={"situacao": "confere", "motivo": None, "valor_crm": 2})
    consulta = text("SELECT base, corte, lida_em, situacao FROM conferencia_segunda_fonte")
    with Session(owner_engine) as db, db.begin():
        with pytest.raises(DBAPIError, match=mensagem):
            gravar_youse(
                db,
                time_a,
                "rejeitada",
                [] if caso == "vazia" else [ajustado],
                CORTE - timedelta(days=1) if caso == "corte_antigo" else CORTE,
                lida_em=lida_em - timedelta(seconds=1) if caso == "leitura_antiga" else lida_em,
            )
        assert db.execute(consulta).one() == ("primeira", CORTE, lida_em, "sem_explicacao")
        gravar_youse(db, time_a, "nova_base", [ajustado], lida_em=lida_em)
        assert db.execute(consulta).one() == ("nova_base", CORTE, lida_em, "confere")


@pytest.mark.parametrize("dia", ["01/11/2026", "2026-11-1", "2026-11-31", "2026-12-01", "texto"])
def test_item_dia_invalido_falha_no_check(owner_engine: Engine, time_a: Time, dia: str) -> None:
    item = ItemSegundaFonte(
        item_tipo="dia",
        item=dia,
        medida="valor",
        situacao="confere",
        valor_crm=0,
        valor_fonte=0,
    )
    with Session(owner_engine) as db, db.begin():
        with pytest.raises(DBAPIError) as erro, db.begin_nested():
            gravar_youse(db, time_a, "base", [item])
        assert getattr(erro.value.orig, "sqlstate", None) == "23514"


def test_apolices_de_situacoes_diferentes_nao_se_agrupam() -> None:
    base = ItemSegundaFonte(
        item_tipo="apolice",
        item="a",
        medida="liquida",
        situacao="sem_explicacao",
        motivo="diferente",
    )
    outra = base.model_copy(update={"item": "b", "situacao": "sem_prova"})
    saida = detalhar_itens([base, outra, base.model_copy(update={"item": "c"})])
    assert [(d.situacao, d.quantidade) for d in saida] == [("sem_explicacao", 2), ("sem_prova", 1)]


def _ficticia(valor_fonte: int, situacao: Situacao = "sem_explicacao") -> list[ItemSegundaFonte]:
    motivo = None if situacao == "confere" else "diferente"
    return [
        ItemSegundaFonte(
            item_tipo="mes",
            item=str(NOV),
            medida="premio_liquido",
            valor_crm=90000,
            valor_fonte=valor_fonte,
            situacao=situacao,
            motivo=motivo,
        )
    ]


def test_aviso_de_diferenca_sem_explicacao(
    time_a: Time, time_b: Time, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-ficticio")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    textos: list[str] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        textos.append(json.loads(pedido.content)["text"])
        return httpx.Response(200, json={"ok": True})

    cliente = httpx.Client(transport=httpx.MockTransport(responder))
    resp = time_a.cliente("editor").post(
        "/producao/youse/coletas", files={"arquivo": ("youse.zip", pacote(mes(NOV)))}
    )
    assert resp.status_code == 200, resp.text
    with Session(owner_engine) as db:
        base = db.execute(
            text(
                "SELECT coleta_id::text FROM producao_youse_mensal"
                " WHERE tenant_id = :t AND competencia = :m"
            ),
            {"t": time_a.tenant, "m": NOV},
        ).scalar_one()

    def rodar(itens: list[ItemSegundaFonte], base_lida: str = base) -> list[str]:
        with Session(owner_engine) as db, db.begin():
            gravar_youse(db, time_a, base_lida, itens)
        textos.clear()
        avisos.verificar(owner_engine, cliente)
        return [t for t in textos if "sem explicação" in t]

    assert rodar(_ficticia(90000, "confere")) == []
    assert rodar(_ficticia(90100, "sem_prova")) == []
    assert rodar(_ficticia(90100), "base-antiga") == []
    [aviso] = rodar(_ficticia(90100))
    assert "Youse 11/2026: 1 item(ns)." in aviso
    for proibido in ("900", "901", "premio", str(time_a.tenant)):
        assert proibido not in aviso
    # passada a hora de silêncio, o mesmo conjunto não repete
    with Session(owner_engine) as db, db.begin():
        db.execute(
            text(
                "UPDATE robo_avisos SET enviado_em = now() - interval '2 days' WHERE tenant_id = :t"
            ),
            {"t": time_a.tenant},
        )
    assert rodar(_ficticia(90100)) == []
    assert len(rodar(_ficticia(90200))) == 1
    with Session(owner_engine) as db:
        sql = text(
            "SELECT count(*) FROM robo_avisos"
            " WHERE tenant_id = :t AND motivo = 'conferencia_sem_explicacao'"
        )
        assert db.execute(sql, {"t": time_a.tenant}).scalar_one() == 2
        assert db.execute(sql, {"t": time_b.tenant}).scalar_one() == 0

    # leitura quebrada de um tenant e envio quebrado de um aviso não calam os outros
    with Session(owner_engine) as db, db.begin():
        gravar_youse(db, time_b, base, _ficticia(90100))
    ler = segunda_fonte.ler

    def ler_quebrado(db: Session, tenant: UUID, *resto: Any, **nomeados: Any) -> Any:
        if tenant == time_b.tenant:
            db.execute(text("SELECT 1/0"))
        return ler(db, tenant, *resto, **nomeados)

    with monkeypatch.context() as m:
        m.setattr(segunda_fonte, "ler", ler_quebrado)
        assert len(rodar(_ficticia(90300))) == 1

    avisar = avisos.avisar

    def avisar_quebrado(engine: Engine, tenant: UUID, *resto: Any, **nomeados: Any) -> int:
        if tenant == time_b.tenant:
            raise RuntimeError("ficticio")
        return avisar(engine, tenant, *resto, **nomeados)

    achados = [(t.tenant, "youse", NOV, 1, "impressao") for t in (time_b, time_a)]
    with monkeypatch.context() as m:
        m.setattr(segunda_fonte, "sem_explicacao", lambda _: achados)
        m.setattr(avisos, "avisar", avisar_quebrado)
        textos.clear()
        assert avisos._avisar_conferencia(owner_engine, cliente) == 1
        assert len(textos) == 1

    # a falha desta parte não derruba o ciclo
    def quebrar(*_: object) -> None:
        raise RuntimeError("ficticio")

    monkeypatch.setattr("app.producao.segunda_fonte.sem_explicacao", quebrar)
    lembrete: list[object] = []

    def lembrar(*argumentos: object) -> int:
        lembrete.append(argumentos)
        return 0

    monkeypatch.setattr(avisos, "_lembrar_justos", lembrar)
    avisos.verificar(owner_engine, cliente)
    assert len(lembrete) == 1


def test_aviso_acha_a_posicao_atual_da_justos(time_a: Time, owner_engine: Engine) -> None:
    base = com_justos(owner_engine, time_a)

    def achadas(base_lida: str) -> list[int]:
        with Session(owner_engine) as db, db.begin():
            corte = db.execute(
                text(
                    "SELECT least(fim, CAST(gerado_em AT TIME ZONE 'America/Sao_Paulo' AS date))"
                    " FROM justos_renda_importacoes WHERE id = CAST(:i AS uuid)"
                ),
                {"i": base},
            ).scalar_one()
            gravar(
                db,
                tenant=time_a.tenant,
                seguradora="justos",
                fonte="extrato",
                mes=FECHADA,
                corte=corte,
                base=base_lida,
                lida_em=datetime.now(UTC),
                itens=[
                    ItemSegundaFonte(
                        item_tipo="mes",
                        item=str(FECHADA),
                        medida="liquida",
                        valor_crm=10000,
                        valor_fonte=10100,
                        situacao="sem_explicacao",
                        motivo="diferente",
                    )
                ],
            )
            return [n for t, _, _, n, _ in sem_explicacao(db) if t == time_a.tenant]

    assert achadas(base) == [1]
    assert achadas("base-antiga") == []
