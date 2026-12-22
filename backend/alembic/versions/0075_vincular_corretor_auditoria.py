"""Ação `vincular_corretor` e coluna `contagem` em `auditoria_cadastro` (D8)."""

import os
from pathlib import Path

from sqlalchemy import text

from alembic import op, util

revision = "0075"
down_revision = "0071"
branch_labels = None
depends_on = None

_pasta = str(Path(__file__).parent)
_m53 = util.load_python_file(_pasta, "0053_socios_dados_cadastro.py")
_m67 = util.load_python_file(_pasta, "0067_prints_internos_auditados.py")

ACOES_0071 = _m67.ACOES
ACOES = ACOES_0071 + ", 'vincular_corretor'"


def upgrade() -> None:
    op.execute(
        "ALTER TABLE auditoria_cadastro ADD COLUMN contagem integer"
        " CONSTRAINT auditoria_cadastro_contagem_check CHECK (contagem IS NULL OR contagem >= 0)"
    )
    op.execute(_m53.check_auditoria(ACOES))


def downgrade() -> None:
    com_dados = op.get_bind().scalar(
        text(
            "SELECT EXISTS (SELECT 1 FROM auditoria_cadastro"
            " WHERE acao = 'vincular_corretor' OR contagem IS NOT NULL)"
        )
    )
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0075 recusado: apagaria a auditoria de vincular_corretor "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("DELETE FROM auditoria_cadastro WHERE acao = 'vincular_corretor'")
    op.execute(_m53.check_auditoria(ACOES_0071))
    op.execute("ALTER TABLE auditoria_cadastro DROP COLUMN contagem")
