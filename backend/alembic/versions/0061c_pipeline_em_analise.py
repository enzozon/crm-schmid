"""em_analise é falta de dado, não 'esperando a seguradora' (#359)

Revision ID: 0061c
Revises: 0061b
Create Date: 2026-12-16

em_analise é status interno, anterior ao envio. robos_pedidos passa a classificá-lo em
'falta_dado' (faltas 'conferencia', ou 'confirmar_planilha' quando a última entrada em
em_analise veio de conciliar_base:em_processo). 'esperando' fica só com enviado,
envio_indeterminado e envio sem reconciliação. Mesma assinatura, SECURITY DEFINER, search_path
e GRANT da 0061.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0061c"
down_revision: str | None = "0061b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _corpo_0061() -> str:
    caminho = Path(__file__).with_name("0061_robos_v4.py")
    spec = importlib.util.spec_from_file_location("migracao_0061", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    pedidos: str = modulo._PEDIDOS
    return pedidos.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


def _nova() -> str:
    corpo = _corpo_0061()
    trocas = [
        (
            "status IN ('enviado','em_analise',\n                'envio_indeterminado')",
            "status IN ('enviado',\n                'envio_indeterminado')",
        ),
        (
            "status IN ('solicitado','pendente','documentacao_incompleta')",
            "status IN ('solicitado','pendente','documentacao_incompleta','em_analise')",
        ),
        (
            "       ORDER BY 1\n   ) AS codigos WHERE",
            "       ORDER BY 1\n"
            "   ) || array_remove(ARRAY[CASE WHEN p.status='em_analise' AND (\n"
            "     SELECT h.observacao FROM pedido_historico h\n"
            "      WHERE (h.tenant_id,h.par_id)=(p.tenant_id,p.id) AND h.para='em_analise'\n"
            "      ORDER BY h.id DESC LIMIT 1) = 'conciliar_base:em_processo'\n"
            "     THEN 'confirmar_planilha' END], NULL) AS codigos WHERE",
        ),
    ]
    for antigo, novo in trocas:
        assert corpo.count(antigo) == 1, antigo
        corpo = corpo.replace(antigo, novo)
    return corpo


def upgrade() -> None:
    op.execute(_nova())


def downgrade() -> None:
    op.execute(_corpo_0061())
