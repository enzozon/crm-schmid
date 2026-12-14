"""Registra o resultado da importação de documentos do Drive (spec 029)."""

from alembic import op

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None

REGISTRAR = "cadastro_registrar_documento_legado(uuid, text, text, text, bigint, bytea)"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE pedido_documentos ADD CONSTRAINT pedido_documentos_tenant_id_key
            UNIQUE (tenant_id, id);
        ALTER TABLE pedido_documentos_legados
            ADD COLUMN baixado_em timestamptz,
            ADD COLUMN documento_id uuid,
            ADD COLUMN erro text,
            ADD CONSTRAINT pedido_documentos_legados_documento_fk
                FOREIGN KEY (tenant_id, documento_id) REFERENCES pedido_documentos (tenant_id, id)
                ON DELETE SET NULL (documento_id);
        CREATE INDEX pedido_documentos_legados_documento_idx
            ON pedido_documentos_legados (tenant_id, documento_id) WHERE documento_id IS NOT NULL;
    """)
    op.execute("""
        CREATE FUNCTION public.cadastro_registrar_documento_legado(
            p_id uuid, p_erro text, p_chave text, p_mime text, p_tamanho bigint, p_sha256 bytea
        ) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        DECLARE
            legado public.pedido_documentos_legados;
            v_documento uuid;
            v_resultado text := 'ja_existiam';
        BEGIN
            SELECT * INTO legado FROM public.pedido_documentos_legados l
             WHERE l.id = p_id AND (
                session_user = 'crm_owner' OR (
                    public.app_current_papel() = 'gestor'
                    AND l.tenant_id = public.app_current_tenant()
                )
             ) FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'legado_indisponivel' USING ERRCODE = '42501';
            END IF;
            IF legado.baixado_em IS NOT NULL THEN
                RETURN v_resultado;
            END IF;
            IF p_erro IS NOT NULL THEN
                IF p_erro NOT IN ('indisponivel', 'sem_acesso', 'grande_demais', 'tipo_recusado',
                                  'drive_fora', 'fora_da_retencao') THEN
                    RAISE EXCEPTION 'erro_legado_invalido' USING ERRCODE = '22023';
                END IF;
                UPDATE public.pedido_documentos_legados SET erro = p_erro WHERE id = p_id;
                RETURN p_erro;
            END IF;
            SELECT d.id INTO v_documento
              FROM public.pedido_documentos d
             WHERE d.tenant_id = legado.tenant_id AND d.pedido_id = legado.pedido_id
               AND d.sha256 = p_sha256 AND d.situacao = 'ok'
               AND (d.excluir_em IS NULL OR d.excluir_em > now())
             ORDER BY d.criado_em, d.id LIMIT 1 FOR KEY SHARE;
            IF NOT FOUND AND p_chave IS NOT NULL THEN
                IF legado.tipo NOT IN ('cartao_cnpj', 'contrato_social', 'comprovante_bancario',
                       'comprovante_endereco', 'inscricao_municipal', 'documentos_adicionais',
                       'documento_socios')
                   OR p_mime IS NULL OR p_mime NOT IN ('application/pdf', 'image/jpeg', 'image/png')
                   OR p_tamanho IS NULL OR p_tamanho NOT BETWEEN 1 AND 10485760
                   OR octet_length(p_sha256) IS DISTINCT FROM 32
                   OR p_chave !~ ('^' || legado.tenant_id::text ||
                                  '/[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$')
                THEN
                    RAISE EXCEPTION 'documento_legado_invalido' USING ERRCODE = '22023';
                END IF;
                INSERT INTO public.pedido_documentos
                    (tenant_id, pedido_id, tipo, storage_chave, mime, tamanho, sha256, situacao)
                VALUES (legado.tenant_id, legado.pedido_id, legado.tipo, p_chave, p_mime,
                        p_tamanho, p_sha256, 'ok')
                RETURNING id INTO v_documento;
                v_resultado := 'baixados';
            END IF;
            UPDATE public.pedido_documentos_legados SET
                baixado_em = now(), documento_id = v_documento, erro = NULL WHERE id = p_id;
            RETURN v_resultado;
        END;
        $$;
    """)
    op.execute(f"REVOKE ALL ON FUNCTION {REGISTRAR} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {REGISTRAR} TO crm_app")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {REGISTRAR}")
    op.execute("""
        ALTER TABLE pedido_documentos_legados DROP COLUMN baixado_em,
            DROP COLUMN documento_id, DROP COLUMN erro;
        ALTER TABLE pedido_documentos DROP CONSTRAINT pedido_documentos_tenant_id_key;
    """)
