"""Registra pedidos de coleta Bradesco com isolamento por tenant."""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE coletas_bradesco (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES inquilinos (id),
            pedido_por uuid,
            situacao text NOT NULL DEFAULT 'pendente'
                CHECK (situacao IN ('pendente', 'rodando', 'concluida', 'precisa_login', 'erro')),
            criado_em timestamptz DEFAULT now(),
            iniciado_em timestamptz,
            concluido_em timestamptz,
            resumo jsonb,
            FOREIGN KEY (tenant_id, pedido_por) REFERENCES usuarios (tenant_id, id)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX coletas_bradesco_em_andamento ON coletas_bradesco (tenant_id)
        WHERE situacao IN ('pendente', 'rodando')
    """)
    op.execute("""
        CREATE INDEX coletas_bradesco_ultima
        ON coletas_bradesco (tenant_id, criado_em DESC NULLS LAST, id DESC)
    """)
    op.execute("ALTER TABLE coletas_bradesco ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE coletas_bradesco FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY coletas_bradesco_operador ON coletas_bradesco TO crm_owner
        USING (true) WITH CHECK (true)
    """)
    op.execute("REVOKE ALL ON coletas_bradesco FROM crm_app")
    op.execute("GRANT SELECT, INSERT (tenant_id, pedido_por) ON coletas_bradesco TO crm_app")
    op.execute("""
        CREATE POLICY coletas_bradesco_ver ON coletas_bradesco FOR SELECT TO crm_app
        USING (tenant_id = (SELECT app_current_tenant())
               AND (SELECT app_current_papel()) IN ('gestor', 'administrativo'))
    """)
    op.execute("""
        CREATE POLICY coletas_bradesco_inserir ON coletas_bradesco FOR INSERT TO crm_app
        WITH CHECK (tenant_id = (SELECT app_current_tenant())
                    AND pedido_por = (SELECT app_current_usuario())
                    AND (SELECT app_current_papel()) = 'gestor')
    """)


def downgrade() -> None:
    op.execute("DROP TABLE coletas_bradesco")
