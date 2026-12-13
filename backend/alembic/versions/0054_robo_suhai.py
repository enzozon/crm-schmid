"""Robô Suhai (spec 027): terceira seguradora com robô (formulário público do Pipefy).

- seguradora_tem_robo(text): ('excelsior', 'mapfre', 'suhai').
- robo_batimentos.robo e robo_avisos.robo aceitam 'suhai'.
- robo_snapshot(uuid, uuid): ganha 'socios' (pedido_socios do pedido, completo: o robô usa o
  sócio responsável como usuário master) e o 'socio_id' de cada documento (só quando há). O
  snapshot é só do operador (sem GRANT ao crm_app); editar um sócio muda o dados_sha256 e
  invalida a prévia, como o pedido e os bancários.
- cadastro_mudar_status (regra 10.8 da 027): o envio manual (pronto_para_envio -> enviado, com
  observação) também vale quando a última execução do par terminou em revisao_manual (preparar)
  ou em 'abortada' com captcha_desafio/captcha_sem_resposta, sem execução com intenção de clique
  ainda sem reconciliação. Genérico: Excelsior e MAPFRE inclusive.

Downgrade: recusa apagar dados da Suhai (fila, batimentos, avisos) sem
CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 e devolve as funções e restrições da 0053 como eram.

Revision ID: 0054
Revises: 0053
"""

import os
from pathlib import Path

from sqlalchemy import text

from alembic import op, util

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None

_PASTA = str(Path(__file__).parent)
_0032 = util.load_python_file(_PASTA, "0032_aceite_forms_legado.py")
_0052 = util.load_python_file(_PASTA, "0052_robo_mapfre.py")

TEM_ROBO_0052: str = _0052.TEM_ROBO.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
_ANTIGO_ROBOS = "('excelsior', 'mapfre')"
assert TEM_ROBO_0052.count(_ANTIGO_ROBOS) == 1
TEM_ROBO = TEM_ROBO_0052.replace(_ANTIGO_ROBOS, "('excelsior', 'mapfre', 'suhai')")

ROBOS_0052: str = _0052.ROBOS
ROBOS = ROBOS_0052 + ",'suhai'"
_check_robos = _0052._check_robos

SNAPSHOT_0032: str = _0032.SNAPSHOT
_DOC = "'sha256', encode(d.sha256, 'hex'))"
_BANCARIO = "        'documentos', coalesce(("
assert SNAPSHOT_0032.count(_DOC) == 1 and SNAPSHOT_0032.count(_BANCARIO) == 1
SNAPSHOT = SNAPSHOT_0032.replace(
    _DOC,
    # sem sócio, o documento fica como antes (jsonb_strip_nulls tira o socio_id nulo)
    "'sha256', encode(d.sha256, 'hex'))\n"
    "                             || jsonb_strip_nulls(jsonb_build_object('socio_id', d.socio_id))",
).replace(
    _BANCARIO,
    "        'socios', coalesce((\n"
    "            SELECT jsonb_agg(to_jsonb(p) - 'tenant_id' - 'pedido_id' ORDER BY p.ordem)\n"
    "              FROM public.pedido_socios p\n"
    "             WHERE p.tenant_id = s.tenant_id AND p.pedido_id = s.pedido_id), '[]'::jsonb),\n"
    + _BANCARIO,
)

MUDAR_0052: str = _0052.MUDAR
_ANTIGO_MANUAL = "WHERE g.tenant_id = v_tenant AND g.seguradora = v_seguradora), false))"
assert MUDAR_0052.count(_ANTIGO_MANUAL) == 1
MUDAR = MUDAR_0052.replace(
    _ANTIGO_MANUAL,
    _ANTIGO_MANUAL[:-1]
    # regra 10.8: o robô parou sem enviar (revisão manual ou captcha) e nada ficou pendente
    + "\n                OR (coalesce((SELECT"
    "\n                        (e.etapa = 'preparar' AND e.situacao = 'revisao_manual')"
    "\n                       OR (e.etapa = 'finalizar' AND e.situacao = 'abortada'"
    "\n                           AND e.motivo IN ('captcha_desafio', 'captcha_sem_resposta'))"
    "\n                      FROM public.robo_execucoes e"
    "\n                     WHERE e.tenant_id = v_tenant AND e.par_id = p_par"
    "\n                     ORDER BY e.criado_em DESC, e.id DESC LIMIT 1), false)"
    "\n                    AND NOT EXISTS (SELECT 1 FROM public.robo_execucoes e"
    "\n                     WHERE e.tenant_id = v_tenant AND e.par_id = p_par"
    "\n                       AND e.intencao_clique_em IS NOT NULL AND e.reconciliada_em IS NULL"
    "\n                       AND e.situacao <> 'enviado')))",
)


def upgrade() -> None:
    op.execute(TEM_ROBO)
    op.execute(_check_robos("robo_batimentos", ROBOS))
    op.execute(_check_robos("robo_avisos", ROBOS))
    op.execute(SNAPSHOT)
    op.execute(MUDAR)


def downgrade() -> None:
    conn = op.get_bind()
    com_dados = conn.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM robo_batimentos WHERE robo = 'suhai')"
            " OR EXISTS (SELECT 1 FROM robo_avisos WHERE robo = 'suhai')"
            " OR EXISTS (SELECT 1 FROM robo_execucoes e JOIN pedido_seguradoras s"
            "   ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id) WHERE s.seguradora = 'suhai')"
        )
    ).scalar_one()
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "há dados do robô Suhai; defina CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para descer"
        )
    # sem o robô Suhai, nada da fila dele pode ficar pendente ou rodando
    op.execute(
        "UPDATE robo_execucoes e SET situacao = 'cancelada', motivo = 'migracao_descida',"
        " trava_dono = NULL, trava_ate = NULL, concluido_em = now()"
        " FROM pedido_seguradoras s"
        " WHERE (s.tenant_id, s.id) = (e.tenant_id, e.par_id) AND s.seguradora = 'suhai'"
        " AND e.situacao IN ('pendente', 'rodando')"
    )
    op.execute(MUDAR_0052)
    op.execute(SNAPSHOT_0032)
    op.execute("DELETE FROM robo_avisos WHERE robo = 'suhai'")
    op.execute("DELETE FROM robo_batimentos WHERE robo = 'suhai'")
    op.execute(_check_robos("robo_avisos", ROBOS_0052))
    op.execute(_check_robos("robo_batimentos", ROBOS_0052))
    op.execute(TEM_ROBO_0052)
