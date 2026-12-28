"""Ficha do cadastro assistido na Pottencial (spec 065)

Revision ID: 0127
Revises: 0125
Create Date: 2026-12-28

- cadastro_ficha_pottencial(uuid): os seis campos que o site da Pottencial pede, inclusive CPF e
  celular do sócio responsável. É a única leitura desses dados aberta ao comercial, e só no par da
  Pottencial ainda aberto e com o aceite da corretora. Cada leitura grava 'abrir_pottencial'.
- Pedido da equipe continua invisível para o comercial (0074).
- A descida apaga a auditoria 'abrir_pottencial' (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma).
"""

import os
from pathlib import Path

from sqlalchemy import text

from alembic import op, util

revision = "0127"
down_revision = "0125"
branch_labels = None
depends_on = None

_0108 = util.load_python_file(str(Path(__file__).parent), "0108_cancelar_robo.py")
ACOES = ("'cancelar_robo'::text", "'cancelar_robo'::text, 'abrir_pottencial'::text")

FICHA = """
CREATE FUNCTION public.cadastro_ficha_pottencial(p_par uuid)
RETURNS TABLE (razao_social text, cnpj text, email text,
               responsavel_nome text, responsavel_cpf text, responsavel_celular text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_par public.pedido_seguradoras;
    v_pedido public.pedidos_cadastro;
    v_socio public.pedido_socios;
    v_trava text;
BEGIN
    IF v_tenant IS NULL OR v_papel IS NULL
       OR v_papel NOT IN ('gestor', 'administrativo', 'comercial') THEN
        RAISE EXCEPTION 'sem permissão para a ficha' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO v_par FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.id = p_par AND s.seguradora = 'pottencial';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    SELECT c.* INTO v_pedido FROM public.pedidos_cadastro c
      LEFT JOIN public.corretores r ON (r.tenant_id, r.id) = (c.tenant_id, c.corretor_id)
     WHERE c.tenant_id = v_tenant AND c.id = v_par.pedido_id
       AND (v_papel <> 'comercial' OR
            (c.origem <> 'equipe' AND coalesce(c.responsavel_id, r.responsavel_id) = v_usuario));
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    IF v_par.enviado_por_fora_em IS NOT NULL OR v_par.status NOT IN
       ('solicitado', 'pendente', 'documentacao_incompleta', 'em_analise', 'pronto_para_envio') THEN
        RAISE EXCEPTION 'cadastro_encerrado' USING ERRCODE = 'P0001';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.pedido_aceites a
                    WHERE a.tenant_id = v_tenant AND a.pedido_id = v_pedido.id
                      AND 'pottencial' = ANY (a.seguradoras_ciencia)) THEN
        RAISE EXCEPTION 'sem_aceite' USING ERRCODE = 'P0001';
    END IF;
    v_trava := public.cadastro_trava_equipe(
        v_tenant, v_pedido.id, 'pottencial', v_par.enviado_por_fora_em);
    IF v_trava IS NOT NULL THEN
        RAISE EXCEPTION '%', v_trava USING ERRCODE = 'P0001';
    END IF;
    SELECT * INTO v_socio FROM public.pedido_socios s
     WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido.id AND s.responsavel;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sem_responsavel' USING ERRCODE = 'P0001';
    END IF;
    INSERT INTO public.auditoria_cadastro
        (tenant_id, usuario_id, acao, pedido_id, par_id, seguradora)
    VALUES (v_tenant, v_usuario, 'abrir_pottencial', v_pedido.id, v_par.id, 'pottencial');
    RETURN QUERY SELECT v_pedido.razao_social::text, v_pedido.cnpj::text, v_pedido.email::text,
                        v_socio.nome::text, v_socio.cpf::text, v_socio.celular::text;
END;
$$;
REVOKE EXECUTE ON FUNCTION public.cadastro_ficha_pottencial(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.cadastro_ficha_pottencial(uuid) TO crm_app;
"""


def upgrade() -> None:
    _0108._acoes(*ACOES)
    op.execute(FICHA)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM auditoria_cadastro WHERE acao = 'abrir_pottencial')")
    )
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0127 recusado: apagaria a auditoria de abrir_pottencial "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("DROP FUNCTION public.cadastro_ficha_pottencial(uuid)")
    op.execute("DELETE FROM auditoria_cadastro WHERE acao = 'abrir_pottencial'")
    _0108._acoes(ACOES[1], ACOES[0])
