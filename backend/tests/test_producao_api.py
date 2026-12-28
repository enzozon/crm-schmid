"""Produção por HTTP com sessão real e arquivos sintéticos."""

import logging
from datetime import date
from io import BytesIO
from pathlib import Path
from uuid import UUID

import pytest
import xlrd  # type: ignore[import-untyped]
import xlwt  # type: ignore[import-untyped]
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

import tests.test_producao_db as db
from app.auth.deps import nome_cookie
from app.cli import main as cli
from app.logs import mascarar
from app.producao.indicadores import dias_uteis
from tests.conftest import novo_cliente
from tests.producao.test_importadores import NOME, bi_nove_colunas, pdf, xls, xlsx
from tests.test_producao_db import DOC_X, MARCADOR, Pessoa
from tests.test_producao_db import corretores as corretores
from tests.test_producao_db import equipe as equipe

BASE = "/producao"
COMPETENCIA = "2026-10-01"


def entrar(cliente: TestClient, pessoa: Pessoa) -> None:
    cliente.cookies.set(nome_cookie(), pessoa.token)


def carregar(cliente: TestClient, nome: str, conteudo: bytes) -> dict[str, object]:
    resposta = cliente.post(f"{BASE}/importacoes", files={"arquivo": (nome, conteudo)})
    assert resposta.status_code == 201, resposta.text
    assert MARCADOR not in resposta.text
    return resposta.json()  # type: ignore[no-any-return]


def confirmar(cliente: TestClient, previa: dict[str, object], **dados: object) -> int:
    resposta = cliente.post(
        f"{BASE}/importacoes/{previa['id']}/confirmar",
        json={"substitui_esperado": None, "vinculos": [], **dados},
    )
    assert MARCADOR not in resposta.text
    return int(resposta.status_code)


def test_importacao_administrativo_e_conflito(equipe: dict[str, Pessoa]) -> None:
    arquivo = xls()
    with novo_cliente() as cliente:
        assert cliente.get(f"{BASE}/referencias").status_code == 401
        entrar(cliente, equipe["comercial"])
        assert cliente.get(f"{BASE}/referencias").json()["atual"] is None
        assert (
            cliente.post(
                f"{BASE}/importacoes",
                files={"arquivo": ("PremioAceito_2026-10.xls", arquivo)},
            ).status_code
            == 403
        )
        assert cliente.get(f"{BASE}/importacoes").status_code == 403
        assert cliente.put(f"{BASE}/vinculos", json={}).status_code == 403
        entrar(cliente, equipe["administrativo"])
        a = carregar(cliente, "PremioAceito_2026-10.xls", arquivo)
        b = carregar(cliente, "PremioAceito_2026-10.xls", arquivo)
        assert a["total_confere"] == "nao_aplicavel"
        assert confirmar(cliente, a) == 200
        assert confirmar(cliente, b) == 409
        c = carregar(cliente, "PremioAceito_2026-10.xls", arquivo)
        assert c["substitui"] is not None
        assert "Arquivo já importado" in str(c["avisos"])
        assert cliente.delete(f"{BASE}/importacoes/{c['id']}").status_code == 204
        historico = cliente.get(f"{BASE}/importacoes", params={"fonte": "premio_aceito_xls"})
        assert historico.status_code == 200
        assert historico.json()["por_pagina"] == 25
        assert historico.json()["total"] == 3
        assert MARCADOR not in historico.text
        assert cliente.put(f"{BASE}/ramos-internos", json=[]).status_code == 403
        assert (
            cliente.post(
                f"{BASE}/importacoes",
                files={"arquivo": ("outro.txt", b"arquivo")},
            ).status_code
            == 415
        )
        assert (
            cliente.post(
                f"{BASE}/importacoes",
                files={"arquivo": ("outro.xls", b"x" * (20 * 1024**2 + 1))},
            ).status_code
            == 413
        )


def test_carteira_ficha_parcelas_e_csv(
    equipe: dict[str, Pessoa],
    corretores: dict[str, UUID],
    owner_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        previa = carregar(
            cliente,
            "PremioAceito_2026-10.xls",
            xls(documento=DOC_X, segurado=MARCADOR),
        )
        assert confirmar(cliente, previa) == 200
        entrar(cliente, equipe["comercial"])
        x, y = [f"{BASE}/corretoras/{corretores[chave]}" for chave in ("x", "y")]
        lista = cliente.get(f"{BASE}/corretoras", params={"competencia_pa": COMPETENCIA}).json()
        assert lista["total"] == 1
        assert lista["itens"][0]["corretor_id"] == str(corretores["x"])
        assert lista["itens"][0]["documento_mascarado"] != DOC_X
        csv = cliente.get(f"{BASE}/corretoras.csv")
        assert csv.content.startswith(b"\xef\xbb\xbf")
        assert "Content-Disposition" in csv.headers["access-control-expose-headers"]
        assert all(termo not in csv.text for termo in (DOC_X, MARCADOR, "Beta"))
        ficha = cliente.get(x, params={"competencia_pa": COMPETENCIA})
        assert ficha.json()["documento"] == DOC_X
        assert ficha.json()["kpis"]["premio_aceito_atual"] == 4938.24
        assert MARCADOR not in ficha.text
        assert cliente.get(y).status_code == 404
        assert (
            cliente.get(
                f"{BASE}/evolucao", params={"corretor_id": str(corretores["y"])}
            ).status_code
            == 404
        )
        corpo = {"competencia": COMPETENCIA, "busca": MARCADOR, "pagina": 1}
        rota = "/parcelas/consulta"
        assert cliente.post(y + rota, json=corpo).status_code == 404
        resposta = cliente.post(x + rota, json=corpo)
        assert resposta.status_code == 200, resposta.text
        assert resposta.headers["Cache-Control"] == "no-store"
        assert resposta.json()["itens"][0]["segurado_nome"] == MARCADOR
        assert resposta.json()["por_pagina"] == 50
        assert resposta.json()["resumo"] == {"parcelas": 4, "apolices": 1, "premio_total": 4938.24}
        vazia = cliente.post(x + rota, json={**corpo, "pagina": 2}).json()
        assert vazia["itens"] == [] and vazia["total"] == 4
        invalida = cliente.post(x + rota, json={**corpo, "busca": MARCADOR * 201})
        assert invalida.status_code == 422 and MARCADOR not in invalida.text
        acesso = logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            "",
            0,
            '%s - "%s %s HTTP/%s" %s',
            ("cliente", "POST", f"{x}{rota}?busca={MARCADOR}", "1.1", 200),
            None,
        )
        assert MARCADOR not in mascarar(acesso.getMessage())
        entrar(cliente, equipe["gestor_t2"])
        assert cliente.get(x).status_code == 404
        assert cliente.post(x + rota, json=corpo).status_code == 404
        assert cliente.get(f"{BASE}/corretoras").json()["total"] == 0
    assert MARCADOR not in caplog.text
    with owner_engine.connect() as conn:
        auditoria = (
            conn.execute(
                text("SELECT detalhe::text FROM auditoria_producao WHERE acao = 'ler_parcelas'")
            )
            .scalars()
            .all()
        )
        assert auditoria and all(MARCADOR not in linha for linha in auditoria)


