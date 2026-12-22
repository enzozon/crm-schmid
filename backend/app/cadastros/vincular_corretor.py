"""Vincula pedidos importados sem corretor_id ao corretor do mesmo CNPJ no tenant (D8)."""

import json
import sys
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.cadastros.importador_planilha import EntradaInvalida
from app.db import ROLE_CHECK_SQL, sqlalchemy_url

TRAVAR_CNPJS = text("""
    SELECT x.cnpj, pg_advisory_xact_lock(
               hashtextextended(format('cadastro:%s:%s', x.tenant_id, x.cnpj), 0))
      FROM (SELECT DISTINCT p.tenant_id, p.cnpj
              FROM pedidos_cadastro p
             WHERE p.tenant_id = :t
               AND p.origem = 'importado'
               AND p.corretor_id IS NULL
             ORDER BY p.cnpj) x
""")

TRAVAR_PEDIDOS = text("""
    SELECT p.id
      FROM pedidos_cadastro p
     WHERE p.tenant_id = :t
       AND p.origem = 'importado'
       AND p.corretor_id IS NULL
     ORDER BY p.id
       FOR UPDATE
""")

CANDIDATOS = text("""
    SELECT p.id,
           CASE WHEN count(c.id) = 1 THEN (array_agg(c.id))[1] END AS corretor_id,
           count(c.id) AS candidatos
      FROM pedidos_cadastro p
      LEFT JOIN corretores c
        ON c.tenant_id = p.tenant_id
       AND c.documento = p.cnpj
       AND c.anonimizado_em IS NULL
     WHERE p.tenant_id = :t
       AND p.origem = 'importado'
       AND p.corretor_id IS NULL
     GROUP BY p.id
     ORDER BY p.id
""")

VINCULAR = text("""
    WITH alvo AS (
        SELECT p.id, (array_agg(c.id))[1] AS corretor_id
          FROM pedidos_cadastro p
          JOIN corretores c
            ON c.tenant_id = p.tenant_id
           AND c.documento = p.cnpj
           AND c.anonimizado_em IS NULL
         WHERE p.tenant_id = :t
           AND p.origem = 'importado'
           AND p.corretor_id IS NULL
         GROUP BY p.id
        HAVING count(c.id) = 1
    )
    UPDATE pedidos_cadastro p
       SET corretor_id = a.corretor_id
      FROM alvo a
     WHERE p.tenant_id = :t
       AND p.id = a.id
       AND p.corretor_id IS NULL
    RETURNING p.id
""")


def vincular_corretores(conn: Connection, tenant: str, dry_run: bool) -> dict[str, Any] | None:
    """Preenche apenas `pedidos_cadastro.corretor_id` nulo em pedidos importados."""
    papel, superusuario, bypass, dono = conn.execute(text(ROLE_CHECK_SQL)).one()
    if papel != "crm_owner" or superusuario or bypass or not dono:
        raise EntradaInvalida("papel_invalido")
    try:
        tenant_id = UUID(tenant)
    except ValueError:
        tenant_id = conn.scalar(text("SELECT id FROM inquilinos WHERE nome = :n"), {"n": tenant})
    else:
        tenant_id = conn.scalar(text("SELECT id FROM inquilinos WHERE id = :t"), {"t": tenant_id})
    if tenant_id is None:
        return None
    conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant_id)})

    conn.execute(TRAVAR_CNPJS, {"t": tenant_id}).all()
    conn.execute(TRAVAR_PEDIDOS, {"t": tenant_id}).all()
    linhas = conn.execute(CANDIDATOS, {"t": tenant_id}).all()

    pedidos = [linha.id for linha in linhas if linha.corretor_id is not None]
    if not dry_run and pedidos:
        pedidos = sorted(conn.execute(VINCULAR, {"t": tenant_id}).scalars())
        # uma linha por pedido: o corretor era nulo antes, então a lista basta para desfazer
        conn.execute(
            text("""
                INSERT INTO auditoria_cadastro (tenant_id, acao, pedido_id)
                VALUES (:t, 'vincular_corretor', :pedido)
            """),
            [{"t": tenant_id, "pedido": pedido} for pedido in pedidos],
        )

    return {
        "dry_run": dry_run,
        "sem_vinculo": len(linhas),
        "vinculados": len(pedidos),
        "sem_corretor": sum(1 for linha in linhas if linha.candidatos == 0),
        "ambiguos": sum(1 for linha in linhas if linha.candidatos > 1),
        "pedidos": [str(pedido) for pedido in pedidos],
    }


def vincular_corretor_cli(url: str | None, tenant: str, dry_run: bool) -> int:
    if not url:
        print("configuracao_invalida", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.begin() as conn:
            resumo = vincular_corretores(conn, tenant, dry_run)
            if resumo is None:
                print("tenant_inexistente", file=sys.stderr)
                return 3
    except EntradaInvalida as erro:
        print(str(erro), file=sys.stderr)
        return 2
    except SQLAlchemyError:
        print("falha_banco", file=sys.stderr)
        return 4
    finally:
        engine.dispose()
    print(json.dumps(resumo))
    return 0
