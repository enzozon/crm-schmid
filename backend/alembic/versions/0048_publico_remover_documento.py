"""portal público: remover documento já recebido enquanto o pedido está aberto.

publico_remover_documento(bytea, uuid): mesmo token/escopo do envio (portal com inquilino, token
válido e não revogado), só remove documento do próprio pedido, só enquanto nenhum par foi
enviado à seguradora nem finalizado, e grava um evento por par no histórico do pedido.
Devolve a chave do arquivo (a rota apaga do armazenamento depois do commit).
Falhas: P0001 'pedido_invalido' com DETAIL = campo (token, documento, pedido_fechado).

publico_listar_documentos(bytea): documentos recebidos do pedido do token (id, tipo, tamanho),
para o portal conferir o que o servidor gravou depois de uma falha de rede no envio.
Falha: P0001 'pedido_invalido' com DETAIL = token.

Revision ID: 0048
Revises: 0047
"""

from pathlib import Path

from alembic import op, util

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None

ASSINATURA = "publico_remover_documento(bytea, uuid)"
LISTAR = "publico_listar_documentos(bytea)"
_REGISTRAR = "'public.publico_registrar_documento(bytea, text, text, text, bigint, bytea)'"
_0036 = util.load_python_file(str(Path(__file__).parent), "0036_funil_cadastro.py")
_ANTERIOR: str = _0036.INVENTARIO
_ITEM = f"{_REGISTRAR}::regprocedure::text"
assert _ANTERIOR.count(_ITEM) == 1, "inventário da 0036 mudou: ajuste a 0048"
INVENTARIO = _ANTERIOR.replace(
    _ITEM,
    f"{_ITEM}, 'public.{ASSINATURA}'::regprocedure::text, 'public.{LISTAR}'::regprocedure::text",
)

FUNCAO = """
CREATE FUNCTION public.publico_remover_documento(p_token_hash bytea, p_documento uuid)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid;
    v_pedido uuid;
    v_cnpj text;
    v_chave text;
    v_tipo text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.portal_inquilino) THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'portal';
    END IF;
    SELECT c.tenant_id, c.id, c.cnpj INTO v_tenant, v_pedido, v_cnpj
      FROM public.portal_inquilino p
      JOIN public.pedidos_cadastro c ON c.tenant_id = p.tenant_id
     WHERE c.token_hash = p_token_hash;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
    -- mesma trava do envio: remover e enviar não correm juntos no mesmo pedido
    PERFORM pg_advisory_xact_lock(hashtextextended(format('cadastro:%s:%s', v_tenant, v_cnpj), 0));
    PERFORM 1 FROM public.pedidos_cadastro c
     WHERE c.tenant_id = v_tenant AND c.id = v_pedido FOR UPDATE;
    IF NOT EXISTS (
        SELECT 1 FROM public.pedidos_cadastro c
         WHERE c.tenant_id = v_tenant AND c.id = v_pedido AND c.token_hash = p_token_hash
           AND c.token_revogado_em IS NULL AND c.token_expira_em > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
    IF EXISTS (SELECT 1 FROM public.pedido_seguradoras s
                WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido
                  AND s.status IN ('enviado', 'envio_indeterminado', 'concluido', 'recusado'))
    THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'pedido_fechado';
    END IF;
    DELETE FROM public.pedido_documentos d
     WHERE d.tenant_id = v_tenant AND d.pedido_id = v_pedido AND d.id = p_documento
    RETURNING d.storage_chave, d.tipo INTO v_chave, v_tipo;
    IF v_chave IS NULL THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'documento';
    END IF;
    INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem, observacao)
    SELECT s.tenant_id, s.id, s.status, s.status, 'portal', 'documento removido: ' || v_tipo
      FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido;
    RETURN v_chave;
END;
$$;
"""

FUNCAO_LISTAR = """
CREATE FUNCTION public.publico_listar_documentos(p_token_hash bytea)
RETURNS TABLE (id uuid, tipo text, tamanho bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RETURN QUERY
    SELECT d.id, d.tipo, d.tamanho
      FROM public.portal_inquilino p
      JOIN public.pedidos_cadastro c ON c.tenant_id = p.tenant_id
      JOIN public.pedido_documentos d ON d.tenant_id = c.tenant_id AND d.pedido_id = c.id
     WHERE c.token_hash = p_token_hash
       AND c.token_revogado_em IS NULL AND c.token_expira_em > now()
     ORDER BY d.criado_em, d.id;
    IF NOT EXISTS (
        SELECT 1 FROM public.portal_inquilino p
          JOIN public.pedidos_cadastro c ON c.tenant_id = p.tenant_id
         WHERE c.token_hash = p_token_hash
           AND c.token_revogado_em IS NULL AND c.token_expira_em > now()
    ) THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
END;
$$;
"""


def upgrade() -> None:
    op.execute(FUNCAO)
    op.execute(FUNCAO_LISTAR)
    op.execute(f"REVOKE EXECUTE ON FUNCTION public.{LISTAR} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{LISTAR} TO crm_publico")
    op.execute(f"REVOKE EXECUTE ON FUNCTION public.{ASSINATURA} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{ASSINATURA} TO crm_publico")
    op.execute(INVENTARIO)


def downgrade() -> None:
    op.execute(f"DROP FUNCTION public.{LISTAR}")
    op.execute(f"DROP FUNCTION public.{ASSINATURA}")
    op.execute(_ANTERIOR)