def test_pel_precedencia_filtros_e_base_ausente(
    equipe: dict[str, Pessoa],
    corretores: dict[str, UUID],
    owner_engine: Engine,
) -> None:
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        mapa = carregar(cliente, "Mapa.pdf", pdf())
        bi = carregar(cliente, "BI.xlsx", xlsx())
        ref = mapa["referencia"]
        assert bi["referencia"] is None
        assert cliente.get(f"{BASE}/corretoras").json()["total"] == 0
        assert confirmar(cliente, bi, referencia=ref) == 409
        assert confirmar(cliente, mapa, forcar_motivo="Conferência do arquivo sintético") == 200
        assert (
            confirmar(cliente, bi, referencia=ref, forcar_motivo="Conferência do arquivo sintético")
            == 200
        )
        incompleto = carregar(cliente, "Mapa.pdf", pdf(sem_resumo=True))
        assert (
            confirmar(cliente, incompleto, forcar_motivo="Conferência do arquivo sintético") == 422
        )

        # Exercita o casamento pela carteira com um zero oficial e um valor ausente no Mapa.
        with owner_engine.begin() as conn:
            conn.execute(
                text("""
                UPDATE producao_corretor SET corretor_id = :id, realizado = 0, objetivo = NULL
                WHERE id = (SELECT min(c.id) FROM producao_corretor c
                            JOIN importacoes_producao i ON i.id = c.importacao_id
                            WHERE i.id = :mapa AND c.produto = 'total' AND c.periodo = 'mes')
                """),
                {"id": corretores["x"], "mapa": mapa["id"]},
            )
            conn.execute(
                text("""
                UPDATE producao_corretor SET corretor_id = :id, realizado = 99, objetivo = 42
                WHERE id = (SELECT min(c.id) FROM producao_corretor c
                            JOIN importacoes_producao i ON i.id = c.importacao_id
                            WHERE i.id = :bi AND c.produto = 'total' AND c.periodo = 'mes')
                """),
                {"id": corretores["x"], "bi": bi["id"]},
            )
            # spec 042, regra 3: só aparece quem tem realizado no ano
            conn.execute(
                text("""
                UPDATE producao_corretor SET corretor_id = :id, realizado = 10,
                       pct_cresc_real = NULL
                WHERE id = (SELECT min(c.id) FROM producao_corretor c
                            WHERE c.importacao_id = :mapa AND c.produto = 'total'
                              AND c.periodo = 'ano')
                """),
                {"id": corretores["x"], "mapa": mapa["id"]},
            )
        entrar(cliente, equipe["comercial"])
        assert cliente.get(f"{BASE}/referencias").json()["atual"]["referencia"] == ref
        lista = cliente.get(f"{BASE}/corretoras").json()
        assert lista["total"] == 1
        linha = lista["itens"][0]
        assert linha["total"] == 0
        assert linha["fontes"]["realizado"] == "mapa_pdf"
        assert linha["fontes"]["objetivo"] == "bi_xlsx"
        visao = cliente.get(f"{BASE}/visao-geral").json()
        assert visao["kpis"]["realizado"]["valor"] == 0
        assert visao["kpis"]["objetivo"] == {"valor": 42, "fonte": "bi_xlsx"}
        assert cliente.get(f"{BASE}/comparativo", params={"modo": "ano_cheio"}).status_code == 409
        assert cliente.get(f"{BASE}/comparativo").status_code == 409
        assert cliente.get(f"{BASE}/comparativo.csv").status_code == 409


def test_visao_geral_filtrada_usa_segmento_derivado_do_bi(equipe: dict[str, Pessoa]) -> None:
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        previa = carregar(cliente, "bi_2026-12-02.xlsx", bi_nove_colunas(segmentos_do_grupo=False))
        assert confirmar(cliente, previa) == 200
        resposta = cliente.get(f"{BASE}/visao-geral", params={"periodo": "mes", "produto": "auto"})
        assert resposta.status_code == 200, resposta.text
        assert resposta.json()["kpis"]["realizado"] == {"valor": 140.25, "fonte": "bi_xlsx"}


