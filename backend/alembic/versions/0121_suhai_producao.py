"""Suhai: coletas e totais por corretora lidos do painel do portal (spec 061, parte 2, #603)

Revision ID: 0121
Revises: 0119
Create Date: 2026-12-26

- A 0120 é da Ezze (#589), ainda fora da main: quem mesclar por último religa o down_revision.
- suhai_coletas: uma linha por pacote gravado, inclusive canário e rodada que falhou.
- suhai_totais: cada mudança é uma linha nova na coleta que a viu; vale a mais recente. Valor e
  quantidade negativos são aceitos; código sem corretor_id é "sem corretora".
- O crm_app só lê, e só o gestor do próprio tenant. Grava o gravador, que roda como crm_owner.
- A descida recusa se houver coleta (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0121"
down_revision = "0119"
branch_labels = None
depends_on = None

TABELAS = ("suhai_coletas", "suhai_totais")

DDL = """
CREATE TABLE suhai_coletas (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    tipo text NOT NULL CHECK (tipo IN ('coleta', 'canario')),
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    coletada_em timestamptz NOT NULL,
    periodo_ini date NOT NULL,
    periodo_fim date NOT NULL,
    situacao text NOT NULL CHECK (situacao IN ('ok', 'falha')),
    falha text CHECK (falha ~ '^[a-z_]{1,40}$'),
    contagens jsonb NOT NULL CHECK (jsonb_typeof(contagens) = 'object'),
    CHECK (periodo_ini <= periodo_fim),
    CHECK ((situacao = 'falha') = (falha IS NOT NULL)),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, sha256)
);
CREATE INDEX suhai_coletas_coletada_em ON suhai_coletas (tenant_id, coletada_em DESC);
CREATE TABLE suhai_totais (
    tenant_id uuid NOT NULL,
    coleta_id uuid NOT NULL,
    mes date NOT NULL CHECK (extract(day FROM mes) = 1),
    documento text NOT NULL CHECK (documento IN ('apolice', 'endosso')),
    corretor_codigo text NOT NULL CHECK (corretor_codigo ~ '^[0-9]{1,40}$'),
    pf_codigo text CHECK (pf_codigo ~ '^pf-[0-9a-f]{12}$'),
    corretor_id uuid,
    quantidade integer NOT NULL,
    valor_centavos bigint NOT NULL,
    PRIMARY KEY (tenant_id, mes, documento, corretor_codigo, coleta_id),
    FOREIGN KEY (tenant_id, coleta_id) REFERENCES suhai_coletas (tenant_id, id),
    FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id)
);
COMMENT ON COLUMN suhai_totais.pf_codigo IS
    'pseudônimo do CPF da corretora pessoa física: só para o vínculo, fora de log e aviso';
CREATE INDEX suhai_totais_coleta ON suhai_totais (tenant_id, coleta_id);
CREATE INDEX suhai_totais_corretor ON suhai_totais (tenant_id, corretor_id);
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
    com_dados = op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM suhai_coletas)"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0121 recusado: apagaria a produção da Suhai"
            " (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(f"DROP TABLE {', '.join(reversed(TABELAS))}")
