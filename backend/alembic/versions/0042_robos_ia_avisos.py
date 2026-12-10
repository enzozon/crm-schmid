"""Spec 022, regras 4–7: diagnóstico por IA das execuções e limite dos avisos no Telegram.

- robo_execucoes.diagnostico e coletas_bradesco.diagnostico (resposta da IA, saneada) e passo
  (onde o robô parou);
- robo_avisos: 1 aviso por (tenant, robô, motivo) a cada 60 min; só o operador grava;
- robos_diagnosticos(): leitura para gestor e administrativo do próprio tenant.
"""

from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None

DDL = """
ALTER TABLE robo_execucoes
    ADD COLUMN diagnostico jsonb CHECK (jsonb_typeof(diagnostico) = 'object'),
    ADD COLUMN passo text CHECK (passo ~ '^[a-z0-9_]{1,40}$');
ALTER TABLE coletas_bradesco
    ADD COLUMN diagnostico jsonb CHECK (jsonb_typeof(diagnostico) = 'object'),
    ADD COLUMN passo text CHECK (passo ~ '^[a-z0-9_]{1,40}$');

CREATE TABLE robo_avisos (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    robo text NOT NULL CHECK (robo IN ('excelsior','canario','bradesco','backup')),
    motivo text NOT NULL CHECK (motivo ~ '^[a-z_]{1,40}$'),
    enviado_em timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX robo_avisos_motivo ON robo_avisos (tenant_id, robo, motivo, enviado_em DESC);
ALTER TABLE robo_avisos ENABLE ROW LEVEL SECURITY;
ALTER TABLE robo_avisos FORCE ROW LEVEL SECURITY;
CREATE POLICY avisos_owner ON robo_avisos TO crm_owner USING (true);
CREATE POLICY avisos_leitura ON robo_avisos FOR SELECT TO crm_app USING (
    tenant_id=(SELECT app_current_tenant()) AND
    (SELECT app_current_papel()) IN ('gestor','administrativo')
);
REVOKE ALL ON robo_avisos FROM PUBLIC, crm_app;
REVOKE ALL ON SEQUENCE robo_avisos_id_seq FROM PUBLIC, crm_app;
GRANT SELECT ON robo_avisos TO crm_app;

CREATE FUNCTION robos_diagnosticos() RETURNS TABLE (
    origem text, id text, em timestamptz, passo text, diagnostico jsonb
) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
    SELECT 'execucao', e.id::text, coalesce(e.concluido_em,e.criado_em), e.passo, e.diagnostico
    FROM robo_execucoes e
    WHERE e.tenant_id=app_current_tenant()
      AND app_current_papel() IN ('gestor','administrativo')
      AND e.diagnostico ? 'causa'
    UNION ALL
    SELECT 'coleta', b.id::text, coalesce(b.concluido_em,b.criado_em), b.passo, b.diagnostico
    FROM coletas_bradesco b
    WHERE b.tenant_id=app_current_tenant()
      AND app_current_papel() IN ('gestor','administrativo')
      AND b.diagnostico ? 'causa'
$$;
REVOKE ALL ON FUNCTION robos_diagnosticos() FROM PUBLIC, crm_app;
GRANT EXECUTE ON FUNCTION robos_diagnosticos() TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    op.execute("DROP FUNCTION robos_diagnosticos()")
    op.execute("DROP TABLE robo_avisos")
    for tabela in ("coletas_bradesco", "robo_execucoes"):
        op.execute(f"ALTER TABLE {tabela} DROP COLUMN passo, DROP COLUMN diagnostico")
