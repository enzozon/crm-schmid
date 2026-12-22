"""Aceite C2, com duas assessorias e contas sintéticas."""

# ruff: noqa: F811
from datetime import date
from io import BytesIO
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi import HTTPException
from httpx2 import Response
from sqlalchemy import Engine, text

from tests.test_metas_c1 import HOJE, Time, time_a, time_b  # noqa: F401


def test_previa_equipe(time_a: Time, time_b: Time) -> None:
    lia = time_a.cliente("lia")
    arquivo = f"data;seguradora;comercial;id_venda;valor;produto\n{HOJE};AXA;lia;00001;180;Auto\n"
    previa = lia.post("/metas/importacoes", files={"arquivo": ("v.csv", arquivo)})
    assert previa.status_code == 200
    url = f"/metas/importacoes/{previa.json()['id']}/confirmar"
    for time, nome in [(time_a, "davi"), (time_b, "lia")]:
        assert time.cliente(nome).post(url).status_code == 404
    assert lia.post(url).status_code == 200
    for nome, esperado in [("lia", 27), ("davi", None), ("editor", 27)]:
        for visao in ["equipe", "historico", "relatorio"]:
            resp = time_a.cliente(nome).get(
                f"/metas/{visao}", params={"competencia": str(HOJE.replace(day=1))}
            )
            linha = next(
                x for x in resp.json()["linhas"] if x["usuario_id"] == str(time_a.ids["lia"])
            )
            assert linha["realizado"] == 18000 and linha["comissao"] == esperado
    assert time_a.cliente("gestor").get("/metas/equipe").status_code == 403
    assert not any(
        x["realizado"] for x in time_b.cliente("lia").get("/metas/equipe").json()["linhas"]
    )


def test_comissao_de_colega_nunca_sai(time_a: Time) -> None:
    """#221: o frontend confia no backend para ocultar a comissão alheia."""
    mes = str(HOJE.replace(day=1))
    for nome, valor in [("lia", "180"), ("davi", "1000")]:
        csv = "data;seguradora;comercial;id_venda;valor;produto\n"
        csv += f"{HOJE};AXA;{nome};{nome};{valor};Auto\n"
        cliente = time_a.cliente(nome)
        previa = cliente.post("/metas/importacoes", files={"arquivo": ("v.csv", csv)})
        assert previa.status_code == 200
        url = f"/metas/importacoes/{previa.json()['id']}/confirmar"
        assert cliente.post(url).status_code == 200
    propria = {"lia": 27, "davi": 150}
    for leitor in ["lia", "davi", "editor"]:
        cliente = time_a.cliente(leitor)
        for visao in ["relatorio", "historico", "equipe"]:
            for periodo in ["mes", "semana", "dia"]:
                for filtro in [None, "lia", "davi"]:
                    params = {"competencia": mes, "periodo": periodo}
                    if filtro:
                        params["usuario_id"] = str(time_a.ids[filtro])
                    resp = cliente.get(f"/metas/{visao}", params=params)
                    assert resp.status_code == 200
                    linhas = {x["usuario_id"]: x["comissao"] for x in resp.json()["linhas"]}
                    for dono, valor_comissao in propria.items():
                        if filtro not in (None, dono):
                            continue
                        visivel = leitor in ("editor", dono)
                        esperado = valor_comissao if visivel else None
                        assert linhas[str(time_a.ids[dono])] == esperado, (leitor, visao, dono)
                    # a comissão alheia não pode sair nem com outro nome no JSON
                    assert "comiss" not in resp.text.replace('"comissao"', "")
        if leitor != "editor":
            minhas = cliente.get("/metas/minhas", params={"competencia": mes}).json()["linhas"]
            assert [x["usuario_id"] for x in minhas] == [str(time_a.ids[leitor])]


def test_motor() -> None:
    from app.metas.motor import alvo_recorrente, centavos, chave, comissao, janela_venda, movimentos

    assert chave("  São   ÁGUIA ") == "sao aguia"
    assert [comissao(x) for x in [18000, 1000, -999]] == [27, 2, 0]
    assert [alvo_recorrente(10, [1, 0, 0, 10, 11][:n]) for n in range(6)] == [
        10,
        11,
        11,
        11,
        11,
        10,
    ]
    assert centavos("1,005") == 101
    assert janela_venda(date(2025, 3, 1)) == date(2025, 2, 28)
    assert janela_venda(date(2025, 3, 2)) == date(2025, 3, 1)
    dias = [date(2025, 2, n) for n in [12, 8, 18]]
    mov = movimentos(
        [(dias[0], {"auto": 18000}), (dias[1], {"auto": 12000}), (dias[2], {"auto": -100})]
    )
    assert mov == [
        (dias[1], "auto", 12000, True),
        (dias[0], "auto", 6000, False),
        (dias[2], "auto", -18100, False),
    ]