def test_comparativo_proporcional_com_base_parcial(
    equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        mapa = carregar(cliente, "Mapa.pdf", pdf())
        assert confirmar(cliente, mapa, forcar_motivo="Conferência sintética") == 200
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE producao_corretor SET pct_cresc_real = NULL WHERE importacao_id = :id"
                ),
                {"id": mapa["id"]},
            )
            conn.execute(
                text("UPDATE producao_grupo SET pct_cresc_real = NULL WHERE importacao_id = :id"),
                {"id": mapa["id"]},
            )
        url = f"{BASE}/comparativo"
        params = {"busca": "Corretora Inexistente"}
        assert cliente.get(url).status_code == 409
        assert cliente.get(url, params=params).status_code == 409
        assert cliente.get(url + ".csv").status_code == 409
        with owner_engine.begin() as conn:
            conn.execute(
                text("""
                    UPDATE producao_corretor SET pct_cresc_real = 25
                    WHERE importacao_id = :id AND periodo = 'ano'
                      AND produto = 'total' AND realizado > 0
                """),
                {"id": mapa["id"]},
            )
        cabecalho = cliente.get(url + ".csv").text.splitlines()[1]
        for recorte in (params, {"produto": "residencial"}):
            vazio = cliente.get(url, params=recorte)
            assert vazio.status_code == 200
            # recorte sem base com a referência tendo base: 200, linhas do recorte só indisponíveis
            assert all(linha["valor_base"] is None for linha in vazio.json()["linhas"])
            csv_vazio = cliente.get(url + ".csv", params=recorte)
            assert csv_vazio.status_code == 200
            assert cabecalho in csv_vazio.text.lstrip("\ufeff").splitlines()

        resposta = cliente.get(url)
        assert resposta.status_code == 200
        linhas = resposta.json()["linhas"]
        assert len(linhas) == 2
        assert linhas[0]["valor_base"] == pytest.approx(9876)
        assert linhas[0]["base_indisponivel"] is False
        assert linhas[1]["valor_base"] is None
        assert linhas[1]["base_indisponivel"] is True
        assert linhas[1]["status"] is None
        assert cliente.get(url + ".csv").status_code == 200


def test_cli_importa_producao_com_isolamento(
    equipe: dict[str, Pessoa],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    owner_engine: Engine,
) -> None:
    arquivo = tmp_path / f"{MARCADOR}_2026-10.xls"
    arquivo.write_bytes(xls(documento=DOC_X, segurado=MARCADOR))
    with owner_engine.connect() as conn:
        sessoes = conn.execute(text("SELECT count(*) FROM sessoes")).scalar_one()
    sem_referencia = tmp_path / f"{MARCADOR}.xls"
    sem_referencia.write_bytes(arquivo.read_bytes())
    assert (
        cli(["importar-producao", str(sem_referencia), "--tenant", str(equipe["gestor"].tenant)])
        == 1
    )
    saida = capsys.readouterr()
    assert saida.out == ""
    assert saida.err == "Importação recusada (422).\n"
    for papel in ("gestor_t2", "gestor", "gestor"):
        assert cli(["importar-producao", str(arquivo), "--tenant", str(equipe[papel].tenant)]) == 0
        saida = capsys.readouterr()
        assert "Parcelas: 4" in saida.out
        assert all(termo not in saida.out for termo in (DOC_X, MARCADOR))
        assert saida.err == ""
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM sessoes")).scalar_one() == sessoes
    with novo_cliente() as cliente:
        for papel, total in (("gestor", 2), ("gestor_t2", 1)):
            entrar(cliente, equipe[papel])
            resposta = cliente.get(f"{BASE}/importacoes")
            assert resposta.status_code == 200
            historico = resposta.json()
            assert historico["total"] == total
            assert sum(linha["situacao"] == "ativo" for linha in historico["itens"]) == 1
            assert all(
                "automatico" not in linha["resumo"] and linha["importado_por_nome"]
                for linha in historico["itens"]
            )


def test_pa_sem_competencia_pode_ser_datado_na_confirmacao(
    equipe: dict[str, Pessoa],
    corretores: dict[str, UUID],
) -> None:
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        previa = carregar(cliente, "PremioAceito.xls", xls(documento=DOC_X, segurado=MARCADOR))
        assert previa["referencia"] is None
        assert confirmar(cliente, previa) == 422
        assert confirmar(cliente, previa, referencia="2000-01-02") == 422
        assert confirmar(cliente, previa, referencia="2000-01-01") == 200
        url = f"{BASE}/corretoras/{corretores['x']}/parcelas/consulta"
        resposta = cliente.post(url, json={"competencia": "2000-01-01"})
        assert resposta.status_code == 200
        assert resposta.json()["total"] == 4
        assert all(p["segurado_nome"] is None for p in resposta.json()["itens"])


def test_bi_vincula_ocorrencias_pelo_nome_do_pa(
    equipe: dict[str, Pessoa],
    corretores: dict[str, UUID],
) -> None:
    nome_pa = NOME.replace(" ", "  ", 1) + " Ltda"
    nome_bi = nome_pa[:32]
    arquivo = xlsx(titulos=True, repetido=True, data=True, nome_corretor=nome_bi)
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        pa = carregar(cliente, "PA_2026-11.xls", xls(documento=DOC_X, nome_corretor=nome_pa))
        assert pa["nao_vinculados"] == []
        assert cliente.get(f"{BASE}/vinculos").json() == []
        assert confirmar(cliente, pa) == 200
        (vinculo,) = cliente.get(f"{BASE}/vinculos").json()
        assert vinculo["chave_origem"] == " ".join(nome_bi.upper().split())
        assert vinculo["corretor_id"] == str(corretores["x"])

        bi = carregar(cliente, "bi.xlsx", arquivo)
        assert bi["nao_vinculados"] == []
        assert confirmar(cliente, bi, forcar_motivo="Divergência no arquivo de teste") == 200
        assert cliente.get(f"{BASE}/nao-vinculados").json() == []

        entrar(cliente, equipe["gestor_t2"])
        assert cliente.get(f"{BASE}/vinculos").json() == []
        outra_previa = carregar(cliente, "bi.xlsx", arquivo)
        pendentes = outra_previa["nao_vinculados"]
        assert isinstance(pendentes, list)
        assert len(pendentes) == 2
        assert {p["nome_origem"] for p in pendentes} == {nome_bi}


