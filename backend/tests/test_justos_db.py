# ruff: noqa: F811, E402
"""Integração Justos: somente valores e pessoas fictícios, PostgreSQL com RLS."""

import os
from copy import deepcopy
from datetime import date

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from tests.conftest import criar_sessao
from tests.test_carteira_db import contexto
from tests.test_justos_contract import pacote
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401


def test_reupload_conference_permissions_and_rls(
    time_a: Time, time_b: Time, app_engine: Engine, owner_engine: Engine
) -> None:
    editor = time_a.cliente("editor")
    owner = str(time_a.ids["lia"])
    body = {"usuario_id": owner, "pacote": pacote()}
    first = editor.post("/justos/renda", json=body)
    assert first.status_code == 200, first.text
    ident = first.json()["id"]
    again = editor.post("/justos/renda", json=body)
    assert again.json()["id"] == ident
    assert editor.post(f"/justos/renda/{ident}/publicar").status_code == 409
    assert time_a.cliente("davi").post("/justos/renda", json=body).status_code == 403
    assert (
        time_a.cliente("davi").get("/justos/renda", params={"usuario_id": owner}).status_code == 403
    )
    other = time_b.cliente("editor")
    assert other.get("/justos/renda", params={"usuario_id": owner}).status_code == 404
    assert other.post(f"/justos/renda/{ident}/publicar").status_code == 404
    token = criar_sessao(owner_engine, time_b.tenant, time_b.ids["editor"])
    with app_engine.begin() as conn:
        contexto(conn, time_b.tenant, token)
        assert conn.scalar(text("SELECT count(*) FROM justos_renda_importacoes")) == 0
    result = time_a.cliente("lia").get("/metas/minhas", params={"competencia": "2026-01-01"}).json()
    line = result["linhas"][0]
    assert line["realizado"] == 0
    assert line["justos_conferencia"]["valor_centavos"] == 10000


def test_publication_preserves_last_official_until_next_homologation(time_a: Time) -> None:
    editor = time_a.cliente("editor")
    owner = str(time_a.ids["lia"])
    p = pacote()
    p["blockers"]["documents"] = 0
    p.update(state="homologado", coverage="homologada")
    pos = editor.post("/justos/renda", json={"usuario_id": owner, "pacote": p}).json()
    assert editor.post(f"/justos/renda/{pos['id']}/publicar").status_code == 200
    assert editor.post(f"/justos/renda/{pos['id']}/publicar").status_code == 200
    newer = deepcopy(pacote())
    newer["days"][0]["premium_cents"] = 20000
    newer["months"][0]["premium_cents"] = 20000
    assert (
        editor.post("/justos/renda", json={"usuario_id": owner, "pacote": newer}).status_code == 200
    )
    result = time_a.cliente("lia").get("/metas/minhas", params={"competencia": "2026-01-01"}).json()
    line = result["linhas"][0]
    assert line["realizado"] == 10000
    assert line["justos_conferencia"]["valor_centavos"] == 20000
    equipe = (
        time_a.cliente("davi").get("/metas/equipe", params={"competencia": "2026-01-01"}).json()
    )
    lia = next(r for r in equipe["linhas"] if r["usuario_id"] == owner)
    assert lia["realizado"] == 10000
    assert lia["comissao"] is None
    # Reupload do artefato antigo não o torna ativo novamente nem duplica o realizado.
    repeated = editor.post("/justos/renda", json={"usuario_id": owner, "pacote": p})
    assert repeated.json()["ativa"] is False


def test_manual_competence_blocks_publication(time_a: Time, owner_engine: Engine) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("""INSERT INTO metas_vendas
          (tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)
          VALUES(:t,:u,'justos','ficticia',:d,1000)"""),
            {"t": time_a.tenant, "u": time_a.ids["lia"], "d": date(2026, 1, 2)},
        )
    p = pacote()
    p["blockers"]["documents"] = 0
    p.update(state="homologado", coverage="homologada")
    editor = time_a.cliente("editor")
    pos = editor.post(
        "/justos/renda", json={"usuario_id": str(time_a.ids["lia"]), "pacote": p}
    ).json()
    assert editor.post(f"/justos/renda/{pos['id']}/publicar").status_code == 409


def test_published_snapshot_blocks_manual_insert(time_a: Time, owner_engine: Engine) -> None:
    p = pacote()
    p["blockers"]["documents"] = 0
    p.update(state="homologado", coverage="homologada")
    editor = time_a.cliente("editor")
    pos = editor.post(
        "/justos/renda", json={"usuario_id": str(time_a.ids["lia"]), "pacote": p}
    ).json()
    assert editor.post(f"/justos/renda/{pos['id']}/publicar").status_code == 200
    with pytest.raises(DBAPIError) as error, owner_engine.begin() as conn:
        conn.execute(
            text("""INSERT INTO metas_vendas
          (tenant_id,usuario_id,seguradora_codigo,id_venda,data,valor)
          VALUES(:t,:u,'justos','nao-duplicar',:d,1000)"""),
            {"t": time_a.tenant, "u": time_a.ids["lia"], "d": date(2026, 1, 2)},
        )
    assert getattr(error.value.orig, "sqlstate", None) == "CR409"