def test_limites() -> None:
    from app.metas.arquivos import ler_arquivo

    csv = b"data;seguradora;comercial;id_venda;valor\n" + b"1;2;3;4;5\n" * 5001
    bomba = BytesIO()
    with ZipFile(bomba, "w", ZIP_DEFLATED) as z:
        z.writestr("a.xml", b" " * (25 * 1024**2 + 1))
    for nome, conteudo, status in [
        ("a.csv", csv, 422),
        ("a.xlsx", b"0" * (5 * 1024**2 + 1), 413),
        ("a.xlsx", bomba.getvalue(), 422),
    ]:
        with pytest.raises(HTTPException) as e:
            ler_arquivo(nome, conteudo)
        assert e.value.status_code == status


@pytest.fixture
def dia(monkeypatch: pytest.MonkeyPatch) -> list[date]:
    """Congela somente a data comercial. Sessão e transação permanecem reais."""
    from app.auth.deps import DbDep
    from app.main import app
    from app.metas.contexto import Contexto, contexto

    relogio = [date(2027, 2, 28)]

    def congelado(db: DbDep) -> Contexto:
        ctx = contexto(db)
        ctx.hoje = relogio[0]
        return ctx

    monkeypatch.setitem(app.dependency_overrides, contexto, congelado)
    return relogio


