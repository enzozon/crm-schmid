"""Libera prints de bloqueio e erro ao gestor por 24 horas."""

from alembic import op

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None

ANTES = """
        CREATE OR REPLACE FUNCTION public.cadastro_ler_prints(p_execucao uuid)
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
               AND e.etapa = 'preparar' AND e.prints IS NOT NULL
               AND ((e.situacao = 'previa_pronta' AND e.expira_em > now())
                    OR (e.situacao = 'revisao_manual'
                        AND e.concluido_em > now() - interval '24 hours'))
               AND NOT EXISTS (SELECT 1 FROM public.robo_execucoes n
                                WHERE n.tenant_id = e.tenant_id AND n.par_id = e.par_id
                                  AND n.etapa = 'preparar'
                                  AND (n.criado_em, n.id) > (e.criado_em, e.id));
            RETURN v_prints;
        END;
        $$
        """
assert "e.situacao = 'revisao_manual'" in ANTES
DEPOIS = ANTES.replace(
    "e.situacao = 'revisao_manual'",
    "e.situacao IN ('revisao_manual', 'bloqueado', 'erro', 'ja_cadastrado')",
)


def upgrade() -> None:
    op.execute(DEPOIS)


def downgrade() -> None:
    op.execute(ANTES)
