"""#393: posições auditáveis de renda Justos, separadas do Bradesco."""

from alembic import op

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE justos_renda_importacoes (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      tenant_id uuid NOT NULL DEFAULT app_current_tenant(),
      usuario_id uuid NOT NULL,
      arquivo_sha256 text NOT NULL CHECK(arquivo_sha256 ~ '^[a-f0-9]{64}$'),
      inicio date NOT NULL, fim date NOT NULL CHECK(fim>=inicio),
      payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
      ativa boolean NOT NULL DEFAULT true, publicada boolean NOT NULL DEFAULT false,
      importado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
      importado_por uuid NOT NULL DEFAULT app_current_usuario(),
      publicado_em timestamptz, publicado_por uuid,
      FOREIGN KEY(tenant_id,usuario_id) REFERENCES usuarios(tenant_id,id),
      FOREIGN KEY(tenant_id,importado_por) REFERENCES usuarios(tenant_id,id),
      FOREIGN KEY(tenant_id,publicado_por) REFERENCES usuarios(tenant_id,id),
      UNIQUE(tenant_id,arquivo_sha256)
    );
    CREATE UNIQUE INDEX justos_renda_ativa ON justos_renda_importacoes(tenant_id,usuario_id)
      WHERE ativa;
    CREATE UNIQUE INDEX justos_renda_publicada ON justos_renda_importacoes(tenant_id,usuario_id)
      WHERE publicada;
    ALTER TABLE justos_renda_importacoes ENABLE ROW LEVEL SECURITY;
    ALTER TABLE justos_renda_importacoes FORCE ROW LEVEL SECURITY;
    CREATE POLICY operador ON justos_renda_importacoes TO crm_owner
      USING(true) WITH CHECK(true);
    CREATE POLICY leitura ON justos_renda_importacoes FOR SELECT TO crm_app
      USING(tenant_id=app_current_tenant() AND
        (usuario_id=app_current_usuario() OR app_current_editor_metas()));
    CREATE POLICY inserir ON justos_renda_importacoes FOR INSERT TO crm_app
      WITH CHECK(tenant_id=app_current_tenant() AND app_current_editor_metas());
    CREATE POLICY atualizar ON justos_renda_importacoes FOR UPDATE TO crm_app
      USING(tenant_id=app_current_tenant() AND app_current_editor_metas())
      WITH CHECK(tenant_id=app_current_tenant() AND app_current_editor_metas());
    REVOKE ALL ON justos_renda_importacoes FROM PUBLIC,crm_app,crm_auth,crm_publico;
    GRANT SELECT ON justos_renda_importacoes TO crm_app;
    GRANT INSERT(usuario_id,arquivo_sha256,inicio,fim,payload)
      ON justos_renda_importacoes TO crm_app;
    GRANT UPDATE(ativa) ON justos_renda_importacoes TO crm_app;

    CREATE FUNCTION justos_renda_publicar(p_id uuid) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
    DECLARE r public.justos_renda_importacoes;
    BEGIN
      IF NOT coalesce(public.app_current_editor_metas(),false) THEN
        RAISE EXCEPTION 'Exige editor de metas' USING ERRCODE='CR403';
      END IF;
      SELECT * INTO r FROM public.justos_renda_importacoes
       WHERE id=p_id AND tenant_id=public.app_current_tenant();
      IF NOT FOUND THEN RAISE EXCEPTION 'Posição não encontrada' USING ERRCODE='CR404'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended('justos:'||r.tenant_id||':'||r.usuario_id,0));
      SELECT * INTO r FROM public.justos_renda_importacoes WHERE id=p_id FOR UPDATE;
      IF NOT r.ativa THEN RAISE EXCEPTION 'Posição substituída' USING ERRCODE='CR409'; END IF;
      IF r.publicada THEN RETURN; END IF;
      IF NOT EXISTS(SELECT 1 FROM public.metas_usuarios m WHERE m.tenant_id=r.tenant_id
        AND m.usuario_id=r.usuario_id AND m.comercial_ativo) THEN
        RAISE EXCEPTION 'Titular não está ativo nas Metas' USING ERRCODE='CR409';
      END IF;
      IF coalesce(r.payload->>'state','')<>'homologado'
       OR coalesce(r.payload->>'coverage','')<>'homologada'
       OR NOT coalesce((r.payload->'blockers') ?& ARRAY[
          'documents','unlinked_movements','source_absences','technical_errors'],false)
       OR EXISTS(SELECT 1 FROM jsonb_each_text(r.payload->'blockers') b WHERE b.value<>'0') THEN
        RAISE EXCEPTION 'Posição em conferência: homologação pendente' USING ERRCODE='CR409';
      END IF;
      IF EXISTS(SELECT 1 FROM public.metas_vendas WHERE tenant_id=r.tenant_id
         AND usuario_id=r.usuario_id AND seguradora_codigo='justos'
         AND date_trunc('month',data) BETWEEN date_trunc('month',r.inicio)
                                             AND date_trunc('month',r.fim))
       OR EXISTS(SELECT 1 FROM public.metas_acumulados WHERE tenant_id=r.tenant_id
         AND usuario_id=r.usuario_id AND seguradora_codigo='justos'
         AND date_trunc('month',data) BETWEEN date_trunc('month',r.inicio)
                                             AND date_trunc('month',r.fim)) THEN
        RAISE EXCEPTION 'Competência Justos com lançamento manual' USING ERRCODE='CR409';
      END IF;
      UPDATE public.justos_renda_importacoes SET publicada=false
       WHERE tenant_id=r.tenant_id AND usuario_id=r.usuario_id AND publicada;
      UPDATE public.justos_renda_importacoes SET publicada=true,
       publicado_em=clock_timestamp(),publicado_por=public.app_current_usuario() WHERE id=p_id;
    END $$;
    REVOKE ALL ON FUNCTION justos_renda_publicar(uuid) FROM PUBLIC,crm_auth,crm_publico;
    GRANT EXECUTE ON FUNCTION justos_renda_publicar(uuid) TO crm_app;

    CREATE FUNCTION justos_renda_eventos(p_usuario uuid,p_inicio date,p_fim date)
      RETURNS TABLE(data date,valor bigint)
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
    BEGIN
      IF NOT (coalesce(public.app_current_editor_metas(),false)
        OR public.app_current_codigo_comercial() IS NOT NULL) THEN
        RAISE EXCEPTION 'Sem acesso às metas' USING ERRCODE='CR403';
      END IF;
      RETURN QUERY SELECT (d->>'date')::date,
        (d->>'premium_cents')::bigint+(d->>'adjustment_cents')::bigint
        FROM public.justos_renda_importacoes j
        CROSS JOIN LATERAL jsonb_array_elements(j.payload->'days') d
        WHERE j.tenant_id=public.app_current_tenant() AND j.usuario_id=p_usuario AND j.publicada
        AND (d->>'date')::date BETWEEN p_inicio AND p_fim;
    END $$;
    REVOKE ALL ON FUNCTION justos_renda_eventos(uuid,date,date)
      FROM PUBLIC,crm_auth,crm_publico;
    GRANT EXECUTE ON FUNCTION justos_renda_eventos(uuid,date,date) TO crm_app;

    CREATE FUNCTION justos_renda_sem_mistura() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NEW.seguradora_codigo='justos' THEN
        PERFORM pg_advisory_xact_lock(hashtextextended(
          'justos:'||NEW.tenant_id||':'||NEW.usuario_id,0));
        IF EXISTS(SELECT 1 FROM justos_renda_importacoes j WHERE j.tenant_id=NEW.tenant_id
          AND j.usuario_id=NEW.usuario_id AND j.publicada
          AND date_trunc('month',NEW.data) BETWEEN date_trunc('month',j.inicio)
                                                  AND date_trunc('month',j.fim)) THEN
          RAISE EXCEPTION 'Competência Justos possui coleta publicada' USING ERRCODE='CR409';
        END IF;
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER justos_sem_mistura_vendas BEFORE INSERT OR UPDATE ON metas_vendas
      FOR EACH ROW EXECUTE FUNCTION justos_renda_sem_mistura();
    CREATE TRIGGER justos_sem_mistura_acumulados BEFORE INSERT OR UPDATE ON metas_acumulados
      FOR EACH ROW EXECUTE FUNCTION justos_renda_sem_mistura();
    """)


def downgrade() -> None:
    op.execute("""
    DROP TRIGGER justos_sem_mistura_acumulados ON metas_acumulados;
    DROP TRIGGER justos_sem_mistura_vendas ON metas_vendas;
    DROP FUNCTION justos_renda_sem_mistura();
    DROP FUNCTION justos_renda_publicar(uuid);
    DROP FUNCTION justos_renda_eventos(uuid,date,date);
    DROP TABLE justos_renda_importacoes;
    """)
