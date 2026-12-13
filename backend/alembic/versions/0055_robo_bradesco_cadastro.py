"""Robô Bradesco de pré-credenciamento (spec 028): quarta seguradora com robô.

- seguradora_tem_robo(text): ('excelsior', 'mapfre', 'suhai', 'bradesco').
- robo_batimentos.robo e robo_avisos.robo aceitam 'bradesco_cadastro' (o robô de cadastro não se
  mistura com a coleta, que é 'bradesco').
- robos_eventos(): a execução de um par Bradesco é do robô 'bradesco_cadastro' (Saúde dos robôs).
- robo_execucoes.prints: de 1..10 para 1..20 itens (um print por sócio, até 10 sócios).
- pedido_seguradoras ganha sondagem_em e sondagem_resultado (acompanhamento sem captcha, regra 12):
  gravados pelo operador (worker); a leitura segue a RLS do par.
- robo_snapshot já traz os sócios e o socio_id dos documentos (0054): nada muda aqui.
- carteira_promover_pedido_como(tenant, par, usuario): o corpo da promoção para a carteira (o da
  0038), sem depender da sessão; carteira_promover_pedido(par) vira o invólucro que confere a
  permissão da sessão e chama a nova. Só o dono executa a nova.
- robo_bradesco_concluir_sondagem(tenant, par, obs): a sondagem na fase automática conclui o par
  enviado com a mesma trava do CNPJ de cadastro_mudar_status, histórico origem 'robo', auditoria
  e promoção para a carteira. Só o operador (worker) executa.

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
_0038 = util.load_python_file(_PASTA, "0038_metas_modelo_acesso.py")


def _trocar(sql: str, antigo: str, novo: str) -> str:
    assert sql.count(antigo) == 1, antigo
    return sql.replace(antigo, novo)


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

PROMOVER_0038: str = _0038.PROMOVER_NOVO
_SESSAO = (
    "    v_tenant uuid := public.app_current_tenant();\n"
    "    v_usuario uuid := public.app_current_usuario();\n"
    "    v_papel public.papel_usuario := public.app_current_papel();\n"
)
_PERMISSAO = (
    "    IF v_usuario IS NULL OR v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo')"
    " THEN\n        RAISE EXCEPTION 'sem permissão para promover pedido' USING ERRCODE = '42501';\n"
    "    END IF;\n"
)
PROMOVER_COMO = _trocar(
    _trocar(
        _trocar(
            _trocar(
                PROMOVER_0038,
                "CREATE OR REPLACE FUNCTION public.carteira_promover_pedido(p_par uuid)",
                "CREATE FUNCTION public.carteira_promover_pedido_como(\n"
                "    p_tenant uuid, p_par uuid, p_usuario uuid)",
            ),
            _SESSAO,
            "    v_tenant uuid := p_tenant;\n"
            "    v_usuario uuid := p_usuario;  -- NULL: o robô (spec 028), sem usuário\n",
        ),
        _PERMISSAO,
        "    -- quem chama confere a permissão: o invólucro (sessão) ou o operador (robô)\n",
    ),
    "REVOKE ALL ON FUNCTION public.carteira_promover_pedido(uuid)",
    "REVOKE ALL ON FUNCTION public.carteira_promover_pedido_como(uuid, uuid, uuid)",
)
PROMOVER = """
CREATE OR REPLACE FUNCTION public.carteira_promover_pedido(p_par uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
BEGIN
    IF v_usuario IS NULL OR v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para promover pedido' USING ERRCODE = '42501';
    END IF;
    RETURN public.carteira_promover_pedido_como(public.app_current_tenant(), p_par, v_usuario);
END;
$$;
REVOKE ALL ON FUNCTION public.carteira_promover_pedido(uuid)
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
"""
# regra 12, fase automática: a única transição que a sondagem faz (enviado -> concluido), com a
# trava do CNPJ de cadastro_mudar_status, o histórico, a auditoria e a promoção para a carteira
CONCLUIR_SONDAGEM = """
CREATE FUNCTION public.robo_bradesco_concluir_sondagem(p_tenant uuid, p_par uuid, p_obs text)
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_cnpj text;
    v_de public.status_pedido_seguradora;
    v_pedido uuid;
BEGIN
    SELECT s.cnpj INTO v_cnpj FROM public.pedido_seguradoras s
     WHERE s.tenant_id = p_tenant AND s.id = p_par AND s.seguradora = 'bradesco';
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', p_tenant, v_cnpj), 0));
    SELECT s.status, s.pedido_id INTO v_de, v_pedido FROM public.pedido_seguradoras s
     WHERE s.tenant_id = p_tenant AND s.id = p_par FOR UPDATE;
    IF v_de IS DISTINCT FROM 'enviado' THEN
        RETURN false;  -- alguém mudou o par: o robô não insiste
    END IF;
    UPDATE public.pedido_seguradoras SET status = 'concluido', atualizado_em = now(),
           motivo_recusa = NULL, motivo_recusa_texto = NULL
     WHERE tenant_id = p_tenant AND id = p_par;
    INSERT INTO public.pedido_historico
        (tenant_id, par_id, de, para, usuario_id, origem, observacao)
    VALUES (p_tenant, p_par, v_de, 'concluido', NULL, 'robo', p_obs);
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, par_id)
    VALUES (p_tenant, NULL, 'mudar_status', v_pedido, p_par);
    PERFORM public.carteira_promover_pedido_como(p_tenant, p_par, NULL);
    RETURN true;
END;
$$;
REVOKE ALL ON FUNCTION public.robo_bradesco_concluir_sondagem(uuid, uuid, text)
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
"""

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
    op.execute(PROMOVER_COMO)
    op.execute(PROMOVER)
    op.execute(CONCLUIR_SONDAGEM)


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
    op.execute("DROP FUNCTION public.robo_bradesco_concluir_sondagem(uuid, uuid, text)")
    op.execute(PROMOVER_0038)  # volta o corpo inteiro na função pública
    op.execute("DROP FUNCTION public.carteira_promover_pedido_como(uuid, uuid, uuid)")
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
