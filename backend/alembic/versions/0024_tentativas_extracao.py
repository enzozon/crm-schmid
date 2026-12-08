"""Tentativas e espera por documento na fila de extração.

Revision ID: 0024
Revises: 0023
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

MOTIVOS_0023 = "'teto', 'esquema', 'recusa', 'api'"


def _motivos(motivos: str) -> None:
    op.execute(
        "ALTER TABLE extracoes_documento DROP CONSTRAINT extracoes_documento_motivo_check,"
        f" ADD CONSTRAINT extracoes_documento_motivo_check CHECK (motivo IN ({motivos}))"
    )


def upgrade() -> None:
    op.execute(
        "ALTER TABLE extracoes_documento"
        " ADD COLUMN tentativa integer NOT NULL DEFAULT 1 CHECK (tentativa >= 1),"
        " ADD COLUMN proxima_tentativa_em timestamptz"
    )
    _motivos(MOTIVOS_0023 + ", 'arquivo'")


def downgrade() -> None:
    op.execute("UPDATE extracoes_documento SET motivo = NULL WHERE motivo = 'arquivo'")
    _motivos(MOTIVOS_0023)
    op.execute(
        "ALTER TABLE extracoes_documento DROP COLUMN proxima_tentativa_em, DROP COLUMN tentativa"
    )
