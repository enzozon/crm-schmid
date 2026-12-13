"""Robô Bradesco de pré-credenciamento (spec 028): quarta seguradora com robô.

- seguradora_tem_robo(text): ('excelsior', 'mapfre', 'suhai', 'bradesco').
- robo_batimentos.robo e robo_avisos.robo aceitam 'bradesco_cadastro' (o robô de cadastro não se
  mistura com a coleta, que é 'bradesco').
- robos_eventos(): a execução de um par Bradesco é do robô 'bradesco_cadastro' (Saúde dos robôs).
- robo_execucoes.prints: de 1..10 para 1..20 itens (um print por sócio, até 10 sócios).
- pedido_seguradoras ganha sondagem_em e sondagem_resultado (acompanhamento sem captcha, regra 12):
  gravados pelo operador (worker); a leitura segue a RLS do par.
- robo_snapshot já traz os sócios e o socio_id dos documentos (0054): nada muda aqui.

Downgrade: recusa apagar dados do robô (fila, batimentos, avisos, sondagens, prints acima de 10)
sem CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 e devolve funções e restrições da 0054 como eram.

Revision ID: 0055
Revises: 0054
"""

import os
from pathlib import Path

from sqlalchemy import text

from alembic import op, util

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None

_PASTA = str(Path(__file__).parent)
_0052 = util.load_python_file(_PASTA, "0052_robo_mapfre.py")
_0054 = util.load_python_file(_PASTA, "0054_robo_suhai.py")

TEM_ROBO_0054: str = _0054.TEM_ROBO
_ANTIGO_ROBOS = "('excelsior', 'mapfre', 'suhai')"
assert TEM_ROBO_0054.count(_ANTIGO_ROBOS) == 1
TEM_ROBO = TEM_ROBO_0054.replace(_ANTIGO_ROBOS, "('excelsior', 'mapfre', 'suhai', 'bradesco')")

ROBOS_0054: str = _0054.ROBOS
ROBOS = ROBOS_0054 + ",'bradesco_cadastro'"
_check_robos = _0052._check_robos

EVENTOS_0052: str = _0052.EVENTOS
_ANTIGO_EVENTO = "(SELECT s.seguradora FROM pedido_seguradoras s"
assert EVENTOS_0052.count(_ANTIGO_EVENTO) == 1
EVENTOS = EVENTOS_0052.replace(
    _ANTIGO_EVENTO,
    "(SELECT CASE s.seguradora WHEN 'bradesco' THEN 'bradesco_cadastro' ELSE s.seguradora END"
    " FROM pedido_seguradoras s",
)

PRINTS = (
    "ALTER TABLE robo_execucoes DROP CONSTRAINT robo_execucoes_prints_check,"
    " ADD CONSTRAINT robo_execucoes_prints_check CHECK ("
    " cardinality(prints) BETWEEN 1 AND {n}"
    " AND array_to_string(prints, ',', '?') ~ '^[a-z0-9_]{{1,40}}(,[a-z0-9_]{{1,40}})*$')"
)


def upgrade() -> None:
    op.execute(TEM_ROBO)
    op.execute(_check_robos("robo_batimentos", ROBOS))
    op.execute(_check_robos("robo_avisos", ROBOS))
    op.execute(EVENTOS)
    op.execute(PRINTS.format(n=20))
    op.execute(
        "ALTER TABLE pedido_seguradoras ADD COLUMN sondagem_em timestamptz,"
        " ADD COLUMN sondagem_resultado text CHECK (sondagem_resultado IN"
        " ('em_andamento', 'ja_cadastrado', 'livre', 'falhou'))"
    )


def downgrade() -> None:
    conn = op.get_bind()
    com_dados = conn.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM robo_batimentos WHERE robo = 'bradesco_cadastro')"
            " OR EXISTS (SELECT 1 FROM robo_avisos WHERE robo = 'bradesco_cadastro')"
            " OR EXISTS (SELECT 1 FROM pedido_seguradoras WHERE sondagem_em IS NOT NULL)"
            " OR EXISTS (SELECT 1 FROM robo_execucoes WHERE cardinality(prints) > 10)"
            " OR EXISTS (SELECT 1 FROM robo_execucoes e JOIN pedido_seguradoras s"
            "   ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id) WHERE s.seguradora = 'bradesco')"
        )
    ).scalar_one()
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "há dados do robô Bradesco (cadastro); defina CRM_PERMITIR_DOWNGRADE_COM_DADOS=1"
            " para descer"
        )
    # sem o robô Bradesco de cadastro, nada da fila dele pode ficar pendente ou rodando
    op.execute(
        "UPDATE robo_execucoes e SET situacao = 'cancelada', motivo = 'migracao_descida',"
        " trava_dono = NULL, trava_ate = NULL, concluido_em = now()"
        " FROM pedido_seguradoras s"
        " WHERE (s.tenant_id, s.id) = (e.tenant_id, e.par_id) AND s.seguradora = 'bradesco'"
        " AND e.situacao IN ('pendente', 'rodando')"
    )
    op.execute(
        "ALTER TABLE pedido_seguradoras DROP COLUMN sondagem_resultado, DROP COLUMN sondagem_em"
    )
    op.execute("UPDATE robo_execucoes SET prints = prints[1:10] WHERE cardinality(prints) > 10")
    op.execute(PRINTS.format(n=10))
    op.execute(EVENTOS_0052)
    op.execute("DELETE FROM robo_avisos WHERE robo = 'bradesco_cadastro'")
    op.execute("DELETE FROM robo_batimentos WHERE robo = 'bradesco_cadastro'")
    op.execute(_check_robos("robo_avisos", ROBOS_0054))
    op.execute(_check_robos("robo_batimentos", ROBOS_0054))
    op.execute(TEM_ROBO_0054)