def test_virada_desafio_recorrencia_e_corte(
    time_a: Time, dia: list[date], owner_engine: Engine
) -> None:
    mes = "2027-02-01"
    ontem = "2027-02-28"
    lia = time_a.cliente("lia")
    editor = time_a.cliente("editor")
    uid = str(time_a.ids["lia"])
    alvo = dict(usuario_id=uid, competencia=mes, seguradora_codigo="axa", mensal=10050, divisor=20)
    meta = editor.post("/metas/metas", json=alvo)
    assert meta.status_code == 200
    meta_url = "/metas/metas/" + meta.json()["id"]
    assert lia.patch(meta_url, json={"divisor": 10}).status_code == 200
    assert time_a.cliente("davi").patch(meta_url, json={"divisor": 3}).status_code in (403, 404)
    assert lia.delete(meta_url).status_code == 403
    desafio = dict(usuario_id=uid, starts_on=mes, ends_on=ontem, alvo=10, tipo="contact")
    assert lia.post("/metas/desafios", json=desafio).status_code == 403
    ident = editor.post("/metas/desafios", json=desafio).json()["id"]
    evento = dict(tipo="contact", data=ontem, corretora=" Águia   Azul ", desafio_id=ident)
    assert lia.post("/metas/atividades", json=evento).status_code == 200
    assert (
        lia.post("/metas/atividades", json=evento | {"corretora": "aguia azul"}).status_code == 409
    )
    url = "/metas/desafios/" + ident
    assert editor.patch(url, json={"ends_on": "2027-02-27"}).status_code == 200
    assert lia.get("/metas/minhas").json()["linhas"][0]["desafios"][0]["realizado"] == 0
    assert editor.delete(url).status_code == 200
    assert lia.post("/metas/atividades", json=evento).status_code == 409
    with owner_engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM metas_atividades")) == 1
        assert conn.scalar(text("SELECT count(*) FROM metas_desafio_historico")) == 2
    rotina = {"tipo": "visit", "data": ontem, "corretora": "Nova"}
    atividade = lia.post("/metas/atividades", json=rotina).json()["id"]
    assert lia.post("/metas/atividades", json=rotina | {"data": "2027-02-27"}).status_code == 409
    venda_desafio = editor.post("/metas/desafios", json=desafio | {"tipo": "sale"}).json()["id"]
    assert (
        editor.patch(
            "/metas/configuracao",
            json={
                "vigencias_novas": [
                    dict(
                        tipo="acumulado",
                        usuario_id=uid,
                        seguradora_codigo="bradesco",
                        active_from=mes,
                    )
                ]
            },
        ).status_code
        == 200
    )
    corte = dict(seguradora="bradesco", data="2027-02-18", produtos={"Auto": "180"})

    def confirmar_corte(c: dict[str, Any]) -> None:
        p = lia.post("/metas/acumulados", json=c)
        assert p.status_code == 200
        assert lia.post(f"/metas/importacoes/{p.json()['id']}/confirmar").status_code == 200

    confirmar_corte(corte)
    assert lia.get("/metas/minhas").json()["linhas"][0]["desafios"][0]["realizado"] == 0
    confirmar_corte(corte | {"data": "2027-02-08", "produtos": {"Auto": "120"}})
    linha = lia.get("/metas/minhas").json()["linhas"][0]
    assert (linha["realizado"], linha["comissao"], linha["desafios"][0]["realizado"]) == (
        18000,
        27,
        6000,
    )
    assert (
        lia.post(
            "/metas/acumulados", json=corte | {"produtos": {"Áuto": "1", "auto": "2"}}
        ).status_code
        == 422
    )
    assert lia.post("/metas/acumulados", json=corte | {"total_mapa": "0"}).status_code == 422

    def previa(data: str, ident: str) -> Response:
        csv = f"data;seguradora;comercial;id_venda;valor\n{data};axa;lia;{ident};1,005"
        return lia.post("/metas/importacoes", files={"arquivo": ("v.csv", csv)})

    venda = previa("2027-02-20", "001").json()["id"]
    assert lia.post(f"/metas/importacoes/{venda}/confirmar").status_code == 200
    atrasada = previa(ontem, "001").json()["id"]
    dia[0] = date(2027, 3, 1)
    assert editor.delete(meta_url).status_code == 409
    assert lia.patch(meta_url, json={"mensal": 1}).status_code == 409
    assert editor.delete("/metas/desafios/" + venda_desafio).status_code == 409
    assert lia.post("/metas/atividades", json=rotina).status_code == 422
    assert lia.delete("/metas/atividades/" + atividade).status_code == 409
    assert lia.post(f"/metas/importacoes/{atrasada}/confirmar").status_code == 409
    permitida = previa(ontem, "002").json()["id"]
    assert lia.post(f"/metas/importacoes/{permitida}/confirmar").status_code == 200
    confirmar_corte(corte | {"data": ontem, "produtos": {"Auto": "-100"}})
    anterior = lia.get("/metas/relatorio").json()
    linha = next(x for x in anterior["linhas"] if x["usuario_id"] == uid)
    assert anterior["estado"] == "Em fechamento"
    assert linha["realizado"] == -9798 and linha["comissao"] == 0
    assert next(s for s in linha["seguradoras"] if s["seguradora_codigo"] == "bradesco")[
        "produtos"
    ] == {"auto": -10000}
    atual = lia.get("/metas/minhas").json()["linhas"][0]
    assert atual["realizado"] == 0 and atual["seguradoras"][0]["mensal"] == 10050
    nova = lia.patch(meta_url, json={"competencia": "2027-03-01", "mensal": 2500})
    assert nova.status_code == 200 and nova.json()["id"] != meta.json()["id"]
    assert editor.delete("/metas/metas/" + nova.json()["id"]).status_code == 200
    assert lia.get("/metas/minhas").json()["linhas"][0]["seguradoras"] == []
    dia[0] = date(2027, 3, 2)
    assert previa(ontem, "002").status_code == 409
    assert lia.get("/metas/relatorio").json()["estado"] == "Fechado"


def test_lotes_inversos(time_a: Time) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    clientes = [time_a.cliente("lia"), time_a.cliente("lia")]
    urls = []
    for i, cliente in enumerate(clientes):
        ordem = ["axa", "bradesco"] if i == 0 else ["bradesco", "axa"]
        arquivo = "data;seguradora;comercial;id_venda;valor\n" + "\n".join(
            f"{HOJE};{s};lia;0{i};10" for s in ordem
        )
        p = cliente.post("/metas/importacoes", files={"arquivo": ("v.csv", arquivo)})
        urls.append("/metas/importacoes/" + p.json()["id"] + "/confirmar")
    inicio = Barrier(2, timeout=10)

    def confirmar(i: int) -> int:
        inicio.wait()
        return clientes[i].post(urls[i]).status_code

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(confirmar, range(2))) == [200, 200]
    assert clientes[0].get("/metas/minhas").json()["linhas"][0]["realizado"] == 4000


@pytest.mark.parametrize(
    ("dia", "bloco", "fim"),
    [(7, 1, 7), (8, 2, 14), (14, 2, 14), (15, 3, 21), (21, 3, 21), (22, 4, 28)],
)
def test_marcos(dia: int, bloco: int, fim: int) -> None:
    from app.metas.motor import marco

    assert marco(date(2027, 2, dia)) == (7 * (bloco - 1) + 1, fim, bloco)


