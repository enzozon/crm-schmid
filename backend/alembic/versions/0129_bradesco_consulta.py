"""Bradesco: leituras mensais e linhas da Consulta Expressa Assessoria (spec 067, parte 2, #660)

Revision ID: 0129
Revises: 0128
Create Date: 2026-12-29

- bradesco_consulta_leituras: uma por leitura gravada; a vigente do mês tem substituida_em nulo.
- bradesco_consulta_linhas: as linhas da leitura, sem segurado.
- O crm_app só lê, e só o gestor do próprio tenant. Grava o gravador, que roda como crm_owner.
- A descida recusa se houver leitura (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0129"
down_revision = "0128"
branch_labels = None
depends_on = None

TABELAS = ("bradesco_consulta_leituras", "bradesco_consulta_linhas")

DDL = """
CREATE TABLE bradesco_consulta_leituras (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    mes date NOT NULL CHECK (extract(day FROM mes) = 1),
    lida_em timestamptz NOT NULL,
    lida_de date NOT NULL,
    lida_ate date NOT NULL,
    parcial boolean NOT NULL,
    resumo jsonb NOT NULL CHECK (jsonb_typeof(resumo) = 'object'),
    substituida_em timestamptz,
    CHECK (lida_de <= lida_ate),
    CHECK (lida_de >= mes AND lida_ate < mes + interval '1 month'),
    UNIQUE (tenant_id, id)
);
CREATE UNIQUE INDEX bradesco_consulta_leituras_vigente
    ON bradesco_consulta_leituras (tenant_id, mes) WHERE substituida_em IS NULL;
CREATE TABLE bradesco_consulta_linhas (
    tenant_id uuid NOT NULL,
    leitura_id uuid NOT NULL,
    corretor_codigo text NOT NULL CHECK (corretor_codigo ~ '^(0|[1-9][0-9]*)$'),
    corretor_nome text NOT NULL,
    cia text NOT NULL,
    ramo text NOT NULL,
    apolice text NOT NULL,
    item integer NOT NULL,
    endosso integer NOT NULL,
    emissao date NOT NULL,
    liquido numeric(14,2) NOT NULL,
    total numeric(14,2) NOT NULL,
    fora text CHECK (fora IN ('corretora', 'endosso', 'frota')),
    PRIMARY KEY (tenant_id, leitura_id, corretor_codigo, cia, ramo, apolice, item, endosso),
    FOREIGN KEY (tenant_id, leitura_id) REFERENCES bradesco_consulta_leituras (tenant_id, id)
);
"""


def upgrade() -> None:
    op.execute(DDL)
    for tabela in TABELAS:
        op.execute(f"""
            ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY;
            CREATE POLICY operador ON {tabela} TO crm_owner USING (true) WITH CHECK (true);
            CREATE POLICY leitura ON {tabela} FOR SELECT TO crm_app
                USING (tenant_id = (SELECT app_current_tenant())
                    AND (SELECT app_current_papel()) = 'gestor');
            REVOKE ALL ON {tabela} FROM PUBLIC, crm_app, crm_auth, crm_publico, crm_robo;
            GRANT SELECT ON {tabela} TO crm_app;
        """)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM bradesco_consulta_leituras)")
    )
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0129 recusado: apagaria a produção do Bradesco, que o portal não devolve"
            " (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(f"DROP TABLE {', '.join(reversed(TABELAS))}")
