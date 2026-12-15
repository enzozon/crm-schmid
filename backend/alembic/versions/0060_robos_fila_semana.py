"""Fila de preparo e primeiras prévias da semana (spec 034)."""

from alembic import op

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION robos_fila(p_seguradora text)
        RETURNS TABLE (seguradora text, par_id uuid, pedido_id uuid, protocolo text,
                       corretora text, desde timestamptz, situacao text, motivo text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
          WITH pares AS (
            SELECT s.seguradora, s.id, s.pedido_id, c.protocolo, c.razao_social, s.atualizado_em,
                CASE
                  WHEN ativa.situacao = 'pendente' THEN 'na_fila'
                  WHEN ativa.situacao = 'rodando' THEN 'rodando'
                  WHEN NOT coalesce((robo_snapshot(s.tenant_id,s.id)
                                     -> 'aceite' ->> 'ciencia')::boolean, false) THEN 'bloqueado'
                  WHEN EXISTS (
                    SELECT 1 FROM robo_execucoes e
                    WHERE e.tenant_id=s.tenant_id AND e.par_id=s.id AND e.etapa='preparar'
                      AND e.situacao='previa_pronta' AND e.expira_em > now()
                      AND e.dados_sha256 = robo_dados_sha256(s.tenant_id,s.id)
                  ) THEN 'previa_pronta'
                  ELSE 'esperando'
                END AS situacao
            FROM pedido_seguradoras s
            JOIN pedidos_cadastro c ON (c.tenant_id,c.id)=(s.tenant_id,s.pedido_id)
            LEFT JOIN robo_execucoes ativa ON (ativa.tenant_id,ativa.par_id)=(s.tenant_id,s.id)
                                          AND ativa.situacao IN ('pendente','rodando')
            WHERE s.tenant_id=app_current_tenant()
              AND app_current_papel() IN ('gestor','administrativo')
              AND s.status='pronto_para_envio' AND seguradora_tem_robo(s.seguradora)
              AND (p_seguradora IS NULL OR s.seguradora=p_seguradora)
          )
          SELECT *, CASE WHEN situacao='bloqueado' THEN 'sem_aceite' END FROM pares
        $$;
        REVOKE ALL ON FUNCTION robos_fila(text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION robos_fila(text) TO crm_app;

        CREATE FUNCTION robos_preparados_semana(p_inicio date)
        RETURNS TABLE (par_id uuid, dia date)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
          SELECT e.par_id, (min(e.concluido_em) AT TIME ZONE 'America/Sao_Paulo')::date
          FROM robo_execucoes e
          WHERE e.tenant_id=app_current_tenant()
            AND app_current_papel() IN ('gestor','administrativo')
            AND e.etapa='preparar' AND e.situacao='previa_pronta'
            AND e.concluido_em >= (p_inicio::timestamp AT TIME ZONE 'America/Sao_Paulo')
            AND e.concluido_em < ((p_inicio+5)::timestamp AT TIME ZONE 'America/Sao_Paulo')
          GROUP BY e.par_id
        $$;
        REVOKE ALL ON FUNCTION robos_preparados_semana(date) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION robos_preparados_semana(date) TO crm_app;
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION robos_preparados_semana(date), robos_fila(text)")
