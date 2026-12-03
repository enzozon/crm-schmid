"""listar_base no banco, como crm_app sob RLS. Só dados fictícios."""

import uuid
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import Connection, Engine, text

import tests.test_carteira_db as carteira
from app.base_corretores.estado import listar_base
from app.base_corretores.relatorios import gerar_regras_xlsx
from tests.conftest import criar_inquilino

Pessoa = carteira.Pessoa


def vincular(
    conn: Connection, tenant: uuid.UUID, corretor: Any, seg: str, planilha: str,
    verificado: str | None, fonte: str,
) -> None:  # fmt: skip
    conn.execute(
        text(
            "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
            " status_planilha, status_verificado, fonte) VALUES (:t, :c, :s,"
            " CAST(:p AS status_vinculo), CAST(:v AS status_vinculo), CAST(:f AS fonte_vinculo))"
        ),
        {"t": tenant, "c": corretor, "s": seg, "p": planilha, "v": verificado, "f": fonte},
    )


def test_listar_base_rls_e_estado(
    app_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, tmp_path: Path
) -> None:
    gestor = Pessoa(owner_engine, tenant, "gestora@exemplo.test", "gestor")
    comercial = Pessoa(owner_engine, tenant, "comercial@exemplo.test", "comercial")
    outro = criar_inquilino(owner_engine, "Outro")
    with owner_engine.begin() as conn:
        a = carteira.inserir_corretor(conn, tenant, comercial.id, "100000001")
        b = carteira.inserir_corretor(
            conn, tenant, comercial.id, "100000002", nome="BETA", cidade=None, uf=None
        )
        conn.execute(
            text(
                "UPDATE corretores SET razao_social_receita = 'ALFA LTDA',"
                " susep_consultada_em = now(), susep_situacao = 'SUSPENSO' WHERE id = :a"
            ),
            {"a": a},
        )
        conn.execute(
            text(
                "UPDATE corretores SET municipio_receita = 'Vitória', uf_receita = 'ES'"
                " WHERE id = :b"
            ),
            {"b": b},
        )
        # mapfre tem fonte csv (via a); suhai só planilha
        vincular(conn, tenant, a, "mapfre", "sem_cadastro", "cadastrado", "csv")
        vincular(conn, tenant, b, "mapfre", "cadastrado", None, "planilha")
        vincular(conn, tenant, b, "suhai", "cadastrado", None, "planilha")
        alheio = Pessoa(owner_engine, outro, "outro@exemplo.test", "comercial")
        carteira.inserir_corretor(conn, outro, alheio.id, "100000003")  # não pode aparecer
    with app_engine.begin() as conn:
        carteira.contexto(conn, tenant, gestor.token)
        itens = listar_base(conn, tenant)
    assert [i["razao_social"] for i in itens] == ["ALFA LTDA", "BETA"]
    ia, ib = itens
    assert ia["nome_fantasia"] == "Corretor Fictício 100000001"  # nome difere da razão
    assert ia["susep_alerta"] == "suspensa"
    assert ib["nome_fantasia"] is None
    assert (ib["cidade"], ib["uf"]) == ("Vitória", "ES")
    assert list(ia["vinculos"])[:3] == ["bradesco", "suhai", "ezze"]
    assert len(ia["vinculos"]) == 13
    mapfre = ia["vinculos"]["mapfre"]
    assert (mapfre["estado"], mapfre["fonte"], mapfre["texto_planilha"]) == (
        "confirmado", "csv", "sem_cadastro",
    )  # fmt: skip
    assert (mapfre["status_planilha"], mapfre["status_verificado"]) == (
        "sem_cadastro", "cadastrado",
    )  # fmt: skip
    assert ib["vinculos"]["mapfre"]["estado"] == "nao_achado_portal"  # mapfre tem fonte
    assert ib["vinculos"]["suhai"]["estado"] == "so_planilha"  # suhai não tem
    assert ia["documento_mascarado"].startswith("***.") and ia["documento_mascarado"].endswith(
        "-**"
    )
    assert "documento" not in ia
    assert mapfre["tag"] == "cadastrado"  # verificado vence a planilha (sem_cadastro)
    assert ib["vinculos"]["mapfre"]["tag"] == "cadastrado"  # sem verificado: planilha
    assert ib["vinculos"]["ezze"]["tag"] is None  # nao_verificado
    with owner_engine.begin() as conn:
        gerar_regras_xlsx(conn, tenant, tmp_path / "r.xlsx")
    wb = load_workbook(tmp_path / "r.xlsx")
    docs = {r[1] for r in wb["Conferência"].iter_rows(min_row=2, values_only=True)}
    assert docs == {ia["documento_mascarado"], ib["documento_mascarado"]}
    assert all(str(d).startswith("***.") for d in docs)
    sem = list(wb["Sem SUSEP"].iter_rows(min_row=2, values_only=True))
    assert [r[1] for r in sem] == [ia["documento_mascarado"]]
    ezze = ib["vinculos"]["ezze"]
    assert (ezze["estado"], ezze["fonte"], ezze["texto_planilha"]) == ("sem_cadastro", None, None)
