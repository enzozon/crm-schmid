"""Justos: a corretora de cada apólice (specs 052 e 054, #499)

Revision ID: 0096
Revises: 0098
Create Date: 2026-12-23

- justos_apolices.corretora: CNPJ de 14 dígitos ou 'pf' (corretora com CPF, que nunca é guardado).
  Os movimentos herdam a corretora pela apólice.
- As apólices já guardadas ficam NULL até a próxima coleta; as que saíram do extrato ficam assim.
- Leitura e escrita seguem as políticas e os grants da 0090.
- A descida recusa se houver corretora guardada: em mês fechado vale a que estava na época, e o
  portal só informa a de hoje (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0096"
down_revision = "0098"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE justos_apolices ADD COLUMN corretora text"
        " CHECK (corretora = 'pf' OR corretora ~ '^[0-9]{14}$')"
    )


def downgrade() -> None:
    com_dados = op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM justos_apolices WHERE corretora IS NOT NULL)")
    )
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0096 recusado: a corretora das apólices de meses fechados não volta "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("ALTER TABLE justos_apolices DROP COLUMN corretora")
