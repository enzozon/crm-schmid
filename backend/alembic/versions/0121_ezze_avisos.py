"""robo_avisos aceita o robô 'ezze' (spec 060, parte 5, #589)

Revision ID: 0121
Revises: 0120
Create Date: 2026-12-26

A descida apaga os avisos da Ezze: são só o registro do que já foi enviado.
"""

from sqlalchemy import text

from alembic import op

revision = "0121"
down_revision = "0120"
branch_labels = None
depends_on = None

ANTES = "(robo = 'leitura_portais'::text)"
DEPOIS = f"{ANTES} OR (robo = 'ezze'::text)"


def _trocar(de: str, para: str) -> None:
    atual = str(
        op.get_bind().scalar(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                " WHERE conname = 'robo_avisos_robo_check'"
            )
        )
    )
    if atual.count(de) != 1:
        raise RuntimeError("robo_avisos_robo_check mudou; revisar a migração 0121")
    op.execute(
        "ALTER TABLE robo_avisos DROP CONSTRAINT robo_avisos_robo_check,"
        f" ADD CONSTRAINT robo_avisos_robo_check {atual.replace(de, para)}"
    )


def upgrade() -> None:
    _trocar(ANTES, DEPOIS)


def downgrade() -> None:
    op.execute("DELETE FROM robo_avisos WHERE robo = 'ezze'")
    _trocar(" OR (robo = 'ezze'::text)", "")
