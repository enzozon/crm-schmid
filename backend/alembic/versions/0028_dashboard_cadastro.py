"""Índices, motivos de recusa e agregação restrita de custo do cadastro."""

import os
from pathlib import Path

from alembic import op, util

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

_PASTA = str(Path(__file__).parent)
_0027 = util.load_python_file(_PASTA, "0027_importador_historico.py")
_ANCORA = "        WHEN 'pendente'"
_0018: str = util.load_python_file(_PASTA, "0018_cadastro_carteira.py").MUDAR_STATUS
assert _0018.count(_ANCORA) == 1
# Definição vigente após a 0027: a da 0018 mais as transições de solicitado.
_ANTERIOR: str = _0018.replace(_ANCORA, _0027.TRANSICAO + _ANCORA, 1)
_ORIGINAL = "public.cadastro_mudar_status(uuid, public.status_pedido_seguradora, text)"
_NOVA = "public.cadastro_mudar_status(uuid, public.status_pedido_seguradora, text, text, text)"
_IA = "public.cadastro_dashboard_ia(date, date, numeric)"
_MOTIVOS = (
    "'documentacao_incompleta', 'restricao_cadastral', 'susep_irregular', "
    "'fora_do_perfil', 'ja_cadastrada', 'outro'"
)
_RECUSA_VALIDA = f"""
    p_motivo_recusa IS NOT NULL AND p_motivo_recusa IN ({_MOTIVOS})
    AND CASE WHEN p_motivo_recusa = 'outro'
        THEN p_motivo_recusa_texto IS NOT NULL
             AND char_length(btrim(p_motivo_recusa_texto)) BETWEEN 1 AND 200
        ELSE p_motivo_recusa_texto IS NULL END
"""
_MUDAR_STATUS = _ANTERIOR.replace(
    "p_obs text)",
    "p_obs text, p_motivo_recusa text DEFAULT NULL, p_motivo_recusa_texto text DEFAULT NULL)",
).replace(
    "    UPDATE public.pedido_seguradoras SET status = p_para, atualizado_em = now()",
    f"""    IF p_para = 'recusado' AND NOT ({_RECUSA_VALIDA}) THEN
        RAISE EXCEPTION 'motivo de recusa inválido' USING ERRCODE = '22023';
    END IF;
    UPDATE public.pedido_seguradoras SET status = p_para, atualizado_em = now(),
        motivo_recusa = CASE WHEN p_para = 'recusado' THEN p_motivo_recusa END,
        motivo_recusa_texto = CASE WHEN p_para = 'recusado'
            THEN btrim(p_motivo_recusa_texto) END""",
)
assert _0027.TRANSICAO in _MUDAR_STATUS and "motivo_recusa =" in _MUDAR_STATUS

# As tabelas da IA continuam privadas. A função só devolve agregados de um tenant.
_CUSTO_IA = """
CREATE FUNCTION public.cadastro_dashboard_ia(p_de date, p_ate date, p_teto_padrao numeric)
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_mes date := date_trunc('month', now() AT TIME ZONE 'America/Sao_Paulo')::date;
BEGIN
    IF v_tenant IS NULL OR public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'sem permissão para consultar custo de IA' USING ERRCODE = '42501';
    END IF;
    RETURN (
        WITH serie AS (
            SELECT (criado_em AT TIME ZONE 'America/Sao_Paulo')::date AS dia, modelo,
                   count(*) AS extracoes,
                   sum(coalesce(tokens_entrada, 0)::bigint + coalesce(tokens_saida, 0))
                       AS tokens_total,
                   coalesce(sum(custo), 0) AS custo_total
              FROM public.extracoes_documento
             WHERE tenant_id = v_tenant
               AND (criado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN p_de AND p_ate
             GROUP BY dia, modelo
        ), mes AS (
            SELECT coalesce(sum(custo), 0) AS custo, count(*) AS extracoes,
                   count(DISTINCT pedido_id) FILTER (WHERE motivo = 'teto')
                       AS pedidos_sem_ia_por_teto,
                   coalesce((SELECT teto FROM public.orcamento_ia
                             WHERE tenant_id = v_tenant AND mes = v_mes),
                            p_teto_padrao) AS teto_mensal
              FROM public.extracoes_documento
             WHERE tenant_id = v_tenant
               AND date_trunc('month', criado_em AT TIME ZONE 'America/Sao_Paulo')::date = v_mes
        )
        SELECT jsonb_build_object(
            'mes_atual', to_jsonb(mes) || jsonb_build_object(
                'percentual', custo * 100 / nullif(teto_mensal, 0)),
            'periodo', (
                SELECT jsonb_build_object(
                    'custo_total', coalesce(sum(custo_total), 0),
                    'tokens_total', coalesce(sum(tokens_total), 0),
                    'extracoes', coalesce(sum(extracoes), 0),
                    'por_dia_modelo', coalesce(jsonb_agg(serie ORDER BY dia, modelo), '[]'))
                FROM serie))
          FROM mes
    );
END;
$$
"""


def _conceder(assinatura: str) -> None:
    op.execute(f"REVOKE ALL ON FUNCTION {assinatura} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {assinatura} TO crm_app")


def upgrade() -> None:
    op.execute(f"""
        ALTER TABLE pedido_seguradoras
          ADD COLUMN motivo_recusa text,
          ADD COLUMN motivo_recusa_texto text,
          ADD CONSTRAINT pedido_seguradoras_motivo_recusa_check CHECK (
            (motivo_recusa IS NULL AND motivo_recusa_texto IS NULL)
            OR (status = 'recusado' AND motivo_recusa IS NOT NULL
                AND motivo_recusa IN ({_MOTIVOS})
                AND CASE WHEN motivo_recusa = 'outro'
                    THEN motivo_recusa_texto IS NOT NULL
                         AND char_length(btrim(motivo_recusa_texto)) BETWEEN 1 AND 200
                    ELSE motivo_recusa_texto IS NULL END))
    """)
    op.execute(
        "CREATE INDEX pedido_seguradoras_dash_idx"
        " ON pedido_seguradoras (tenant_id, status, atualizado_em)"
    )
    op.execute(
        "CREATE INDEX pedido_historico_envio_idx ON pedido_historico (tenant_id, para, criado_em)"
    )
    op.execute(f"DROP FUNCTION {_ORIGINAL}")
    op.execute(_MUDAR_STATUS)
    _conceder(_NOVA)
    op.execute(_CUSTO_IA)
    _conceder(_IA)


def downgrade() -> None:
    if (
        os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1"
        and op.get_bind()
        .exec_driver_sql(
            "SELECT EXISTS (SELECT 1 FROM pedido_seguradoras WHERE motivo_recusa IS NOT NULL)"
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Downgrade apagaria motivos de recusa (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1)"
        )
    op.execute(f"DROP FUNCTION {_IA}")
    op.execute(f"DROP FUNCTION {_NOVA}")
    op.execute(_ANTERIOR)
    _conceder(_ORIGINAL)
    op.execute("DROP INDEX pedido_historico_envio_idx")
    op.execute("DROP INDEX pedido_seguradoras_dash_idx")
    op.execute(
        "ALTER TABLE pedido_seguradoras DROP COLUMN motivo_recusa, DROP COLUMN motivo_recusa_texto"
    )
