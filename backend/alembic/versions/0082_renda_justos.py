"""Renda Justos: posições do bot e competências oficiais das Metas (spec 045, #393)

Revision ID: 0082
Revises: 0081
Create Date: 2026-12-22

- justos_renda_importacoes: cada pacote importado. O pacote é da conta inteira da assessoria; o
  titular é quem recebe o realizado. Uma posição vigente (ativa) por titular.
- justos_renda_competencias: o que vale nas Metas, uma linha por tenant e competência. Só as
  funções abaixo gravam, e só em competência aberta: a fechada fica como foi publicada.
- Todas as escritas (importar, publicar, despublicar, lançamento manual Justos) usam a mesma
  trava por tenant, 'justos:<tenant>'.
- A descida recusa se houver posição importada (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None

TENANT = "tenant_id = (SELECT app_current_tenant())"
EDITOR = "(SELECT app_current_editor_metas())"
# Primeira competência ainda aberta: no dia 1 o mês anterior está "Em fechamento" (janela_venda).
ABERTURA = (
    "date_trunc('month', (now() AT TIME ZONE 'America/Sao_Paulo')::date - interval '1 day')::date"
)

DDL = f"""
CREATE TABLE justos_renda_importacoes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL DEFAULT app_current_tenant(),
    usuario_id uuid NOT NULL,
    arquivo_sha256 text NOT NULL CHECK (arquivo_sha256 ~ '^[a-f0-9]{{64}}$'),
    gerado_em timestamptz NOT NULL,
    inicio date NOT NULL,
    fim date NOT NULL CHECK (fim >= inicio),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    ativa boolean NOT NULL DEFAULT true,
    importado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
    importado_por uuid NOT NULL DEFAULT app_current_usuario(),
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id),
    FOREIGN KEY (tenant_id, importado_por) REFERENCES usuarios (tenant_id, id),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, usuario_id, arquivo_sha256)
);
CREATE UNIQUE INDEX justos_renda_ativa
    ON justos_renda_importacoes (tenant_id, usuario_id) WHERE ativa;
CREATE UNIQUE INDEX justos_renda_arquivo_ativo
    ON justos_renda_importacoes (tenant_id, arquivo_sha256) WHERE ativa;

CREATE TABLE justos_renda_competencias (
    tenant_id uuid NOT NULL,
    competencia date NOT NULL CHECK (extract(day FROM competencia) = 1),
    importacao_id uuid NOT NULL,
    publicado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
    publicado_por uuid NOT NULL,
    PRIMARY KEY (tenant_id, competencia),
    FOREIGN KEY (tenant_id, importacao_id) REFERENCES justos_renda_importacoes (tenant_id, id),
    FOREIGN KEY (tenant_id, publicado_por) REFERENCES usuarios (tenant_id, id)
);
CREATE INDEX justos_renda_competencias_importacao
    ON justos_renda_competencias (tenant_id, importacao_id);

ALTER TABLE justos_renda_importacoes ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_renda_importacoes FORCE ROW LEVEL SECURITY;
ALTER TABLE justos_renda_competencias ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_renda_competencias FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON justos_renda_importacoes TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY operador ON justos_renda_competencias TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON justos_renda_importacoes FOR SELECT TO crm_app
    USING ({TENANT} AND ({EDITOR} OR usuario_id = (SELECT app_current_usuario())));
CREATE POLICY inserir ON justos_renda_importacoes FOR INSERT TO crm_app
    WITH CHECK ({TENANT} AND {EDITOR});
CREATE POLICY atualizar ON justos_renda_importacoes FOR UPDATE TO crm_app
    USING ({TENANT} AND {EDITOR}) WITH CHECK ({TENANT} AND {EDITOR});
-- Quem lança venda precisa saber que o mês já tem coleta, mesmo sendo de outro titular.
CREATE POLICY leitura ON justos_renda_competencias FOR SELECT TO crm_app
    USING ({TENANT} AND ({EDITOR} OR (SELECT app_current_codigo_comercial()) IS NOT NULL));
REVOKE ALL ON justos_renda_importacoes, justos_renda_competencias
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON justos_renda_importacoes, justos_renda_competencias TO crm_app;
GRANT INSERT (usuario_id, arquivo_sha256, gerado_em, inicio, fim, payload)
    ON justos_renda_importacoes TO crm_app;
GRANT UPDATE (ativa) ON justos_renda_importacoes TO crm_app;

