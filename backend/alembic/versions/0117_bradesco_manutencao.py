"""Portal do Bradesco em manutenção vira situação própria da coleta (#583).

- coletas_bradesco.situacao aceita `manutencao`; a data de fim fica em resumo->>'manutencao_ate'.
- robos_eventos() não conta a manutenção como execução (nem sucesso, nem falha).
A descida converte `manutencao` em `erro`, como a 0072 faz com `parcial`.
"""

from sqlalchemy import text

from alembic import op

revision = "0117"
down_revision = "0105"
branch_labels = None
depends_on = None

ANTES = "situacao NOT IN ('pendente','rodando')\n    UNION ALL\n    SELECT 'pedido'"
DEPOIS = "situacao NOT IN ('pendente','rodando','manutencao')\n    UNION ALL\n    SELECT 'pedido'"
SITUACOES = ("pendente", "rodando", "concluida", "parcial", "precisa_login", "erro")


def _eventos(de: str, para: str) -> None:
    corpo = str(
        op.get_bind().scalar(
            text("SELECT pg_get_functiondef(to_regprocedure('public.robos_eventos()'))")
        )
    )
    if corpo.count(de) != 1:
        raise RuntimeError(f"robos_eventos() mudou; revisar a migração {revision}")
    op.execute(corpo.replace(de, para))


def _situacoes(valores: tuple[str, ...]) -> None:
    lista = ", ".join(f"'{v}'" for v in valores)
    op.execute(
        "ALTER TABLE public.coletas_bradesco"
        " DROP CONSTRAINT coletas_bradesco_situacao_check,"
        f" ADD CONSTRAINT coletas_bradesco_situacao_check CHECK (situacao IN ({lista}))"
    )


def upgrade() -> None:
    _situacoes((*SITUACOES, "manutencao"))
    _eventos(ANTES, DEPOIS)


def downgrade() -> None:
    _eventos(DEPOIS, ANTES)
    op.execute("UPDATE public.coletas_bradesco SET situacao = 'erro' WHERE situacao = 'manutencao'")
    _situacoes(SITUACOES)
