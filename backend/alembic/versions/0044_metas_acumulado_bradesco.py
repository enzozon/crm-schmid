"""Metas C5: acumulado Bradesco pela coleta bi_xlsx (spec 021e, #195)

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-10

- metas_coleta_vinculos: quem recebe o acumulado da coleta (um por tenant e seguradora).
  `automatico` começa desligado (modo conferência): a leitura é gravada só para conferência e
  não conta no acumulado. Só o operador grava (CLI metas-vinculo-bradesco, crm_owner); o
  crm_app lê a própria linha (bloqueio do upload manual) e o editor lê todas.
- metas_leituras_coleta: uma linha por importação (aplicada, conferência, ignorada ou
  pendente com motivo). É a auditoria da sincronização e a fila de pendências do editor.
- metas_sincronizar_acumulado_bradesco(p_importacao_id): SECURITY DEFINER, dono crm_owner,
  sem EXECUTE para PUBLIC/crm_app/crm_auth/crm_publico; roda em transação própria depois da
  publicação da Produção. A data comercial vem de America/Sao_Paulo; o miolo
  metas_sincronizar_bradesco_em recebe a data para os testes (mesmo REVOKE).
"""

from alembic import op

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None

TENANT = "tenant_id = (SELECT app_current_tenant())"
EDITOR = "(SELECT app_current_editor_metas())"

