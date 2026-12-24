"""Justos: índice dos arquivos de prova da coleta (spec 053, #506)

Revision ID: 0102
Revises: 0101
Create Date: 2026-12-24

- justos_provas: uma linha por coleta aceita e mês lido, com a posição que ela gravou e o SHA-256 e
  o tamanho do arquivo em $CRM_RAIZ/justos-prova. Coletas iguais apontam para o mesmo arquivo.
- O crm_app só lê: gestor e administrativo do próprio tenant. Grava a coleta, que roda como
  crm_owner.
- A descida recusa se houver prova guardada: hora e posição só existem aqui
  (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma). Os arquivos ficam no disco.
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0102"
down_revision = "0101"
branch_labels = None
depends_on = None

DDL = """
CREATE TABLE justos_provas (
    tenant_id uuid NOT NULL,
    mes date NOT NULL CHECK (extract(day FROM mes) = 1),
    lida_em timestamptz NOT NULL,
    importacao_id uuid NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    tamanho bigint NOT NULL CHECK (tamanho > 0),
    regra text NOT NULL CHECK (regra ~ '^[a-z0-9_]{1,60}$'),
    versao integer NOT NULL CHECK (versao >= 1),
    PRIMARY KEY (tenant_id, mes, lida_em),
    FOREIGN KEY (tenant_id, importacao_id) REFERENCES justos_renda_importacoes (tenant_id, id)
);
CREATE INDEX justos_provas_importacao ON justos_provas (tenant_id, importacao_id);
CREATE INDEX justos_provas_lida_em ON justos_provas (lida_em);
ALTER TABLE justos_provas ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_provas FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON justos_provas TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON justos_provas FOR SELECT TO crm_app
    USING (tenant_id = (SELECT app_current_tenant())
        AND (SELECT app_current_papel()) IN ('gestor', 'administrativo'));
REVOKE ALL ON justos_provas FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON justos_provas TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM justos_provas)"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0102 recusado: há provas de coleta da Justos no índice "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("DROP TABLE justos_provas")
