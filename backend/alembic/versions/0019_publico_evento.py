"""portal público (spec 017e, F2b1): publico_evento, escrita agregada em eventos_portal

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-07

- crm_publico ganha só EXECUTE em publico_evento(text, text): soma 1 no total do dia
  (America/Sao_Paulo) por tipo e utm_source, no tenant de portal_inquilino. Sem IP nem dado
  pessoal; utm_source só de uma lista conhecida (instagram, google, facebook, whatsapp, linkedin,
  email, direto); o resto vira 'outro' (nada de e-mail, telefone ou CPF colado na URL).
- Falha sai como P0001 'pedido_invalido' com DETAIL = campo, como em publico_criar_pedido;
  erro transitório (SQLSTATE 40*: serialização, deadlock) sai como veio, para o app repetir.
- O inventário da 0017 roda de novo com a função nova na lista permitida.
- Revises 0017: a 0018 (PR #125) ainda não está na main; ao mesclar, encadear depois dela.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ASSINATURA = "publico_evento(text, text)"

FUNCAO = """
CREATE FUNCTION public.publico_evento(p_tipo text, p_utm text)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_campo text := 'portal';
    v_tenant uuid;
BEGIN
    SELECT p.tenant_id INTO v_tenant FROM public.portal_inquilino p;
    IF v_tenant IS NULL THEN
        RAISE EXCEPTION 'sem portal';
    END IF;
    v_campo := 'tipo';
    IF p_tipo IS NULL OR p_tipo NOT IN ('abriu_landing', 'comecou_cadastro', 'enviou_cadastro')
    THEN
        RAISE EXCEPTION 'tipo';
    END IF;
    v_campo := 'portal';
    INSERT INTO public.eventos_portal (tenant_id, tipo, utm_source, dia, total)
    VALUES (v_tenant, p_tipo,
            CASE WHEN p_utm IS NULL THEN NULL
                 WHEN p_utm IN ('instagram', 'google', 'facebook', 'whatsapp', 'linkedin',
                                'email', 'direto') THEN p_utm
                 ELSE 'outro' END,
            (now() AT TIME ZONE 'America/Sao_Paulo')::date, 1)
    ON CONFLICT (tenant_id, tipo, utm_source, dia)
    DO UPDATE SET total = public.eventos_portal.total + 1;
EXCEPTION WHEN OTHERS THEN
    IF SQLSTATE LIKE '40%' THEN
        RAISE;
    END IF;
    RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
END;
$$;
"""


def _inventario() -> str:
    """Inventário da 0017 com publico_evento na lista do que o crm_publico pode executar."""
    caminho = Path(__file__).with_name("0017_cadastro_seguradoras.py")
    spec = importlib.util.spec_from_file_location("migracao_0017", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    antigo = "'public.publico_criar_pedido(jsonb, bytea)'::regprocedure::text)"
    novo = (
        "'public.publico_criar_pedido(jsonb, bytea)'::regprocedure::text,"
        f" 'public.{ASSINATURA}'::regprocedure::text)"
    )
    sql: str = modulo.INVENTARIO
    if sql.count(antigo) != 1:
        raise RuntimeError("inventário da 0017 mudou: ajuste a 0019")
    return sql.replace(antigo, novo)


INVENTARIO = _inventario()


def upgrade() -> None:
    op.execute(FUNCAO)
    op.execute(f"REVOKE EXECUTE ON FUNCTION public.{ASSINATURA} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{ASSINATURA} TO crm_publico")
    op.execute(INVENTARIO)


def downgrade() -> None:
    op.execute(f"DROP FUNCTION public.{ASSINATURA}")
