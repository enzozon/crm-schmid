"""Metas C5: resolver pendência do acumulado Bradesco (issue #246).

- metas_leituras_coleta ganha resolvida_em/resolvida_por/resolucao (tudo ou nada).
- metas_resolver_pendencia(p_leitura_id, p_obs): SECURITY DEFINER, só o editor de metas; exige
  observação, só vale para situação 'pendente' ainda aberta e grava auditoria_metas. O crm_app
  continua sem INSERT/UPDATE direto nas tabelas.
"""

from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None

UP = """
ALTER TABLE metas_leituras_coleta
    ADD COLUMN resolvida_em timestamptz,
    ADD COLUMN resolvida_por uuid,
    ADD COLUMN resolucao text CHECK (resolucao IS NULL
        OR (btrim(resolucao) <> '' AND length(resolucao) <= 500)),
    ADD CONSTRAINT metas_leituras_coleta_resolucao_tudo_ou_nada CHECK (
        (resolvida_em IS NULL) = (resolvida_por IS NULL)
        AND (resolvida_em IS NULL) = (resolucao IS NULL)),
    ADD FOREIGN KEY (tenant_id, resolvida_por) REFERENCES usuarios (tenant_id, id);

CREATE FUNCTION public.metas_resolver_pendencia(p_leitura_id uuid, p_obs text)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_obs text := btrim(coalesce(p_obs, ''));
    v_l public.metas_leituras_coleta%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_usuario IS NULL OR NOT public.app_current_editor_metas() THEN
        RAISE EXCEPTION 'só o editor de metas resolve pendências' USING ERRCODE = 'CR403';
    END IF;
    IF v_obs = '' OR length(v_obs) > 500 THEN
        RAISE EXCEPTION 'observação obrigatória (até 500 caracteres)' USING ERRCODE = 'CR422';
    END IF;
    SELECT * INTO v_l FROM public.metas_leituras_coleta l
     WHERE l.tenant_id = v_tenant AND l.id = p_leitura_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'leitura não encontrada' USING ERRCODE = 'CR404';
    END IF;
    IF v_l.situacao <> 'pendente' OR v_l.resolvida_em IS NOT NULL THEN
        RAISE EXCEPTION 'não há pendência aberta nesta leitura' USING ERRCODE = 'CR409';
    END IF;
    UPDATE public.metas_leituras_coleta
       SET resolvida_em = now(), resolvida_por = v_usuario, resolucao = v_obs
     WHERE id = v_l.id;
    INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, antes, depois)
    VALUES (v_tenant, coalesce(v_l.usuario_id, v_usuario), 'editor:' || v_usuario::text,
            jsonb_build_object('leitura', v_l.id, 'situacao', v_l.situacao, 'motivo', v_l.motivo),
            jsonb_build_object('coleta_bradesco_resolvida',
                               jsonb_build_object('leitura', v_l.id, 'data', v_l.data,
                                                  'observacao', v_obs)));
END $$;
REVOKE ALL ON FUNCTION public.metas_resolver_pendencia(uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.metas_resolver_pendencia(uuid, text) TO crm_app;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    # Apagar as colunas perderia a observação das pendências resolvidas: recusa em vez de perder.
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM metas_leituras_coleta WHERE resolvida_em IS NOT NULL) THEN
            RAISE EXCEPTION 'downgrade C5 recusado: há pendências resolvidas; nada apagado'
                USING ERRCODE = 'CR409';
        END IF;
    END $$""")
    op.execute("DROP FUNCTION public.metas_resolver_pendencia(uuid, text)")
    op.execute(
        "ALTER TABLE metas_leituras_coleta DROP COLUMN resolvida_em,"
        " DROP COLUMN resolvida_por, DROP COLUMN resolucao"
    )
