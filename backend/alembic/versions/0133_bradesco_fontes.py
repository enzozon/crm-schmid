"""Agregados do Prêmio Aceito para a comparação das fontes (spec 067)."""

from alembic import op

revision = "0133"
down_revision = "0131"
branch_labels = None
depends_on = None

ASSINATURA = "public.bradesco_fontes_premio(date)"


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION public.bradesco_fontes_premio(p_mes date)
        RETURNS TABLE (corretor_id uuid, nome text, chave text, total numeric)
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        DECLARE
            v_tenant uuid := public.app_current_tenant();
        BEGIN
            IF public.app_current_usuario() IS NULL
               OR public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
                RAISE EXCEPTION 'requer gestor' USING ERRCODE = '42501';
            END IF;

            RETURN QUERY
            WITH parcelas AS (
                SELECT p.corretor_id, nullif(btrim(p.nome_corretor), '') AS nome,
                       p.linha_origem, p.premio,
                       CASE WHEN p.corretor_id IS NULL THEN
                           coalesce('doc:' || p.documento_corretor,
                                    'bp:' || nullif(btrim(p.bp_corretor), ''),
                                    'nome:' || nullif(btrim(p.nome_corretor), ''),
                                    'linha:' || p.linha_origem::text)
                       END AS identidade
                  FROM public.importacoes_producao i
                  JOIN public.premio_aceito_parcelas p
                    ON (p.tenant_id, p.importacao_id) = (i.tenant_id, i.id)
                 WHERE i.tenant_id = v_tenant AND i.seguradora = 'bradesco'
                   AND i.fonte = 'premio_aceito_xls' AND i.situacao = 'ativo'
                   AND i.referencia = p_mes AND p.competencia = p_mes
            ), agregados AS (
                SELECT p.corretor_id,
                       (array_agg(p.nome ORDER BY p.linha_origem DESC)
                           FILTER (WHERE p.nome IS NOT NULL))[1] AS nome,
                       sum(p.premio) AS total
                  FROM parcelas p
                 GROUP BY p.corretor_id, p.identidade
            )
            SELECT a.corretor_id, a.nome, public.producao_chave(a.nome), a.total
              FROM agregados a;
        END;
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {ASSINATURA} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {ASSINATURA} TO crm_app")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {ASSINATURA}")
