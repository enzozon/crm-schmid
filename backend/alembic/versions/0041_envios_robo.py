"""Lista dos envios do robô (etapa 'finalizar') para a aba "Robô" de Cadastros (#109).

robo_execucoes não tem SELECT para o crm_app; a leitura passa por esta função, que confere o
tenant e o papel (gestor/administrativo) e não devolve prévia, hash nem dados bancários.
"""

from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION public.cadastro_envios_robo()
        RETURNS TABLE (id uuid, par_id uuid, pedido_id uuid, razao_social text, cnpj text,
                       seguradora text, situacao text, motivo text, aprovada_por_nome text,
                       aprovada_em timestamptz, intencao_clique_em timestamptz,
                       protocolo_seguradora text, reconciliada_em timestamptz,
                       criado_em timestamptz, concluido_em timestamptz, dia date)
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
        AS $$
        #variable_conflict use_column
        DECLARE
            v_tenant uuid := public.app_current_tenant();
            v_papel public.papel_usuario := public.app_current_papel();
        BEGIN
            IF v_tenant IS NULL OR v_papel IS NULL
               OR v_papel NOT IN ('gestor', 'administrativo') THEN
                RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
            END IF;
            RETURN QUERY
                SELECT e.id, e.par_id, p.id, p.razao_social, p.cnpj, s.seguradora, e.situacao,
                       e.motivo, u.nome, e.aprovada_em, e.intencao_clique_em,
                       e.protocolo_seguradora, e.reconciliada_em, e.criado_em, e.concluido_em,
                       (e.criado_em AT TIME ZONE 'America/Sao_Paulo')::date
                  FROM public.robo_execucoes e
                  JOIN public.pedido_seguradoras s
                    ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
                  JOIN public.pedidos_cadastro p
                    ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
                  LEFT JOIN public.usuarios u
                    ON (u.tenant_id, u.id) = (e.tenant_id, e.aprovada_por)
                 WHERE e.tenant_id = v_tenant AND e.etapa = 'finalizar';
        END;
        $$;
        REVOKE ALL ON FUNCTION public.cadastro_envios_robo() FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.cadastro_envios_robo() TO crm_app;
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION public.cadastro_envios_robo()")
