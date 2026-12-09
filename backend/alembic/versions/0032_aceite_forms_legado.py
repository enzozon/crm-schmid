"""aceite do Forms legado autoriza robô e IA nos pedidos importados (017l, decisão de 09/12)

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-09

- robo_snapshot(uuid, uuid): no pedido de origem 'importado' cujo último aceite é 'forms-legado'
  com o item 'termo', a Ciência vale para as seguradoras do próprio pedido (o par é sempre do
  pedido) e o snapshot grava 'ciencia_origem' = 'forms-legado' para auditoria. Pedido do portal
  segue exigindo a Ciência por seguradora; o snapshot dele não muda (o hash das prévias também).
  Disparo (0029), worker e finalização (0030) leem a Ciência do snapshot.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _m0029() -> ModuleType:
    caminho = Path(__file__).with_name("0029_robo_excelsior.py")
    spec = importlib.util.spec_from_file_location("migracao_0029", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


_FUNCOES = _m0029().FUNCOES
SNAPSHOT_0029 = _FUNCOES[
    _FUNCOES.index("CREATE FUNCTION public.robo_snapshot") : _FUNCOES.index(
        "CREATE FUNCTION public.robo_dados_sha256"
    )
].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)

LEGADO = "(c.origem = 'importado' AND a.termo_versao = 'forms-legado' AND 'termo' = ANY (a.itens))"
CIENCIA = "'ciencia', s.seguradora = ANY (a.seguradoras_ciencia))"
assert SNAPSHOT_0029.count(CIENCIA) == 1
SNAPSHOT = SNAPSHOT_0029.replace(
    CIENCIA,
    f"'ciencia', s.seguradora = ANY (a.seguradoras_ciencia) OR {LEGADO})"
    f' || CASE WHEN {LEGADO} THEN \'{{"ciencia_origem": "forms-legado"}}\'::jsonb'
    " ELSE '{}'::jsonb END",
)


def upgrade() -> None:
    op.execute(SNAPSHOT)


def downgrade() -> None:
    op.execute(SNAPSHOT_0029)
