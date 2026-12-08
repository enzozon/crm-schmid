"""portal público (spec 017g, F2b3): upload de documentos, leitura auditada e expurgo

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-08

- cadastro_documento_tipos(uuid, uuid): união dos tipos documentais do pedido.
- publico_completar_documentos(bytea): validade e tipos exigidos, com seus limites.
- cadastro_documento_vaga(bytea, text, bigint, boolean): token válido, tipo na união dos
  requisitos do pedido e cotas (max do tipo, 20 arquivos, 60 MB). Interna: ninguém executa
  direto; as publico_* abaixo chamam como dono.
- publico_documento_preparar(bytea, text): antes de ler o corpo; devolve só o tenant (o
  diretório do arquivo).
- publico_registrar_documento(bytea, text, text, text, bigint, bytea): refaz tudo sob trava por
  pedido e grava a linha (situacao 'ok': o arquivo já passou pela quarentena).
- cadastro_ler_documento(uuid): gestor/administrativo; audita 'ler_documento' e devolve a
  chave no storage.
- cadastro_expurgar_documentos(integer): só o dono; regra 16/D9; devolve as chaves apagadas.
- Falhas públicas: P0001 'pedido_invalido' com DETAIL = campo (token, tipo, cota, arquivo).
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MAX_ARQUIVO = 10 * 1024 * 1024
MAX_PEDIDO_BYTES = 60 * 1024 * 1024
MAX_PEDIDO_ARQUIVOS = 20
UUID4 = "[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
PUBLICAS = (
    "publico_documento_preparar(bytea, text)",
    "publico_completar_documentos(bytea)",
    "publico_registrar_documento(bytea, text, text, text, bigint, bytea)",
)
VAGA = "cadastro_documento_vaga(bytea, text, bigint, boolean)"
TIPOS = "cadastro_documento_tipos(uuid, uuid)"
LER = "cadastro_ler_documento(uuid)"
EXPURGAR = "cadastro_expurgar_documentos(integer)"

FUNCOES = f"""
CREATE FUNCTION public.cadastro_documento_tipos(p_tenant uuid, p_pedido uuid)
RETURNS TABLE (tipo text, maximo integer)
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT d.tipo,
           max(CASE WHEN jsonb_typeof(e) = 'object' AND jsonb_typeof(e -> 'max') = 'number'
                         AND (e ->> 'max') ~ '^[1-9][0-9]{{0,2}}$' THEN (e ->> 'max')::integer
                    ELSE 1 END)
      FROM public.pedido_seguradoras s
      JOIN public.seguradora_config g ON g.tenant_id = s.tenant_id AND g.seguradora = s.seguradora
     CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(g.requisitos -> 'documentos')
                    = 'array' THEN g.requisitos -> 'documentos' ELSE '[]'::jsonb END) e
     CROSS JOIN LATERAL (SELECT CASE jsonb_typeof(e) WHEN 'string' THEN e #>> '{{}}'
                                WHEN 'object' THEN e ->> 'tipo' END AS tipo) d
     WHERE s.tenant_id = p_tenant AND s.pedido_id = p_pedido AND d.tipo ~ '^[a-z0-9_]{{1,60}}$'
     GROUP BY d.tipo;
$$;

CREATE FUNCTION public.publico_completar_documentos(p_token_hash bytea)
RETURNS TABLE (expira_em timestamptz, documentos jsonb)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RETURN QUERY
    SELECT c.token_expira_em,
           coalesce((SELECT jsonb_agg(jsonb_build_object('tipo', d.tipo, 'max', d.maximo)
                                      ORDER BY d.tipo)
                       FROM public.cadastro_documento_tipos(c.tenant_id, c.id) d), '[]'::jsonb)
      FROM public.portal_inquilino p
      JOIN public.pedidos_cadastro c ON c.tenant_id = p.tenant_id
     WHERE c.token_hash = p_token_hash
       AND c.token_revogado_em IS NULL AND c.token_expira_em > now();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
END;
$$;

