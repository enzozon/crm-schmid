"""Função cadastro_pares_ja_cadastrado para fila de decisão no acompanhamento (D14).

Só gestor e administrativo decidem; o comercial não recebe a lista (nem par de pedido `equipe`)."""

from alembic import op

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None

DDL = """
CREATE FUNCTION public.cadastro_pares_ja_cadastrado()
RETURNS TABLE (
    par_id uuid,
    pedido_id uuid,
    protocolo text,
    razao_social text,
    cnpj text,
    seguradora text,
    status public.status_pedido_seguradora,
    origem_sinal text,
    detectado_em timestamptz
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT s.id AS par_id,
           s.pedido_id,
           p.protocolo,
           p.razao_social,
           s.cnpj,
           s.seguradora,
           s.status,
           CASE
               WHEN s.sondagem_resultado = 'ja_cadastrado'
                    AND (e.situacao IS NULL
                         OR (e.situacao <> 'ja_cadastrado'
                             AND e.motivo IS DISTINCT FROM 'ja_cadastrado'))
               THEN 'sondagem'
               ELSE 'robo'
           END AS origem_sinal,
           coalesce(
               CASE WHEN e.situacao = 'ja_cadastrado' OR e.motivo = 'ja_cadastrado'
                    THEN coalesce(e.concluido_em, e.criado_em) END,
               s.sondagem_em,
               s.atualizado_em
           ) AS detectado_em
      FROM public.pedido_seguradoras s
      JOIN public.pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
      LEFT JOIN LATERAL (
          SELECT r.situacao, r.motivo, r.criado_em, r.concluido_em
            FROM public.robo_execucoes r
           WHERE r.tenant_id = s.tenant_id AND r.par_id = s.id
           ORDER BY r.criado_em DESC, r.id DESC
           LIMIT 1
      ) e ON true
     WHERE s.tenant_id = public.app_current_tenant()
       AND s.status NOT IN ('concluido', 'recusado', 'cancelado')
       AND (
           s.sondagem_resultado = 'ja_cadastrado'
           OR e.situacao = 'ja_cadastrado'
           OR e.motivo = 'ja_cadastrado'
       )
       AND public.app_current_papel() IN ('gestor', 'administrativo')
     ORDER BY detectado_em DESC, s.id
$$;
REVOKE ALL ON FUNCTION public.cadastro_pares_ja_cadastrado() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.cadastro_pares_ja_cadastrado() TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    op.execute("DROP FUNCTION public.cadastro_pares_ja_cadastrado()")
