"""Quem abriu cada ficha da Pottencial, para a tela Auditoria (155, #650)

Revision ID: 0132
Revises: 0131
Create Date: 2026-12-30

- auditoria_pottencial_listar(...): leitura das linhas 'abrir_pottencial' de auditoria_cadastro,
  só para gestor e só do inquilino da sessão. Não devolve dado pessoal do sócio.
- Índice parcial para o período e a ordem da consulta.
- Usuário ou pedido apagado não esconde a linha (nome/razão social nulos).
"""

from alembic import op

revision = "0132"
down_revision = "0131"
branch_labels = None
depends_on = None

ASSINATURA = "public.auditoria_pottencial_listar(timestamptz, timestamptz, uuid, integer, integer)"

# Período e paginação iguais aos de auditoria_auth_listar (0014).
LISTAR = """
CREATE FUNCTION public.auditoria_pottencial_listar(
    p_de timestamptz, p_ate timestamptz, p_usuario uuid, p_limite integer, p_offset integer
) RETURNS TABLE (id bigint, em timestamptz, usuario_id uuid, usuario_nome text,
                 pedido_id uuid, razao_social text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.painel_exige_gestor();
    v_ate timestamptz := coalesce(p_ate, now());
    v_de timestamptz := coalesce(p_de, coalesce(p_ate, now()) - interval '30 days');
BEGIN
    IF v_de > v_ate OR v_ate - v_de > interval '366 days' THEN
        RAISE EXCEPTION 'período inválido' USING ERRCODE = 'CR422';
    END IF;
    IF p_limite IS NULL OR p_limite NOT BETWEEN 1 AND 200
       OR p_offset IS NULL OR p_offset < 0 THEN
        RAISE EXCEPTION 'paginação inválida' USING ERRCODE = 'CR422';
    END IF;
    RETURN QUERY
    SELECT a.id, a.em, a.usuario_id, u.nome::text, a.pedido_id, p.razao_social::text
      FROM public.auditoria_cadastro a
      LEFT JOIN public.usuarios u ON u.tenant_id = a.tenant_id AND u.id = a.usuario_id
      LEFT JOIN public.pedidos_cadastro p ON p.tenant_id = a.tenant_id AND p.id = a.pedido_id
     WHERE a.tenant_id = v_tenant AND a.acao = 'abrir_pottencial'
       AND a.em >= v_de AND a.em <= v_ate
       AND (p_usuario IS NULL OR a.usuario_id = p_usuario)
     ORDER BY a.em DESC, a.id DESC
     LIMIT p_limite OFFSET p_offset;
END;
$$;
"""


INDICE = """
CREATE INDEX auditoria_cadastro_pottencial
    ON public.auditoria_cadastro (tenant_id, em DESC, id DESC)
 WHERE acao = 'abrir_pottencial'
"""


def upgrade() -> None:
    op.execute(INDICE)
    op.execute(LISTAR)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {ASSINATURA} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {ASSINATURA} TO crm_app")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {ASSINATURA}")
    op.execute("DROP INDEX public.auditoria_cadastro_pottencial")
