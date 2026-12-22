"""Justos: configuração da coleta automática e origem da posição (spec 046, #434)

Revision ID: 0084
Revises: 0083
Create Date: 2026-12-22

- justos_coleta_config: um registro por tenant, com o titular, a chave e o resultado da última
  tentativa (só contagens e código do motivo). O crm_app só lê, e só o editor de Metas; a escrita
  passa por justos_coleta_configurar, que audita. publicar_automatico é da entrega 3.
- justos_renda_importacoes.origem: 'arquivo' ou 'portal'. O crm_app não recebe INSERT na coluna:
  pela API toda posição nasce 'arquivo'.
- A descida recusa se houver coleta ligada ou posição do portal, que perderia a origem
  (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None

DDL = """
ALTER TABLE justos_renda_importacoes ADD COLUMN origem text NOT NULL DEFAULT 'arquivo'
    CHECK (origem IN ('arquivo', 'portal'));

CREATE TABLE justos_coleta_config (
    tenant_id uuid PRIMARY KEY REFERENCES inquilinos (id),
    titular_id uuid NOT NULL,
    ligada boolean NOT NULL DEFAULT false,
    publicar_automatico boolean NOT NULL DEFAULT false,
    atualizado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
    atualizado_por uuid NOT NULL,
    ultima_coleta_em timestamptz,
    ultima_tentativa_em timestamptz,
    tentativas_dia integer NOT NULL DEFAULT 0 CHECK (tentativas_dia >= 0),
    falha text CHECK (falha ~ '^[a-z0-9_]{1,60}( [a-z0-9_-]{1,40})?$'),
    pendencias jsonb CHECK (jsonb_typeof(pendencias) = 'object'),
    FOREIGN KEY (tenant_id, titular_id) REFERENCES usuarios (tenant_id, id),
    FOREIGN KEY (tenant_id, atualizado_por) REFERENCES usuarios (tenant_id, id)
);
ALTER TABLE justos_coleta_config ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_coleta_config FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON justos_coleta_config TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON justos_coleta_config FOR SELECT TO crm_app
    USING (tenant_id = (SELECT app_current_tenant()) AND (SELECT app_current_editor_metas()));
REVOKE ALL ON justos_coleta_config FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON justos_coleta_config TO crm_app;

CREATE FUNCTION public.justos_coleta_configurar(p_titular uuid, p_ligada boolean) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    a public.justos_coleta_config%ROWTYPE;
    v_antes jsonb;
BEGIN
    IF NOT coalesce(public.app_current_editor_metas(), false) THEN
        RAISE EXCEPTION 'Exige editor de metas' USING ERRCODE = 'CR403';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('justos:' || v_tenant, 0));
    SELECT * INTO a FROM public.justos_coleta_config WHERE tenant_id = v_tenant;
    IF FOUND THEN
        IF a.titular_id = p_titular AND a.ligada = p_ligada THEN
            RETURN;  -- nada mudou: não audita
        END IF;
        v_antes := jsonb_build_object('justos_coleta',
            jsonb_build_object('titular', a.titular_id, 'ligada', a.ligada));
    END IF;
    -- Desligar com o mesmo titular vale mesmo depois de ele sair das Metas.
    IF (p_ligada OR a.titular_id IS DISTINCT FROM p_titular)
       AND NOT EXISTS (SELECT 1 FROM public.metas_usuarios m WHERE m.tenant_id = v_tenant
            AND m.usuario_id = p_titular AND m.comercial_ativo) THEN
        RAISE EXCEPTION 'O titular precisa ser um comercial ativo nas Metas'
            USING ERRCODE = 'CR422';
    END IF;
    INSERT INTO public.justos_coleta_config AS c (tenant_id, titular_id, ligada, atualizado_por)
    VALUES (v_tenant, p_titular, p_ligada, v_usuario)
    ON CONFLICT (tenant_id) DO UPDATE
       SET titular_id = EXCLUDED.titular_id, ligada = EXCLUDED.ligada,
           atualizado_por = EXCLUDED.atualizado_por, atualizado_em = clock_timestamp();
    IF a.titular_id IS DISTINCT FROM p_titular THEN
        -- O resultado guardado era do titular anterior: o novo recebe uma coleta ainda hoje.
        UPDATE public.justos_coleta_config
           SET ultima_coleta_em = NULL, ultima_tentativa_em = NULL, tentativas_dia = 0,
               falha = NULL, pendencias = NULL, publicar_automatico = false
         WHERE tenant_id = v_tenant;
    END IF;
    INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, antes, depois)
    VALUES (v_tenant, p_titular, 'editor:' || v_usuario, v_antes,
            jsonb_build_object('justos_coleta',
                jsonb_build_object('titular', p_titular, 'ligada', p_ligada)));
END $$;
REVOKE ALL ON FUNCTION public.justos_coleta_configurar(uuid, boolean)
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT EXECUTE ON FUNCTION public.justos_coleta_configurar(uuid, boolean) TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(
        text(
            "SELECT EXISTS (SELECT 1 FROM justos_coleta_config WHERE ligada)"
            " OR EXISTS (SELECT 1 FROM justos_renda_importacoes WHERE origem = 'portal')"
        )
    )
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0084 recusado: há coleta Justos ligada ou posição vinda do portal "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("""
    DROP FUNCTION public.justos_coleta_configurar(uuid, boolean);
    DROP TABLE justos_coleta_config;
    ALTER TABLE justos_renda_importacoes DROP COLUMN origem;
    """)