def test_previa_bi_vincula_todos_os_produtos_do_bloco(
    equipe: dict[str, Pessoa],
    corretores: dict[str, UUID],
    owner_engine: Engine,
) -> None:
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        previa = carregar(cliente, "bi.xlsx", xlsx(data=True))
        pendentes = previa["nao_vinculados"]
        assert isinstance(pendentes, list)
        (pendente,) = pendentes
        assert pendente["nome_origem"] == NOME
        assert pendente["motivo"] == "sem_candidato"
        assert (
            confirmar(
                cliente,
                previa,
                forcar_motivo="Divergência no arquivo de teste",
                vinculos=[
                    {"linha_origem": pendente["linha_origem"], "corretor_id": str(corretores["x"])}
                ],
            )
            == 200
        )
        assert cliente.get(f"{BASE}/vinculos").json()[0]["corretor_id"] == str(corretores["x"])

    with owner_engine.connect() as conn:
        linhas = conn.execute(
            text(
                "SELECT produto, periodo, corretor_id FROM producao_corretor"
                " WHERE importacao_id = :importacao"
            ),
            {"importacao": previa["id"]},
        ).all()
    assert {(p, t) for p, t, _ in linhas} == {
        (produto, periodo)
        for produto in ("total", "auto", "residencial", "demais_re")
        for periodo in ("mes", "ano")
    }
    assert {corretor for _, _, corretor in linhas} == {corretores["x"]}


def snapshot_bi(
    app_engine: Engine,
    gestor: Pessoa,
    ref: str,
    grupo: dict[str, tuple[float, float | None]],
    corretoras: list[tuple[str, float]],
    fonte: str = "bi_xlsx",
    *,
    pct_corretoras: float | None = None,
    mensais: tuple[tuple[str, float], ...] = (),
    taxas: dict[str, float] | None = None,
    pct_obj: dict[str, float] | None = None,
    produtos: dict[str, tuple[float, float | None]] | None = None,
    itens: dict[str, tuple[float, float | None]] | None = None,
) -> None:
    """Snapshot sintético com total do grupo por período (e por produto, no ano) e corretoras."""
    with app_engine.begin() as conn:
        db.entrar(conn, gestor)
        importacao = db.nova_previa(conn, fonte, date.fromisoformat(ref))
        grupos = [("total", periodo, r, pct) for periodo, (r, pct) in grupo.items()]
        grupos += [(prod, "ano", r, pct) for prod, (r, pct) in (produtos or {}).items()]
        for produto, periodo, realizado, pct in grupos:
            conn.execute(
                text(
                    "INSERT INTO producao_grupo (tenant_id, importacao_id, produto, periodo,"
                    " realizado, itens, pct_cresc_real, pct_real_obj) VALUES"
                    " (app_current_tenant(), :i, CAST(:prod AS produto_producao),"
                    " CAST(:p AS periodo_producao), :r, 100, :pct, :obj)"
                ),
                {
                    "i": importacao,
                    "prod": produto,
                    "p": periodo,
                    "r": realizado,
                    "pct": pct,
                    "obj": (pct_obj or {}).get(periodo) if produto == "total" else None,
                },
            )
        linhas = [(nome, valor, "ano") for nome, valor in corretoras]
        linhas += [(nome, valor, "mes") for nome, valor in mensais]
        for linha, (nome, realizado, periodo) in enumerate(linhas):
            conn.execute(
                text(
                    "INSERT INTO producao_corretor (tenant_id, importacao_id, linha_origem,"
                    " nome_origem, produto, periodo, realizado, pct_cresc_real, itens,"
                    " pct_cresc_itens) VALUES (app_current_tenant(), :i, :l, :n, 'total',"
                    " CAST(:p AS periodo_producao), :r, :pct, :it, :pit)"
                ),
                {
                    "i": importacao,
                    "l": linha,
                    "n": nome,
                    "p": periodo,
                    "r": realizado,
                    "pct": (taxas or {}).get(nome, pct_corretoras),
                    "it": (itens or {}).get(nome, (None, None))[0] if periodo == "ano" else None,
                    "pit": (itens or {}).get(nome, (None, None))[1] if periodo == "ano" else None,
                },
            )
        db.preparar(conn, importacao)
        db.publicar(conn, importacao, motivo="Conferência sintética")


