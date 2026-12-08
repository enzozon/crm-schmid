"""Completa a procedência de cadastros do sistema para um tenant."""

import argparse
import sys
from uuid import UUID

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.base_corretores.importador import _hash
from app.db import sqlalchemy_url
from app.settings import get_settings

_CANDIDATOS = """
FROM corretores c
CROSS JOIN LATERAL (VALUES ('nome', c.nome), ('documento', c.documento)) AS v(campo, valor)
WHERE c.tenant_id = :tenant AND c.origem = 'sistema' AND c.anonimizado_em IS NULL
  AND v.valor IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM procedencia_campos p
      WHERE p.tenant_id = c.tenant_id AND p.corretor_id = c.id AND p.campo = v.campo
  )
"""


def completar(conn: Connection, tenant: UUID, *, dry_run: bool) -> int:
    """Conta ou insere campos ausentes. A transação pertence ao chamador."""
    params = {"tenant": tenant}
    if dry_run:
        total: int = conn.execute(text("SELECT count(*) " + _CANDIDATOS), params).scalar_one()
        return total

    candidatos = conn.execute(
        text("SELECT c.id, v.campo, v.valor " + _CANDIDATOS + " ORDER BY c.id FOR SHARE OF c"),
        params,
    )
    total = 0
    for corretor, campo, valor in candidatos:
        total += conn.execute(
            text(
                "INSERT INTO procedencia_campos (tenant_id, corretor_id, campo, valor_hash, fonte)"
                " VALUES (:tenant, :corretor, :campo, :hash, 'manual')"
                " ON CONFLICT (tenant_id, corretor_id, campo) DO NOTHING"
            ),
            {**params, "corretor": corretor, "campo": campo, "hash": _hash(valor)},
        ).rowcount
    return total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", type=UUID, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    url = get_settings().migration_database_url
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2

    try:
        engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
        try:
            with engine.begin() as conn:
                total = completar(conn, args.tenant, dry_run=args.dry_run)
        finally:
            engine.dispose()
    except SQLAlchemyError:
        print("Falha de banco ao completar a procedência.", file=sys.stderr)
        return 1
    print(f"Campos {'pendentes' if args.dry_run else 'inseridos'}: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
