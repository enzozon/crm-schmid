"""Robô MAPFRE (spec 025): segunda seguradora com robô, envio por e-mail e reconciliação.

- seguradora_tem_robo(text): a lista fixa ('excelsior') da 0029 e da 0046 vira uma função só,
  com ('excelsior', 'mapfre'). cadastro_disparar_robo passa a usá-la.
- cadastro_mudar_status (D5): envio manual permitido para seguradora sem robô **ou** com o envio
  real desligado (017j, regra 4), para a Excelsior e a MAPFRE.
- robo_execucoes ganha provedor_rascunho_id (id do rascunho na caixa de e-mail, antes do envio)
  e reconciliacao_busca ([{em, achado}]: cada busca do Message-ID em Enviados, sem dados).
- robo_reconciliar_automatico(uuid, text): só o operador (worker). Execução em
  envio_indeterminado cujo e-mail foi achado em Enviados vira 'enviado', e o par também. Nunca
  reenvia nada: a ausência em Enviados continua com o humano (cadastro_reconciliar_envio).
- cadastro_ler_finalizacao devolve também reconciliacao_busca.
- robo_batimentos.robo e robo_avisos.robo aceitam 'mapfre'; robos_eventos() rotula a execução
  pela seguradora do par (antes, toda execução era 'excelsior').

Downgrade: recusa apagar dados da MAPFRE (rascunho, buscas, batimentos, avisos) sem
CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 e devolve as funções da 0029, 0030, 0043 e 0046 como eram.

Revision ID: 0052
Revises: 0051
"""

import os
from pathlib import Path

from sqlalchemy import text

from alembic import op, util

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None

_PASTA = str(Path(__file__).parent)
_0029 = util.load_python_file(_PASTA, "0029_robo_excelsior.py")
_0030 = util.load_python_file(_PASTA, "0030_robo_finalizar.py")
_0043 = util.load_python_file(_PASTA, "0043_bradesco_tentativas_sessao.py")
_0046 = util.load_python_file(_PASTA, "0046_envio_manual_sem_robo.py")


def _trecho(sql: str, inicio: str, fim: str) -> str:
    return sql[sql.index(inicio) : sql.index(fim)]


DISPARAR_0029 = _trecho(
    _0029.FUNCOES,
    "CREATE FUNCTION public.cadastro_disparar_robo",
    "CREATE FUNCTION public.cadastro_ler_previa",
).replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
_ANTIGO_DISPARAR = "IF v_par.seguradora <> 'excelsior' THEN"
assert DISPARAR_0029.count(_ANTIGO_DISPARAR) == 1
DISPARAR = DISPARAR_0029.replace(
    _ANTIGO_DISPARAR, "IF NOT public.seguradora_tem_robo(v_par.seguradora) THEN"
)

MUDAR_0046: str = _0046._NOVA
_ANTIGO_MANUAL = "v_seguradora NOT IN ('excelsior')"
assert MUDAR_0046.count(_ANTIGO_MANUAL) == 1
MUDAR = MUDAR_0046.replace(
    _ANTIGO_MANUAL,
    "(NOT public.seguradora_tem_robo(v_seguradora)"
    " OR NOT coalesce((SELECT g.envio_real_ativo FROM public.seguradora_config g"
    " WHERE g.tenant_id = v_tenant AND g.seguradora = v_seguradora), false))",
)

EVENTOS_0043: str = _0043.EVENTOS
_ANTIGO_EVENTO = "SELECT 'execucao', e.id::text, 'excelsior',"
assert EVENTOS_0043.count(_ANTIGO_EVENTO) == 1
EVENTOS = EVENTOS_0043.replace(
    _ANTIGO_EVENTO,
    "SELECT 'execucao', e.id::text, (SELECT s.seguradora FROM pedido_seguradoras s"
    " WHERE s.tenant_id = e.tenant_id AND s.id = e.par_id),",
)

LER_FINALIZACAO_0030 = _trecho(
    _0030.FUNCOES,
    "CREATE FUNCTION public.cadastro_ler_finalizacao",
    "CREATE FUNCTION public.cadastro_canario",
)
LER_FINALIZACAO = LER_FINALIZACAO_0030.replace(
    "criado_em timestamptz, concluido_em timestamptz)",
    "criado_em timestamptz, concluido_em timestamptz, reconciliacao_busca jsonb)",
).replace(
    "e.protocolo_seguradora, e.reconciliada_em, e.criado_em, e.concluido_em",
    "e.protocolo_seguradora, e.reconciliada_em, e.criado_em, e.concluido_em,\n"
    "               e.reconciliacao_busca",
)
assert LER_FINALIZACAO.count("reconciliacao_busca") == 2
LER = "cadastro_ler_finalizacao(uuid)"

ROBOS_0042 = "'excelsior','canario','bradesco','backup'"
ROBOS = ROBOS_0042 + ",'mapfre'"

TEM_ROBO = """
CREATE FUNCTION public.seguradora_tem_robo(p_seguradora text) RETURNS boolean
LANGUAGE sql IMMUTABLE SET search_path = pg_catalog AS $$
    SELECT p_seguradora IN ('excelsior', 'mapfre')
$$;
REVOKE ALL ON FUNCTION public.seguradora_tem_robo(text) FROM PUBLIC;
"""

