"""Tentativas e espera por documento na fila de extração.

Revision ID: 0023
Revises: 0022
"""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

MOTIVOS_0022 = "'teto', 'esquema', 'recusa', 'api'"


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
    _motivos(MOTIVOS_0022 + ", 'arquivo'")


def downgrade() -> None:
    op.execute("UPDATE extracoes_documento SET motivo = NULL WHERE motivo = 'arquivo'")
    _motivos(MOTIVOS_0022)
    op.execute(
        "ALTER TABLE extracoes_documento DROP COLUMN proxima_tentativa_em, DROP COLUMN tentativa"
    )
