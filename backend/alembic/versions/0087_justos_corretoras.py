"""Justos: produção por corretora e mês (spec 051, #455)

Revision ID: 0087
Revises: 0085
Create Date: 2026-12-22

- justos_corretoras_meses: um registro por mês com detalhe gravado, e por que a comissão por
  corretora ficou vazia. justos_corretoras: prêmio, quantidade e comissão de cada CNPJ no mês;
  documento nulo é a soma das corretoras pessoa física.
- O crm_app só lê. Quem grava é a coleta, que roda como crm_owner. A comercial só alcança as
  linhas da própria carteira; a comissão é filtrada na API, como na 0082.
- justos_coleta_config.corretoras_falha: por que a última coleta não gravou o detalhe.
- A descida apaga o detalhe sem recusar: a coleta seguinte o refaz a partir do portal.
"""

from alembic import op

revision = "0087"
down_revision = "0085"  # a 0086 está na PR #459: trocar quando ela entrar
branch_labels = None
depends_on = None

TENANT = "tenant_id = (SELECT app_current_tenant())"
PAPEL = "(SELECT app_current_papel())"

DDL = f"""
CREATE TABLE justos_corretoras_meses (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    competencia date NOT NULL CHECK (extract(day FROM competencia) = 1),
    atualizado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
    comissao_vazia text CHECK (comissao_vazia IN ('provisoria', 'diverge')),
    PRIMARY KEY (tenant_id, competencia)
);
CREATE TABLE justos_corretoras (
    tenant_id uuid NOT NULL,
    competencia date NOT NULL,
    documento text CHECK (documento ~ '^[0-9]{{14}}$'),
    premio_centavos bigint NOT NULL CHECK (premio_centavos >= 0),
    quantidade integer NOT NULL CHECK (quantidade >= 0),
    comissao_centavos bigint,
    UNIQUE NULLS NOT DISTINCT (tenant_id, competencia, documento),
    FOREIGN KEY (tenant_id, competencia)
        REFERENCES justos_corretoras_meses (tenant_id, competencia) ON DELETE CASCADE
);
ALTER TABLE justos_coleta_config ADD COLUMN corretoras_falha text
    CHECK (corretoras_falha ~ '^[a-z0-9_]{{1,60}}( [a-z0-9_-]{{1,40}})?$');

ALTER TABLE justos_corretoras_meses ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_corretoras_meses FORCE ROW LEVEL SECURITY;
ALTER TABLE justos_corretoras ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_corretoras FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON justos_corretoras_meses TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY operador ON justos_corretoras TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON justos_corretoras_meses FOR SELECT TO crm_app
    USING ({TENANT} AND {PAPEL} IN ('gestor', 'administrativo', 'comercial'));
CREATE POLICY leitura ON justos_corretoras FOR SELECT TO crm_app
    USING ({TENANT} AND ({PAPEL} IN ('gestor', 'administrativo')
        OR ({PAPEL} = 'comercial' AND EXISTS (SELECT 1 FROM corretores c
            WHERE c.tenant_id = justos_corretoras.tenant_id
              AND c.documento = justos_corretoras.documento
              AND c.anonimizado_em IS NULL
              AND c.responsavel_id = (SELECT app_current_usuario())))));
REVOKE ALL ON justos_corretoras_meses, justos_corretoras
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON justos_corretoras_meses, justos_corretoras TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    op.execute("""
    DROP TABLE justos_corretoras, justos_corretoras_meses;
    ALTER TABLE justos_coleta_config DROP COLUMN corretoras_falha;
    """)
