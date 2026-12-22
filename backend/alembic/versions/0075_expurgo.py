"""Permite o batimento independente do expurgo diário."""

from sqlalchemy import text

from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def _trocar(antes: str, depois: str) -> None:
    atual = (
        op.get_bind()
        .execute(
            text("""
        SELECT pg_get_constraintdef(oid) FROM pg_constraint
        WHERE conrelid='robo_batimentos'::regclass AND conname='robo_batimentos_robo_check'
    """)
        )
        .scalar_one()
    )
    if atual.count(antes) != 1:
        raise RuntimeError("Revisar CHECK dos batimentos")
    op.execute(
        "ALTER TABLE robo_batimentos DROP CONSTRAINT robo_batimentos_robo_check, "
        "ADD CONSTRAINT robo_batimentos_robo_check " + atual.replace(antes, depois)
    )


ANTIGO = "'backup'::text"
NOVO = "'backup'::text, 'expurgo'::text"


def upgrade() -> None:
    _trocar(ANTIGO, NOVO)


def downgrade() -> None:
    op.execute("DELETE FROM robo_batimentos WHERE robo='expurgo'")
    _trocar(NOVO, ANTIGO)