def test_mapa_antigo_nao_vira_a_ultima_posicao(
    app_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = equipe["gestor"]
    total: dict[str, tuple[float, float | None]] = {"ano": (1000.0, None)}

    def atual() -> tuple[str, str]:
        r = cliente.get(f"{BASE}/referencias").json()["atual"]
        return r["referencia"], r["fonte"]

    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        snapshot_bi(app_engine, gestor, "2026-12-24", total, [])
        snapshot_bi(app_engine, gestor, "2026-11-27", total, [], "mapa_pdf")
        assert atual() == ("2026-12-24", "bi_xlsx")
        snapshot_bi(app_engine, gestor, "2026-12-24", total, [], "mapa_pdf")
        assert atual() == ("2026-12-24", "mapa_pdf")


ANTIGA, NOVA = "Corretora Antiga Ficticia", "Corretora Nova Ficticia"
ATUAIS: list[tuple[str, float]] = [(ANTIGA, 11_619_951.0), (NOVA, 100_000.0)]


@pytest.mark.parametrize("pct", [27.7, None])
def test_comparativo_cartao_usa_total_e_crescimento_oficial_do_grupo(
    equipe: dict[str, Pessoa], app_engine: Engine, pct: float | None
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(app_engine, gestor, "2025-12-30", {"ano": (10_874_885, None)}, [(ANTIGA, 9e6)])
    snapshot_bi(
        app_engine,
        gestor,
        "2026-11-24",
        {"ano": (11_719_951, pct), "mes": (1_000_000, None)},
        ATUAIS,
    )
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        dados = cliente.get(f"{BASE}/comparativo").json()
        kpis = dados["kpis"]
        # corretora nova entra no total do cartão e fica fora do recorte comparável
        # issue #93: sem base do grupo, o cartão fica só nas comparáveis (mesmo conjunto)
        assert kpis["realizado_atual"] == (11_719_951 if pct is not None else 11_619_951)
        assert kpis["realizado_atual_fonte"] == ("grupo" if pct is not None else "corretoras")
        assert kpis["comparaveis_atual"] == 11_619_951
        assert kpis["comparaveis_qtd"] == 1
        assert {linha["nome"]: linha["status"] for linha in dados["linhas"]}[NOVA] == "nova"
        if pct is not None:
            assert kpis["variacao_pct"] == pytest.approx(27.7)
            assert kpis["realizado_base"] == pytest.approx(11_719_951 / 1.277)
            assert kpis["variacao_fonte"] == "grupo"
            assert kpis["variacao_estimada"] is False
            assert dados["base_fonte"] == "crescimento_oficial"
        else:
            fator = 328 / 365
            assert kpis["variacao_estimada"] is True
            assert kpis["variacao_fonte"] == "comparaveis"
            assert kpis["realizado_base"] == pytest.approx(9e6 * fator)
            assert dados["base_fonte"] == "estimativa"
            assert dados["base_referencia"] == "2025-12-30"
            assert dados["fator_estimativa"] == pytest.approx(fator)
        visao = cliente.get(
            f"{BASE}/visao-geral", params={"referencia": "2025-12-30", "periodo": "ano"}
        ).json()
        assert visao["referencia"] == "2025-12-30"
        assert visao["kpis"]["realizado"]["valor"] == 10_874_885


def test_comparativo_usa_pct_objetivo_e_produtos_do_grupo(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(app_engine, gestor, "2025-12-30", {"ano": (10_874_885, None)}, [(ANTIGA, 9e6)])
    snapshot_bi(
        app_engine,
        gestor,
        "2026-11-24",
        {"ano": (11_719_951, 27.7), "mes": (1_000_000, None)},
        ATUAIS,
        pct_obj={"ano": 91.2, "mes": 88.4},
        produtos={"auto": (8_000_000, 30.0), "residencial": (500_000, None)},
    )
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        dados = cliente.get(f"{BASE}/comparativo").json()
        # regra 8.5: escopo grupo sem busca usa a % de objetivo publicada do grupo
        assert dados["kpis"]["pct_real_obj_atual"] == pytest.approx(91.2)
        assert dados["kpis"]["pct_real_obj_mes"] == pytest.approx(88.4)
        produtos = {item["produto"]: item for item in dados["por_produto"]}
        auto = produtos["auto"]
        assert auto["fonte"] == "grupo"
        assert auto["valor_atual"] == 8_000_000
        assert auto["valor_base"] == pytest.approx(8_000_000 / 1.3)
        assert auto["variacao_pct"] == pytest.approx(30.0)
        # sem % oficial do produto: cai no recorte comparável (sem linhas de residencial aqui)
        assert all(item["fonte"] == "comparaveis" for p, item in produtos.items() if p != "auto")
        busca = cliente.get(f"{BASE}/comparativo", params={"busca": "Antiga"}).json()
        assert busca["kpis"]["pct_real_obj_atual"] is None
        assert all(item["fonte"] == "comparaveis" for item in busca["por_produto"])


def test_comparativo_usa_crescimento_oficial_da_corretora_no_bi(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(app_engine, gestor, "2026-11-24", {}, [(ANTIGA, 125.0)], pct_corretoras=25)
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        resposta = cliente.get(f"{BASE}/comparativo")
        assert resposta.status_code == 200, resposta.text
        dados = resposta.json()
        assert dados["base_fonte"] == "crescimento_oficial"
        (linha,) = dados["linhas"]
        assert linha["valor_base"] == pytest.approx(100)
        assert linha["base_estimada"] is False


def test_comparativo_corte_equivalente_real_nao_e_estimativa(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(app_engine, gestor, "2025-12-30", {"ano": (10_874_885, None)}, [(ANTIGA, 9e6)])
    snapshot_bi(app_engine, gestor, "2025-11-24", {"ano": (8e6, None)}, [(ANTIGA, 8e6)])
    snapshot_bi(app_engine, gestor, "2026-11-24", {"ano": (11_719_951, None)}, ATUAIS)
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        dados = cliente.get(f"{BASE}/comparativo").json()
        assert dados["base_fonte"] == "corte_equivalente"
        assert dados["base_referencia"] == "2025-11-24"
        assert dados["fator_estimativa"] is None
        assert dados["kpis"]["variacao_estimada"] is False
        assert dados["kpis"]["realizado_base"] == pytest.approx(8e6)


@pytest.mark.parametrize("corte", ["2025-11-24", "2025-12-30"])
def test_comparativo_mensal_sem_taxa_usa_snapshot_anterior(
    equipe: dict[str, Pessoa], app_engine: Engine, corte: str
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(app_engine, gestor, corte, {}, [(ANTIGA, 400)], mensais=((ANTIGA, 80),))
    snapshot_bi(
        app_engine,
        gestor,
        "2026-11-24",
        {"ano": (500, 25), "mes": (100, None)},
        [(ANTIGA, 500)],
        mensais=((ANTIGA, 100),),
    )
    # issue #93: sem corte equivalente nem snapshot de nov/2025, sem base mensal
    outro_mes = corte == "2025-12-30"
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        resposta = cliente.get(f"{BASE}/comparativo")
        assert resposta.status_code == 200, resposta.text
        dados = resposta.json()
        esperado = None if outro_mes else pytest.approx(100 * (100 - 80) / 80)
        assert dados["kpis"]["variacao_mes_pct"] == esperado
        assert "Variação mensal com base estimada" not in dados["nota_metodo"]


@pytest.mark.parametrize("pct", [-100, -110])
def test_comparativo_rotula_base_mista_e_recorre_ao_corte_quando_taxa_invalida(
    equipe: dict[str, Pessoa], app_engine: Engine, pct: float
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(app_engine, gestor, "2025-11-24", {}, [(ANTIGA, 90), (NOVA, 50)])
    snapshot_bi(
        app_engine,
        gestor,
        "2026-11-24",
        {},
        [(ANTIGA, 125), (NOVA, 25)],
        taxas={ANTIGA: 25, NOVA: pct},
    )
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        resposta = cliente.get(f"{BASE}/comparativo")
        assert resposta.status_code == 200, resposta.text
        dados = resposta.json()
        assert dados["base_fonte"] == "corte_equivalente"
        assert dados["base_referencia"] == "2025-11-24"
        assert dados["usa_crescimento_oficial"] is True
        assert dados["kpis"]["variacao_fonte"] == "comparaveis"
        assert dados["kpis"]["realizado_base"] == pytest.approx(150)
        _, linha_fallback = dados["linhas"]
        assert linha_fallback["valor_base"] == pytest.approx(50)
        assert linha_fallback["base_indisponivel"] is False


@pytest.mark.parametrize("pct", [None, 25])
def test_comparativo_mostra_total_do_grupo_sem_corretoras(
    equipe: dict[str, Pessoa], app_engine: Engine, pct: float | None
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(app_engine, gestor, "2026-11-24", {"ano": (500, pct)}, [])
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        resposta = cliente.get(f"{BASE}/comparativo")
        assert resposta.status_code == 200, resposta.text
        dados = resposta.json()
        assert dados["linhas"] == []
        assert dados["kpis"]["realizado_atual"] == 500
        assert dados["kpis"]["realizado_atual_fonte"] == "grupo"
        assert dados["kpis"]["variacao_fonte"] == ("grupo" if pct is not None else None)


@pytest.mark.parametrize("corte", ["2025-12-31", "2025-12-30", "2025-12-28"])
def test_ano_cheio_aceita_bi_com_corte_a_partir_de_30_12(
    equipe: dict[str, Pessoa], app_engine: Engine, corte: str
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(app_engine, gestor, corte, {"ano": (10_874_885, None)}, [(ANTIGA, 9e6)])
    snapshot_bi(app_engine, gestor, "2026-11-24", {"ano": (11_719_951, None)}, ATUAIS)
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        resposta = cliente.get(f"{BASE}/comparativo", params={"modo": "ano_cheio"})
        if corte == "2025-12-28":
            assert resposta.status_code == 409
            assert "30/12/2025" in resposta.json()["detail"]
            assert "31/12/2025" in resposta.json()["detail"]
            assert cliente.get(f"{BASE}/comparativo").json()["permite_ano_cheio"] is False
            return
        assert resposta.status_code == 200, resposta.text
        dados = resposta.json()
        assert dados["permite_ano_cheio"] is True
        assert dados["base_fonte"] == "ano_cheio"
        assert dados["base_referencia"] == corte
        assert f"BI até {corte[-2:]}/12/2025" in dados["nota_metodo"]
        kpis = dados["kpis"]
        assert kpis["realizado_atual"] == pytest.approx(11_719_951)
        assert kpis["realizado_atual_fonte"] == "grupo"
        assert kpis["realizado_base"] == pytest.approx(10_874_885)
        assert kpis["variacao_fonte"] == "grupo"
        assert kpis["variacao_pct"] == pytest.approx(100 * (11_719_951 - 10_874_885) / 10_874_885)
        assert kpis["comparaveis_atual"] == pytest.approx(11_619_951)
        assert kpis["comparaveis_base"] == pytest.approx(9e6)
        assert kpis["comparaveis_variacao_pct"] == pytest.approx(100 * (11_619_951 - 9e6) / 9e6)


def test_ano_cheio_mapa_31_12_prevalece_sobre_bi(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(app_engine, gestor, "2025-12-30", {"ano": (10e6, None)}, [(ANTIGA, 9e6)])
    snapshot_bi(
        app_engine, gestor, "2025-12-31", {"ano": (11e6, None)}, [(ANTIGA, 95e5)], "mapa_pdf"
    )
    snapshot_bi(app_engine, gestor, "2026-11-24", {"ano": (11_719_951, None)}, ATUAIS)
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        # o Mapa vira a referência padrão; o comparativo é pedido para o BI de 2026
        params = {"modo": "ano_cheio", "referencia": "2026-11-24"}
        dados = cliente.get(f"{BASE}/comparativo", params=params).json()
        assert dados["base_fonte"] == "ano_cheio"
        assert dados["base_referencia"] is None
        assert dados["nota_metodo"] == "Base do Mapa de 31/12 do ano anterior"
        kpis = dados["kpis"]
        assert kpis["realizado_base"] == pytest.approx(11e6)
        assert kpis["variacao_fonte"] == "grupo"
        assert kpis["comparaveis_base"] == pytest.approx(95e5)


def test_ano_cheio_sem_total_grupo_usa_mesmas_corretoras(
    equipe: dict[str, Pessoa], app_engine: Engine
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(app_engine, gestor, "2025-12-30", {}, [(ANTIGA, 9e6)])
    snapshot_bi(app_engine, gestor, "2026-11-24", {"ano": (11_719_951, None)}, ATUAIS)
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        dados = cliente.get(f"{BASE}/comparativo", params={"modo": "ano_cheio"}).json()
        kpis = dados["kpis"]
        assert kpis["realizado_atual_fonte"] == "corretoras"
        assert kpis["realizado_atual"] == pytest.approx(11_619_951)
        assert kpis["realizado_base"] == pytest.approx(9e6)
        assert kpis["variacao_fonte"] == "comparaveis"
        esperado = 100 * (11_619_951 - 9e6) / 9e6
        assert kpis["variacao_pct"] == pytest.approx(esperado)
        assert kpis["comparaveis_variacao_pct"] == pytest.approx(esperado)


def test_coletas_permissoes_ultima_e_conflito(equipe: dict[str, Pessoa]) -> None:
    rota = f"{BASE}/coletas"
    with novo_cliente() as cliente:
        assert cliente.get(f"{rota}/ultima").status_code == 401
        assert cliente.post(rota).status_code == 401
        entrar(cliente, equipe["comercial"])
        assert cliente.get(f"{rota}/ultima").status_code == 403
        assert cliente.post(rota).status_code == 403
        entrar(cliente, equipe["administrativo"])
        vazia = cliente.get(f"{rota}/ultima")
        assert vazia.status_code == 200
        assert vazia.json() is None
        assert cliente.post(rota).status_code == 403

        entrar(cliente, equipe["gestor"])
        criada = cliente.post(rota)
        assert criada.status_code == 201
        coleta = criada.json()
        assert coleta["situacao"] == "pendente"
        assert coleta["pedido_por_nome"]
        assert coleta["criado_em"]
        assert coleta["iniciado_em"] is coleta["concluido_em"] is coleta["resumo"] is None
        conflito = cliente.post(rota)
        assert conflito.status_code == 409
        assert conflito.json() == coleta
        entrar(cliente, equipe["administrativo"])
        assert cliente.get(f"{rota}/ultima").json() == coleta
        entrar(cliente, equipe["gestor_t2"])
        assert cliente.get(f"{rota}/ultima").json() is None


def test_dias_uteis_sem_feriados_nacionais() -> None:
    assert dias_uteis(date(2025, 1, 1), date(2025, 11, 30)) == 230
    assert dias_uteis(date(2025, 12, 1), date(2025, 12, 30)) == 21
    assert dias_uteis(date(2026, 12, 1), date(2026, 12, 31)) == 22
    assert dias_uteis(date(2026, 12, 2), date(2026, 12, 1)) == 0


@pytest.mark.parametrize("com_ultima", [True, False])
def test_comparativo_sem_pct_usa_ultima_oficial_e_dias_uteis(
    equipe: dict[str, Pessoa], app_engine: Engine, com_ultima: bool
) -> None:
    gestor = equipe["gestor"]
    snapshot_bi(
        app_engine,
        gestor,
        "2025-12-30",
        {"ano": (10_000_000, None), "mes": (1_050_000, None)},
        [(ANTIGA, 9e6)],
        mensais=((ANTIGA, 900_000),),
        produtos={"auto": (7_000_000, None)},
    )
    pct = 25.0 if com_ultima else None
    snapshot_bi(
        app_engine,
        gestor,
        "2026-11-24",
        {"ano": (11_000_000, pct)},
        [(ANTIGA, 10e6), (NOVA, 90_000)],
        pct_corretoras=pct,
        produtos={"auto": (8e6, 30.0 if com_ultima else None)},
    )
    snapshot_bi(
        app_engine,
        gestor,
        "2026-12-04",
        {"ano": (11_500_000, None), "mes": (200_000, None)},
        [(ANTIGA, 10_400_000), (NOVA, 100_000)],
        mensais=((ANTIGA, 180_000),),
        produtos={"auto": (8_500_000, None)},
    )

    # (24/11/2025, 04/12/2025]: 4 dias úteis em nov e 4 em dez; 230 jan–nov e 21 em dez
    def incremento(ano: float, mes: float) -> float:
        return (ano - mes) * 4 / 230 + mes * 4 / 21

    base_mes = 1_050_000 * 4 / 22  # 4 de 22 dias úteis de dez/2026
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        resposta = cliente.get(f"{BASE}/comparativo")
        assert resposta.status_code == 200, resposta.text
        dados = resposta.json()
        kpis = dados["kpis"]
        linhas = {linha["nome"]: linha for linha in dados["linhas"]}
        assert kpis["variacao_mes_pct"] == pytest.approx(100 * (200_000 - base_mes) / base_mes)
        assert "mesmo mês de 2025 × 4/22 dias úteis" in dados["nota_metodo"]
        assert kpis["variacao_estimada"] is True
        if not com_ultima:
            # sem BI com % no ano: regra anterior (corte de 30/12 × fração do ano)
            fator = 338 / 365
            assert dados["base_fonte"] == "estimativa"
            assert dados["fator_estimativa"] == pytest.approx(fator)
            assert kpis["realizado_atual"] == 10_400_000
            assert kpis["realizado_atual_fonte"] == "corretoras"
            assert kpis["realizado_base"] == pytest.approx(9e6 * fator)
            assert linhas[NOVA]["status"] == "nova"
            return
        base_grupo = 11e6 / 1.25 + incremento(10e6, 1_050_000)
        assert dados["base_fonte"] == "ultima_oficial"
        assert dados["base_referencia"] == "2026-11-24"
        assert dados["fator_estimativa"] is None
        assert dados["usa_crescimento_oficial"] is False
        assert (
            "Estimada: última % oficial (24/11/2026) + dias úteis de 2025" in (dados["nota_metodo"])
        )
        assert kpis["realizado_atual"] == 11_500_000
        assert kpis["realizado_atual_fonte"] == "grupo"
        assert kpis["variacao_fonte"] == "grupo"
        assert kpis["realizado_base"] == pytest.approx(base_grupo)
        assert kpis["variacao_pct"] == pytest.approx(100 * (11_500_000 - base_grupo) / base_grupo)
        antiga = 8e6 + incremento(9e6, 900_000)
        assert linhas[ANTIGA]["valor_base"] == pytest.approx(antiga)
        assert linhas[ANTIGA]["base_estimada"] is True
        # sem linha no fechamento de 2025: incremento zero
        assert linhas[NOVA]["valor_base"] == pytest.approx(90_000 / 1.25)
        assert kpis["comparaveis_base"] == pytest.approx(antiga + 72_000)
        auto = {item["produto"]: item for item in dados["por_produto"]}["auto"]
        base_auto = 8e6 / 1.3 + 7e6 * 4 / 230
        assert auto["fonte"] == "grupo"
        assert auto["valor_base"] == pytest.approx(base_auto)
        assert auto["variacao_pct"] == pytest.approx(100 * (8_500_000 - base_auto) / base_auto)


@pytest.mark.parametrize("fechamento_grupo", [10e6, 0.0, None])
def test_pct_ano_cheio_usa_o_total_do_grupo(
    equipe: dict[str, Pessoa], app_engine: Engine, fechamento_grupo: float | None
) -> None:
    gestor = equipe["gestor"]
    # corretoras somam diferente do grupo em 2025: cartão do grupo usa só o fechamento do grupo
    grupo_fechamento: dict[str, tuple[float, float | None]] = (
        {"ano": (fechamento_grupo, None)} if fechamento_grupo is not None else {}
    )
    snapshot_bi(app_engine, gestor, "2025-12-30", grupo_fechamento, [(ANTIGA, 9e6)])
    snapshot_bi(
        app_engine, gestor, "2026-11-24", {"ano": (11_719_951, 25.0)}, ATUAIS, pct_corretoras=25.0
    )
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        kpis = cliente.get(f"{BASE}/comparativo").json()["kpis"]
        assert kpis["realizado_atual_fonte"] == "grupo"
        if fechamento_grupo is None:
            assert kpis["realizado_ano_anterior_cheio"] is None
            assert kpis["pct_atingido_ano_anterior"] is None
        else:
            assert kpis["realizado_ano_anterior_cheio"] == pytest.approx(fechamento_grupo)
            assert kpis["pct_atingido_ano_anterior"] == (
                pytest.approx(100 * kpis["realizado_atual"] / fechamento_grupo)
                if fechamento_grupo
                else None
            )
        recorte = cliente.get(f"{BASE}/comparativo", params={"busca": "Antiga"}).json()["kpis"]
        assert recorte["realizado_atual_fonte"] == "corretoras"
        assert recorte["realizado_ano_anterior_cheio"] == pytest.approx(9e6)
        assert recorte["pct_atingido_ano_anterior"] == pytest.approx(100 * 11_619_951 / 9e6)


def test_insights_em_formato_brasileiro(equipe: dict[str, Pessoa], app_engine: Engine) -> None:
    from app.producao.indicadores import _brl, _pct_br

    assert _brl(-18209.54) == "R$ -18.209,54"
    assert _brl(1234567.8) == "R$ 1.234.567,80"
    assert _pct_br(34.34) == "34,3%"

    gestor = equipe["gestor"]
    snapshot_bi(
        app_engine,
        gestor,
        "2026-11-24",
        {},
        [(NOVA, 656.6), (ANTIGA, 343.4), ("Corretora Negativa Ficticia", -18209.54)],
    )
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        visao = cliente.get(f"{BASE}/visao-geral", params={"periodo": "ano"}).json()
        por_codigo = {item["codigo"]: item["texto"] for item in visao["insights"]}
        assert por_codigo["lider"] == f"{NOVA} lidera com 65,7% do PEL positivo"
        assert por_codigo["top5"] == "As cinco maiores concentram 100,0% do PEL positivo"
        assert por_codigo["negativas"] == "1 corretoras com PEL negativo (R$ -18.209,54)"


def pa_ramos(*ramos: tuple[str, object]) -> bytes:
    """Prêmio Aceito sintético com uma parcela por (ramo, ramo interno)."""
    origem = xlrd.open_workbook(file_contents=xls(documento=DOC_X, segurado=MARCADOR))
    modelo = origem.sheet_by_index(0)
    livro = xlwt.Workbook()
    aba = livro.add_sheet("Prêmio Aceito")
    for coluna, valor in enumerate(modelo.row_values(0)):
        aba.write(0, coluna, valor)
    for linha, (ramo, codigo) in enumerate(ramos, 1):
        valores = modelo.row_values(1)
        valores[7], valores[8], valores[19] = ramo, codigo, linha
        for coluna, valor in enumerate(valores):
            aba.write(linha, coluna, valor)
    saida = BytesIO()
    livro.save(saida)
    return saida.getvalue()


def avisos_ramo(previa: dict[str, object]) -> list[str]:
    avisos = previa["avisos"]
    assert isinstance(avisos, list)
    return [a for a in avisos if "ramo sem classificação" in a]


def test_premio_aceito_avisa_ramo_sem_de_para_do_tenant(
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
) -> None:
    with novo_cliente() as cliente:
        for papel, codigo in (("gestor_t2", 13), ("gestor", 12)):
            entrar(cliente, equipe[papel])
            corpo = [{"codigo": codigo, "produto": "residencial"}]
            assert cliente.put(f"{BASE}/ramos-internos", json=corpo).status_code == 200
        previa = carregar(cliente, "PremioAceito_2026-10.xls", xls(documento=DOC_X))
        esperado = (
            "2 parcela(s) de ramo sem classificação, prêmio de R$ 2.469,12 (ramo interno: 13)."
            " Entram como RE sem classificação até o de-para em Ramos internos."
        )
        assert avisos_ramo(previa) == [esperado]
        assert previa["total_confere"] == "nao_aplicavel"
        assert confirmar(cliente, previa) == 200
        historico = cliente.get(f"{BASE}/importacoes").json()["itens"]
        assert esperado in historico[0]["resumo"]["avisos"]
    with owner_engine.connect() as conn:
        produtos = conn.execute(
            text(
                "SELECT produto::text, sum(premio)::text FROM premio_aceito_corretor"
                " WHERE tenant_id = :t GROUP BY produto"
            ),
            {"t": equipe["gestor"].tenant},
        ).all()
    assert dict(produtos) == {"residencial": "2469.12", "re_sem_classificacao": "2469.12"}


def test_premio_aceito_de_auto_ou_com_de_para_nao_avisa(equipe: dict[str, Pessoa]) -> None:
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        corpo = [{"codigo": 12, "produto": "demais_re"}]
        assert cliente.put(f"{BASE}/ramos-internos", json=corpo).status_code == 200
        arquivo = pa_ramos(("AUT", 999), ("aut", ""), ("RE", 12), ("RE", "0012"))
        assert avisos_ramo(carregar(cliente, "PremioAceito_2026-10.xls", arquivo)) == []


@pytest.mark.parametrize(
    ("codigos", "lista"),
    [
        (["", 30, "123.456.789-01", 7, 7, 12345678901], "7, 30, código ilegível, sem código"),
        (list(range(32, 20, -1)), "21, 22, 23, 24, 25, 26, 27, 28, 29, 30 e mais 2"),
    ],
)
def test_aviso_de_ramo_lista_codigos_sem_dado_pessoal(
    equipe: dict[str, Pessoa], codigos: list[object], lista: str
) -> None:
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        arquivo = pa_ramos(*(("RE", c) for c in codigos))
        [aviso] = avisos_ramo(carregar(cliente, "PremioAceito_2026-10.xls", arquivo))
    assert aviso.startswith(f"{len(codigos)} parcela(s)")
    assert f"(ramo interno: {lista})." in aviso
    assert all(t not in aviso for t in (MARCADOR, DOC_X, "Fictícia", "00002", "456"))
