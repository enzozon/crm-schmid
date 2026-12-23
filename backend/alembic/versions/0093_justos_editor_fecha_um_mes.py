"""Justos: a publicação do editor fecha um mês por vez (specs 045 e 052, #505)

Revision ID: 0093
Revises: 0091
Create Date: 2026-12-23

- Os descontos são calculados na coleta. Se o editor libera um mês depois dela e publica essa
  mesma leitura, o desconto do mês seguinte ainda não sabe que a emissão passou a contar. Por isso
  o editor fecha só o mês mais antigo, e a coleta seguinte recalcula e fecha o outro.
- justos_fechamentos.importacao_id: a leitura que fechou o último mês. Publicá-la de novo não fecha
  o mês seguinte.
- Só vale para a leitura que conferiu as apólices (com_apolices): sem elas não há desconto a
  recalcular, e o arquivo importado segue fechando tudo o que já passou.
- A descida devolve a justos_fechar da 0091, lida do arquivo dela.
"""

import importlib.util
from pathlib import Path

from alembic import op

revision = "0093"
down_revision = "0091"
branch_labels = None
depends_on = None

ANTES_DE_FECHAR = "    UPDATE public.justos_fechamentos SET aberta_desde = v_mes,"
UM_POR_VEZ = """    IF p_operador <> 'coleta-justos' AND r.com_apolices THEN
        IF EXISTS (SELECT 1 FROM public.justos_fechamentos f
                    WHERE f.tenant_id = p_tenant AND f.importacao_id = p_id) THEN
            RETURN;
        END IF;
        v_mes := least(v_mes, (v_antes + interval '1 month')::date);
    END IF;
    UPDATE public.justos_fechamentos SET aberta_desde = v_mes, importacao_id = p_id,"""


def _fechar_da_0091() -> str:
    caminho = Path(__file__).with_name("0091_justos_fechamento.py")
    spec = importlib.util.spec_from_file_location(f"migracao_{caminho.stem}", caminho)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    ddl: str = modulo.DDL
    inicio = ddl.index("FUNCTION public.justos_fechar(")
    fim = ddl.index("END $$;", inicio) + len("END $$;")
    return f"CREATE OR REPLACE {ddl[inicio:fim]}\n"


def upgrade() -> None:
    fechar = _fechar_da_0091()
    assert fechar.count(ANTES_DE_FECHAR) == 1
    op.execute(
        """
    ALTER TABLE justos_fechamentos ADD COLUMN importacao_id uuid,
        ADD FOREIGN KEY (tenant_id, importacao_id)
            REFERENCES justos_renda_importacoes (tenant_id, id);
    """
        + fechar.replace(ANTES_DE_FECHAR, UM_POR_VEZ)
    )


def downgrade() -> None:
    op.execute(_fechar_da_0091() + "ALTER TABLE justos_fechamentos DROP COLUMN importacao_id;")
