"""Função `producao_grupo_mes` para o ritmo da meta (#259, spec 023).

`producao_grupo` é visível só à gestão (RLS `producao_grupo_ver`, inalterada). O comercial
também vê o ritmo do grupo, então lê só os agregados do mês pela função SECURITY DEFINER:
produto, realizado e objetivo da importação ativa da referência, no tenant da sessão e
apenas para papéis do `_interno`. Mapa antes de BI, por métrica (como `q.grupo`).

Revision ID: 0047
Revises: 0046
"""

from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None

ASSINATURA = "producao_grupo_mes(date)"


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION producao_grupo_mes(p_ref date)
        RETURNS TABLE (produto text, realizado numeric, objetivo numeric)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
            SELECT g.produto::text,
                   (array_agg(g.realizado ORDER BY (i.fonte = 'mapa_pdf') DESC)
                        FILTER (WHERE g.realizado IS NOT NULL))[1],
                   (array_agg(g.objetivo ORDER BY (i.fonte = 'mapa_pdf') DESC)
                        FILTER (WHERE g.objetivo IS NOT NULL))[1]
              FROM producao_grupo g
              JOIN importacoes_producao i ON (i.tenant_id, i.id) = (g.tenant_id, g.importacao_id)
             WHERE g.tenant_id = (SELECT app_current_tenant())
               AND (SELECT app_current_papel()) IN ('gestor', 'administrativo', 'comercial')
               AND i.situacao = 'ativo' AND i.referencia = p_ref AND g.periodo = 'mes'
               AND i.fonte IN ('mapa_pdf', 'bi_xlsx')
             GROUP BY g.produto
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {ASSINATURA} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {ASSINATURA} TO crm_app")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {ASSINATURA}")
