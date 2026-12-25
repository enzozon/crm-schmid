"""Justos: cancelamento pelo valor pago e anual ativa sem linha no extrato (spec 052, #491)

Revision ID: 0101
Revises: 0096
Create Date: 2026-12-24

- justos_apolices.a_conferir aceita 'pagamento_sem_prova': o extrato não comprova todas as parcelas
  que o portal diz que foram cobradas, e a apólice não desconta.
- justos_apolices.diferenca_regra: quanto o desconto de mês fechado, feito pela regra anterior
  (parcela 1 x quantidade), difere do emitido menos o pago. NULL nas que já estavam guardadas, até a
  próxima coleta comparar. Sem isso a troca da regra geraria movimento novo.
- justos_coleta_config.anuais_sem_linha: anuais ativas na lista do portal e sem nenhuma linha no
  extrato, na última coleta que leu a lista. Só a contagem.
- Leitura e escrita seguem as políticas e os grants da 0090 e da 0084.
- Na descida, 'pagamento_sem_prova' vira 'parcelas_mudaram', que também não desconta. Subir de novo
  trata as guardadas como da regra anterior: o que já foi descontado em mês fechado não muda.
"""

from alembic import op

revision = "0101"
down_revision = "0096"
branch_labels = None
depends_on = None

MOTIVOS = (
    "'original_desconhecido', 'a_vista', 'sem_reducao', 'parcelas_mudaram', 'cobrada_de_novo',"
    " 'fora_da_lista', 'fora_do_extrato'"
)


def _motivos(aceitos: str) -> str:
    return f"""
    ALTER TABLE justos_apolices DROP CONSTRAINT justos_apolices_a_conferir_check;
    ALTER TABLE justos_apolices ADD CONSTRAINT justos_apolices_a_conferir_check
        CHECK (a_conferir IN ({aceitos}));
    """


def upgrade() -> None:
    op.execute(
        _motivos(f"{MOTIVOS}, 'pagamento_sem_prova'")
        + "ALTER TABLE justos_apolices ADD COLUMN diferenca_regra bigint;"
        "ALTER TABLE justos_coleta_config ADD COLUMN anuais_sem_linha integer"
        " CHECK (anuais_sem_linha >= 0);"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE justos_apolices SET a_conferir='parcelas_mudaram'"
        " WHERE a_conferir='pagamento_sem_prova';"
        + _motivos(MOTIVOS)
        + "ALTER TABLE justos_apolices DROP COLUMN diferenca_regra;"
        "ALTER TABLE justos_coleta_config DROP COLUMN anuais_sem_linha;"
    )
