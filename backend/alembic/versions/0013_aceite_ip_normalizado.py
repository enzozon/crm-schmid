"""Normaliza o IP dos aceites do termo no banco.

Revision ID: 0013
Revises: 0012

O downgrade restaura a função anterior e mantém os IPs já normalizados.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# CREATE OR REPLACE preserva o dono e os grants da função existente.
FUNCAO = """
CREATE OR REPLACE FUNCTION public.portal_aceitar_termo(p_versao text, p_ip text DEFAULT NULL)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.app_current_usuario();
BEGIN
    IF v_usuario IS NULL OR public.app_current_papel() IS DISTINCT FROM 'corretor' THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    IF p_versao IS DISTINCT FROM public.portal_termo_vigente() THEN
        RAISE EXCEPTION 'versão do termo não vigente' USING ERRCODE = 'CR409';
    END IF;
    INSERT INTO public.aceites_termo (tenant_id, usuario_id, versao, ip_truncado)
    VALUES (public.app_current_tenant(), v_usuario, p_versao, {ip})
    ON CONFLICT (usuario_id, versao) DO NOTHING;
END;
$$;
"""


def upgrade() -> None:
    op.execute(FUNCAO.format(ip="public.auditoria_ip(p_ip)"))
    op.execute(
        """
        UPDATE public.aceites_termo
           SET ip_truncado = public.auditoria_ip(ip_truncado)
         WHERE ip_truncado IS DISTINCT FROM public.auditoria_ip(ip_truncado)
        """
    )


def downgrade() -> None:
    op.execute(FUNCAO.format(ip="p_ip"))