@pytest.mark.parametrize(
    ("valor", "cor"),
    [
        (8000, "vermelho"),
        (8001, "laranja"),
        (8999, "laranja"),
        (9000, "amarelo"),
        (9999, "amarelo"),
        (10000, "verde"),
        (-1, "vermelho"),
    ],
)
def test_cores(valor: int, cor: str) -> None:
    from app.metas.motor import desempenho

    assert desempenho(valor, 10000)[1] == cor
    assert desempenho(valor, 0) == (None, "Sem meta")


def test_rls_das_tabelas(
    time_a: Time, time_b: Time, owner_engine: Engine, app_engine: Engine
) -> None:
    from tests.conftest import criar_sessao
    from tests.test_carteira_db import contexto

    tabelas = [
        "metas_financeiras",
        "metas_desafios",
        "metas_desafio_historico",
        "metas_atividades",
        "metas_vendas",
        "metas_acumulados",
        "metas_importacoes_previas",
    ]
    t, u = time_a.tenant, time_a.ids["lia"]
    with owner_engine.begin() as conn:
        for tabela, campos, valores in [
            (
                "metas_financeiras",
                "seguradora_codigo,competencia,mensal,divisor,week4",
                "'axa','2026-01-01',1,1,1",
            ),
            (
                "metas_vendas",
                "seguradora_codigo,id_venda,data,valor",
                "'axa','0001',current_date,1",
            ),
            ("metas_acumulados", "seguradora_codigo,data,produtos", "'bradesco',current_date,'{}'"),
        ]:
            conn.execute(
                text(
                    f"INSERT INTO {tabela}(tenant_id,usuario_id,{campos}) VALUES (:t,:u,{valores})"
                ),
                {"t": t, "u": u},
            )
        d = conn.scalar(
            text("""INSERT INTO metas_desafios(tenant_id,usuario_id,tipo,starts_on,ends_on,alvo)
            VALUES (:t,:u,'contact',current_date,current_date,1) RETURNING id"""),
            {"t": t, "u": u},
        )
        conn.execute(
            text("""INSERT INTO metas_desafio_historico
                (tenant_id,usuario_id,ator,desafio_id,antes,depois)
            VALUES (:t,:u,:ator,:d,'{}','{}')"""),
            {"t": t, "u": u, "ator": time_a.ids["editor"], "d": d},
        )
        conn.execute(
            text("""INSERT INTO metas_atividades
                (tenant_id,usuario_id,tipo,data,broker_key,desafio_id)
            VALUES (:t,:u,'contact',current_date,'ficticia',:d)"""),
            {"t": t, "u": u, "d": d},
        )
        conn.execute(
            text("""INSERT INTO metas_importacoes_previas(tenant_id,criado_por,tipo,payload)
            VALUES (:t,:u,'vendas','[]')"""),
            {"t": t, "u": u},
        )
    for time, nome in [(time_a, "lia"), (time_a, "editor"), (time_a, "davi"), (time_b, "editor")]:
        token = criar_sessao(owner_engine, time.tenant, time.ids[nome])
        with app_engine.begin() as conn:
            contexto(conn, time.tenant, token)
            for tabela in tabelas:
                visivel = time == time_a
                if tabela == "metas_importacoes_previas":
                    visivel = visivel and nome == "lia"
                if tabela == "metas_desafio_historico":
                    visivel = visivel and nome == "editor"
                assert conn.scalar(text(f"SELECT count(*) FROM {tabela}")) == int(visivel)


def test_layout_alias_ttl_e_titular(time_a: Time, owner_engine: Engine) -> None:
    from app import cli

    lia = time_a.cliente("lia")
    davi = time_a.cliente("davi")
    assert (
        time_a.cliente("editor")
        .patch(
            "/metas/configuracao",
            json={"aliases_novos": [{"alias": "AzÚl Fictícia", "seguradora_codigo": "axa"}]},
        )
        .status_code
        == 200
    )
    cab = "data;seguradora;comercial;id_venda;valor"
    r = f"{HOJE};Azul-Ficticia;lia;001;1,005"
    p = lia.post(
        "/metas/importacoes", files={"arquivo": ("a.csv", f"{cab};produto\n{r};Máquinas")}
    ).json()
    url = f"/metas/importacoes/{p['id']}/confirmar"
    assert lia.post(url).status_code == 200
    with owner_engine.connect() as conn:
        assert tuple(
            conn.execute(text("SELECT id_venda,produto,produto_key FROM metas_vendas")).one()
        ) == ("001", "Máquinas", "maquinas")
    assert lia.post(url).status_code == 404

    def previa(csv: str) -> Response:
        return lia.post("/metas/importacoes", files={"arquivo": ("a.csv", csv)})

    assert previa(f"{cab}\n{r}\n{r}").status_code == 422
    assert previa(f"{cab}\n{r.replace('lia;', 'davi;')}").status_code == 422
    conflito = davi.post(
        "/metas/importacoes", files={"arquivo": ("a.csv", f"{cab}\n{r.replace('lia;', 'davi;')}")}
    )
    assert conflito.status_code == 409 and conflito.json()["detail"] == "Conflito de registro"
    p = previa(f"{cab}\n{r}").json()
    assert p["iguais"] == 1
    assert lia.get("/metas/minhas").json()["linhas"][0]["seguradoras"][0]["produtos"] == {
        "maquinas": 101
    }
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE metas_importacoes_previas SET expira_em=now()-interval '1 second'")
        )
    assert lia.post(f"/metas/importacoes/{p['id']}/confirmar").status_code == 404
    assert cli.main(["limpar-previas-metas"]) == 0
    with owner_engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM metas_importacoes_previas")) == 0


