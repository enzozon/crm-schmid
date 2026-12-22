"""Privilégios do crm_app: visões de produção e alembic_version só leitura; tabela nova sem escrita

Revision ID: 0078
Revises: 0077
Create Date: 2026-12-22

- importacoes_producao_ativas roda com os direitos do dono: escrever por ela contornava a proibição
  da tabela. As visões ficam só com SELECT.
- O privilégio padrão do crm_owner (0001) dava escrita ao crm_app em toda tabela nova. Daqui em
  diante a migração que precisar de escrita declara o GRANT.
"""

from alembic import op

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None

SO_LEITURA = "importacoes_producao_ativas, producao_vigente, alembic_version"
PADRAO = "ALTER DEFAULT PRIVILEGES FOR ROLE crm_owner IN SCHEMA public"


def upgrade() -> None:
    op.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {SO_LEITURA} FROM crm_app")
    op.execute(f"{PADRAO} REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLES FROM crm_app")


def downgrade() -> None:
    # TRUNCATE nunca foi concedido (0001)
    op.execute(f"{PADRAO} GRANT INSERT, UPDATE, DELETE ON TABLES TO crm_app")
    op.execute(f"GRANT INSERT, UPDATE, DELETE ON {SO_LEITURA} TO crm_app")
