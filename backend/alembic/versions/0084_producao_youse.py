"""Produção Youse: coletas do portal, indicadores mensais e relatórios originais (spec 047)

Revision ID: 0084
Revises: 0083
Create Date: 2026-12-22

- producao_youse_coletas: uma linha por lote coletado.
- producao_youse_relatorios: o CSV original, uma vez por conteúdo.
- producao_youse_mensal: os 9 indicadores por coleta e competência; um ativo por competência.
- Guarda permanente: o portal só devolve cerca de seis meses. Um gatilho recusa DELETE nas três,
  inclusive do dono, para nenhum expurgo alcançá-las.
- exportacao_auditar aceita o alvo 'youse' (baixar o relatório original deixa registro).
- A descida recusa se houver coleta (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None

TABELAS = "producao_youse_coletas, producao_youse_relatorios, producao_youse_mensal"
TENANT = "tenant_id = (SELECT app_current_tenant())"
GESTOR = "(SELECT app_current_papel()) = 'gestor'"
ADM = "(SELECT app_current_papel()) IN ('gestor', 'administrativo')"
SHA = "~ '^[a-f0-9]{64}$'"

DDL = f"""
CREATE TABLE producao_youse_coletas (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL DEFAULT app_current_tenant(),
    lote_sha256 text NOT NULL CHECK (lote_sha256 {SHA}),
    coletado_em timestamptz NOT NULL,
    assessoria text NOT NULL CHECK (length(assessoria) <= 200),
    importado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
    importado_por uuid NOT NULL DEFAULT app_current_usuario(),
    FOREIGN KEY (tenant_id, importado_por) REFERENCES usuarios (tenant_id, id),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, lote_sha256)
);
CREATE TABLE producao_youse_relatorios (
    tenant_id uuid NOT NULL DEFAULT app_current_tenant() REFERENCES inquilinos (id),
    sha256 text NOT NULL CHECK (sha256 = encode(sha256(conteudo), 'hex')),
    conteudo bytea NOT NULL,
    PRIMARY KEY (tenant_id, sha256)
);
CREATE TABLE producao_youse_mensal (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL DEFAULT app_current_tenant(),
    coleta_id uuid NOT NULL,
    coletado_em timestamptz NOT NULL,
    competencia date NOT NULL CHECK (extract(day FROM competencia) = 1),
    periodo_fim date NOT NULL
        CHECK (date_trunc('month', periodo_fim::timestamp) = competencia::timestamp),
    fechado boolean NOT NULL,
    vendas_novas numeric(14, 2) NOT NULL,
    premio_emitido numeric(14, 2) NOT NULL,
    premio_liquido numeric(14, 2) NOT NULL,
    cancelamento_valor numeric(14, 2) NOT NULL,
    apolices_ativas integer NOT NULL CHECK (apolices_ativas >= 0),
    vendas_realizadas integer NOT NULL CHECK (vendas_realizadas >= 0),
    cotacoes_realizadas integer NOT NULL CHECK (cotacoes_realizadas >= 0),
    renovacoes integer NOT NULL CHECK (renovacoes >= 0),
    cancelamentos_qtd integer NOT NULL CHECK (cancelamentos_qtd >= 0),
    regras_falhas jsonb NOT NULL CHECK (jsonb_typeof(regras_falhas) = 'array'),
    avisos jsonb NOT NULL CHECK (jsonb_typeof(avisos) = 'array'),
    vendas_sha256 text NOT NULL,
    cancelamentos_sha256 text NOT NULL,
    situacao text NOT NULL CHECK (situacao IN ('previa', 'ativo', 'substituido')),
    CHECK ((situacao = 'previa') = (jsonb_array_length(regras_falhas) > 0)),
    FOREIGN KEY (tenant_id, coleta_id) REFERENCES producao_youse_coletas (tenant_id, id),
    FOREIGN KEY (tenant_id, vendas_sha256)
        REFERENCES producao_youse_relatorios (tenant_id, sha256),
    FOREIGN KEY (tenant_id, cancelamentos_sha256)
        REFERENCES producao_youse_relatorios (tenant_id, sha256),
    UNIQUE (tenant_id, coleta_id, competencia)
);
CREATE UNIQUE INDEX producao_youse_mensal_ativo
    ON producao_youse_mensal (tenant_id, competencia) WHERE situacao = 'ativo';