def test_xlsx_selecao_e_teto() -> None:
    from openpyxl import Workbook

    from app.metas.arquivos import ler_arquivo

    livro = Workbook()
    folha = livro.create_sheet("Teste")
    folha.cell(60, 1, "Dia")
    for i, campo in enumerate(["seguradora", "comercial", "Código", "valor", "produto"], 2):
        folha.cell(60, i, campo)
    for i in range(5000):
        folha.append([date(2027, 2, 1), "axa", "lia", f"{i:05d}", 1.005, "Auto"])

    def ler() -> list[dict[str, str]]:
        saida = BytesIO()
        livro.save(saida)
        return ler_arquivo(
            "amostra.xlsx", saida.getvalue(), "Teste", 60, {"data": "Dia", "id_venda": "Código"}
        )

    dados = ler()
    assert len(dados) == 5000 and dados[0]["id_venda"] == "00000" and dados[-1]["produto"] == "Auto"
    folha.append(["2027-02-01", "axa", "lia", "05000", 1, "Auto"])
    with pytest.raises(HTTPException) as erro:
        ler()
    assert erro.value.status_code == 422


def test_meta_diaria_herdada_divide_pelos_dias_uteis_do_mes_exibido(
    time_a: Time, dia: list[date]
) -> None:
    dia[0] = date(2026, 8, 10)
    editor = time_a.cliente("editor")
    lia = time_a.cliente("lia")
    uid = str(time_a.ids["lia"])
    criada = editor.post(
        "/metas/metas",
        json=dict(
            usuario_id=uid,
            competencia="2026-08-01",
            seguradora_codigo="axa",
            mensal=20000,
            divisor=10,
        ),
    )
    assert criada.status_code == 200
    # No próprio mês gravado (ago/2026), usa o divisor gravado (10).
    ago = lia.get("/metas/minhas", params={"competencia": "2026-08-01", "periodo": "dia"}).json()
    assert ago["linhas"][0]["seguradoras"][0]["alvo"] == 2000
    # Vira o mês: set/2026 tem 20 dias úteis (feriados 7/9 e 8/9 Vitória), sem meta própria.
    dia[0] = date(2026, 9, 10)
    set_herdada = lia.get(
        "/metas/minhas", params={"competencia": "2026-09-01", "periodo": "dia"}
    ).json()
    assert set_herdada["linhas"][0]["seguradoras"][0]["alvo"] == 1000
    # Mudar só o mensal em out/2026 (21 dias úteis) não copia o divisor de agosto.
    dia[0] = date(2026, 10, 13)
    revisada = editor.patch(
        f"/metas/metas/{criada.json()['id']}",
        json={"competencia": "2026-10-01", "mensal": 21000},
    )
    assert revisada.status_code == 200
    out = lia.get("/metas/minhas", params={"competencia": "2026-10-01", "periodo": "dia"}).json()
    assert out["linhas"][0]["seguradoras"][0]["alvo"] == 1000
    dia[0] = date(2026, 9, 10)
    # Divisor gravado explicitamente para set/2026 volta a valer.
    assert (
        editor.patch(
            f"/metas/metas/{criada.json()['id']}",
            json={"competencia": "2026-09-01", "divisor": 5},
        ).status_code
        == 200
    )
    set_propria = lia.get(
        "/metas/minhas", params={"competencia": "2026-09-01", "periodo": "dia"}
    ).json()
    assert set_propria["linhas"][0]["seguradoras"][0]["alvo"] == 4000
