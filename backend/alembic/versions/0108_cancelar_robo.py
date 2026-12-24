"""A equipe cancela a execução do robô que ficou pendente (#542)

Revision ID: 0108
Revises: 0109
Create Date: 2026-12-24

- cadastro_cancelar_robo(uuid): gestor/administrativo; só a execução 'pendente' do par. O status do
  par não muda, como numa falha de preparo. Grava histórico e auditoria 'cancelar_robo'.
- Na Youse, a execução que já criou o cadastro volta a 'faltam_documentos', de onde o disparo a
  tirou: virar 'cancelada' liberaria um segundo cadastro. Volta com o motivo e a hora da falha
  original, que cadastro_disparar_robo guarda em falha_anterior_* antes de zerar.
- robos_erros e robos_sete_dias: o cancelamento da equipe não é falha do robô.
- A descida apaga a auditoria 'cancelar_robo' e as colunas falha_anterior_*; as execuções seguem
  'cancelada' (0030).
"""

import os

from sqlalchemy import text

from alembic import op

revision = "0108"
down_revision = "0109"
branch_labels = None
depends_on = None

ACOES = ("'conferir_disparo'::text", "'conferir_disparo'::text, 'cancelar_robo'::text")
# (função, trecho antes, trecho depois)
CONTAGENS = (
    (
        "public.robos_erros(integer)",
        "e.codigo IS NOT NULL",
        "e.codigo IS NOT NULL AND e.codigo <> 'cancelada_pela_equipe'",
    ),
    (
        "public.robos_sete_dias()",
        "e.situacao NOT IN ('pendente','rodando')",
        "e.situacao NOT IN ('pendente','rodando')"
        " AND e.motivo IS DISTINCT FROM 'cancelada_pela_equipe'",
    ),
)
DISPARO = (
    "public.cadastro_disparar_robo(uuid)",
    "SET situacao = 'pendente', motivo = NULL, concluido_em = NULL\n",
    "SET situacao = 'pendente', motivo = NULL, concluido_em = NULL,\n"
    "           falha_anterior_motivo = motivo, falha_anterior_em = concluido_em\n",
)
CANCELAR = """
CREATE FUNCTION public.cadastro_cancelar_robo(p_par uuid)
RETURNS TABLE (id uuid, situacao text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_par public.pedido_seguradoras;
    v_exec public.robo_execucoes;
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para cancelar o robô' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO v_par FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.id = p_par;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    -- mesma ordem das vizinhas: CNPJ antes do par
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', v_tenant, v_par.cnpj), 0));
    -- NO KEY: quem já travou a execução (desligar envio, canário) ainda grava o histórico do par
    SELECT * INTO v_par FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.id = p_par FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    -- disputa a linha com o worker: se ele reivindicou antes, a condição já não vale
    UPDATE public.robo_execucoes e
       SET situacao = CASE WHEN e.intencao_clique_em IS NULL THEN 'cancelada'
                           ELSE 'faltam_documentos' END,
           -- sem falha guardada (pausa logo depois de criar o cadastro), vale o cancelamento
           motivo = CASE WHEN e.intencao_clique_em IS NULL OR e.falha_anterior_em IS NULL
                         THEN 'cancelada_pela_equipe' ELSE e.falha_anterior_motivo END,
           concluido_em = CASE WHEN e.intencao_clique_em IS NULL THEN now()
                               ELSE coalesce(e.falha_anterior_em, now()) END
     WHERE e.tenant_id = v_tenant AND e.par_id = p_par AND e.situacao = 'pendente'
    RETURNING e.* INTO v_exec;
    IF NOT FOUND THEN
        IF EXISTS (SELECT 1 FROM public.robo_execucoes e
                    WHERE e.tenant_id = v_tenant AND e.par_id = p_par
                      AND e.situacao = 'rodando') THEN
            RAISE EXCEPTION 'robo_em_execucao' USING ERRCODE = 'P0001';
        END IF;
        RAISE EXCEPTION 'sem_execucao_pendente' USING ERRCODE = 'P0001';
    END IF;
    INSERT INTO public.pedido_historico
        (tenant_id, par_id, de, para, usuario_id, origem, observacao)
    VALUES (v_tenant, p_par, v_par.status, v_par.status, v_usuario, 'interno',
            CASE WHEN v_exec.situacao = 'faltam_documentos'
                 THEN 'anexação do robô cancelada antes de começar; faltam documentos'
                 WHEN v_exec.etapa = 'finalizar'
                 THEN 'envio pelo robô cancelado antes de começar'
                 ELSE 'preparo do robô cancelado antes de começar' END);
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, par_id,
                                           seguradora)
    VALUES (v_tenant, v_usuario, 'cancelar_robo', v_par.pedido_id, p_par, v_par.seguradora);
    RETURN QUERY SELECT v_exec.id, v_exec.situacao;
END;
$$;
REVOKE EXECUTE ON FUNCTION public.cadastro_cancelar_robo(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.cadastro_cancelar_robo(uuid) TO crm_app;
"""


def _trocar(corpo: str, de: str, para: str) -> str:
    if corpo.count(de) != 1:
        raise RuntimeError(f"Definição incompatível com a revisão 0108: {de}")
    return corpo.replace(de, para)


def _acoes(de: str, para: str) -> None:
    corpo = str(
        op.get_bind().scalar(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                " WHERE conrelid = 'public.auditoria_cadastro'::regclass"
                " AND conname = 'auditoria_cadastro_acao_check'"
            )
        )
    )
    op.execute(
        "ALTER TABLE public.auditoria_cadastro DROP CONSTRAINT auditoria_cadastro_acao_check,"
        f" ADD CONSTRAINT auditoria_cadastro_acao_check {_trocar(corpo, de, para)}"
    )


def _funcao(funcao: str, de: str, para: str) -> None:
    corpo = str(
        op.get_bind().scalar(text("SELECT pg_get_functiondef(to_regprocedure(:f))"), {"f": funcao})
    )
    # exec_driver_sql: o corpo tem ":" e "%" que não são parâmetros
    op.get_bind().exec_driver_sql(_trocar(corpo, de, para))


def upgrade() -> None:
    _acoes(*ACOES)
    op.execute(
        "ALTER TABLE public.robo_execucoes ADD COLUMN falha_anterior_motivo text,"
        " ADD COLUMN falha_anterior_em timestamptz"
    )
    for funcao, antes, depois in (*CONTAGENS, DISPARO):
        _funcao(funcao, antes, depois)
    op.execute(CANCELAR)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM auditoria_cadastro WHERE acao = 'cancelar_robo')")
    )
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0108 recusado: apagaria a auditoria de cancelar_robo "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute("DROP FUNCTION public.cadastro_cancelar_robo(uuid)")
    for funcao, antes, depois in (*CONTAGENS, DISPARO):
        _funcao(funcao, depois, antes)
    op.execute(
        "ALTER TABLE public.robo_execucoes DROP COLUMN falha_anterior_motivo,"
        " DROP COLUMN falha_anterior_em"
    )
    op.execute("DELETE FROM auditoria_cadastro WHERE acao = 'cancelar_robo'")
    _acoes(ACOES[1], ACOES[0])
