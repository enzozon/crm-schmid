"""Soma das parcelas de Prêmio Aceito para a conferência do Bradesco (spec 058, #528)

Revision ID: 0105
Revises: 0103
Create Date: 2026-12-24

crm_app segue sem SELECT em premio_aceito_parcelas. A função devolve só a importação, a soma e a
quantidade de parcelas das importações ativas do tenant da sessão, com ou sem corretora vinculada,
e só para gestor. Nunca nome, documento ou apólice. A descida remove só a função.
"""

from alembic import op

revision = "0105"
down_revision = "0103"
branch_labels = None
depends_on = None

ASSINATURA = "public.producao_parcelas_conferir()"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE FUNCTION {ASSINATURA}
        RETURNS TABLE (importacao_id uuid, soma numeric, parcelas bigint)
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        DECLARE
            v_tenant uuid := public.app_current_tenant();
        BEGIN
            IF public.app_current_usuario() IS NULL
               OR public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
                RAISE EXCEPTION 'requer gestor' USING ERRCODE = '42501';
            END IF;
            RETURN QUERY
            SELECT i.id, sum(p.premio), count(*)
              FROM public.importacoes_producao i
              JOIN public.premio_aceito_parcelas p
                ON p.tenant_id = i.tenant_id AND p.importacao_id = i.id
             WHERE i.tenant_id = v_tenant AND i.situacao = 'ativo'
               AND i.fonte = 'premio_aceito_xls' AND i.seguradora = 'bradesco'
             GROUP BY i.id;
        END;
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {ASSINATURA} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {ASSINATURA} TO crm_app")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {ASSINATURA}")