CREATE FUNCTION public.cadastro_documento_vaga(
    p_token_hash bytea, p_tipo text, p_tamanho bigint, p_travar boolean,
    OUT tenant uuid, OUT pedido uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_cnpj text;
    v_max integer;
    v_tipo integer;
    v_total integer;
    v_bytes bigint;
BEGIN
    SELECT c.tenant_id, c.id, c.cnpj INTO tenant, pedido, v_cnpj
      FROM public.portal_inquilino p
      JOIN public.pedidos_cadastro c ON c.tenant_id = p.tenant_id
     WHERE c.token_hash = p_token_hash;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
    IF p_travar THEN
        -- Mesma identidade que publico_completar_pedido. Trava a linha antes de medir a validade.
        PERFORM pg_advisory_xact_lock(
            hashtextextended(format('cadastro:%s:%s', tenant, v_cnpj), 0));
        PERFORM 1 FROM public.pedidos_cadastro c
         WHERE c.tenant_id = tenant AND c.id = pedido AND c.cnpj = v_cnpj FOR UPDATE;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.pedidos_cadastro c
          JOIN public.portal_inquilino p ON p.tenant_id = c.tenant_id
         WHERE c.tenant_id = tenant AND c.id = pedido AND c.cnpj = v_cnpj
           AND c.token_hash = p_token_hash AND c.token_revogado_em IS NULL
           AND c.token_expira_em > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
    SELECT d.maximo INTO v_max FROM public.cadastro_documento_tipos(tenant, pedido) d
     WHERE d.tipo = p_tipo;
    IF v_max IS NULL THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'tipo';
    END IF;
    IF p_tamanho IS NULL OR p_tamanho < 0 OR p_tamanho > {MAX_ARQUIVO} THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'arquivo';
    END IF;
    SELECT count(*) FILTER (WHERE d.tipo = p_tipo), count(*), coalesce(sum(d.tamanho), 0)
      INTO v_tipo, v_total, v_bytes
      FROM public.pedido_documentos d
     WHERE d.tenant_id = tenant AND d.pedido_id = pedido;
    IF v_tipo >= v_max OR v_total >= {MAX_PEDIDO_ARQUIVOS}
       OR v_bytes + p_tamanho > {MAX_PEDIDO_BYTES} THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'cota';
    END IF;
END;
$$;

CREATE FUNCTION public.publico_documento_preparar(p_token_hash bytea, p_tipo text)
RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.portal_inquilino) THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'portal';
    END IF;
    RETURN (SELECT v.tenant FROM public.cadastro_documento_vaga(p_token_hash, p_tipo, 0, false) v);
END;
$$;

CREATE FUNCTION public.publico_registrar_documento(
    p_token_hash bytea, p_tipo text, p_chave text, p_mime text, p_tamanho bigint,
    p_sha256 bytea)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_campo text := 'portal';
    v_estado text;
    v_detalhe text;
    v_vaga record;
    v_id uuid;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.portal_inquilino) THEN
        RAISE EXCEPTION 'portal sem inquilino';
    END IF;
    SELECT * INTO v_vaga
      FROM public.cadastro_documento_vaga(p_token_hash, p_tipo, p_tamanho, true);
    v_campo := 'arquivo';
    IF p_tamanho < 1
       OR p_mime IS NULL OR p_mime NOT IN ('application/pdf', 'image/jpeg', 'image/png')
       OR octet_length(p_sha256) IS DISTINCT FROM 32
       OR p_chave IS NULL OR p_chave !~ ('^' || v_vaga.tenant::text || '/{UUID4}$')
    THEN
        RAISE EXCEPTION 'arquivo';
    END IF;
    INSERT INTO public.pedido_documentos (tenant_id, pedido_id, tipo, storage_chave, mime,
        tamanho, sha256, situacao)
    VALUES (v_vaga.tenant, v_vaga.pedido, p_tipo, p_chave, p_mime, p_tamanho, p_sha256, 'ok')
    RETURNING id INTO v_id;
    RETURN v_id;
EXCEPTION WHEN OTHERS THEN
    -- nunca repassar a mensagem original (constraint traz a linha)
    GET STACKED DIAGNOSTICS v_estado = RETURNED_SQLSTATE, v_detalhe = PG_EXCEPTION_DETAIL;
    IF v_estado LIKE '40%' THEN
        RAISE EXCEPTION 'pedido_repetir' USING ERRCODE = v_estado, DETAIL = v_campo;
    END IF;
    IF v_estado = 'P0001' AND v_detalhe IN ('token', 'tipo', 'cota', 'arquivo') THEN
        v_campo := v_detalhe;
    END IF;
    RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
