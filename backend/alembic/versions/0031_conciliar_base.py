"""auditoria_cadastro aceita a ação 'conciliar_base' (017l, CLI cadastros conciliar-base)."""

import importlib.util
import os
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from sqlalchemy import text

from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _anterior() -> ModuleType:
    caminho = Path(__file__).with_name("0030_robo_finalizar.py")
    spec = importlib.util.spec_from_file_location("migracao_0030", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


M0030 = _anterior()
ACOES = M0030.ACOES + ", 'conciliar_base'"


def upgrade() -> None:
    op.execute(M0030._check(ACOES))


def downgrade() -> None:
    if (
        os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1"
        and op.get_bind()
        .execute(
            text("SELECT EXISTS (SELECT 1 FROM auditoria_cadastro WHERE acao = 'conciliar_base')")
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Downgrade da 0031 recusado: apagaria a auditoria de conciliar_base "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("DELETE FROM auditoria_cadastro WHERE acao = 'conciliar_base'")
    op.execute(M0030._check(M0030.ACOES))