CREATE FUNCTION public.justos_renda_publicar(p_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    r public.justos_renda_importacoes%ROWTYPE;
    v_meses date[];
    v_antes jsonb;
BEGIN
    IF NOT coalesce(public.app_current_editor_metas(), false) THEN
        RAISE EXCEPTION 'Exige editor de metas' USING ERRCODE = 'CR403';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('justos:' || v_tenant, 0));
    SELECT * INTO r FROM public.justos_renda_importacoes
     WHERE id = p_id AND tenant_id = v_tenant;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Posição não encontrada' USING ERRCODE = 'CR404';
    END IF;
    IF NOT r.ativa THEN
        RAISE EXCEPTION 'Posição substituída' USING ERRCODE = 'CR409';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.metas_usuarios m WHERE m.tenant_id = v_tenant
        AND m.usuario_id = r.usuario_id AND m.comercial_ativo) THEN
        RAISE EXCEPTION 'Titular não está ativo nas Metas' USING ERRCODE = 'CR409';
    END IF;
    IF coalesce(r.payload->>'state', '') <> 'homologado'
       OR coalesce(r.payload->>'coverage', '') <> 'homologada'
       OR NOT coalesce((r.payload->'blockers') ?& ARRAY[
          'documents', 'unlinked_movements', 'source_absences', 'technical_errors'], false)
       OR EXISTS (SELECT 1 FROM jsonb_each_text(r.payload->'blockers') b
                   WHERE b.value <> '0') THEN
        RAISE EXCEPTION 'Posição em conferência: homologação pendente' USING ERRCODE = 'CR409';
    END IF;
    SELECT array_agg(m::date) INTO v_meses
      FROM generate_series(greatest(date_trunc('month', r.inicio)::date, {ABERTURA})::timestamp,
                           date_trunc('month', r.fim)::timestamp, interval '1 month') m;
    IF v_meses IS NULL THEN
        RAISE EXCEPTION 'Todas as competências da posição estão fechadas nas Metas'
            USING ERRCODE = 'CR409';
    END IF;
    IF EXISTS (SELECT 1 FROM public.justos_renda_competencias c
        JOIN public.justos_renda_importacoes i
          ON i.tenant_id = c.tenant_id AND i.id = c.importacao_id
        WHERE c.tenant_id = v_tenant AND c.competencia = ANY (v_meses)
          AND i.usuario_id <> r.usuario_id) THEN
        RAISE EXCEPTION 'Competência Justos já publicada para outro titular; despublique antes'
            USING ERRCODE = 'CR409';
    END IF;
    IF EXISTS (SELECT 1 FROM public.metas_vendas v WHERE v.tenant_id = v_tenant
            AND v.seguradora_codigo = 'justos'
            AND date_trunc('month', v.data)::date = ANY (v_meses))
       OR EXISTS (SELECT 1 FROM public.metas_acumulados a WHERE a.tenant_id = v_tenant
            AND a.seguradora_codigo = 'justos'
            AND date_trunc('month', a.data)::date = ANY (v_meses)) THEN
        RAISE EXCEPTION 'Competência Justos com lançamento manual' USING ERRCODE = 'CR409';
    END IF;
    SELECT jsonb_object_agg(c.competencia, c.importacao_id) INTO v_antes
      FROM public.justos_renda_competencias c
     WHERE c.tenant_id = v_tenant AND c.competencia = ANY (v_meses);
    INSERT INTO public.justos_renda_competencias AS c
        (tenant_id, competencia, importacao_id, publicado_por)
    SELECT v_tenant, m, p_id, v_usuario FROM unnest(v_meses) m
    ON CONFLICT (tenant_id, competencia) DO UPDATE
       SET importacao_id = EXCLUDED.importacao_id, publicado_em = EXCLUDED.publicado_em,
           publicado_por = EXCLUDED.publicado_por
     WHERE c.importacao_id <> EXCLUDED.importacao_id;
    IF NOT FOUND THEN
        RETURN;  -- já publicada: repetir não audita de novo
    END IF;
    INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, antes, depois)
    VALUES (v_tenant, r.usuario_id, 'editor:' || v_usuario, v_antes,
            jsonb_build_object('justos_publicada',
                jsonb_build_object('importacao', p_id, 'competencias', to_jsonb(v_meses))));
END $$;

