"""Leitura auditada dos dados usados na conferência antes do disparo."""

import os

from sqlalchemy import text

from alembic import op

revision = "0086"
down_revision = "0084"
branch_labels = None
depends_on = None

_ASSINATURA = "public.cadastro_ler_conferencia_robo(uuid, uuid, boolean)"
_ANTES = "'vincular_corretor'::text"
_DEPOIS = _ANTES + ", 'conferir_disparo'::text"


def _acoes(antes: str, depois: str) -> None:
    definicao = str(
        op.get_bind().scalar(
            text("""
        SELECT pg_get_constraintdef(oid) FROM pg_constraint
         WHERE conrelid = 'public.auditoria_cadastro'::regclass
           AND conname = 'auditoria_cadastro_acao_check'
    """)
        )
    )
    if definicao.count(antes) != 1:
        raise RuntimeError("Restrição de auditoria incompatível com a revisão 0086")
    op.execute(
        "ALTER TABLE public.auditoria_cadastro DROP CONSTRAINT auditoria_cadastro_acao_check,"
        f" ADD CONSTRAINT auditoria_cadastro_acao_check {definicao.replace(antes, depois)}"
    )


def upgrade() -> None:
    _acoes(_ANTES, _DEPOIS)
    op.execute("""
        CREATE FUNCTION public.cadastro_ler_conferencia_robo(
            p_tenant uuid, p_par uuid, p_travar boolean DEFAULT false
        )
        RETURNS jsonb
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        DECLARE
            v_usuario uuid := public.app_current_usuario();
            v_pedido uuid;
            v_seguradora text;
            v_retrato jsonb;
        BEGIN
            IF p_tenant IS NULL OR p_tenant IS DISTINCT FROM public.app_current_tenant() THEN
                RAISE EXCEPTION 'par_nao_encontrado' USING ERRCODE = 'P0002';
            END IF;
            -- Gestor e administrativo têm acesso à carteira do tenant. Comercial não dispara.
            IF v_usuario IS NULL
               OR (public.app_current_papel() IN ('gestor','administrativo')) IS NOT TRUE THEN
                RAISE EXCEPTION 'sem_permissao' USING ERRCODE = '42501';
            END IF;
            -- O disparo e a reconciliação usam a mesma trava do par.
            IF p_travar THEN
                PERFORM 1 FROM public.pedido_seguradoras
                 WHERE tenant_id = p_tenant AND id = p_par FOR UPDATE;
            END IF;
            SELECT s.pedido_id, s.seguradora, jsonb_build_object(
                       'status', s.status,
                       'retomar_anexos', s.seguradora = 'youse' AND EXISTS (
                           SELECT FROM public.robo_execucoes e
                            WHERE e.tenant_id = p_tenant AND e.par_id = p_par
                              AND e.situacao = 'faltam_documentos' AND e.reconciliada_em IS NULL
                              AND e.provedor_rascunho_id IS NOT NULL
                       ),
                       'ja_cadastrado', EXISTS (
                           SELECT FROM public.cadastro_pares_ja_cadastrado() j
                            WHERE j.par_id = p_par
                       ),
                       'trava', public.cadastro_trava_equipe(
                           p_tenant, s.pedido_id, s.seguradora, s.enviado_por_fora_em),
                       'dados', public.robo_snapshot(p_tenant, p_par)
                           || jsonb_build_object('documentos', (
                           SELECT coalesce(jsonb_agg(jsonb_build_object(
                               'tipo', d.tipo, 'socio_id', d.socio_id, 'mime', d.mime,
                               'tamanho', d.tamanho, 'leitura', d.leitura
                           ) ORDER BY d.criado_em, d.id), '[]'::jsonb)
                             FROM public.pedido_documentos d
                            WHERE d.tenant_id = p_tenant AND d.pedido_id = s.pedido_id
                              AND d.situacao = 'ok'
                       )))
              INTO v_pedido, v_seguradora, v_retrato
              FROM public.pedido_seguradoras s
             WHERE s.tenant_id = p_tenant AND s.id = p_par;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'par_nao_encontrado' USING ERRCODE = 'P0002';
            END IF;

            INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id,
                                                   par_id, seguradora)
            VALUES (p_tenant, v_usuario, 'conferir_disparo', v_pedido, p_par, v_seguradora);
            RETURN v_retrato;
        END;
        $$;
    """)
    op.execute(f"REVOKE ALL ON FUNCTION {_ASSINATURA} FROM PUBLIC, crm_publico")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_ASSINATURA} TO crm_app")


def downgrade() -> None:
    tem_auditoria = op.get_bind().scalar(
        text("""
        SELECT EXISTS (SELECT 1 FROM public.auditoria_cadastro WHERE acao = 'conferir_disparo')
    """)
    )
    if tem_auditoria and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0086 apagaria a auditoria de conferir_disparo "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("DROP FUNCTION " + _ASSINATURA)
    op.execute("DELETE FROM public.auditoria_cadastro WHERE acao = 'conferir_disparo'")
    _acoes(_DEPOIS, _ANTES)