RECONCILIAR = """
CREATE FUNCTION public.robo_reconciliar_automatico(p_execucao uuid, p_protocolo text)
RETURNS boolean
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_exec public.robo_execucoes;
    v_de public.status_pedido_seguradora;
BEGIN
    IF coalesce(btrim(p_protocolo), '') = '' OR length(p_protocolo) > 100 THEN
        RAISE EXCEPTION 'protocolo inválido' USING ERRCODE = '22023';
    END IF;
    SELECT * INTO v_exec FROM public.robo_execucoes
     WHERE id = p_execucao AND etapa = 'finalizar' FOR UPDATE;
    -- só o desfecho desconhecido e ainda sem reconciliação humana
    IF NOT FOUND OR v_exec.situacao <> 'envio_indeterminado'
       OR v_exec.reconciliada_em IS NOT NULL THEN
        RETURN false;
    END IF;
    SELECT status INTO v_de FROM public.pedido_seguradoras
     WHERE tenant_id = v_exec.tenant_id AND id = v_exec.par_id FOR UPDATE;
    UPDATE public.robo_execucoes
       SET situacao = 'enviado', motivo = 'reconciliado_auto', protocolo_seguradora = p_protocolo
     WHERE id = p_execucao;
    IF v_de = 'envio_indeterminado' THEN
        UPDATE public.pedido_seguradoras
           SET status = 'enviado', protocolo_seguradora = p_protocolo, atualizado_em = now()
         WHERE tenant_id = v_exec.tenant_id AND id = v_exec.par_id;
        INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem, observacao)
        VALUES (v_exec.tenant_id, v_exec.par_id, v_de, 'enviado', 'robo',
                'e-mail achado em Enviados pelo robô; Message-ID ' || p_protocolo);
    END IF;
    RETURN true;
END;
$$;
REVOKE ALL ON FUNCTION public.robo_reconciliar_automatico(uuid, text) FROM PUBLIC;
"""


def _check_robos(tabela: str, robos: str) -> str:
    return (
        f"ALTER TABLE {tabela} DROP CONSTRAINT {tabela}_robo_check,"
        f" ADD CONSTRAINT {tabela}_robo_check CHECK (robo IN ({robos}))"
    )


def upgrade() -> None:
    op.execute(TEM_ROBO)
    op.execute(DISPARAR)
    op.execute(MUDAR)
    op.execute(EVENTOS)
    op.execute(
        "ALTER TABLE robo_execucoes"
        " ADD COLUMN provedor_rascunho_id text CHECK (length(provedor_rascunho_id) <= 300),"
        " ADD COLUMN reconciliacao_busca jsonb"
        " CHECK (jsonb_typeof(reconciliacao_busca) = 'array')"
    )
    op.execute(_check_robos("robo_batimentos", ROBOS))
    op.execute(_check_robos("robo_avisos", ROBOS))
    op.execute(RECONCILIAR)
    op.execute(f"DROP FUNCTION public.{LER}")
    op.execute(LER_FINALIZACAO)
    op.execute(f"REVOKE ALL ON FUNCTION public.{LER} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{LER} TO crm_app")


def downgrade() -> None:
    conn = op.get_bind()
    com_dados = conn.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM robo_execucoes WHERE provedor_rascunho_id IS NOT NULL"
            "   OR reconciliacao_busca IS NOT NULL)"
            " OR EXISTS (SELECT 1 FROM robo_batimentos WHERE robo = 'mapfre')"
            " OR EXISTS (SELECT 1 FROM robo_avisos WHERE robo = 'mapfre')"
            " OR EXISTS (SELECT 1 FROM robo_execucoes e JOIN pedido_seguradoras s"
            "   ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id) WHERE s.seguradora = 'mapfre')"
        )
    ).scalar_one()
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "há dados do robô MAPFRE; defina CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para descer"
        )
    # sem o robô MAPFRE, nada da fila dele pode ficar pendente ou rodando
    op.execute(
        "UPDATE robo_execucoes e SET situacao = 'cancelada', motivo = 'migracao_descida',"
        " trava_dono = NULL, trava_ate = NULL, concluido_em = now()"
        " FROM pedido_seguradoras s"
        " WHERE (s.tenant_id, s.id) = (e.tenant_id, e.par_id) AND s.seguradora = 'mapfre'"
        " AND e.situacao IN ('pendente', 'rodando')"
    )
    op.execute(f"DROP FUNCTION public.{LER}")
    op.execute(LER_FINALIZACAO_0030)
    op.execute(f"REVOKE ALL ON FUNCTION public.{LER} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{LER} TO crm_app")
    op.execute("DROP FUNCTION public.robo_reconciliar_automatico(uuid, text)")
    op.execute("DELETE FROM robo_avisos WHERE robo = 'mapfre'")
    op.execute("DELETE FROM robo_batimentos WHERE robo = 'mapfre'")
    op.execute(_check_robos("robo_avisos", ROBOS_0042))
    op.execute(_check_robos("robo_batimentos", ROBOS_0042))
    op.execute(
        "ALTER TABLE robo_execucoes DROP COLUMN reconciliacao_busca,"
        " DROP COLUMN provedor_rascunho_id"
    )
    op.execute(EVENTOS_0043)
    op.execute(MUDAR_0046)
    op.execute(DISPARAR_0029)
    op.execute("DROP FUNCTION public.seguradora_tem_robo(text)")