CREATE FUNCTION public.justos_renda_despublicar(p_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_titular uuid;
    v_meses date[];
BEGIN
    IF NOT coalesce(public.app_current_editor_metas(), false) THEN
        RAISE EXCEPTION 'Exige editor de metas' USING ERRCODE = 'CR403';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('justos:' || v_tenant, 0));
    SELECT usuario_id INTO v_titular FROM public.justos_renda_importacoes
     WHERE id = p_id AND tenant_id = v_tenant;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Posição não encontrada' USING ERRCODE = 'CR404';
    END IF;
    WITH apagadas AS (
        DELETE FROM public.justos_renda_competencias
         WHERE tenant_id = v_tenant AND importacao_id = p_id AND competencia >= {ABERTURA}
        RETURNING competencia)
    SELECT array_agg(competencia ORDER BY competencia) INTO v_meses FROM apagadas;
    IF v_meses IS NULL THEN
        RAISE EXCEPTION 'A posição não está publicada em competência aberta'
            USING ERRCODE = 'CR409';
    END IF;
    INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, depois)
    VALUES (v_tenant, v_titular, 'editor:' || v_usuario,
            jsonb_build_object('justos_despublicada',
                jsonb_build_object('importacao', p_id, 'competencias', to_jsonb(v_meses))));
END $$;

-- Só data e valor: a equipe já vê o realizado dos colegas, nunca o pacote.
CREATE FUNCTION public.justos_renda_eventos(p_usuario uuid, p_inicio date, p_fim date)
RETURNS TABLE (data date, valor bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF NOT (coalesce(public.app_current_editor_metas(), false)
        OR public.app_current_codigo_comercial() IS NOT NULL) THEN
        RAISE EXCEPTION 'Sem acesso às metas' USING ERRCODE = 'CR403';
    END IF;
    RETURN QUERY
    SELECT (d->>'date')::date,
           (d->>'premium_cents')::bigint + (d->>'adjustment_cents')::bigint
      FROM public.justos_renda_competencias c
      JOIN public.justos_renda_importacoes i
        ON i.tenant_id = c.tenant_id AND i.id = c.importacao_id
      CROSS JOIN LATERAL jsonb_array_elements(i.payload->'days') d
     WHERE c.tenant_id = public.app_current_tenant() AND i.usuario_id = p_usuario
       AND date_trunc('month', (d->>'date')::date)::date = c.competencia
       AND (d->>'date')::date BETWEEN p_inicio AND p_fim;
END $$;

CREATE FUNCTION public.justos_renda_sem_mistura() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF NEW.seguradora_codigo = 'justos' THEN
        PERFORM pg_advisory_xact_lock(hashtextextended('justos:' || NEW.tenant_id, 0));
        IF EXISTS (SELECT 1 FROM public.justos_renda_competencias c
             WHERE c.tenant_id = NEW.tenant_id
               AND c.competencia = date_trunc('month', NEW.data)::date) THEN
            RAISE EXCEPTION 'Competência Justos com coleta publicada' USING ERRCODE = 'CR409';
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER justos_sem_mistura_vendas BEFORE INSERT OR UPDATE ON metas_vendas
    FOR EACH ROW EXECUTE FUNCTION justos_renda_sem_mistura();
CREATE TRIGGER justos_sem_mistura_acumulados BEFORE INSERT OR UPDATE ON metas_acumulados
    FOR EACH ROW EXECUTE FUNCTION justos_renda_sem_mistura();

REVOKE ALL ON FUNCTION public.justos_renda_publicar(uuid),
    public.justos_renda_despublicar(uuid), public.justos_renda_eventos(uuid, date, date),
    public.justos_renda_sem_mistura() FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT EXECUTE ON FUNCTION public.justos_renda_publicar(uuid),
    public.justos_renda_despublicar(uuid), public.justos_renda_eventos(uuid, date, date)
    TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM justos_renda_importacoes)"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0082 recusado: apagaria as posições Justos e o realizado publicado "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("""
    DROP TRIGGER justos_sem_mistura_acumulados ON metas_acumulados;
    DROP TRIGGER justos_sem_mistura_vendas ON metas_vendas;
    DROP FUNCTION justos_renda_sem_mistura(), justos_renda_eventos(uuid, date, date),
        justos_renda_despublicar(uuid), justos_renda_publicar(uuid);
    DROP TABLE justos_renda_competencias, justos_renda_importacoes;
    """)
