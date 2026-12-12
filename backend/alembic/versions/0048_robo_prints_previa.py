"""Prints da prévia do robô Excelsior (spec 024).

- robo_execucoes.prints: nomes das etapas fotografadas, na ordem; o PNG n fica em
  $CRM_RAIZ/robo-prints/<execução>/<n>.png, nunca no banco.
- cadastro_ler_prints(uuid): só o gestor, no tenant da sessão, só da última 'preparar' do par
  com prévia pronta e não expirada (os prints mostram dados bancários sem máscara); fora
  disso, ou de outro tenant, devolve NULL (a API responde 404).

Revision ID: 0048
Revises: 0047
"""

from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None

ASSINATURA = "cadastro_ler_prints(uuid)"


def upgrade() -> None:
    op.execute(
        "ALTER TABLE robo_execucoes ADD COLUMN prints text[] CHECK ("
        " cardinality(prints) BETWEEN 1 AND 10"
        " AND array_to_string(prints, ',', '?') ~ '^[a-z0-9_]{1,40}(,[a-z0-9_]{1,40})*$')"
    )
    op.execute(
        """
        CREATE FUNCTION public.cadastro_ler_prints(p_execucao uuid)
        RETURNS text[]
        LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
        AS $$
        DECLARE
            v_prints text[];
        BEGIN
            IF public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
                RAISE EXCEPTION 'sem permissão para prints' USING ERRCODE = '42501';
            END IF;
            SELECT e.prints INTO v_prints
              FROM public.robo_execucoes e
             WHERE e.tenant_id = public.app_current_tenant() AND e.id = p_execucao
               AND e.etapa = 'preparar' AND e.situacao = 'previa_pronta'
               AND e.expira_em > now() AND e.prints IS NOT NULL
               AND NOT EXISTS (SELECT 1 FROM public.robo_execucoes n
                                WHERE n.tenant_id = e.tenant_id AND n.par_id = e.par_id
                                  AND n.etapa = 'preparar'
                                  AND (n.criado_em, n.id) > (e.criado_em, e.id));
            RETURN v_prints;
        END;
        $$
        """
    )
    op.execute(f"REVOKE EXECUTE ON FUNCTION public.{ASSINATURA} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{ASSINATURA} TO crm_app")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION public.{ASSINATURA}")
    op.execute("ALTER TABLE robo_execucoes DROP COLUMN prints")
