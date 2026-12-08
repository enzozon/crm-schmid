"""Registra a procedência do cadastro manual com privilégio restrito."""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

ASSINATURA = "public.corretor_registrar_procedencia(uuid, text, text, text)"


def upgrade() -> None:
    op.execute("""
    CREATE FUNCTION public.corretor_registrar_procedencia(
        p_corretor uuid, p_campo text, p_valor_hash text, p_fonte text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        v_tenant uuid := public.app_current_tenant();
        v_usuario uuid := public.app_current_usuario();
        v_papel text := public.app_current_papel();
    BEGIN
        IF v_usuario IS NULL OR v_papel IS NULL
           OR v_papel NOT IN ('gestor', 'administrativo', 'comercial') THEN
            RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
        END IF;
        IF p_campo IS NULL OR p_campo NOT IN ('documento', 'nome') THEN
            RAISE EXCEPTION 'campo de procedência inválido' USING ERRCODE = '23514';
        END IF;
        IF p_fonte IS DISTINCT FROM 'manual' THEN
            RAISE EXCEPTION 'fonte de procedência inválida' USING ERRCODE = '23514';
        END IF;

        IF p_valor_hash IS NULL OR p_valor_hash COLLATE "C" !~ '^[0-9a-f]{64}$' THEN
            RAISE EXCEPTION 'hash de procedência inválido' USING ERRCODE = '23514';
        END IF;

        PERFORM 1 FROM public.corretores c
         WHERE c.tenant_id = v_tenant AND c.id = p_corretor AND c.anonimizado_em IS NULL
           AND (v_papel <> 'comercial' OR c.responsavel_id = v_usuario)
         FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'corretor indisponível para registro de procedência'
                USING ERRCODE = '42501';
        END IF;

        INSERT INTO public.procedencia_campos (tenant_id, corretor_id, campo, valor_hash, fonte)
        VALUES (v_tenant, p_corretor, p_campo, p_valor_hash, p_fonte)
        ON CONFLICT (tenant_id, corretor_id, campo) DO NOTHING;
    END;
    $$;
    """)
    op.execute(f"REVOKE ALL ON FUNCTION {ASSINATURA} FROM PUBLIC, crm_auth, crm_publico")
    op.execute(f"GRANT EXECUTE ON FUNCTION {ASSINATURA} TO crm_app")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {ASSINATURA}")
