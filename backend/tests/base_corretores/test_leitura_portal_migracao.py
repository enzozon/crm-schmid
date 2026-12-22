"""Migração 0075 (spec 043): downgrade recusa com dado, desfaz tudo e o upgrade volta igual."""

import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from tests.test_cadastro_db import _alembic

FUNCOES = (
    "fila_revisao_auditar()",
    "revisao_gravar_vinculo(bigint,uuid)",
    "revisao_estado(bigint)",
    "revisao_registrar_estado(bigint)",
    "fila_revisao_expurgar()",
)
ESTADO = """
SELECT
  (SELECT array_agg(md5(pg_get_functiondef(CAST(f AS regprocedure))) ORDER BY f)
     FROM unnest(CAST(:f AS text[])) f) AS funcoes,
  to_regprocedure('revisao_portal_aplicar(bigint)') IS NOT NULL AS aplicar,
  to_regprocedure('portal_impedimento_pf(uuid,text)') IS NOT NULL AS impedimento_pf,
  to_regprocedure('portal_validar_saida()') IS NOT NULL AS validar_saida,
  to_regclass('controle_leitura_portal') IS NOT NULL AS controle,
  to_regclass('leituras_portal') IS NOT NULL AS leituras,
  to_regclass('ausencias_portal') IS NOT NULL AS ausencias,
  (SELECT array_agg(e.enumlabel::text ORDER BY e.enumsortorder) FROM pg_enum e
     WHERE e.enumtypid = CAST('tipo_revisao' AS regtype)) AS tipos,
  (SELECT array_agg(e.enumlabel::text ORDER BY e.enumsortorder) FROM pg_enum e
     WHERE e.enumtypid = CAST('origem_cadastro' AS regtype)) AS origens,
  (SELECT string_agg(pg_get_constraintdef(c.oid), ' ' ORDER BY c.conname) FROM pg_constraint c
     WHERE c.conrelid IN (CAST('robo_batimentos' AS regclass), CAST('robo_avisos' AS regclass))
       AND c.contype = 'c') AS checks,
  (SELECT indexdef FROM pg_indexes WHERE indexname = 'fila_revisao_chave') AS indice
"""


def _estado(engine: Engine) -> dict[str, Any]:
    with engine.begin() as conn:
        return dict(conn.execute(text(ESTADO), {"f": list(FUNCOES)}).mappings().one())


def test_downgrade_recusa_com_dado_e_volta_igual(
    owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", raising=False)
    no_topo = _estado(owner_engine)
    assert no_topo["aplicar"] and no_topo["leituras"] and no_topo["ausencias"]
    assert {"novo_no_portal", "saiu_do_portal"} <= set(no_topo["tipos"])
    assert "portal" in no_topo["origens"]
    assert "leitura_portais" in str(no_topo["checks"])
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO leituras_portal (tenant_id, seguradora, situacao, concluida_em)"
                " VALUES (:t, 'ezze', 'concluida', now())"
            ),
            {"t": tenant},
        )
    try:
        assert _alembic("downgrade", "0066").returncode != 0
        monkeypatch.setenv("CRM_PERMITIR_DOWNGRADE_COM_DADOS", "1")
        desce = _alembic("downgrade", "0066")
        assert desce.returncode == 0, desce.stderr
        antes = _estado(owner_engine)
        assert not (
            antes["aplicar"]
            or antes["impedimento_pf"]
            or antes["validar_saida"]
            or antes["controle"]
            or antes["leituras"]
            or antes["ausencias"]
        )
        assert not {"novo_no_portal", "saiu_do_portal"} & set(antes["tipos"])
        assert "portal" not in antes["origens"]
        assert "leitura_portais" not in str(antes["checks"])
        assert antes["indice"] == no_topo["indice"]
        assert antes["funcoes"] != no_topo["funcoes"]
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
        assert _estado(owner_engine) == no_topo
    finally:
        assert _alembic("upgrade", "head").returncode == 0


@pytest.mark.parametrize("tabela", ["leituras_portal", "ausencias_portal"])
def test_app_so_le_as_tabelas_da_leitura(owner_engine: Engine, tabela: str) -> None:
    with owner_engine.connect() as conn:
        pode = {
            p: conn.execute(
                text("SELECT has_table_privilege('crm_app', :t, :p)"), {"t": tabela, "p": p}
            ).scalar_one()
            for p in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
        }
    assert [p for p, tem in pode.items() if tem] == ["SELECT"]


@pytest.mark.parametrize("tabela", ["robo_avisos", "robo_batimentos"])
def test_downgrade_so_com_aviso_ou_batimento(
    owner_engine: Engine, tenant: uuid.UUID, tabela: str
) -> None:
    with owner_engine.begin() as conn:
        if tabela == "robo_avisos":
            conn.execute(
                text(
                    "INSERT INTO robo_avisos (robo,tenant_id,motivo)"
                    " VALUES ('leitura_portais',:t,'teste')"
                ),
                {"t": tenant},
            )
        else:
            conn.execute(text("INSERT INTO robo_batimentos (robo) VALUES ('leitura_portais')"))
    assert _alembic("downgrade", "0066").returncode != 0
