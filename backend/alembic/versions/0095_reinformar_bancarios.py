"""Reinformar os mesmos dados bancários também vai para a auditoria (#514)

A limpeza conta 12 meses desde o último 'editar_bancarios'. A função só auditava quando algum
campo mudava, então confirmar os dados iguais não reiniciava o prazo e a limpeza os apagava.
Sem mudança, campos fica NULL: o gatilho auditoria_historico_equipe (0074) escreve
'dados bancários'.

Revision ID: 0095
Revises: 0093
"""

from sqlalchemy import text

from alembic import op

revision = "0095"
down_revision = "0093"
branch_labels = None
depends_on = None

FUNCAO = "public.cadastro_editar_bancarios(uuid, jsonb)"
ANTIGO = """    IF cardinality(v_alterados) > 0 THEN
        INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, campos)
        VALUES (v_tenant, v_usuario, 'editar_bancarios', p_pedido, v_alterados);
    END IF;
"""
NOVO = """    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, campos)
    VALUES (v_tenant, v_usuario, 'editar_bancarios', p_pedido, nullif(v_alterados, '{}'));
"""


def _trocar(antigo: str, novo: str) -> None:
    funcao = str(
        op.get_bind().scalar(text("SELECT pg_get_functiondef(to_regprocedure(:f))"), {"f": FUNCAO})
    )
    if funcao.count(antigo) != 1:
        raise RuntimeError(f"Revisar {FUNCAO} (auditoria)")
    op.execute(funcao.replace(antigo, novo))


def upgrade() -> None:
    _trocar(ANTIGO, NOVO)


def downgrade() -> None:
    _trocar(NOVO, ANTIGO)
