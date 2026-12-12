"""`producao_grupo_mes` deriva o objetivo do % Real/Obj quando a fonte não traz o valor.

O export do Power BI (`bi_xlsx`) grava realizado e `pct_real_obj`, mas não o objetivo; sem
objetivo o ritmo da meta some. Na mesma linha (fonte e período), objetivo ausente passa a ser
`realizado / pct_real_obj * 100`, arredondado a centavos, só com pct > 0 e realizado presente.
Mapa continua antes de BI. Assinatura e grants iguais aos da 0047.

Revision ID: 0048
Revises: 0047
"""

from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None

CORPO = """
    CREATE OR REPLACE FUNCTION producao_grupo_mes(p_ref date)
    RETURNS TABLE (produto text, realizado numeric, objetivo numeric)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT g.produto::text,
               (array_agg(g.realizado ORDER BY (i.fonte = 'mapa_pdf') DESC)
                    FILTER (WHERE g.realizado IS NOT NULL))[1],
               (array_agg({objetivo} ORDER BY (i.fonte = 'mapa_pdf') DESC)
                    FILTER (WHERE {objetivo} IS NOT NULL))[1]
          FROM producao_grupo g
          JOIN importacoes_producao i ON (i.tenant_id, i.id) = (g.tenant_id, g.importacao_id)
         WHERE g.tenant_id = (SELECT app_current_tenant())
           AND (SELECT app_current_papel()) IN ('gestor', 'administrativo', 'comercial')
           AND i.situacao = 'ativo' AND i.referencia = p_ref AND g.periodo = 'mes'
           AND i.fonte IN ('mapa_pdf', 'bi_xlsx')
         GROUP BY g.produto
    $$
"""

DERIVADO = (
    "coalesce(g.objetivo, CASE WHEN g.pct_real_obj > 0 AND g.realizado IS NOT NULL"
    " THEN round(g.realizado / g.pct_real_obj * 100, 2) END)"
)


def upgrade() -> None:
    op.execute(CORPO.format(objetivo=DERIVADO))


def downgrade() -> None:
    op.execute(CORPO.format(objetivo="g.objetivo"))
