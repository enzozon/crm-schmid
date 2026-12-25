"""Funções do envio dos robôs para o papel crm_robo (spec 057, parte 4, #414)

Revision ID: 0114
Revises: 0113
Create Date: 2026-12-25

- Sete funções robo_svc_* (SECURITY DEFINER do crm_owner): motivo_finalizar, intencao,
  concluir_envio, indeterminado, abortar, devolver e previa_aprovada. EXECUTE só para o crm_robo,
  que segue sem direito em tabela. Todas exigem a trava viva do próprio dono (senão,
  lease_perdida); só concluir_envio aceita o prazo vencido, para não perder o protocolo já lido.
- A regra é a de app.robos.finalizar e das funções da 0030, que não mudam e que o crm_robo não
  executa. Nenhum robô usa estas funções ainda.
- Depois da intenção de clique, abortar e devolver recusam sempre (intencao_registrada): o envio só
  conclui ou fica para conferência. O caminho atual ainda devolve a Youse que só falta anexar.
- Só aditiva; a descida remove as sete funções.
"""

from alembic import op
from app.db import exige_papel

revision = "0114"
down_revision = "0113"
branch_labels = None
depends_on = None

_OPCOES = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
_TRAVA = """e.id = p_execucao AND e.trava_dono = p_dono AND e.situacao = 'rodando'
       AND e.trava_ate > clock_timestamp() AND e.etapa = 'finalizar'"""
_EXIGE_TRAVA = f"""PERFORM 1 FROM public.robo_execucoes e WHERE {_TRAVA} FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF"""
_SEM_INTENCAO = """IF EXISTS (SELECT 1 FROM public.robo_execucoes e
                WHERE e.id = p_execucao AND e.intencao_clique_em IS NOT NULL) THEN
        RAISE EXCEPTION 'intencao_registrada' USING ERRCODE = 'P0001';
    END IF"""

# p_hash é o que o robô recalculou da tela: só é comparado com o aprovado, nunca gravado.
# A função da 0030 pode esperar travas do gestor; se o prazo venceu na espera, não clica.
_INTENCAO = f"""
CREATE FUNCTION public.robo_svc_intencao(p_execucao uuid, p_dono uuid, p_hash bytea) RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
BEGIN
    {_EXIGE_TRAVA};
    PERFORM public.robo_registrar_intencao_clique(p_execucao, p_dono, p_hash);
    {_EXIGE_TRAVA};
END $$
"""

# O prazo pode ter vencido entre o clique e o protocolo. A linha fica travada e a recuperação limpa
# o dono e muda a situação: quem já foi recuperado é recusado. Se o par mudou durante o envio, a
# função da 0030 marca a conferência sem o protocolo; aqui ele fica na execução, para o gestor.
_CONCLUIR = f"""
CREATE FUNCTION public.robo_svc_concluir_envio(p_execucao uuid, p_dono uuid, p_protocolo text)
RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
BEGIN
    PERFORM 1 FROM public.robo_execucoes e
      WHERE e.id = p_execucao AND e.trava_dono = p_dono AND e.situacao = 'rodando'
        AND e.etapa = 'finalizar' AND e.intencao_clique_em IS NOT NULL FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    IF (btrim(p_protocolo) <> '' AND length(p_protocolo) <= 100) IS NOT TRUE THEN
        RAISE EXCEPTION 'parametro_invalido' USING ERRCODE = 'P0001';
    END IF;
    PERFORM public.robo_concluir_finalizacao(p_execucao, p_dono, p_protocolo);
    UPDATE public.robo_execucoes e SET protocolo_seguradora = p_protocolo
     WHERE e.id = p_execucao AND e.situacao <> 'enviado';
END $$
"""

_INDETERMINADO = f"""
CREATE FUNCTION public.robo_svc_indeterminado(p_execucao uuid, p_dono uuid, p_motivo text)
RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
BEGIN
    {_EXIGE_TRAVA};
    IF NOT EXISTS (SELECT 1 FROM public.robo_execucoes e
                    WHERE e.id = p_execucao AND e.intencao_clique_em IS NOT NULL) THEN
        RAISE EXCEPTION 'sem_intencao' USING ERRCODE = 'P0001';
    END IF;
    PERFORM public.robo_marcar_indeterminado(p_execucao, p_motivo);
END $$
"""

