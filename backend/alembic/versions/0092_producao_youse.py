"""Produção Youse: coletas do portal, indicadores mensais e relatórios originais (spec 055)

Revision ID: 0092
Revises: 0091
Create Date: 2026-12-22

- producao_youse_coletas: uma linha por lote coletado.
- producao_youse_relatorios: os CSVs originais de cada coleta.
- producao_youse_mensal: os 9 indicadores por coleta e competência; um ativo por competência.
- Só gestor lê e grava: o total é da assessoria, sem divisão por carteira.
- Guarda: o portal só devolve cerca de seis meses. Gatilhos recusam DELETE e TRUNCATE nas três
  tabelas, inclusive do dono. O conteúdo de um relatório pode ser excluído (vira NULL) a partir de
  5 anos da coleta; o próprio gatilho registra na linha quando e quem, ou qual papel do banco.
- exportacao_auditar aceita o alvo 'youse' (baixar o relatório original deixa registro).
- A descida recusa se houver coleta (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0092"
down_revision = "0091"
branch_labels = None
depends_on = None

TABELAS = "producao_youse_coletas, producao_youse_relatorios, producao_youse_mensal"
TENANT = "tenant_id = (SELECT app_current_tenant())"
GESTOR = "(SELECT app_current_papel()) = 'gestor'"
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
    tenant_id uuid NOT NULL DEFAULT app_current_tenant(),
    coleta_id uuid NOT NULL,
    sha256 text NOT NULL CHECK (sha256 {SHA}),
    conteudo bytea CHECK (sha256 = encode(sha256(conteudo), 'hex')),
    excluido_em timestamptz,
    excluido_por uuid,
    excluido_rotina text,
    CHECK ((conteudo IS NULL) = (excluido_em IS NOT NULL)),
    CHECK ((excluido_em IS NULL) = (excluido_rotina IS NULL)),
    FOREIGN KEY (tenant_id, coleta_id) REFERENCES producao_youse_coletas (tenant_id, id),
    FOREIGN KEY (tenant_id, excluido_por) REFERENCES usuarios (tenant_id, id),
    PRIMARY KEY (tenant_id, coleta_id, sha256)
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
    FOREIGN KEY (tenant_id, coleta_id, vendas_sha256)
        REFERENCES producao_youse_relatorios (tenant_id, coleta_id, sha256),
    FOREIGN KEY (tenant_id, coleta_id, cancelamentos_sha256)
        REFERENCES producao_youse_relatorios (tenant_id, coleta_id, sha256),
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
    USING ({TENANT} AND {GESTOR});
CREATE POLICY leitura ON producao_youse_relatorios FOR SELECT TO crm_app
    USING ({TENANT} AND {GESTOR});
CREATE POLICY leitura ON producao_youse_mensal FOR SELECT TO crm_app
    USING ({TENANT} AND {GESTOR});
CREATE POLICY inserir ON producao_youse_coletas FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {GESTOR} AND importado_por = (SELECT app_current_usuario()));
CREATE POLICY inserir ON producao_youse_relatorios FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {GESTOR});
CREATE POLICY inserir ON producao_youse_mensal FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {GESTOR});
CREATE POLICY substituir ON producao_youse_mensal FOR UPDATE TO crm_app
    USING ({TENANT} AND {GESTOR}) WITH CHECK ({TENANT} AND {GESTOR});
REVOKE ALL ON {TABELAS} FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON {TABELAS} TO crm_app;
GRANT INSERT (tenant_id, lote_sha256, coletado_em, assessoria, importado_por)
    ON producao_youse_coletas TO crm_app;
GRANT INSERT ON producao_youse_mensal TO crm_app;
GRANT INSERT (tenant_id, coleta_id, sha256, conteudo) ON producao_youse_relatorios TO crm_app;
GRANT UPDATE (situacao) ON producao_youse_mensal TO crm_app;

CREATE FUNCTION public.producao_youse_nao_apaga() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION 'linha de % não pode ser %', TG_TABLE_NAME,
        CASE TG_OP WHEN 'DELETE' THEN 'apagada' WHEN 'TRUNCATE' THEN 'esvaziada'
        ELSE 'alterada' END USING ERRCODE = 'CR409';
END $$;
CREATE FUNCTION public.producao_youse_excluir_relatorio() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF OLD.conteudo IS NULL OR NEW.conteudo IS NOT NULL
       OR (NEW.tenant_id, NEW.coleta_id, NEW.sha256)
          IS DISTINCT FROM (OLD.tenant_id, OLD.coleta_id, OLD.sha256) THEN
        RAISE EXCEPTION 'relatório não pode ser alterado' USING ERRCODE = 'CR409';
    END IF;
    IF (SELECT c.coletado_em + interval '5 years' <= now() FROM public.producao_youse_coletas c
         WHERE (c.tenant_id, c.id) = (OLD.tenant_id, OLD.coleta_id)) IS NOT TRUE THEN
        RAISE EXCEPTION 'relatório guardado por 5 anos a partir da coleta'
            USING ERRCODE = 'CR409';
    END IF;
    NEW.excluido_em := clock_timestamp();
    NEW.excluido_por := public.app_current_usuario();
    NEW.excluido_rotina := session_user;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION public.producao_youse_nao_apaga(), public.producao_youse_excluir_relatorio()
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
CREATE TRIGGER nao_apaga BEFORE DELETE OR UPDATE ON producao_youse_coletas
    FOR EACH ROW EXECUTE FUNCTION producao_youse_nao_apaga();
CREATE TRIGGER nao_apaga BEFORE DELETE ON producao_youse_relatorios
    FOR EACH ROW EXECUTE FUNCTION producao_youse_nao_apaga();
CREATE TRIGGER excluir BEFORE UPDATE ON producao_youse_relatorios
    FOR EACH ROW EXECUTE FUNCTION producao_youse_excluir_relatorio();
CREATE TRIGGER nao_apaga BEFORE DELETE ON producao_youse_mensal
    FOR EACH ROW EXECUTE FUNCTION producao_youse_nao_apaga();
CREATE TRIGGER nao_esvazia BEFORE TRUNCATE ON producao_youse_coletas
    FOR EACH STATEMENT EXECUTE FUNCTION producao_youse_nao_apaga();
CREATE TRIGGER nao_esvazia BEFORE TRUNCATE ON producao_youse_relatorios
    FOR EACH STATEMENT EXECUTE FUNCTION producao_youse_nao_apaga();
CREATE TRIGGER nao_esvazia BEFORE TRUNCATE ON producao_youse_mensal
    FOR EACH STATEMENT EXECUTE FUNCTION producao_youse_nao_apaga();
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
            "Downgrade da 0092 recusado: apagaria o histórico da Youse, que o portal não devolve"
            " (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    _trocar_alvos(ALVOS_YOUSE, ALVOS)
    op.execute(
        "DROP TABLE producao_youse_mensal, producao_youse_relatorios, producao_youse_coletas;"
        " DROP FUNCTION public.producao_youse_nao_apaga(),"
        " public.producao_youse_excluir_relatorio()"
    )
