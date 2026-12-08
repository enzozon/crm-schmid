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
    BEGIN
        IF p_campo IS NULL OR p_campo NOT IN ('documento', 'nome') THEN
            RAISE EXCEPTION 'campo de procedência inválido' USING ERRCODE = '23514';
        END IF;
        IF p_fonte IS NULL OR p_fonte NOT IN ('manual', 'receita', 'portal') THEN
            RAISE EXCEPTION 'fonte de procedência inválida' USING ERRCODE = '23514';
        END IF;

        PERFORM 1 FROM public.corretores
         WHERE tenant_id = v_tenant AND id = p_corretor AND anonimizado_em IS NULL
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
