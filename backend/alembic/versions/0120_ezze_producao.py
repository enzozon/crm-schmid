"""Ezze: coletas, apólices, endossos e parcelas lidos do portal (spec 060, parte 4, #589)

Revision ID: 0120
Revises: 0119
Create Date: 2026-12-26

- ezze_coletas: uma linha por pacote gravado. `verificadas` guarda as apólices conferidas no portal
  naquela coleta: é o que ordena o rodízio sem alterar linha antiga.
- ezze_apolices, ezze_endossos e ezze_parcelas: cada mudança é uma versão inteira da apólice (com
  todos os endossos e parcelas) na coleta que a viu; vale a da coleta mais recente.
- corretor_codigo nulo é líder a conferir; código sem corretor_id é "sem corretora".
- `comissoes` traz de cada corretora da apólice só código, líder e %; corretor_codigo e
  comissao_pct são os da líder.
- O crm_app só lê, e só o gestor do próprio tenant. Grava o gravador, que roda como crm_owner.
- `falha` é aceita em ezze_coletas pelo modelo da spec; o gravador da parte 4 não grava rodada
  recusada.
- A descida recusa se houver coleta (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0120"
down_revision = "0119"
branch_labels = None
depends_on = None

TABELAS = ("ezze_coletas", "ezze_apolices", "ezze_endossos", "ezze_parcelas")

DDL = """
CREATE TABLE ezze_coletas (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    coletada_em timestamptz NOT NULL,
    periodo_ini date NOT NULL,
    periodo_fim date NOT NULL,
    situacao text NOT NULL CHECK (situacao IN ('ok', 'incompleta', 'falha')),
    falha text CHECK (falha ~ '^[a-z_]{1,40}$'),
    contagens jsonb NOT NULL CHECK (jsonb_typeof(contagens) = 'object'),
    verificadas text[] NOT NULL DEFAULT '{}',
    gravada_em timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (periodo_ini <= periodo_fim),
    CHECK ((situacao = 'falha') = (falha IS NOT NULL)),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, sha256)
);
CREATE INDEX ezze_coletas_coletada_em ON ezze_coletas (tenant_id, coletada_em DESC);
CREATE TABLE ezze_apolices (
    tenant_id uuid NOT NULL,
    numero text NOT NULL CHECK (numero ~ '^[0-9]{1,40}$'),
    coleta_id uuid NOT NULL,
    produto text NOT NULL,
    ramo text NOT NULL,
    emissao date NOT NULL,
    emissao_lista date NOT NULL,
    vigencia_ini date NOT NULL,
    vigencia_fim date NOT NULL,
    status text NOT NULL,
    forma_pagamento text NOT NULL,
    valor_total_centavos bigint NOT NULL,
    valor_detalhe_informativo_centavos bigint,
    corretor_codigo text CHECK (corretor_codigo <> ''),
    corretor_id uuid,
    comissao_pct numeric,
    comissoes jsonb NOT NULL CHECK (jsonb_typeof(comissoes) = 'array'),
    sem_corretora boolean NOT NULL
        GENERATED ALWAYS AS (corretor_codigo IS NOT NULL AND corretor_id IS NULL) STORED,
    listada_em text[] NOT NULL CHECK (cardinality(listada_em) > 0),
    na_lista boolean NOT NULL,
    a_conferir text[] NOT NULL,
    CHECK (corretor_codigo IS NOT NULL OR (corretor_id IS NULL AND comissao_pct IS NULL)),
    PRIMARY KEY (tenant_id, numero, coleta_id),
    FOREIGN KEY (tenant_id, coleta_id) REFERENCES ezze_coletas (tenant_id, id),
    FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id)
);
COMMENT ON COLUMN ezze_apolices.valor_total_centavos IS 'soma dos endossos (spec 060, Valor)';
COMMENT ON COLUMN ezze_apolices.emissao_lista IS
    'data que a lista do portal mostrou: é por ela que a apólice é procurada';
COMMENT ON COLUMN ezze_apolices.comissoes IS
    'de cada corretora: {"codigo", "lider", "pct"}; código nulo é corretora fora da assessoria';
COMMENT ON COLUMN ezze_apolices.valor_detalhe_informativo_centavos IS
    'só informação; nulo quando o portal mandou fração de centavo';
CREATE INDEX ezze_apolices_coleta ON ezze_apolices (tenant_id, coleta_id);
CREATE INDEX ezze_apolices_corretor ON ezze_apolices (tenant_id, corretor_id);
CREATE TABLE ezze_endossos (
    tenant_id uuid NOT NULL,
    numero_apolice text NOT NULL,
    endosso text NOT NULL,
    coleta_id uuid NOT NULL,
    tipo text NOT NULL,
    emissao date NOT NULL,
    valor_total_centavos bigint NOT NULL,
    situacao_parcela text,
    diverge boolean NOT NULL,
    PRIMARY KEY (tenant_id, numero_apolice, endosso, coleta_id),
    FOREIGN KEY (tenant_id, numero_apolice, coleta_id)
        REFERENCES ezze_apolices (tenant_id, numero, coleta_id)
);
COMMENT ON COLUMN ezze_endossos.diverge IS 'a soma das parcelas não dá o valor do endosso';
CREATE TABLE ezze_parcelas (
    tenant_id uuid NOT NULL,
    numero_apolice text NOT NULL,
    endosso text NOT NULL,
    parcela integer NOT NULL,
    coleta_id uuid NOT NULL,
    vencimento date NOT NULL,
    valor_centavos bigint NOT NULL,
    status text NOT NULL,
    PRIMARY KEY (tenant_id, numero_apolice, endosso, parcela, coleta_id),
    FOREIGN KEY (tenant_id, numero_apolice, endosso, coleta_id)
        REFERENCES ezze_endossos (tenant_id, numero_apolice, endosso, coleta_id)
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
            REVOKE ALL ON {tabela} FROM PUBLIC, crm_app, crm_auth, crm_publico;
            GRANT SELECT ON {tabela} TO crm_app;
        """)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM ezze_coletas)"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0120 recusado: apagaria a produção da Ezze"
            " (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(f"DROP TABLE {', '.join(reversed(TABELAS))}")