DDL = f"""
CREATE TABLE metas_coleta_vinculos (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    seguradora_codigo text NOT NULL REFERENCES seguradoras (codigo)
        CHECK (seguradora_codigo = 'bradesco'),
    usuario_id uuid NOT NULL,
    automatico boolean NOT NULL DEFAULT false,
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, seguradora_codigo),
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)
);

CREATE TABLE metas_leituras_coleta (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    importacao_producao_id uuid NOT NULL,
    usuario_id uuid,
    seguradora_codigo text NOT NULL DEFAULT 'bradesco' REFERENCES seguradoras (codigo),
    data date NOT NULL,
    produtos jsonb,
    situacao text NOT NULL
        CHECK (situacao IN ('aplicada', 'conferencia', 'ignorada', 'pendente')),
    motivo text,
    confirmado_em_origem timestamptz NOT NULL,
    em timestamptz NOT NULL DEFAULT now(),
    CHECK ((situacao IN ('ignorada', 'pendente')) = (motivo IS NOT NULL)),
    UNIQUE (tenant_id, importacao_producao_id),
    FOREIGN KEY (tenant_id, importacao_producao_id) REFERENCES importacoes_producao (tenant_id, id),
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)
);
CREATE INDEX metas_leituras_coleta_corte
    ON metas_leituras_coleta (tenant_id, usuario_id, seguradora_codigo, data);

CREATE FUNCTION public.metas_sincronizar_bradesco_em(p_importacao_id uuid, p_hoje date)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_imp public.importacoes_producao%ROWTYPE;
    v_vinc public.metas_coleta_vinculos%ROWTYPE;
    v_anterior public.metas_leituras_coleta%ROWTYPE;
    v_competencia date;
    v_produtos jsonb;
    v_segmentos integer;
    v_soma numeric;
    v_total numeric;
    v_situacao text;
    v_motivo text;
BEGIN
    IF v_tenant IS NULL THEN
        RAISE EXCEPTION 'tenant ausente' USING ERRCODE = 'CR422';
    END IF;
    SELECT * INTO v_imp FROM public.importacoes_producao i
     WHERE i.tenant_id = v_tenant AND i.id = p_importacao_id
       AND i.fonte = 'bi_xlsx' AND i.seguradora = 'bradesco';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'importação bi_xlsx Bradesco não encontrada' USING ERRCODE = 'CR404';
    END IF;
    -- Prévia, descarte ou substituída: a última leitura confirmada segue vigente.
    IF v_imp.situacao <> 'ativo' THEN
        RETURN 'ignorada';
    END IF;
    v_competencia := date_trunc('month', v_imp.referencia)::date;
    SELECT * INTO v_vinc FROM public.metas_coleta_vinculos c
     WHERE c.tenant_id = v_tenant AND c.seguradora_codigo = 'bradesco';
    IF v_vinc.usuario_id IS NOT NULL THEN
        -- Mesma chave do _travar('competencia') da C2: serializa com vendas e acumulado manual.
        PERFORM pg_advisory_xact_lock(hashtextextended(format(
            '["competencia", "%s", "%s", "bradesco", "%s"]',
            v_tenant, v_vinc.usuario_id, v_competencia), 0));
    END IF;
    SELECT * INTO v_anterior FROM public.metas_leituras_coleta l
     WHERE l.tenant_id = v_tenant AND l.importacao_producao_id = p_importacao_id FOR UPDATE;
    IF v_anterior.situacao = 'aplicada' THEN
        RETURN 'aplicada';  -- reprocessar a mesma importação nunca move o acumulado de novo
    END IF;

    -- Conferência em centavos: numeric.round é meio-para-longe-do-zero (ROUND_HALF_UP).
    SELECT jsonb_object_agg(CASE g.produto WHEN 'demais_re' THEN 'demais re'
                                 ELSE g.produto::text END,
                            round(g.realizado * 100)::bigint)
               FILTER (WHERE g.produto <> 'total'),
           count(*) FILTER (WHERE g.produto <> 'total'),
           sum(round(g.realizado * 100)) FILTER (WHERE g.produto <> 'total'),
           max(round(g.realizado * 100)) FILTER (WHERE g.produto = 'total')
      INTO v_produtos, v_segmentos, v_soma, v_total
      FROM public.producao_grupo g
     WHERE g.tenant_id = v_tenant AND g.importacao_id = p_importacao_id AND g.periodo = 'mes';

    v_motivo := CASE
        WHEN v_vinc.usuario_id IS NULL THEN 'sem_vinculo'
        WHEN v_imp.referencia > p_hoje THEN 'referencia_futura'
        WHEN v_imp.referencia < least(date_trunc('month', p_hoje)::date, p_hoje - 1)
            THEN 'competencia_fechada'
        WHEN NOT EXISTS (
            SELECT 1 FROM public.metas_usuarios m
             WHERE m.tenant_id = v_tenant AND m.usuario_id = v_vinc.usuario_id
               AND m.comercial_ativo)
          OR NOT EXISTS (
            SELECT 1 FROM public.metas_vigencias v
             WHERE v.tenant_id = v_tenant AND v.tipo = 'acumulado'
               AND v.usuario_id = v_vinc.usuario_id AND v.seguradora_codigo = 'bradesco'
               AND v.active_from <= v_imp.referencia
               AND (v.active_until IS NULL OR v.active_until >= v_imp.referencia))
            THEN 'vinculo_desabilitado'
        WHEN v_segmentos <> 3 OR v_total IS NULL THEN 'segmentos_incompletos'
        WHEN v_soma <> v_total THEN 'total_divergente'
        WHEN EXISTS (
            SELECT 1 FROM public.metas_vendas s
             WHERE s.tenant_id = v_tenant AND s.usuario_id = v_vinc.usuario_id
               AND s.seguradora_codigo = 'bradesco'
               AND date_trunc('month', s.data) = v_competencia)
            THEN 'vendas_individuais'
    END;
    IF v_motivo IS NOT NULL THEN
        v_situacao := 'pendente';
    ELSIF EXISTS (
        SELECT 1 FROM public.metas_leituras_coleta l
         WHERE l.tenant_id = v_tenant AND l.usuario_id = v_vinc.usuario_id
           AND l.seguradora_codigo = 'bradesco' AND l.data = v_imp.referencia
           AND l.situacao IN ('aplicada', 'conferencia')
           AND l.importacao_producao_id <> p_importacao_id
           AND l.confirmado_em_origem >= v_imp.confirmado_em
    ) THEN
        -- Retry atrasado de revisão antiga do mesmo corte não restaura valores antigos.
        v_situacao := 'ignorada';
        v_motivo := 'revisao_antiga';
    ELSIF v_vinc.automatico AND EXISTS (
        SELECT 1 FROM public.metas_acumulados a
         WHERE a.tenant_id = v_tenant AND a.usuario_id = v_vinc.usuario_id
           AND a.seguradora_codigo = 'bradesco' AND a.data = v_imp.referencia
           AND a.origem = 'manual'
    ) THEN
        -- O corte manual do mesmo dia prevalece; o editor concilia.
        v_situacao := 'pendente';
        v_motivo := 'manual_existente';
    ELSE
        v_situacao := CASE WHEN v_vinc.automatico THEN 'aplicada' ELSE 'conferencia' END;
    END IF;

    IF v_anterior.id IS NOT NULL AND v_anterior.situacao = v_situacao
       AND v_anterior.motivo IS NOT DISTINCT FROM v_motivo
       AND v_anterior.produtos IS NOT DISTINCT FROM v_produtos THEN
        RETURN v_situacao;
    END IF;
    IF v_situacao = 'aplicada' THEN
        -- Os deltas seguintes da competência são recalculados na leitura (motor.movimentos).
        INSERT INTO public.metas_acumulados AS a (tenant_id, usuario_id, seguradora_codigo, data,
               produtos, origem, importacao_producao_id, confirmado_em_origem)
        VALUES (v_tenant, v_vinc.usuario_id, 'bradesco', v_imp.referencia, v_produtos,
                'coleta_bradesco', p_importacao_id, v_imp.confirmado_em)
        ON CONFLICT (tenant_id, usuario_id, seguradora_codigo, data) DO UPDATE
           SET produtos = EXCLUDED.produtos, origem = EXCLUDED.origem,
               importacao_producao_id = EXCLUDED.importacao_producao_id,
               confirmado_em_origem = EXCLUDED.confirmado_em_origem
         WHERE a.origem = 'coleta_bradesco'
           AND a.confirmado_em_origem <= EXCLUDED.confirmado_em_origem;
    END IF;
    INSERT INTO public.metas_leituras_coleta AS l (tenant_id, importacao_producao_id, usuario_id,
           data, produtos, situacao, motivo, confirmado_em_origem)
    VALUES (v_tenant, p_importacao_id, v_vinc.usuario_id, v_imp.referencia, v_produtos,
            v_situacao, v_motivo, v_imp.confirmado_em)
    ON CONFLICT (tenant_id, importacao_producao_id) DO UPDATE
       SET usuario_id = EXCLUDED.usuario_id, produtos = EXCLUDED.produtos,
           situacao = EXCLUDED.situacao, motivo = EXCLUDED.motivo, em = now();
    RETURN v_situacao;
END;
$$;

CREATE FUNCTION public.metas_sincronizar_acumulado_bradesco(p_importacao_id uuid) RETURNS text
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT public.metas_sincronizar_bradesco_em(
        p_importacao_id, (now() AT TIME ZONE 'America/Sao_Paulo')::date)
$$;

ALTER TABLE metas_coleta_vinculos ENABLE ROW LEVEL SECURITY;
ALTER TABLE metas_coleta_vinculos FORCE ROW LEVEL SECURITY;
ALTER TABLE metas_leituras_coleta ENABLE ROW LEVEL SECURITY;
ALTER TABLE metas_leituras_coleta FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON metas_coleta_vinculos TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY operador ON metas_leituras_coleta TO crm_owner USING (true) WITH CHECK (true);
REVOKE ALL ON metas_coleta_vinculos, metas_leituras_coleta
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON metas_coleta_vinculos, metas_leituras_coleta TO crm_app;
CREATE POLICY leitura ON metas_coleta_vinculos FOR SELECT TO crm_app
    USING ({TENANT} AND ({EDITOR} OR usuario_id = (SELECT app_current_usuario())));
CREATE POLICY leitura ON metas_leituras_coleta FOR SELECT TO crm_app
    USING ({TENANT} AND {EDITOR});

REVOKE ALL ON FUNCTION public.metas_sincronizar_bradesco_em(uuid, date),
    public.metas_sincronizar_acumulado_bradesco(uuid)
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    # Apagar a função deixaria acumulados da coleta sem trilha (leituras): recusa em vez de perder.
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM metas_acumulados WHERE origem = 'coleta_bradesco') THEN
            RAISE EXCEPTION 'downgrade C5 recusado: há acumulados coleta_bradesco; nada apagado'
                USING ERRCODE = 'CR409';
        END IF;
    END $$""")
    op.execute(
        "DROP FUNCTION public.metas_sincronizar_acumulado_bradesco(uuid),"
        " public.metas_sincronizar_bradesco_em(uuid, date)"
    )
    op.execute("DROP TABLE metas_leituras_coleta, metas_coleta_vinculos")
