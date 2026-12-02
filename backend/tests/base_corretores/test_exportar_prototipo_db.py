"""Exportação para os protótipos. Só dados fictícios."""

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

import tests.test_carteira_db as carteira
from app import cli
from app.base_corretores.exportar_prototipo import montar_dados
from tests.base_corretores.test_importador_db import carregar, consultar

CHAVES = {"geradoEm", "seguradoras", "kpis", "corretores", "fila"}
KPIS = {
    "total", "ativos", "prospectos", "verificadosPct", "divergencias", "inativasReceita",
    "semContato", "semCidade", "visitasAtrasadas", "filaAberta",
}  # fmt: skip
CORRETOR = {
    "id", "nome", "nomeFantasia", "cnpj", "susep", "cidade", "bairro", "uf", "etapa",
    "responsavel", "situacaoReceita", "susepSituacao", "ultimaVisita", "proximaVisita",
    "contatos", "interacoes", "vinculos", "razao_social", "nome_fantasia", "susep_alerta",
}  # fmt: skip


Pessoa = carteira.Pessoa


def ler(caminho: Path) -> dict[str, Any]:
    texto = caminho.read_text(encoding="utf-8")
    assert texto.startswith("window.DADOS = ")
    dados: dict[str, Any] = json.loads(
        texto.removeprefix("window.DADOS = ").strip().removesuffix(";")
    )
    return dados


def sql(owner_engine: Engine, s: str, **p: Any) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text(s), p)


@pytest.fixture
def base(owner_engine: Engine, tenant: uuid.UUID) -> None:
    carregar(owner_engine, tenant)
    sql(
        owner_engine,
        "UPDATE corretores SET ultima_visita = '2020-01-06', intervalo_visita_dias = 5",
    )
    sql(
        owner_engine,
        "UPDATE corretores SET cidade = NULL"
        " WHERE id = (SELECT id FROM corretores ORDER BY nome LIMIT 1)",
    )
    sql(
        owner_engine,
        "UPDATE corretores SET situacao_receita = 'BAIXADA'"
        " WHERE id = (SELECT id FROM corretores ORDER BY nome DESC LIMIT 1)",
    )
    sql(owner_engine, "DELETE FROM vinculos_seguradora")
    sql(
        owner_engine,
        "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora, status_planilha,"
        " status_verificado, fonte) SELECT tenant_id, id, s.c, 'cadastrado',"
        " CASE s.c WHEN 'suhai' THEN 'sem_cadastro' WHEN 'bradesco' THEN 'cadastrado'"
        " END::status_vinculo,"
        " 'portal' FROM corretores, (VALUES ('bradesco'), ('suhai'), ('ezze')) s(c)"
        " WHERE id = (SELECT id FROM corretores ORDER BY nome LIMIT 1) ON CONFLICT DO NOTHING",
    )


def test_exporta_contrato(
    owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path, base: None,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    saida = tmp_path / "sub" / "dados.js"
    assert (
        cli.main(
            [
                "base-corretores",
                "exportar-prototipo",
                "--tenant",
                str(tenant),
                "--saida",
                str(saida),
            ]
        )
        == 0
    )
    impresso = capsys.readouterr().out
    d = ler(saida)
    assert set(d) == CHAVES and set(d["kpis"]) == KPIS
    assert all(set(c) == CORRETOR for c in d["corretores"])
    assert impresso == f"Corretores: {len(d['corretores'])}; fila: {len(d['fila'])}\n"
    ordens = [s["ordem"] for s in d["seguradoras"]]
    assert ordens == sorted(ordens) and len(ordens) >= 13 and d["seguradoras"][0] == {
        "codigo": "bradesco", "nome": "Bradesco", "ordem": 1,
    }  # fmt: skip
    assert all(c["cnpj"] is None or len(c["cnpj"]) in (14, 18) for c in d["corretores"]) and any(
        c["cnpj"] and "/" in c["cnpj"] for c in d["corretores"]
    )
    for f in d["fila"]:
        assert {
            "id",
            "tipo",
            "motivo",
            "seguradora",
            "resumo",
            "corretorId",
            "preAprovar",
            "candidatos",
        } == set(f)


def test_kpis_e_exclusao_de_anonimizado(
    owner_engine: Engine, tenant: uuid.UUID, base: None
) -> None:
    with owner_engine.begin() as conn:
        antes = montar_dados(conn, tenant)
    n = antes["kpis"]["total"]
    assert n >= 3
    esperado = consultar(
        owner_engine,
        "SELECT count(*) FILTER (WHERE cidade IS NULL), count(*) FILTER (WHERE situacao_receita"
        " IS NOT NULL AND situacao_receita <> 'ATIVA') FROM corretores",
    )[0]
    assert (antes["kpis"]["semCidade"], antes["kpis"]["inativasReceita"]) == tuple(esperado)
    assert esperado[0] >= 1 and esperado[1] >= 1
    assert antes["kpis"]["visitasAtrasadas"] == n  # 2020 + 5 dias úteis, todos no passado
    assert antes["kpis"]["divergencias"] == 1  # só suhai: sem_cadastro != cadastrado
    assert antes["kpis"]["verificadosPct"] == round(100 * 2 / 3, 1)
    assert antes["kpis"]["filaAberta"] == len(antes["fila"])
    corretor = next(c for c in antes["corretores"] if "suhai" in c["vinculos"])
    assert corretor["vinculos"]["ezze"]["verificado"] is None
    assert corretor["vinculos"]["ezze"]["estado"] == "nao_achado_portal"  # ezze tem fonte portal
    assert corretor["vinculos"]["bradesco"]["estado"] == "confirmado"
    assert corretor["razao_social"] and corretor["susep_alerta"] is None
    assert corretor["proximaVisita"] == "2020-01-13"
    sql(
        owner_engine,
        "UPDATE corretores SET anonimizado_em = now(), documento = NULL WHERE id = :i",
        i=corretor["id"],
    )
    with owner_engine.begin() as conn:
        depois = montar_dados(conn, tenant)
    assert depois["kpis"]["total"] == n - 1
    assert corretor["id"] not in {c["id"] for c in depois["corretores"]}
    assert consultar(owner_engine, "SELECT count(*) FROM corretores")[0][0] == n


def test_cpf_nunca_sai_inteiro(owner_engine: Engine, tenant: uuid.UUID, base: None) -> None:
    with owner_engine.begin() as conn:
        pf = Pessoa(owner_engine, tenant, "pf@exemplo.test", "comercial")
        cid = carteira.inserir_corretor(conn, tenant, pf.id, "100000009")
        cpf = conn.execute(
            text("SELECT documento FROM corretores WHERE id = :i"), {"i": cid}
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO fila_revisao (tenant_id, tipo, corretor_id, payload) VALUES"
                " (:t, 'sem_cnpj', :c, CAST(:p AS jsonb))"
            ),
            {"t": tenant, "c": cid, "p": json.dumps({"campo": f"doc {cpf} / 123.456.789-09"})},
        )
        dados = montar_dados(conn, tenant)
    c = next(c for c in dados["corretores"] if c["id"] == str(cid))
    assert len(cpf) == 11 and c["cnpj"] == f"***.{cpf[3:6]}.{cpf[6:9]}-**"
    saida = json.dumps(dados, ensure_ascii=False)
    assert cpf not in saida and "123.456.789-09" not in saida
    assert "***.456.789-**" in saida
