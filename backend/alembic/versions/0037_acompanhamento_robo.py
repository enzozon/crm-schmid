"""Última execução do robô para os pares visíveis no acompanhamento."""

from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION public.cadastro_ponto_robo(p_par uuid) RETURNS jsonb
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT jsonb_build_object(
                'situacao', CASE WHEN e.situacao IN ('bloqueado', 'ja_cadastrado',
                    'envio_indeterminado', 'abortada', 'cancelada') THEN 'revisao_manual'
                    ELSE e.situacao END,
                'motivo', e.motivo)
            FROM public.robo_execucoes e
            JOIN public.pedido_seguradoras s ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
            JOIN public.pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
            LEFT JOIN public.corretores c ON (c.tenant_id, c.id) = (p.tenant_id, p.corretor_id)
            WHERE e.tenant_id = public.app_current_tenant() AND e.par_id = p_par
              AND (public.app_current_papel() IN ('gestor', 'administrativo')
                   OR (public.app_current_papel() = 'comercial' AND
                       coalesce(p.responsavel_id, c.responsavel_id) = public.app_current_usuario()))
            ORDER BY e.criado_em DESC, e.id DESC LIMIT 1
        $$;
        REVOKE ALL ON FUNCTION public.cadastro_ponto_robo(uuid) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.cadastro_ponto_robo(uuid) TO crm_app;
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION public.cadastro_ponto_robo(uuid)")