END;
$$;

-- D4: documento só para gestor e administrativo, cada leitura auditada.
CREATE FUNCTION public.cadastro_ler_documento(p_documento uuid)
RETURNS TABLE (storage_chave text, mime text, tipo text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_pedido uuid;
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para documentos' USING ERRCODE = '42501';
    END IF;
    SELECT d.pedido_id INTO v_pedido FROM public.pedido_documentos d
     WHERE d.tenant_id = v_tenant AND d.id = p_documento AND d.situacao = 'ok';
    IF v_pedido IS NULL THEN
        RETURN;
    END IF;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id)
    VALUES (v_tenant, v_usuario, 'ler_documento', v_pedido);
    RETURN QUERY
        SELECT d.storage_chave, d.mime, d.tipo FROM public.pedido_documentos d
         WHERE d.tenant_id = v_tenant AND d.id = p_documento;
END;
$$;

-- Regra 16 / D9: excluir_em vencido ou pedido abandonado (nenhum par fora de pendente/
-- documentacao_incompleta) sem mudança há p_meses. Idempotente; devolve as chaves apagadas.
CREATE FUNCTION public.cadastro_expurgar_documentos(p_meses integer)
RETURNS SETOF text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF p_meses IS NULL OR p_meses < 1 THEN
        RAISE EXCEPTION 'p_meses inválido' USING ERRCODE = '22023';
    END IF;
    RETURN QUERY
    WITH abandonados AS (
        SELECT c.tenant_id, c.id
          FROM public.pedidos_cadastro c
         WHERE NOT EXISTS (SELECT 1 FROM public.pedido_seguradoras s
                            WHERE s.tenant_id = c.tenant_id AND s.pedido_id = c.id
                              AND s.status NOT IN ('pendente', 'documentacao_incompleta'))
           AND greatest(
                 c.criado_em,
                 (SELECT max(h.criado_em) FROM public.pedido_historico h
                    JOIN public.pedido_seguradoras s
                      ON s.tenant_id = h.tenant_id AND s.id = h.par_id
                   WHERE s.tenant_id = c.tenant_id AND s.pedido_id = c.id),
                 (SELECT max(d.criado_em) FROM public.pedido_documentos d
                   WHERE d.tenant_id = c.tenant_id AND d.pedido_id = c.id)
               ) < now() - make_interval(months => p_meses)
    )
    DELETE FROM public.pedido_documentos d
     WHERE d.excluir_em <= now()
        OR (d.tenant_id, d.pedido_id) IN (SELECT a.tenant_id, a.id FROM abandonados a)
    RETURNING d.storage_chave;
END;
$$;
"""


def _inventario() -> str:
    """Inventário da 0020 com as funções publico_* novas no que o crm_publico executa."""
    caminho = Path(__file__).with_name("0020_publico_completar.py")
    spec = importlib.util.spec_from_file_location("migracao_0020", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    antigo = "'public.publico_completar_pedido(bytea, jsonb)'::regprocedure::text)"
    novas = "".join(f", 'public.{a}'::regprocedure::text" for a in PUBLICAS)
    novo = f"'public.publico_completar_pedido(bytea, jsonb)'::regprocedure::text{novas})"
    sql: str = modulo.INVENTARIO
    if sql.count(antigo) != 1:
        raise RuntimeError("inventário da 0020 mudou: ajuste a 0021")
    return sql.replace(antigo, novo)


INVENTARIO = _inventario()


def upgrade() -> None:
    op.execute(FUNCOES)
    for assinatura in (*PUBLICAS, TIPOS, VAGA, LER, EXPURGAR):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in PUBLICAS:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_publico")
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{LER} TO crm_app")
    op.execute(INVENTARIO)


def downgrade() -> None:
    for assinatura in (*PUBLICAS, LER, EXPURGAR, VAGA, TIPOS):
        op.execute(f"DROP FUNCTION IF EXISTS public.{assinatura}")
