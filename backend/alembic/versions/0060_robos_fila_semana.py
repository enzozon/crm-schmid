"""Fila de preparo e primeiras prévias da semana (spec 034)."""

from alembic import op

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE INDEX pedido_aceites_pedido_idx ON pedido_aceites (tenant_id, pedido_id);
        CREATE INDEX pedido_documentos_pedido_idx ON pedido_documentos (tenant_id, pedido_id);

        CREATE FUNCTION robos_fila(p_seguradora text)
        RETURNS TABLE (seguradora text, par_id uuid, pedido_id uuid, protocolo text,
                       corretora text, desde timestamptz, situacao text, motivo text,
                       preparo_situacao text, preparo_motivo text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
          WITH pares AS MATERIALIZED (
            SELECT s.seguradora, s.id, s.pedido_id, c.protocolo, c.razao_social, s.atualizado_em,
                CASE
                  WHEN ativa.situacao = 'pendente' THEN 'na_fila'
                  WHEN ativa.situacao = 'rodando' THEN 'rodando'
                  -- mesmo critério de robo_confirmar_envio e do conciliar-base
                  WHEN EXISTS (
                    SELECT 1 FROM robo_execucoes e
                    WHERE e.tenant_id=s.tenant_id AND e.par_id=s.id
                      AND e.intencao_clique_em IS NOT NULL AND e.reconciliada_em IS NULL
                      AND e.situacao <> 'enviado'
                  ) THEN 'envio_sem_reconciliacao'
                  WHEN NOT coalesce((atual.dados -> 'aceite' ->> 'ciencia')::boolean, false)
                    THEN 'sem_aceite'
                  -- sha256 do snapshot: a mesma conta de robo_dados_sha256, sem ler tudo de novo
                  WHEN preparo.situacao='previa_pronta' AND preparo.expira_em > now()
                    AND preparo.dados_sha256 = sha256(convert_to(atual.dados::text, 'UTF8'))
                    THEN 'previa_pronta'
                  ELSE 'esperando'
                END AS situacao,
                preparo.situacao AS preparo_situacao, preparo.motivo AS preparo_motivo
            FROM pedido_seguradoras s
            JOIN pedidos_cadastro c ON (c.tenant_id,c.id)=(s.tenant_id,s.pedido_id)
            LEFT JOIN robo_execucoes ativa ON (ativa.tenant_id,ativa.par_id)=(s.tenant_id,s.id)
                                          AND ativa.situacao IN ('pendente','rodando')
            -- como em cadastro_ler_previa: só a última preparação do par vale
            LEFT JOIN LATERAL (
              SELECT e.situacao, e.motivo, e.expira_em, e.dados_sha256 FROM robo_execucoes e
              WHERE e.tenant_id=s.tenant_id AND e.par_id=s.id AND e.etapa='preparar'
              ORDER BY e.criado_em DESC, e.id DESC LIMIT 1
            ) preparo ON true
            -- OFFSET 0: o planejador não repete o snapshot em cada uso de "dados"
            CROSS JOIN LATERAL (SELECT robo_snapshot(s.tenant_id,s.id) AS dados OFFSET 0) atual
            WHERE s.tenant_id=app_current_tenant()
              AND app_current_papel() IN ('gestor','administrativo')
              AND s.status='pronto_para_envio' AND seguradora_tem_robo(s.seguradora)
              AND (p_seguradora IS NULL OR s.seguradora=p_seguradora)
          )
          SELECT seguradora, id, pedido_id, protocolo, razao_social, atualizado_em,
                 CASE WHEN bloqueado THEN 'bloqueado' ELSE situacao END,
                 CASE WHEN bloqueado THEN situacao END,
                 preparo_situacao, preparo_motivo
          FROM pares, LATERAL (
            SELECT situacao IN ('sem_aceite','envio_sem_reconciliacao') AS bloqueado) b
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
    op.execute("DROP INDEX pedido_documentos_pedido_idx, pedido_aceites_pedido_idx")
