"""Portal: documento não sai de pedido já liberado para envio (#538)

publico_remover_documento passa a recusar com qualquer par do pedido em pronto_para_envio, como a
equipe já é recusada com `par_liberado`. Falha com pedido_invalido, DETAIL `remocao_indisponivel`,
a mesma resposta neutra da 0104 e da 0106.

A condição entra na checagem da 0106: depois da trava dos pares, antes do DELETE e só para
documento que o link enxerga.

Troca exata de trecho sobre a 0106: dono, SECURITY DEFINER, search_path e permissões não mudam,
e se a base mudou a migração falha.
"""

from sqlalchemy import text

from alembic import op

revision = "0109"
down_revision = "0106"
branch_labels = None
depends_on = None

FUNCAO = "publico_remover_documento(bytea,uuid)"
TROCAS = [
    (
        """\
       AND (EXISTS (
        SELECT 1 FROM public.robo_execucoes e
""",
        """\
       AND (EXISTS (
        -- liberado para envio: a lista que a equipe conferiu não muda mais pelo link
        SELECT 1 FROM public.pedido_seguradoras s
         WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido
           AND s.status = 'pronto_para_envio')
       OR EXISTS (
        SELECT 1 FROM public.robo_execucoes e
""",
    ),
]


def _aplicar(*, descer: bool) -> None:
    conn = op.get_bind()
    corpo = str(
        conn.execute(
            text("SELECT pg_get_functiondef(to_regprocedure('public.' || :f))"), {"f": FUNCAO}
        ).scalar_one()
    )
    for antes, depois in TROCAS:
        de, para = (depois, antes) if descer else (antes, depois)
        if corpo.count(de) != 1:
            raise RuntimeError(f"{FUNCAO} mudou; revisar a migração 0109")
        corpo = corpo.replace(de, para)
    conn.exec_driver_sql(corpo.replace("%", "%%"))


def upgrade() -> None:
    _aplicar(descer=False)


def downgrade() -> None:
    _aplicar(descer=True)
