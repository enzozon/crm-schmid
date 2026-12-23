"""Aprovar item da MAPFRE na revisão não grava o código sintético no vínculo (spec 043).

A MAPFRE não mostra código: a leitura usa `nome-<hash>` no item e no alias. O vínculo mantém o
código que já tinha.

Revision ID: 0089
Revises: 0088
"""

from sqlalchemy import text

from alembic import op

revision = "0089"
down_revision = "0088"
branch_labels = None
depends_on = None

ANTES = "f.payload->>'codigo'"
DEPOIS = "CASE WHEN f.payload->>'codigo' !~ '^nome-[0-9a-f]{12}$' THEN f.payload->>'codigo' END"


def _trocar(antes: str, depois: str) -> None:
    corpo = str(
        op.get_bind()
        .execute(
            text(
                "SELECT pg_get_functiondef("
                "'public.revisao_gravar_vinculo(bigint,uuid)'::regprocedure)"
            )
        )
        .scalar_one()
    )
    if corpo.count(antes) != 2:  # UPDATE do vínculo manual e INSERT
        raise RuntimeError("revisao_gravar_vinculo mudou; revisar a migração 0089")
    op.execute(corpo.replace(antes, depois))


def upgrade() -> None:
    _trocar(ANTES, DEPOIS)


def downgrade() -> None:
    _trocar(DEPOIS, ANTES)
