"""Coletas agregadas da produção MAPFRE (spec 050)."""

import os

from sqlalchemy import text

from alembic import op

revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None

DDL = """
CREATE TABLE producao_mapfre_coletas (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    execucao_id uuid NOT NULL,
    competencia date NOT NULL CHECK (EXTRACT(DAY FROM competencia) = 1),
    fim date NOT NULL CHECK (fim >= competencia AND fim < competencia + INTERVAL '1 month'),
    coletado_em timestamptz NOT NULL,
    estado text NOT NULL CHECK (estado IN ('completa', 'parcial')),
    importado_por uuid NOT NULL,
    importado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
    pacote jsonb NOT NULL CHECK (jsonb_typeof(pacote) = 'object'),
    PRIMARY KEY (tenant_id, execucao_id),
    FOREIGN KEY (tenant_id, importado_por) REFERENCES usuarios (tenant_id, id)
);
CREATE INDEX producao_mapfre_ultima_idx ON producao_mapfre_coletas
    (tenant_id, competencia, coletado_em DESC, execucao_id DESC);
CREATE INDEX producao_mapfre_oficial_idx ON producao_mapfre_coletas
    (tenant_id, competencia, fim DESC, coletado_em DESC, execucao_id DESC)
    WHERE estado = 'completa';

ALTER TABLE producao_mapfre_coletas ENABLE ROW LEVEL SECURITY;
ALTER TABLE producao_mapfre_coletas FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON producao_mapfre_coletas TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON producao_mapfre_coletas FOR SELECT TO crm_app USING (
    tenant_id = (SELECT app_current_tenant())
    AND (SELECT app_current_papel()) IN ('gestor', 'administrativo')
);
CREATE POLICY gravacao ON producao_mapfre_coletas FOR INSERT TO crm_app WITH CHECK (
    tenant_id = (SELECT app_current_tenant())
    AND importado_por = (SELECT app_current_usuario())
    AND (SELECT app_current_papel()) = 'gestor'
);
REVOKE ALL ON producao_mapfre_coletas FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT, INSERT ON producao_mapfre_coletas TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    if (
        op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM producao_mapfre_coletas)"))
        and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1"
    ):
        raise RuntimeError(
            "Downgrade da 0085 recusado: há coletas MAPFRE "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)."
        )
    op.execute("DROP TABLE producao_mapfre_coletas")
