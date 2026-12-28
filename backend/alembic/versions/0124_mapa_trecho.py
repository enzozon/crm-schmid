"""Marca quem está no trecho da rua (número aproximado) em corretor_localizacao (spec 049).

Revision ID: 0124
Revises: 0123
"""

from alembic import op

revision = "0124"
down_revision = "0123"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE corretor_localizacao ADD COLUMN trecho boolean NOT NULL DEFAULT false
        CONSTRAINT corretor_localizacao_trecho_na_rua CHECK (NOT trecho OR precisao = 3);
    -- a 0097 libera a leitura coluna por coluna
    GRANT SELECT (trecho) ON corretor_localizacao TO crm_app;
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE corretor_localizacao DROP COLUMN trecho")
