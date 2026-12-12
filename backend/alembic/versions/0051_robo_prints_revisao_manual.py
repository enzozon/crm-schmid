"""Prints da falha e tempos por passo do robô Excelsior.

- robo_execucoes.tempos: [{tentativa, motivo, passos: [{passo, ms}]}] de cada preparação, para
  calibrar as esperas com o site real (só nomes de passo, motivo e ms; nada do pedido).

- cadastro_ler_prints(uuid) passa a servir também a última 'preparar' do par em revisão manual,
  por 24 h depois de concluída (a mesma validade da prévia), para o gestor ver o porquê da falha.
  O resto não muda: só o gestor, só no tenant da sessão, só a última 'preparar' do par.

Revision ID: 0051
Revises: 0050
"""

from alembic import op

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None

# corpo exato da 0050 (a descida devolve a mesma função, byte a byte)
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
REGRA_0050 = """AND e.situacao = 'previa_pronta'
               AND e.expira_em > now() AND e.prints IS NOT NULL"""
REGRA_0051 = """AND e.prints IS NOT NULL
               AND ((e.situacao = 'previa_pronta' AND e.expira_em > now())
                    OR (e.situacao = 'revisao_manual'
                        AND e.concluido_em > now() - interval '24 hours'))"""
assert REGRA_0050 in ANTES


def upgrade() -> None:
    op.execute(
        "ALTER TABLE robo_execucoes ADD COLUMN tempos jsonb CHECK (jsonb_typeof(tempos) = 'array')"
    )
    op.execute(ANTES.replace(REGRA_0050, REGRA_0051))


def downgrade() -> None:
    # prints da falha que sobrarem na coluna ficam ilegíveis (a regra de 0050 não os serve)
    op.execute(ANTES)
    op.execute("ALTER TABLE robo_execucoes DROP COLUMN tempos")
