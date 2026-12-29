"""Relatórios mensais de produção da MAPFRE (spec 064, #632)."""

import os

from sqlalchemy import text

from alembic import op

revision = "0127"
down_revision = "0126"
branch_labels = None
depends_on = None

TABELAS = ("mapfre_relatorios", "mapfre_totais")
GESTOR = "tenant_id = (SELECT app_current_tenant()) AND (SELECT app_current_papel()) = 'gestor'"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE mapfre_relatorios (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES inquilinos (id),
            mes date NOT NULL CHECK (extract(day FROM mes) = 1),
            sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
            lancamentos integer NOT NULL CHECK (lancamentos > 0),
            total_centavos bigint NOT NULL,
            publicado_por uuid NOT NULL,
            publicado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
            substituido_em timestamptz,
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, publicado_por) REFERENCES usuarios (tenant_id, id)
        );
        CREATE UNIQUE INDEX mapfre_relatorios_vigentes ON mapfre_relatorios (tenant_id, mes)
            WHERE substituido_em IS NULL;
        CREATE TABLE mapfre_totais (
            tenant_id uuid NOT NULL,
            relatorio_id uuid NOT NULL,
            corretor_codigo text NOT NULL CHECK (btrim(corretor_codigo) <> ''),
            corretor_nome text NOT NULL CHECK (btrim(corretor_nome) <> ''),
            lancamentos integer NOT NULL CHECK (lancamentos > 0),
            valor_centavos bigint NOT NULL,
            PRIMARY KEY (tenant_id, relatorio_id, corretor_codigo),
            FOREIGN KEY (tenant_id, relatorio_id) REFERENCES mapfre_relatorios (tenant_id, id)
        );
    """)
    for tabela in TABELAS:
        op.execute(f"""
            ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY;
            CREATE POLICY operador ON {tabela} TO crm_owner USING (true) WITH CHECK (true);
            CREATE POLICY leitura ON {tabela} FOR SELECT TO crm_app USING ({GESTOR});
            CREATE POLICY insercao ON {tabela} FOR INSERT TO crm_app WITH CHECK ({GESTOR});
            REVOKE ALL ON {tabela} FROM PUBLIC, crm_app, crm_auth, crm_publico, crm_robo;
            GRANT SELECT, INSERT ON {tabela} TO crm_app;
        """)
    op.execute(f"""
        CREATE POLICY substituicao ON mapfre_relatorios FOR UPDATE TO crm_app
            USING ({GESTOR} AND substituido_em IS NULL)
            WITH CHECK ({GESTOR} AND substituido_em IS NOT NULL);
        GRANT UPDATE (substituido_em) ON mapfre_relatorios TO crm_app;
    """)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM mapfre_relatorios)"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0127 recusado: apagaria a produção da MAPFRE"
            " (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("DROP TABLE mapfre_totais, mapfre_relatorios")