ALTER TABLE producao_youse_coletas ENABLE ROW LEVEL SECURITY;
ALTER TABLE producao_youse_coletas FORCE ROW LEVEL SECURITY;
ALTER TABLE producao_youse_relatorios ENABLE ROW LEVEL SECURITY;
ALTER TABLE producao_youse_relatorios FORCE ROW LEVEL SECURITY;
ALTER TABLE producao_youse_mensal ENABLE ROW LEVEL SECURITY;
ALTER TABLE producao_youse_mensal FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON producao_youse_coletas TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY operador ON producao_youse_relatorios TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY operador ON producao_youse_mensal TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON producao_youse_coletas FOR SELECT TO crm_app
    USING ({TENANT} AND {ADM});
CREATE POLICY leitura ON producao_youse_relatorios FOR SELECT TO crm_app
    USING ({TENANT} AND {GESTOR});
CREATE POLICY leitura ON producao_youse_mensal FOR SELECT TO crm_app
    USING ({TENANT} AND ({ADM}
        OR (situacao = 'ativo' AND (SELECT app_current_papel()) = 'comercial')));
CREATE POLICY inserir ON producao_youse_coletas FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {GESTOR});
CREATE POLICY inserir ON producao_youse_relatorios FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {GESTOR});
CREATE POLICY inserir ON producao_youse_mensal FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {GESTOR});
CREATE POLICY substituir ON producao_youse_mensal FOR UPDATE TO crm_app
    USING ({TENANT} AND {GESTOR}) WITH CHECK ({TENANT} AND {GESTOR});
REVOKE ALL ON {TABELAS} FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT, INSERT ON {TABELAS} TO crm_app;
GRANT UPDATE (situacao) ON producao_youse_mensal TO crm_app;

CREATE FUNCTION public.producao_youse_nao_apaga() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION 'Produção Youse tem guarda permanente' USING ERRCODE = 'CR409';
END $$;
REVOKE ALL ON FUNCTION public.producao_youse_nao_apaga()
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
CREATE TRIGGER nao_apaga BEFORE DELETE ON producao_youse_coletas
    FOR EACH ROW EXECUTE FUNCTION producao_youse_nao_apaga();
CREATE TRIGGER nao_apaga BEFORE DELETE ON producao_youse_relatorios
    FOR EACH ROW EXECUTE FUNCTION producao_youse_nao_apaga();
CREATE TRIGGER nao_apaga BEFORE DELETE ON producao_youse_mensal
    FOR EACH ROW EXECUTE FUNCTION producao_youse_nao_apaga();
"""

FUNCAO = "public.exportacao_auditar(text, jsonb, integer)"
ALVOS = "'comparativo', 'regioes')"
ALVOS_YOUSE = "'comparativo', 'regioes', 'youse')"


def _trocar_alvos(antes: str, depois: str) -> None:
    atual = op.get_bind().scalar(text(f"SELECT pg_get_functiondef('{FUNCAO}'::regprocedure)"))
    if atual is None or atual.count(antes) != 1:
        raise RuntimeError("Revisar os alvos de exportacao_auditar")
    op.get_bind().exec_driver_sql(atual.replace(antes, depois))


def upgrade() -> None:
    op.execute(DDL)
    _trocar_alvos(ALVOS, ALVOS_YOUSE)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM producao_youse_coletas)"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0084 recusado: apagaria o histórico da Youse, que o portal não devolve"
            " (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    _trocar_alvos(ALVOS_YOUSE, ALVOS)
    op.execute(
        "DROP TABLE producao_youse_mensal, producao_youse_relatorios, producao_youse_coletas;"
        " DROP FUNCTION public.producao_youse_nao_apaga()"
    )
