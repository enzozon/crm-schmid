"""Contrato do operador Bradesco com banco e planilhas fictícias."""

import json
from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from uuid import UUID

import pytest
import xlrd  # type: ignore[import-untyped]
import xlwt  # type: ignore[import-untyped]
from openpyxl import load_workbook
from sqlalchemy import Engine, text

from app.auth.deps import nome_cookie
from app.cli import main as cli
from app.producao.importacoes import impressao_conteudo
from app.producao.importadores import LoteNormalizado, ler_arquivo
from tests.conftest import novo_cliente
from tests.producao.test_importadores import pdf, xls, xlsx
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe


def test_coleta_cli(
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gestor = equipe["gestor"]
    iniciar = ["coleta-iniciar", "--tenant", str(gestor.tenant)]
    assert cli(iniciar) == 4
    assert capsys.readouterr().out == ""

    with owner_engine.begin() as conn:
        pendente = conn.execute(
            text("""
                INSERT INTO coletas_bradesco (tenant_id, pedido_por)
                VALUES (:t, :u) RETURNING id
            """),
            {"t": gestor.tenant, "u": gestor.id},
        ).scalar_one()
    assert cli([*iniciar, "--agenda"]) == 0
    assert capsys.readouterr().out == f"{pendente}\n"
    assert cli([*iniciar, "--agenda"]) == 3
    assert capsys.readouterr().out == ""

    resumo = tmp_path / "resumo.json"
    conteudo = {
        "bi_xlsx": {
            "referencia": "2026-12-07",
            "situacao": "publicada",
            "corretoras": 2,
            "linhas": 4,
            "parcelas": 0,
            "pendencias": 0,
        },
        "mapa": "sem_dados",
    }
    resumo.write_text(json.dumps(conteudo), encoding="utf-8")
    finalizar = [
        "coleta-finalizar",
        "--id",
        str(pendente),
        "--situacao",
        "concluida",
        "--resumo",
        str(resumo),
        "--tentativas",
        "2",
        "--tenant",
    ]
    assert cli([*finalizar, str(equipe["gestor_t2"].tenant)]) == 1
    assert cli([*finalizar, str(gestor.tenant)]) == 0
    with owner_engine.begin() as conn:
        estado = conn.execute(
            text("SELECT * FROM coletas_bradesco WHERE id = :id"), {"id": pendente}
        ).one()
        assert estado.situacao == "concluida"
        assert estado.iniciado_em <= estado.concluido_em
        assert estado.resumo == conteudo
        assert estado.tentativas == 2
    assert capsys.readouterr().out == ""

    assert cli([*iniciar, "--agenda"]) == 0
    agendada = UUID(capsys.readouterr().out.strip())
    with owner_engine.begin() as conn:
        pedido_por = conn.execute(
            text("""
                UPDATE coletas_bradesco SET iniciado_em = now() - interval '31 minutes'
                WHERE id = :id RETURNING pedido_por
            """),
            {"id": agendada},
        ).scalar_one()
        assert pedido_por is None
    assert cli([*iniciar, "--agenda"]) == 0
    assert UUID(capsys.readouterr().out.strip()) != agendada
    with owner_engine.begin() as conn:
        assert (
            conn.execute(
                text("SELECT situacao FROM coletas_bradesco WHERE id = :id"), {"id": agendada}
            ).scalar_one()
            == "erro"
        )


def test_importacao_automatica(
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gestor = equipe["gestor"]

    def importar(nome: str, dados: bytes, referencia: str, codigo: int, situacao: str) -> None:
        arquivo = tmp_path / nome
        arquivo.write_bytes(dados)
        assert (
            cli(
                [
                    "importar-producao",
                    str(arquivo),
                    "--tenant",
                    str(gestor.tenant),
                    "--referencia",
                    referencia,
                    "--automatico",
                ]
            )
            == codigo
        )
        saida = capsys.readouterr()
        assert saida.err == ""
        assert len(saida.out.splitlines()) == 1
        registro = json.loads(saida.out)
        assert set(registro) == {
            "fonte",
            "referencia",
            "situacao",
            "corretoras",
            "linhas",
            "parcelas",
            "pendencias",
        }
        assert registro["situacao"] == situacao
        assert registro["referencia"] == referencia

    def bi(realizado_ano: int, autor: str) -> bytes:
        # Total do grupo igual à soma dos corretores, para a prévia ser publicável.
        livro = load_workbook(BytesIO(xlsx()))
        aba = livro["Export"]
        aba["D2"], aba["G2"], aba["G3"], aba["G4"] = -1998, realizado_ano, realizado_ano, 0
        livro.properties.creator = autor
        saida = BytesIO()
        livro.save(saida)
        return saida.getvalue()

    def pa_vazio() -> bytes:
        # Só o cabeçalho do Prêmio Aceito: mês ainda sem parcelas.
        origem = xlrd.open_workbook(file_contents=xls()).sheet_by_index(0)
        livro = xlwt.Workbook()
        aba = livro.add_sheet("Prêmio Aceito")
        for coluna, valor in enumerate(origem.row_values(0)):
            aba.write(0, coluna, valor)
        saida = BytesIO()
        livro.save(saida)
        return saida.getvalue()

    atual = xls()
    importar("pa.xls", pa_vazio(), "2026-12-01", 5, "sem_novidade")
    importar("pa.xls", atual, "2026-11-01", 0, "publicada")
    importar("pa.xls", atual, "2026-11-01", 5, "sem_novidade")
    importar("pa.xls", xls(premio=400), "2026-10-01", 6, "previa")
    importar("pa.xls", xls(premio=500), "2026-11-01", 0, "publicada")
    importar("bi.xlsx", xlsx(), "2026-11-27", 6, "previa")
    assert bi(105, "a") != bi(105, "b")
    importar("bi.xlsx", bi(105, "a"), "2026-11-27", 0, "publicada")
    importar("bi.xlsx", bi(105, "b"), "2026-11-27", 5, "sem_novidade")
    importar("bi.xlsx", bi(110, "c"), "2026-11-27", 0, "publicada")
    importar("mapa.pdf", pdf(sem_resumo=True), "2026-11-27", 6, "previa")
    with owner_engine.begin() as conn:
        importacoes = conn.execute(
            text("""
                SELECT situacao, importado_por FROM importacoes_producao
                WHERE tenant_id = :t ORDER BY situacao::text
            """),
            {"t": gestor.tenant},
        ).all()
    assert importacoes == [
        (situacao, gestor.id)
        for situacao in (
            "ativo",
            "ativo",
            "previa",
            "previa",
            "previa",
            "substituido",
            "substituido",
        )
    ]
    with novo_cliente() as cliente:
        cliente.cookies.set(nome_cookie(), gestor.token)
        itens = cliente.get("/producao/importacoes").json()["itens"]
    # Coleta automática não aparece no histórico como feita pelo gestor.
    assert len(itens) == 7
    assert all(item["resumo"]["automatico"] is True for item in itens)

    # Mesmo conteúdo em nova referência publica; divergência de referência/dia/arquivo recusa (1).
    importar("bi.xlsx", bi(110, "d"), "2026-11-28", 0, "publicada")
    for nome, dados, ref in (
        ("pa.xls", pa_vazio(), "2026-12-15"),
        ("PremioAceito_2026-12.xls", pa_vazio(), "2026-11-01"),
        ("invalido.xlsx", b"nao e xlsx", "2026-11-28"),
    ):
        caminho = tmp_path / nome
        caminho.write_bytes(dados)
        assert (
            cli(
                [
                    "importar-producao",
                    str(caminho),
                    "--tenant",
                    str(gestor.tenant),
                    "--referencia",
                    ref,
                    "--automatico",
                ]
            )
            == 1
        )
        assert "422" in capsys.readouterr().err


def test_impressao_conteudo_deterministica() -> None:
    lote_bi = ler_arquivo("bi.xlsx", xlsx())
    # Reordenar linhas, deslocar linha_origem e variar escala de Decimal/-0.0 não muda o hash.
    lote_bi_reordenado = LoteNormalizado(
        fonte=lote_bi.fonte,
        grupo=[
            replace(
                g,
                realizado=Decimal(f"{g.realizado:.2f}") if g.realizado is not None else None,
            )
            for g in reversed(lote_bi.grupo)
        ],
        producao=[
            replace(
                p,
                linha_origem=p.linha_origem + 10,
                linha_origem_corretor=p.linha_origem_corretor + 10,
                realizado=Decimal("-0.0")
                if p.realizado == 0
                else (Decimal(f"{p.realizado:.2f}") if p.realizado is not None else None),
            )
            for p in reversed(lote_bi.producao)
        ],
    )
    assert impressao_conteudo(lote_bi) == impressao_conteudo(lote_bi_reordenado)

    # Homônimos trocando valores entre si precisam gerar hashes diferentes.
    base = lote_bi.producao[0]
    h1_a = replace(
        base, linha_origem=3, linha_origem_corretor=3, produto="auto", realizado=Decimal("100")
    )
    h1_r = replace(
        base, linha_origem=4, linha_origem_corretor=3, produto="residencial", realizado=Decimal("0")
    )
    h2_a = replace(
        base, linha_origem=5, linha_origem_corretor=5, produto="auto", realizado=Decimal("0")
    )
    h2_r = replace(
        base,
        linha_origem=6,
        linha_origem_corretor=5,
        produto="residencial",
        realizado=Decimal("50"),
    )
    lote_h1 = LoteNormalizado(fonte="bi_xlsx", producao=[h1_a, h1_r, h2_a, h2_r])
    lote_h2 = LoteNormalizado(
        fonte="bi_xlsx",
        producao=[
            h1_a,
            replace(h2_r, linha_origem=4, linha_origem_corretor=3),
            h2_a,
            replace(h1_r, linha_origem=6, linha_origem_corretor=5),
        ],
    )
    assert impressao_conteudo(lote_h1) != impressao_conteudo(lote_h2)

    # Prêmio Aceito com parcelas em outra ordem e prêmio em outra escala mantém o mesmo hash.
    lote_pa = ler_arquivo("pa.xls", xls())
    lote_pa_reordenado = LoteNormalizado(
        fonte=lote_pa.fonte,
        parcelas=[
            replace(p, linha_origem=p.linha_origem + 5, premio=Decimal(f"{p.premio:.4f}"))
            for p in reversed(lote_pa.parcelas)
        ],
    )
    assert impressao_conteudo(lote_pa) == impressao_conteudo(lote_pa_reordenado)


def test_mapa_sem_dados_nao_toca_o_acumulado_do_metas(
    equipe: dict[str, Pessoa], owner_engine: Engine, tmp_path: Path
) -> None:
    gestor = equipe["gestor"]
    with owner_engine.begin() as conn:
        coleta = conn.execute(
            text("""
                INSERT INTO coletas_bradesco (tenant_id, pedido_por, situacao, iniciado_em)
                VALUES (:t, :u, 'rodando', now()) RETURNING id
            """),
            {"t": gestor.tenant, "u": gestor.id},
        ).scalar_one()
    consulta = text("""
        SELECT (SELECT count(*) FROM metas_acumulados) a,
               (SELECT count(*) FROM metas_leituras_coleta) l
    """)
    with owner_engine.begin() as conn:
        antes = tuple(conn.execute(consulta).one())
    resumo = tmp_path / "resumo.json"
    resumo.write_text(json.dumps({"mapa": "sem_dados"}), encoding="utf-8")
    args = ["coleta-finalizar", "--id", str(coleta), "--situacao", "concluida"]
    assert cli([*args, "--resumo", str(resumo), "--tenant", str(gestor.tenant)]) == 0
    with owner_engine.begin() as conn:
        assert tuple(conn.execute(consulta).one()) == antes
        assert conn.execute(
            text("SELECT resumo FROM coletas_bradesco WHERE id = :i"), {"i": coleta}
        ).scalar_one() == {"mapa": "sem_dados"}


def test_bi_automatico_compara_filtros_sem_as_datas(
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant = equipe["gestor"].tenant

    def importar(dia: str, filtro: str, esperado: int) -> dict[str, object]:
        livro = load_workbook(BytesIO(xlsx()))
        aba = livro["Export"]
        aba["D2"], aba["G2"], aba["G3"], aba["G4"] = -1998, 105, 105, 0
        aba.append([f"Filtros aplicados:\nSegmento: {filtro}\nAtualizado até: {dia}/12/2026"])
        arquivo = tmp_path / "bi.xlsx"
        livro.save(arquivo)
        args = [
            "importar-producao",
            str(arquivo),
            "--tenant",
            str(tenant),
            "--automatico",
            "--referencia",
            f"2026-12-{dia}",
        ]
        assert cli(args) == esperado
        registro: dict[str, object] = json.loads(capsys.readouterr().out)
        return registro

    assert importar("10", "Todos", 0)["situacao"] == "publicada"
    assert importar("11", "Todos", 0)["situacao"] == "publicada"
    # Conteúdo e referência iguais aos do ativo, com outro filtro.
    assert importar("11", "RE", 6)["filtros_bi_alterados"] is True
    with owner_engine.begin() as conn:
        ativo, previa = (
            conn.execute(
                text("""
                SELECT resumo ->> 'filtros_bi' FROM importacoes_producao
                 WHERE tenant_id = :t AND referencia = '2026-12-11'
                 ORDER BY situacao::text
            """),
                {"t": tenant},
            )
            .scalars()
            .all()
        )
    assert "Segmento: Todos" in ativo
    assert "Segmento: RE" in previa
