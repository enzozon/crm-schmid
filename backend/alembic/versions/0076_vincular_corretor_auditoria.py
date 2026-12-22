"""Ação `vincular_corretor` e coluna `contagem` em `auditoria_cadastro` (D8)."""

import os

from sqlalchemy import text

from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None

# troca exata sobre a definição vigente, para não perder ação incluída por outra migração
SEM = "'remover_documento'::text"
COM = SEM + ", 'vincular_corretor'::text"


def _acoes(de: str, para: str) -> None:
    corpo = str(
        op.get_bind().scalar(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                " WHERE conname = 'auditoria_cadastro_acao_check'"
            )
        )
    )
    if corpo.count(de) != 1:
        raise RuntimeError("auditoria_cadastro_acao_check mudou; revisar a migração 0076")
    op.execute(
        "ALTER TABLE auditoria_cadastro DROP CONSTRAINT auditoria_cadastro_acao_check,"
        f" ADD CONSTRAINT auditoria_cadastro_acao_check {corpo.replace(de, para)}"
    )


def upgrade() -> None:
    op.execute(
        "ALTER TABLE auditoria_cadastro ADD COLUMN contagem integer"
        " CONSTRAINT auditoria_cadastro_contagem_check CHECK (contagem IS NULL OR contagem >= 0)"
    )
    _acoes(SEM, COM)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(
        text(
            "SELECT EXISTS (SELECT 1 FROM auditoria_cadastro"
            " WHERE acao = 'vincular_corretor' OR contagem IS NOT NULL)"
        )
    )
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0076 recusado: apagaria a auditoria de vincular_corretor "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("DELETE FROM auditoria_cadastro WHERE acao = 'vincular_corretor'")
    _acoes(COM, SEM)
    op.execute("ALTER TABLE auditoria_cadastro DROP COLUMN contagem")
