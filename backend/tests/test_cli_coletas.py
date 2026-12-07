"""Contrato do operador Bradesco com banco e planilhas fictícias."""

import json
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from app.cli import main as cli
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
        }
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

    atual = xls()
    importar("pa.xls", atual, "2026-11-01", 0, "publicada")
    importar("pa.xls", atual, "2026-11-01", 5, "sem_novidade")
    importar("pa.xls", xls(premio=400), "2026-10-01", 6, "previa")
    importar("pa.xls", xls(premio=500), "2026-11-01", 0, "publicada")
    importar("bi.xlsx", xlsx(), "2026-11-27", 6, "previa")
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
        (situacao, gestor.id) for situacao in ("ativo", "previa", "previa", "previa", "substituido")
    ]
