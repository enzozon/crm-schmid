"""`producao_grupo_mes` deriva o objetivo do % Real/Obj quando a fonte não traz o valor.

O export do Power BI (`bi_xlsx`) grava realizado e `pct_real_obj`, mas não o objetivo; sem
objetivo o ritmo da meta some. Objetivo ausente passa a ser `realizado / pct_real_obj * 100`,
arredondado a centavos, só com pct >= 1 (pct pequeno amplifica o arredondamento) e não NaN.

Realizado e objetivo saem da mesma linha (uma fonte por produto), nunca misturados. Entre as
linhas com realizado, vence a que tem objetivo utilizável (> 0); entre essas, mapa antes de BI.
Assim um mapa sem objetivo cede ao BI com objetivo derivado. Assinatura e grants iguais aos da
0047; o downgrade volta ao corpo dela.

Revision ID: 0048
Revises: 0047
"""

from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None

CABECALHO = """
    CREATE OR REPLACE FUNCTION producao_grupo_mes(p_ref date)
    RETURNS TABLE (produto text, realizado numeric, objetivo numeric)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
"""

FILTRO = """
         WHERE g.tenant_id = (SELECT app_current_tenant())
           AND (SELECT app_current_papel()) IN ('gestor', 'administrativo', 'comercial')
           AND i.situacao = 'ativo' AND i.referencia = p_ref AND g.periodo = 'mes'
           AND i.fonte IN ('mapa_pdf', 'bi_xlsx')
"""

NOVO = f"""{CABECALHO}
        SELECT DISTINCT ON (g.produto) g.produto::text, g.realizado, d.objetivo
          FROM producao_grupo g
          JOIN importacoes_producao i ON (i.tenant_id, i.id) = (g.tenant_id, g.importacao_id)
         CROSS JOIN LATERAL (
               SELECT coalesce(g.objetivo, CASE WHEN g.pct_real_obj >= 1
                                                 AND g.pct_real_obj <> 'NaN'
                               THEN round(g.realizado / g.pct_real_obj * 100, 2) END) AS objetivo
         ) d
        {FILTRO}
           AND g.realizado IS NOT NULL
         ORDER BY g.produto, (d.objetivo > 0) IS TRUE DESC, (i.fonte = 'mapa_pdf') DESC
    $$
"""

ANTIGO_0047 = f"""{CABECALHO}
        SELECT g.produto::text,
               (array_agg(g.realizado ORDER BY (i.fonte = 'mapa_pdf') DESC)
                    FILTER (WHERE g.realizado IS NOT NULL))[1],
               (array_agg(g.objetivo ORDER BY (i.fonte = 'mapa_pdf') DESC)
                    FILTER (WHERE g.objetivo IS NOT NULL))[1]
          FROM producao_grupo g
          JOIN importacoes_producao i ON (i.tenant_id, i.id) = (g.tenant_id, g.importacao_id)
        {FILTRO}
         GROUP BY g.produto
    $$
"""


def upgrade() -> None:
    op.execute(NOVO)


def downgrade() -> None:
    op.execute(ANTIGO_0047)
