"""base: extensão vector, app_current_tenant(), privilégios de crm_app e rls_probe

Revision ID: 0001
Revises:
Create Date: 2026-11-27
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # vector não é "trusted": no banco novo já vem do template (wt-db) ou do setup do CI.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    # NULL se app.tenant vazio, ausente ou inválido: a política compara com NULL e falha fechada.
    op.execute(
        """
        CREATE FUNCTION app_current_tenant() RETURNS uuid
        LANGUAGE plpgsql STABLE AS $$
        BEGIN
            RETURN nullif(current_setting('app.tenant', true), '')::uuid;
        EXCEPTION WHEN invalid_text_representation THEN
            RETURN NULL;
        END;
        $$
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO crm_app")
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE crm_owner IN SCHEMA public "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO crm_app"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE crm_owner IN SCHEMA public "
        "GRANT USAGE, SELECT ON SEQUENCES TO crm_app"
    )

    # Modelo copiável para toda tabela com dado de cliente.
    op.execute(
        """
        CREATE TABLE rls_probe (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tenant_id uuid NOT NULL,
            valor text NOT NULL
        )
        """
    )
    op.execute("ALTER TABLE rls_probe ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE rls_probe FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY rls_probe_tenant ON rls_probe
            USING (tenant_id = app_current_tenant())
            WITH CHECK (tenant_id = app_current_tenant())
        """
    )


def downgrade() -> None:
    # Privilégios padrão e a extensão ficam: também são aplicados pelo wt-db/CI e são idempotentes.
    op.execute("DROP TABLE rls_probe")
    op.execute("DROP FUNCTION app_current_tenant()")
