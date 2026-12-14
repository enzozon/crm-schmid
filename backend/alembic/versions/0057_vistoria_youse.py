"""Motivo e ação de auditoria da vistoria (spec 030)."""

from pathlib import Path

from alembic import op, util

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None

_PASTA = str(Path(__file__).parent)
_0028 = util.load_python_file(_PASTA, "0028_dashboard_cadastro.py")
_0053 = util.load_python_file(_PASTA, "0053_socios_dados_cadastro.py")
_0055 = util.load_python_file(_PASTA, "0055_robo_bradesco_cadastro.py")

# Reaproveita a promoção da carteira. A vistoria grava o vínculo com sua própria fonte.
_PROMOVER = "public.carteira_promover_vistoria(uuid, uuid, uuid)"
_PROMOCAO = _0055.PROMOVER_COMO.replace(
    "public.carteira_promover_pedido_como(", "public.carteira_promover_vistoria("
)
_ANTES_VINCULO, _VINCULO = _PROMOCAO.split("    -- vínculo: grava o conferido", 1)
_DEPOIS_VINCULO = _VINCULO[_VINCULO.index("    UPDATE public.pedidos_cadastro") :]
_PROMOCAO = _ANTES_VINCULO + _DEPOIS_VINCULO


_TRANSICAO = "public.cadastro_fechar_vistoria(uuid, uuid, text, text)"
_FECHAR = f"""
CREATE FUNCTION public.cadastro_fechar_vistoria(
    p_tenant uuid, p_par uuid, p_cnpj text, p_resultado text
) RETURNS TABLE (pedido_id uuid, corretor_id uuid)
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_de public.status_pedido_seguradora;
    v_para public.status_pedido_seguradora;
    v_motivo text;
BEGIN
    IF public.app_current_tenant() IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'tenant_invalido' USING ERRCODE = '42501';
    END IF;
    CASE p_resultado
        WHEN 'concluido' THEN v_para := 'concluido';
        WHEN 'outra_assessoria' THEN
            v_para := 'recusado';
            v_motivo := 'outra_assessoria';
        ELSE RAISE EXCEPTION 'resultado_invalido' USING ERRCODE = '22023';
    END CASE;

    -- A mesma trava do cadastro vem antes da trava da linha.
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', p_tenant, p_cnpj), 0));
    SELECT s.status, s.pedido_id INTO v_de, pedido_id FROM public.pedido_seguradoras s
     WHERE s.tenant_id = p_tenant AND s.id = p_par AND s.cnpj = p_cnpj
       AND s.seguradora = 'youse'
       AND s.status IN ('solicitado', 'em_analise', 'pendente', 'pronto_para_envio')
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;

    UPDATE public.pedido_seguradoras
       SET status = v_para, motivo_recusa = v_motivo, motivo_recusa_texto = NULL,
           atualizado_em = now()
     WHERE tenant_id = p_tenant AND id = p_par;
    INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem, observacao)
    VALUES (p_tenant, p_par, v_de, v_para, 'robo', 'vistoria:youse:' || p_resultado);
    INSERT INTO public.auditoria_cadastro (tenant_id, acao, pedido_id, par_id, seguradora)
    VALUES (p_tenant, 'vistoria', pedido_id, p_par, 'youse');

    IF v_para = 'concluido' THEN
        corretor_id := public.carteira_promover_vistoria(p_tenant, p_par, NULL);
    END IF;
    RETURN NEXT;
END;
$$;
REVOKE ALL ON FUNCTION {_TRANSICAO} FROM PUBLIC, crm_app, crm_auth, crm_publico;
"""


def _recusa(motivos: str) -> None:
    op.execute(f"""
        ALTER TABLE pedido_seguradoras DROP CONSTRAINT pedido_seguradoras_motivo_recusa_check,
        ADD CONSTRAINT pedido_seguradoras_motivo_recusa_check CHECK (
            (motivo_recusa IS NULL AND motivo_recusa_texto IS NULL)
            OR (status = 'recusado' AND motivo_recusa IS NOT NULL
                AND motivo_recusa IN ({motivos})
                AND CASE WHEN motivo_recusa = 'outro'
                    THEN motivo_recusa_texto IS NOT NULL
                         AND char_length(btrim(motivo_recusa_texto)) BETWEEN 1 AND 200
                    ELSE motivo_recusa_texto IS NULL END))
    """)


def upgrade() -> None:
    _recusa(_0028._MOTIVOS + ", 'outra_assessoria'")
    op.execute(_0053.check_auditoria(_0053.ACOES + ", 'vistoria'"))
    op.execute(_PROMOCAO)
    op.execute(_FECHAR)


def downgrade() -> None:
    # Os CHECKs restaurados impedem a descida enquanto houver dados da vistoria.
    _recusa(_0028._MOTIVOS)
    op.execute(f"DROP FUNCTION {_TRANSICAO}")
    op.execute(f"DROP FUNCTION {_PROMOVER}")
    op.execute(_0053.check_auditoria(_0053.ACOES))
