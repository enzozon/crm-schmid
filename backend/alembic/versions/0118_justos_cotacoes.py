"""Justos: contagem de cotações por corretora e mês (#564)

Revision ID: 0118
Revises: 0115
Create Date: 2026-12-25

- justos_cotacoes_meses: um registro por mês lido; `incompleto` diz que alguma corretora falhou ou
  que o mês ainda não tinha acabado na leitura (aí não há taxa). `tem_sem_ligacao` diz que há
  corretora sem CNPJ ligado, fora pessoa física: o comercial não vê essas linhas, só este aviso.
- justos_cotacoes: a contagem de cada corretora do portal (slug), sem nenhum dado de cliente.
  documento: CNPJ ligado com segurança; sem ele, `a_conferir` diz o motivo.
  falha: código da última leitura que falhou; o total e a data são da última que deu certo.
- O crm_app só lê, com o mesmo alcance da 0088. Quem grava roda como crm_owner.
- A descida recusa se houver contagem gravada (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0118"
down_revision = "0115"
branch_labels = None
depends_on = None

TENANT = "tenant_id = (SELECT app_current_tenant())"
PAPEL = "(SELECT app_current_papel())"

DDL = f"""
CREATE TABLE justos_cotacoes_meses (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    competencia date NOT NULL CHECK (extract(day FROM competencia) = 1),
    lida_em timestamptz NOT NULL,
    incompleto boolean NOT NULL,
    tem_sem_ligacao boolean NOT NULL,
    PRIMARY KEY (tenant_id, competencia)
);
CREATE TABLE justos_cotacoes (
    tenant_id uuid NOT NULL,
    competencia date NOT NULL,
    slug text NOT NULL CHECK (length(slug) BETWEEN 1 AND 200),
    documento text CHECK (documento ~ '^[0-9]{{14}}$'),
    a_conferir text CHECK (a_conferir IN ('sem_ligacao', 'mais_de_um_documento', 'pessoa_fisica')),
    total integer CHECK (total >= 0),
    mensais integer CHECK (mensais >= 0),
    anuais integer CHECK (anuais >= 0),
    lida_em timestamptz,
    falha text CHECK (falha ~ '^[a-z0-9_]{{1,60}}$'),
    PRIMARY KEY (tenant_id, competencia, slug),
    FOREIGN KEY (tenant_id, competencia)
        REFERENCES justos_cotacoes_meses (tenant_id, competencia) ON DELETE CASCADE,
    CHECK ((documento IS NULL) = (a_conferir IS NOT NULL)),
    CHECK ((total IS NULL) = (lida_em IS NULL)),
    CHECK (total IS NOT NULL OR falha IS NOT NULL),
    CHECK ((mensais IS NULL) = (anuais IS NULL)),
    CHECK (mensais IS NULL OR (total IS NOT NULL AND mensais::bigint + anuais = total))
);

ALTER TABLE justos_cotacoes_meses ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_cotacoes_meses FORCE ROW LEVEL SECURITY;
ALTER TABLE justos_cotacoes ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_cotacoes FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON justos_cotacoes_meses TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY operador ON justos_cotacoes TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON justos_cotacoes_meses FOR SELECT TO crm_app
    USING ({TENANT} AND {PAPEL} IN ('gestor', 'administrativo', 'comercial'));
CREATE POLICY leitura ON justos_cotacoes FOR SELECT TO crm_app
    USING ({TENANT} AND ({PAPEL} IN ('gestor', 'administrativo')
        OR ({PAPEL} = 'comercial' AND EXISTS (SELECT 1 FROM corretores c
            WHERE c.tenant_id = justos_cotacoes.tenant_id
              AND c.documento = justos_cotacoes.documento
              AND c.anonimizado_em IS NULL
              AND c.responsavel_id = (SELECT app_current_usuario())))));
REVOKE ALL ON justos_cotacoes_meses, justos_cotacoes
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON justos_cotacoes_meses, justos_cotacoes TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM justos_cotacoes_meses)"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0118 recusado: há cotações da Justos gravadas "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("DROP TABLE justos_cotacoes, justos_cotacoes_meses")
