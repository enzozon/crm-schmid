"""Justos: mês antigo ilegível segura o fechamento (spec 046, regra 15, #556)

Revision ID: 0111
Revises: 0094
Create Date: 2026-12-24

- justos_renda_importacoes.segura_desde: primeiro mês aberto em que a leitura deixou venda mensal a
  conferir, porque um mês antigo veio ilegível. justos_fechar não passa dele, seja a publicação da
  coleta ou do editor; os meses anteriores fecham. Só a coleta (crm_owner) grava.
- Leitura já guardada fica com NULL: a próxima coleta preenche. Nenhum mês fechado muda.
- A descida devolve a justos_fechar da 0093, montada com o arquivo dela.
"""

import importlib.util
from pathlib import Path

from alembic import op

revision = "0111"
down_revision = "0094"
branch_labels = None
depends_on = None

SEGURA = "    v_mes := least(v_mes, r.segura_desde);\n"  # least ignora NULL


def _fechar(segura: str) -> str:
    """justos_fechar da 0093, com `segura` antes da leitura da abertura."""
    caminho = Path(__file__).with_name("0093_justos_editor_fecha_um_mes.py")
    spec = importlib.util.spec_from_file_location(f"migracao_{caminho.stem}", caminho)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    fechar: str = m._fechar_da_0091()
    assert fechar.count(m.ANTES_DE_FECHAR) == fechar.count(m.ABERTURA) == 1
    return fechar.replace(m.ABERTURA, segura + m.ABERTURA + m.MARCA).replace(
        m.ANTES_DE_FECHAR, m.UM_POR_VEZ
    )


def upgrade() -> None:
    op.execute(
        "ALTER TABLE justos_renda_importacoes ADD COLUMN segura_desde date"
        " CHECK (extract(day FROM segura_desde) = 1);\n" + _fechar(SEGURA)
    )


def downgrade() -> None:
    op.execute(_fechar("") + "ALTER TABLE justos_renda_importacoes DROP COLUMN segura_desde;")
