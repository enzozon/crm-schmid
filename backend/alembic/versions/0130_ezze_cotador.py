"""Ezze: leituras e apólices do Cotador Auto e apólices fora da produção (spec 060, #664)

Revision ID: 0130
Revises: 0129
Create Date: 2026-12-29

- ezze_cotador_leituras: uma linha por gravação que mudou algo.
- ezze_cotador_apolices: cada mudança é uma versão nova; vale a da leitura mais recente. O nome da
  corretora e o número da proposta não são guardados.
- ezze_fora: apólice excluída da produção, com o motivo; também versionada.
- ezze_corretora_cotador: apólice em que vale a corretora do Cotador, com o motivo; versionada.
- O crm_app só lê, e só o gestor do próprio tenant. Grava o comando, que roda como crm_owner.
- A descida recusa se houver leitura (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0130"
down_revision = "0129"
branch_labels = None
depends_on = None

TABELAS = ("ezze_cotador_leituras", "ezze_cotador_apolices", "ezze_fora", "ezze_corretora_cotador")

DDL = """
CREATE TABLE ezze_cotador_leituras (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    contagens jsonb NOT NULL CHECK (jsonb_typeof(contagens) = 'object'),
    gravada_em timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (tenant_id, id)
);
CREATE INDEX ezze_cotador_leituras_gravada_em ON ezze_cotador_leituras (tenant_id, gravada_em DESC);
CREATE TABLE ezze_cotador_apolices (
    tenant_id uuid NOT NULL,
    numero text NOT NULL CHECK (numero ~ '^[0-9]{1,40}$'),
    leitura_id uuid NOT NULL,
    emissao date NOT NULL,
    situacao text NOT NULL CHECK (situacao <> ''),
    valor_centavos bigint NOT NULL,
    corretor_codigo text NOT NULL CHECK (corretor_codigo <> ''),
    corretor_id uuid,
    PRIMARY KEY (tenant_id, numero, leitura_id),
    FOREIGN KEY (tenant_id, leitura_id) REFERENCES ezze_cotador_leituras (tenant_id, id),
    FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id)
);
COMMENT ON COLUMN ezze_cotador_apolices.valor_centavos IS 'líquido: sem IOF e sem juros';
COMMENT ON COLUMN ezze_cotador_apolices.corretor_codigo IS
    'código do Cotador, que não é o do Portal';
COMMENT ON COLUMN ezze_cotador_apolices.corretor_id IS
    'ligado pelo nome normalizado; nulo sem corretor ou com mais de um';
CREATE INDEX ezze_cotador_apolices_leitura ON ezze_cotador_apolices (tenant_id, leitura_id);
CREATE INDEX ezze_cotador_apolices_corretor ON ezze_cotador_apolices (tenant_id, corretor_id);
CREATE TABLE ezze_fora (
    tenant_id uuid NOT NULL,
    numero text NOT NULL CHECK (numero ~ '^[0-9]{1,40}$'),
    leitura_id uuid NOT NULL,
    motivo text NOT NULL CHECK (btrim(motivo) <> '' AND length(motivo) <= 200),
    PRIMARY KEY (tenant_id, numero, leitura_id),
    FOREIGN KEY (tenant_id, leitura_id) REFERENCES ezze_cotador_leituras (tenant_id, id)
);
CREATE INDEX ezze_fora_leitura ON ezze_fora (tenant_id, leitura_id);
CREATE TABLE ezze_corretora_cotador (
    tenant_id uuid NOT NULL,
    numero text NOT NULL CHECK (numero ~ '^[0-9]{1,40}$'),
    leitura_id uuid NOT NULL,
    motivo text NOT NULL CHECK (btrim(motivo) <> '' AND length(motivo) <= 200),
    PRIMARY KEY (tenant_id, numero, leitura_id),
    FOREIGN KEY (tenant_id, leitura_id) REFERENCES ezze_cotador_leituras (tenant_id, id)
);
CREATE INDEX ezze_corretora_cotador_leitura ON ezze_corretora_cotador (tenant_id, leitura_id);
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
            REVOKE ALL ON {tabela} FROM PUBLIC, crm_app, crm_auth, crm_publico;
            GRANT SELECT ON {tabela} TO crm_app;
        """)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM ezze_cotador_leituras)"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0130 recusado: apagaria a leitura do Cotador da Ezze"
            " (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(f"DROP TABLE {', '.join(reversed(TABELAS))}")
