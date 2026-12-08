"""Permite comprovante bancário em todo pedido público.

Revision ID: 0026
Revises: 0025
"""

from textwrap import indent

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

FUNCAO = """\
CREATE OR REPLACE FUNCTION public.cadastro_documento_tipos(p_tenant uuid, p_pedido uuid)
RETURNS TABLE (tipo text, maximo integer)
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$"""

# União dos requisitos da revisão 0022, também usada no downgrade.
TIPOS_CONFIGURADOS = """\
SELECT d.tipo,
       max(CASE WHEN jsonb_typeof(e) = 'object' AND jsonb_typeof(e -> 'max') = 'number'
                     AND (e ->> 'max') ~ '^[1-9][0-9]{0,2}$' THEN (e ->> 'max')::integer
                ELSE 1 END) AS maximo
  FROM public.pedido_seguradoras s
  JOIN public.seguradora_config g ON g.tenant_id = s.tenant_id AND g.seguradora = s.seguradora
 CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(g.requisitos -> 'documentos')
                = 'array' THEN g.requisitos -> 'documentos' ELSE '[]'::jsonb END) e
 CROSS JOIN LATERAL (SELECT CASE jsonb_typeof(e) WHEN 'string' THEN e #>> '{}'
                            WHEN 'object' THEN e ->> 'tipo' END AS tipo) d
 WHERE s.tenant_id = p_tenant AND s.pedido_id = p_pedido AND d.tipo ~ '^[a-z0-9_]{1,60}$'
 GROUP BY d.tipo"""


def upgrade() -> None:
    op.execute(
        f"""{FUNCAO}
    SELECT t.tipo, max(t.maximo)
      FROM (
{indent(TIPOS_CONFIGURADOS, "          ")}
          UNION ALL
          SELECT 'comprovante_bancario', 1
      ) t
     GROUP BY t.tipo;
$$;
"""
    )


def downgrade() -> None:
    op.execute(f"{FUNCAO}\n{indent(TIPOS_CONFIGURADOS, '    ')};\n$$;")
