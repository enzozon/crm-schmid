"""Justos: emitida original e cancelamentos por apólice (spec 052, #474)

Revision ID: 0090
Revises: 0088
Create Date: 2026-12-23

- justos_apolices: uma linha por apólice emitida de 2026 em diante, identificada só por um HMAC com
  segredo do ambiente. Guarda o número original de parcelas, a emitida e a primeira vista.
- justos_apolices_movimentos: quanto foi cancelado em cada dia em que isso apareceu; reativação
  entra com sinal contrário. A soma da apólice é o cancelado de hoje.
- O crm_app só lê, e só o editor de Metas ou o titular da posição vigente. Grava a coleta, que roda
  como crm_owner.
- justos_renda_importacoes.com_apolices: a emissão saiu da emitida original. Só o que contou em
  posição assim pode ser descontado depois.
- justos_coleta_config.apolices_falha: por que a última coleta não conferiu os cancelamentos.
- A descida recusa se houver apólice guardada: o portal não informa mais o número original
  (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0090"
down_revision = "0088"
branch_labels = None
depends_on = None

LEITURA = """tenant_id = (SELECT app_current_tenant())
    AND ((SELECT app_current_editor_metas()) OR EXISTS (
        SELECT 1 FROM justos_renda_importacoes i
         WHERE i.tenant_id = (SELECT app_current_tenant()) AND i.ativa
           AND i.usuario_id = (SELECT app_current_usuario())))"""

DDL = f"""
CREATE TABLE justos_apolices (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    codigo text NOT NULL CHECK (codigo ~ '^[0-9a-f]{{64}}$'),
    anual boolean NOT NULL,
    emissao date NOT NULL,
    parcelas_originais integer CHECK (parcelas_originais >= 1),
    emitido_centavos bigint NOT NULL CHECK (emitido_centavos >= 0),
    vista_em timestamptz NOT NULL,
    conferida_em timestamptz,
    a_conferir text CHECK (a_conferir IN ('original_desconhecido', 'a_vista', 'sem_reducao',
        'parcelas_mudaram', 'cobrada_de_novo', 'fora_da_lista', 'fora_do_extrato')),
    PRIMARY KEY (tenant_id, codigo)
);
CREATE TABLE justos_apolices_movimentos (
    tenant_id uuid NOT NULL,
    codigo text NOT NULL,
    dia date NOT NULL,
    centavos bigint NOT NULL,
    PRIMARY KEY (tenant_id, codigo, dia),
    FOREIGN KEY (tenant_id, codigo) REFERENCES justos_apolices (tenant_id, codigo)
        ON DELETE CASCADE
);
ALTER TABLE justos_renda_importacoes ADD COLUMN com_apolices boolean NOT NULL DEFAULT false;
ALTER TABLE justos_coleta_config ADD COLUMN apolices_falha text
    CHECK (apolices_falha ~ '^[a-z0-9_]{{1,60}}( [a-z0-9_-]{{1,40}})*$');

ALTER TABLE justos_apolices ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_apolices FORCE ROW LEVEL SECURITY;
ALTER TABLE justos_apolices_movimentos ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_apolices_movimentos FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON justos_apolices TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY operador ON justos_apolices_movimentos TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON justos_apolices FOR SELECT TO crm_app USING ({LEITURA});
CREATE POLICY leitura ON justos_apolices_movimentos FOR SELECT TO crm_app USING ({LEITURA});
REVOKE ALL ON justos_apolices, justos_apolices_movimentos
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON justos_apolices, justos_apolices_movimentos TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM justos_apolices)"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0090 recusado: há parcelas originais da Justos que o portal não informa "
            "mais (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("""
    DROP TABLE justos_apolices_movimentos, justos_apolices;
    ALTER TABLE justos_renda_importacoes DROP COLUMN com_apolices;
    ALTER TABLE justos_coleta_config DROP COLUMN apolices_falha;
    """)