_ABORTAR = f"""
CREATE FUNCTION public.robo_svc_abortar(
    p_execucao uuid, p_dono uuid, p_situacao text, p_motivo text, p_diagnostico jsonb)
RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
BEGIN
    {_EXIGE_TRAVA};
    {_SEM_INTENCAO};
    IF (p_situacao IN ('abortada', 'ja_cadastrado', 'revisao_manual')) IS NOT TRUE THEN
        RAISE EXCEPTION 'situacao_invalida' USING ERRCODE = 'P0001';
    END IF;
    IF p_diagnostico IS NOT NULL THEN
        p_diagnostico := public.robo_diagnostico_conferido(p_diagnostico);
    END IF;
    UPDATE public.robo_execucoes e
       SET situacao = p_situacao, motivo = p_motivo, trava_dono = NULL, trava_ate = NULL,
           concluido_em = now(), diagnostico = coalesce(p_diagnostico, e.diagnostico)
     WHERE e.id = p_execucao;
END $$
"""

_DEVOLVER = f"""
CREATE FUNCTION public.robo_svc_devolver(p_execucao uuid, p_dono uuid) RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
BEGIN
    {_EXIGE_TRAVA};
    {_SEM_INTENCAO};
    UPDATE public.robo_execucoes e
       SET situacao = 'pendente', motivo = NULL, trava_dono = NULL, trava_ate = NULL,
           iniciado_em = NULL, tentativas = greatest(e.tentativas - 1, 0)
     WHERE e.id = p_execucao;
END $$
"""

_PREVIA = f"""
CREATE FUNCTION public.robo_svc_previa_aprovada(p_execucao uuid, p_dono uuid) RETURNS jsonb
LANGUAGE plpgsql STABLE {_OPCOES} AS $$
DECLARE
    v_previa jsonb;
BEGIN
    SELECT p.previa INTO v_previa
      FROM public.robo_execucoes e
      JOIN public.robo_execucoes p
        ON (p.tenant_id, p.id) = (e.tenant_id, e.previa_execucao_id)
     WHERE {_TRAVA};
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    RETURN v_previa;
END $$
"""

# NULL = pode finalizar; senão o código da recusa. Para saber antes de abrir o navegador: quem
# decide o clique continua sendo a intenção, que confere tudo de novo.
_MOTIVO = f"""
CREATE FUNCTION public.robo_svc_motivo_finalizar(p_execucao uuid, p_dono uuid) RETURNS text
LANGUAGE plpgsql STABLE {_OPCOES} AS $$
DECLARE
    v_motivo text;
BEGIN
    SELECT public.robo_motivo_finalizar(e.tenant_id, e.previa_execucao_id, e.aprovada_hash)
      INTO v_motivo FROM public.robo_execucoes e WHERE {_TRAVA};
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    RETURN v_motivo;
END $$
"""

FUNCOES = {
    "robo_svc_motivo_finalizar(uuid, uuid)": _MOTIVO,
    "robo_svc_intencao(uuid, uuid, bytea)": _INTENCAO,
    "robo_svc_concluir_envio(uuid, uuid, text)": _CONCLUIR,
    "robo_svc_indeterminado(uuid, uuid, text)": _INDETERMINADO,
    "robo_svc_abortar(uuid, uuid, text, text, jsonb)": _ABORTAR,
    "robo_svc_devolver(uuid, uuid)": _DEVOLVER,
    "robo_svc_previa_aprovada(uuid, uuid)": _PREVIA,
}


def upgrade() -> None:
    exige_papel(op.get_bind(), "crm_robo")
    for assinatura, sql in FUNCOES.items():
        op.execute(sql)
        op.execute(
            f"REVOKE ALL ON FUNCTION public.{assinatura}"
            " FROM PUBLIC, crm_app, crm_auth, crm_publico"
        )
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_robo")


def downgrade() -> None:
    for assinatura in FUNCOES:
        op.execute(f"DROP FUNCTION public.{assinatura}")
