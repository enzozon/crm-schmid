"""Recuperação do preparo por IA: orçamento por uso e registro na execução (spec 048, #451)

Revision ID: 0098
Revises: 0093
Create Date: 2026-12-23

- orcamento_ia.uso: a leitura de documentos ('extracao') e a recuperação com o diagnóstico dos
  robôs ('recuperacao') têm tetos separados no mesmo mês. As linhas existentes são da extração.
- orcamento_ia.liquidado: soma do uso real já acertado, base do aviso de 80%. 'reservado' continua
  valendo para o teto e inclui as chamadas em curso. Conta a partir daqui: o gasto anterior da
  extração não é preenchido (ela não usa este aviso).
- cadastro_dashboard_ia (0028): lê só o teto da extração, para o painel não mudar.
- robo_execucoes.recuperacoes: itens da regra 11, sem dado pessoal. RLS e permissões não mudam.
- A descida recusa se houver gasto ou registro da recuperação (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1).
"""

import os
from pathlib import Path

from alembic import op, util

revision = "0098"
down_revision = "0093"
branch_labels = None
depends_on = None

_PAINEL_0028: str = (
    util.load_python_file(str(Path(__file__).parent), "0028_dashboard_cadastro.py")
    ._CUSTO_IA.strip()
    .replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
)
_FILTRO = "WHERE tenant_id = v_tenant AND mes = v_mes)"
assert _PAINEL_0028.count(_FILTRO) == 1
_PAINEL = _PAINEL_0028.replace(
    _FILTRO, "WHERE tenant_id = v_tenant AND mes = v_mes AND uso = 'extracao')"
)


def upgrade() -> None:
    op.execute("""
        ALTER TABLE orcamento_ia
          ADD COLUMN uso text NOT NULL DEFAULT 'extracao'
              CHECK (uso IN ('extracao', 'recuperacao')),
          ADD COLUMN liquidado numeric(12, 6) NOT NULL DEFAULT 0 CHECK (liquidado >= 0),
          DROP CONSTRAINT orcamento_ia_pkey,
          ADD CONSTRAINT orcamento_ia_pkey PRIMARY KEY (tenant_id, mes, uso)
    """)
    op.execute(
        "ALTER TABLE robo_execucoes ADD COLUMN recuperacoes jsonb"
        " CHECK (jsonb_typeof(recuperacoes) = 'array')"
    )
    op.execute(_PAINEL)


def downgrade() -> None:
    if (
        os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1"
        and op.get_bind()
        .exec_driver_sql(
            "SELECT EXISTS (SELECT 1 FROM orcamento_ia WHERE uso <> 'extracao')"
            " OR EXISTS (SELECT 1 FROM robo_execucoes WHERE recuperacoes IS NOT NULL)"
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Downgrade da 0098 recusado: apagaria o gasto e o registro da recuperação por IA "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(_PAINEL_0028)
    op.execute("ALTER TABLE robo_execucoes DROP COLUMN recuperacoes")
    op.execute("DELETE FROM orcamento_ia WHERE uso <> 'extracao'")
    op.execute("""
        ALTER TABLE orcamento_ia
          DROP CONSTRAINT orcamento_ia_pkey,
          DROP COLUMN uso,
          DROP COLUMN liquidado,
          ADD CONSTRAINT orcamento_ia_pkey PRIMARY KEY (tenant_id, mes)
    """)
