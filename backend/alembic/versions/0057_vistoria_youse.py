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

# Reaproveita a normalização e a procedência da carteira. O vínculo é gravado pela vistoria.
_PROMOVER = "public.carteira_promover_vistoria(uuid, uuid, uuid, boolean)"
_trocar = _0055._trocar
_PROMOCAO = _trocar(
    _0055.PROMOVER_COMO,
    "CREATE FUNCTION public.carteira_promover_pedido_como(",
    "CREATE FUNCTION public.carteira_promover_vistoria(",
)
# A referência no REVOKE também faz parte da definição gerada.
_PROMOCAO = _trocar(_PROMOCAO, "public.carteira_promover_pedido_como(uuid, uuid, uuid)", _PROMOVER)
_PROMOCAO = _trocar(
    _PROMOCAO,
    "p_tenant uuid, p_par uuid, p_usuario uuid) RETURNS uuid",
    "p_tenant uuid, p_par uuid, p_usuario uuid, p_recusa boolean)"
    " RETURNS TABLE (corretor uuid, criado boolean)",
)
_ANTES_VINCULO, _VINCULO = _PROMOCAO.split("    -- vínculo: grava o conferido", 1)
_DEPOIS_VINCULO = _VINCULO[_VINCULO.index("    UPDATE public.pedidos_cadastro") :]
_ANTES_VINCULO = _trocar(
    _ANTES_VINCULO,
    "AND s.status = 'concluido';",
    """AND (
         (NOT p_recusa AND s.status = 'concluido')
         OR (p_recusa AND s.status = 'recusado' AND s.motivo_recusa = 'outra_assessoria')
       );""",
)
_ANTES_VINCULO = _trocar(
    _ANTES_VINCULO,
    "    v_corretor uuid;",
    "    v_corretor uuid;\n    v_anonimizado boolean;",
)
_ANTES_VINCULO = _trocar(
    _ANTES_VINCULO,
    """    SELECT c.id INTO v_corretor FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.documento = p.cnpj
       AND c.anonimizado_em IS NULL FOR UPDATE;
    IF NOT FOUND THEN""",
    """    SELECT c.id, c.anonimizado_em IS NOT NULL INTO v_corretor, v_anonimizado
      FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.documento = p.cnpj FOR UPDATE;
    criado := NOT FOUND;
    IF v_anonimizado THEN
        RETURN QUERY SELECT NULL::uuid, false;
        RETURN;
    END IF;
    IF criado THEN""",
)
_ANTES_VINCULO = _trocar(
    _ANTES_VINCULO,
    "AND u.id = p.responsavel_id",
    "AND u.id = p.responsavel_id AND NOT p_recusa",
)
_ANTES_VINCULO = _trocar(
    _ANTES_VINCULO,
    "    ELSE\n        -- não pisa na procedência",
    "    ELSIF NOT p_recusa THEN\n        -- não pisa na procedência",
)
_DEPOIS_VINCULO = _trocar(
    _DEPOIS_VINCULO, "    RETURN v_corretor;", "    RETURN QUERY SELECT v_corretor, criado;"
)
_DEPOIS_VINCULO = (
    """    IF p_recusa THEN
        IF criado THEN
            INSERT INTO public.auditoria_cadastro (tenant_id, acao, pedido_id, par_id, seguradora)
            VALUES (v_tenant, 'criar_corretor_vistoria', p.id, p_par, v_seg);
        END IF;
        RETURN QUERY SELECT v_corretor, criado;
        RETURN;
    END IF;

"""
    + _DEPOIS_VINCULO
)
_PROMOCAO = _ANTES_VINCULO + _DEPOIS_VINCULO


_TRANSICAO = "public.cadastro_fechar_vistoria(uuid, uuid, text, text)"
_FECHAR = f"""
CREATE FUNCTION public.cadastro_fechar_vistoria(
    p_tenant uuid, p_par uuid, p_cnpj text, p_resultado text
) RETURNS TABLE (pedido_id uuid, corretor_id uuid, corretor_criado boolean)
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
    VALUES (p_tenant, p_par, v_de, v_para, 'robo',
            CASE WHEN v_para = 'recusado' THEN 'já cadastrada em outra assessoria na Youse'
                 ELSE 'vistoria:youse:' || p_resultado END);
    INSERT INTO public.auditoria_cadastro (tenant_id, acao, pedido_id, par_id, seguradora)
    VALUES (p_tenant, 'vistoria', pedido_id, p_par, 'youse');

    SELECT p.corretor, p.criado INTO STRICT corretor_id, corretor_criado
      FROM public.carteira_promover_vistoria(p_tenant, p_par, NULL, v_para = 'recusado') p;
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
    op.execute(_0053.check_auditoria(_0053.ACOES + ", 'vistoria', 'criar_corretor_vistoria'"))
    op.execute(_PROMOCAO)
    op.execute(_FECHAR)


def downgrade() -> None:
    # Os CHECKs restaurados impedem a descida enquanto houver dados da vistoria.
    _recusa(_0028._MOTIVOS)
    op.execute(f"DROP FUNCTION {_TRANSICAO}")
    op.execute(f"DROP FUNCTION {_PROMOVER}")
    op.execute(_0053.check_auditoria(_0053.ACOES))
