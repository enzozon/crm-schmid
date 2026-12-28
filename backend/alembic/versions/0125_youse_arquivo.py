"""Produção Youse vinda de arquivo da seguradora (spec 055, #586).

Revision ID: 0125
Revises: 0124
Create Date: 2026-12-28

- producao_youse_arquivo: uma linha por tenant e competência, só totais (sem apólice, segurado ou
  corretora). Cobre os meses antigos que o portal já não devolve.
- Só gestor lê; crm_app não grava; crm_owner opera pelo CLI.
- Gatilhos recusam DELETE, UPDATE e TRUNCATE (reusa public.producao_youse_nao_apaga).
- A descida recusa com dados (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0125"
down_revision = "0124"
branch_labels = None
depends_on = None

TABELA = "producao_youse_arquivo"
TENANT = "tenant_id = (SELECT app_current_tenant())"
GESTOR = "(SELECT app_current_papel()) = 'gestor'"

DDL = f"""
CREATE TABLE {TABELA} (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    competencia date NOT NULL CHECK (extract(day FROM competencia) = 1),
    vendas_qtd integer NOT NULL CHECK (vendas_qtd >= 0),
    vendas_parcela numeric(14, 2) NOT NULL CHECK (vendas_parcela >= 0),
    vendas_total numeric(14, 2) NOT NULL CHECK (vendas_total >= 0),
    vendas_liquido numeric(14, 2) NOT NULL CHECK (vendas_liquido >= 0),
    renovacoes integer NOT NULL CHECK (renovacoes >= 0),
    cancelamentos_qtd integer NOT NULL CHECK (cancelamentos_qtd >= 0),
    cancelamento_total numeric(14, 2) NOT NULL CHECK (cancelamento_total >= 0),
    cancelamento_liquido numeric(14, 2) NOT NULL CHECK (cancelamento_liquido >= 0),
    arquivo_sha256 text NOT NULL CHECK (arquivo_sha256 ~ '^[a-f0-9]{{64}}$'),
    importado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
    importado_por text NOT NULL DEFAULT session_user
        CHECK (btrim(importado_por) <> '' AND length(importado_por) <= 120),
    UNIQUE (tenant_id, competencia)
);
ALTER TABLE {TABELA} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {TABELA} FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON {TABELA} TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON {TABELA} FOR SELECT TO crm_app
    USING ({TENANT} AND {GESTOR});
REVOKE ALL ON {TABELA} FROM PUBLIC, crm_app, crm_auth, crm_publico, crm_robo;
GRANT SELECT ON {TABELA} TO crm_app;
CREATE TRIGGER nao_apaga BEFORE DELETE OR UPDATE ON {TABELA}
    FOR EACH ROW EXECUTE FUNCTION public.producao_youse_nao_apaga();
CREATE TRIGGER nao_esvazia BEFORE TRUNCATE ON {TABELA}
    FOR EACH STATEMENT EXECUTE FUNCTION public.producao_youse_nao_apaga();
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(text(f"SELECT EXISTS (SELECT 1 FROM {TABELA})"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0125 recusado: apagaria os meses da Youse importados do arquivo"
            " (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(f"DROP TABLE {TABELA}")
