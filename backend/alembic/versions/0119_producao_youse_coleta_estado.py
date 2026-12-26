"""Estado da coleta automática da Youse (spec 059, #586).

- Uma linha por tenant: última tentativa, última coleta boa, tentativas do dia e código da falha.
- Só o gestor do tenant lê; só crm_owner (o gravador) escreve.
- falha e canario_falha só aceitam código: sem espaço, número ou acento, nada do portal cabe ali.
- A descida apaga a tabela: não há dado a preservar.
"""

from alembic import op

revision = "0119"
down_revision = "0118"
branch_labels = None
depends_on = None

CODIGO = "~ '^[A-Za-z_]+(:[A-Za-z_]+)*$'"

DDL = f"""
CREATE TABLE producao_youse_coleta_estado (
    tenant_id uuid PRIMARY KEY REFERENCES inquilinos (id),
    ultima_tentativa_em timestamptz,
    ultima_coleta_em timestamptz,
    canario_em timestamptz,
    tentativas_dia integer NOT NULL DEFAULT 0 CHECK (tentativas_dia >= 0),
    falha text CHECK (falha {CODIGO} AND length(falha) <= 80),
    canario_falha text CHECK (canario_falha {CODIGO} AND length(canario_falha) <= 80)
);
ALTER TABLE producao_youse_coleta_estado ENABLE ROW LEVEL SECURITY;
ALTER TABLE producao_youse_coleta_estado FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON producao_youse_coleta_estado TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON producao_youse_coleta_estado FOR SELECT TO crm_app
    USING (tenant_id = (SELECT app_current_tenant()) AND (SELECT app_current_papel()) = 'gestor');
REVOKE ALL ON producao_youse_coleta_estado FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON producao_youse_coleta_estado TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    op.execute("DROP TABLE producao_youse_coleta_estado")
