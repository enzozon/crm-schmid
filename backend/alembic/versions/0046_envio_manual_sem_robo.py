"""Envio manual para seguradora sem robô (#232).

Todas as seguradoras podem ser habilitadas no portal, mas só a Excelsior tem robô. Para as
outras a equipe cadastra à mão no site da seguradora e marca o par como `enviado`, com
observação obrigatória, a partir de `pronto_para_envio`; daí seguem as transições já
existentes (`concluido`/`recusado`).
Para a Excelsior, `enviado` continua reservado ao robô.

Revision ID: 0046
Revises: 0045
"""

from pathlib import Path

from alembic import op, util

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None

_PASTA = str(Path(__file__).parent)
_0028 = util.load_python_file(_PASTA, "0028_dashboard_cadastro.py")
_ANTERIOR: str = _0028._MUDAR_STATUS
assert _ANTERIOR.startswith("CREATE OR REPLACE FUNCTION")

# shortcut: lista fixa como em cadastro_disparar_robo (0029); com o 2º robô, virar tabela/coluna.
_COM_ROBO = "('excelsior')"
_TROCAS = (
    ("    v_cnpj text;\n", "    v_cnpj text;\n    v_seguradora text;\n"),
    (
        "IF p_para IS NULL OR p_para IN ('enviado', 'envio_indeterminado') THEN",
        "IF p_para IS NULL OR p_para = 'envio_indeterminado' THEN",
    ),
    (
        "SELECT s.cnpj INTO v_cnpj FROM public.pedido_seguradoras s",
        "SELECT s.cnpj, s.seguradora INTO v_cnpj, v_seguradora FROM public.pedido_seguradoras s",
    ),
    (
        "WHEN 'pronto_para_envio' THEN p_para IN ('em_analise', 'cancelado')\n",
        "WHEN 'pronto_para_envio' THEN p_para IN ('em_analise', 'cancelado')\n"
        f"            OR (p_para = 'enviado' AND v_seguradora NOT IN {_COM_ROBO}\n"
        # envio manual: registrar como/onde foi feito o cadastro na seguradora
        "                AND coalesce(btrim(p_obs), '') <> '')\n",
    ),
)
_NOVA = _ANTERIOR
for _antigo, _novo in _TROCAS:
    assert _NOVA.count(_antigo) == 1, _antigo
    _NOVA = _NOVA.replace(_antigo, _novo)


def upgrade() -> None:
    op.execute(_NOVA)


def downgrade() -> None:
    op.execute(_ANTERIOR)
