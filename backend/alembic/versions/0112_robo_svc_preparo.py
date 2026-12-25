"""Funções do preparo dos robôs para o papel crm_robo (spec 057, parte 3, #414)

Revision ID: 0112
Revises: 0103
Create Date: 2026-12-25

- Seis funções robo_svc_* (SECURITY DEFINER do crm_owner): reivindicar, renovar, snapshot,
  documentos, concluir_preparo e config. EXECUTE só para o crm_robo, que segue sem direito em
  tabela. As que recebem a execução exigem a trava viva do próprio dono (senão, lease_perdida).
- A regra é a de app.robos.excelsior e app.robos.finalizar (fila, pausa, tentativas, vencidas); as
  funções antigas não mudam e o crm_robo não as executa. Nenhum robô usa estas funções ainda.
- Só aditiva; a descida remove as seis funções e não mexe no papel, que é do cluster.
"""

from alembic import op
from app.db import exige_papel

revision = "0112"
down_revision = "0103"
branch_labels = None
depends_on = None

_OPCOES = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
_TRAVA = """e.id = p_execucao AND e.trava_dono = p_dono AND e.situacao = 'rodando'
       AND e.trava_ate > clock_timestamp()"""

# 2400 s: o maior prazo que um robô pede hoje (LEASE_PREPARAR_SEGUNDOS)
_REIVINDICAR = f"""
CREATE FUNCTION public.robo_svc_reivindicar(
    p_seguradora text, p_etapa text, p_dono uuid, p_lease integer)
RETURNS TABLE (id uuid, tenant_id uuid, par_id uuid, pedido_id uuid,
               previa_execucao_id uuid, aprovada_hash bytea)
LANGUAGE plpgsql {_OPCOES} AS $$
DECLARE
    v_vencida record;
BEGIN
    IF (p_dono IS NOT NULL AND p_lease >= 1
        AND p_etapa IN ('preparar', 'finalizar')) IS NOT TRUE THEN
        RAISE EXCEPTION 'parametro_invalido' USING ERRCODE = 'P0001';
    END IF;
    IF p_etapa = 'preparar' THEN
        UPDATE public.robo_execucoes e
           SET situacao = 'erro', motivo = 'tentativas', trava_dono = NULL, trava_ate = NULL,
               concluido_em = now()
         WHERE e.etapa = 'preparar' AND e.situacao = 'rodando' AND e.trava_ate < now()
           AND e.tentativas >= 3;
    ELSE
        FOR v_vencida IN
            SELECT e.id, e.intencao_clique_em FROM public.robo_execucoes e
             WHERE e.etapa = 'finalizar' AND e.situacao = 'rodando' AND e.trava_ate < now()
               FOR UPDATE SKIP LOCKED
        LOOP
            IF v_vencida.intencao_clique_em IS NULL THEN
                UPDATE public.robo_execucoes e
                   SET situacao = 'abortada', motivo = 'lease_vencida', trava_dono = NULL,
                       trava_ate = NULL, concluido_em = now()
                 WHERE e.id = v_vencida.id;
            ELSE
                PERFORM public.robo_marcar_indeterminado(v_vencida.id, 'lease_vencida');
            END IF;
        END LOOP;
    END IF;
    RETURN QUERY
    UPDATE public.robo_execucoes x
       SET situacao = 'rodando', trava_dono = p_dono,
           trava_ate = now() + make_interval(secs => least(p_lease, 2400)),
           tentativas = x.tentativas + 1,
           iniciado_em = CASE WHEN p_etapa = 'preparar' THEN coalesce(x.iniciado_em, now())
                              ELSE now() END
     WHERE x.id = (SELECT e.id FROM public.robo_execucoes e
                     JOIN public.pedido_seguradoras s
                       ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
                    WHERE e.etapa = p_etapa AND s.seguradora = p_seguradora
                      AND (e.situacao = 'pendente'
                           OR (p_etapa = 'preparar' AND e.situacao = 'rodando'
                               AND e.trava_ate < now()))
                      AND NOT public.robo_em_pausa(s.tenant_id, s.seguradora)
                    ORDER BY e.criado_em, e.id
                    LIMIT 1
                      FOR UPDATE OF e SKIP LOCKED)
    RETURNING x.id, x.tenant_id, x.par_id,
              (SELECT s.pedido_id FROM public.pedido_seguradoras s
                WHERE s.tenant_id = x.tenant_id AND s.id = x.par_id),
              x.previa_execucao_id, x.aprovada_hash;
END $$
"""

# Só o Bradesco renova, com estes prazos (LEASE_PREPARAR_SEGUNDOS e LEASE_ENVIO_SEGUNDOS)
_RENOVAR = f"""
CREATE FUNCTION public.robo_svc_renovar(p_execucao uuid, p_dono uuid) RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
BEGIN
    UPDATE public.robo_execucoes e
       SET trava_ate = now() + make_interval(
               secs => CASE WHEN e.etapa = 'preparar' THEN 2400 ELSE 1800 END)
     WHERE {_TRAVA};
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
END $$
"""

# Uma consulta só: conteúdo, hash e status do mesmo instante
_SNAPSHOT = f"""
CREATE FUNCTION public.robo_svc_snapshot(p_execucao uuid, p_dono uuid)
RETURNS TABLE (snap jsonb, hash bytea, status text)
LANGUAGE plpgsql STABLE {_OPCOES} AS $$
BEGIN
    RETURN QUERY
    SELECT public.robo_snapshot(e.tenant_id, e.par_id),
           public.robo_dados_sha256(e.tenant_id, e.par_id), s.status::text
      FROM public.robo_execucoes e
      JOIN public.pedido_seguradoras s ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
     WHERE {_TRAVA};
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
END $$
"""

_DOCUMENTOS = f"""
CREATE FUNCTION public.robo_svc_documentos(p_execucao uuid, p_dono uuid)
RETURNS TABLE (id uuid, tipo text, socio_id uuid, storage_chave text, mime text,
               tamanho bigint, sha256 bytea)
LANGUAGE plpgsql STABLE {_OPCOES} AS $$
DECLARE
    v_tenant uuid;
    v_pedido uuid;
BEGIN
    SELECT s.tenant_id, s.pedido_id INTO v_tenant, v_pedido
      FROM public.robo_execucoes e
      JOIN public.pedido_seguradoras s ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
     WHERE {_TRAVA};
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    RETURN QUERY
    SELECT d.id, d.tipo, d.socio_id, d.storage_chave, d.mime, d.tamanho, d.sha256
      FROM public.pedido_documentos d
     WHERE d.tenant_id = v_tenant AND d.pedido_id = v_pedido AND d.situacao = 'ok'
     ORDER BY d.criado_em, d.id;
END $$
"""

# A trava é conferida antes da situação: quem a perdeu recebe lease_perdida, como hoje
_CONCLUIR = f"""
CREATE FUNCTION public.robo_svc_concluir_preparo(
    p_execucao uuid, p_dono uuid, p_situacao text, p_motivo text, p_previa jsonb,
    p_dados_sha256 bytea, p_previa_sha256 bytea, p_config_versao integer, p_prints text[],
    p_tempos jsonb, p_diagnostico jsonb)
RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
DECLARE
    v_pronta boolean := p_situacao = 'previa_pronta';
BEGIN
    PERFORM 1 FROM public.robo_execucoes e
      WHERE {_TRAVA} AND e.etapa = 'preparar' FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    IF (p_situacao IN ('previa_pronta', 'ja_cadastrado', 'revisao_manual', 'bloqueado'))
       IS NOT TRUE THEN
        RAISE EXCEPTION 'situacao_invalida' USING ERRCODE = 'P0001';
    END IF;
    UPDATE public.robo_execucoes e
       SET situacao = p_situacao, motivo = p_motivo, trava_dono = NULL, trava_ate = NULL,
           concluido_em = now(),
           previa = CASE WHEN v_pronta THEN p_previa END,
           dados_sha256 = CASE WHEN v_pronta THEN p_dados_sha256 END,
           previa_sha256 = CASE WHEN v_pronta THEN p_previa_sha256 END,
           config_versao = CASE WHEN v_pronta THEN p_config_versao END,
           expira_em = CASE WHEN v_pronta THEN now() + interval '24 hours' END,
           prints = p_prints, tempos = p_tempos,
           diagnostico = coalesce(p_diagnostico, e.diagnostico)
     WHERE e.id = p_execucao;
END $$
"""

_CONFIG = f"""
CREATE FUNCTION public.robo_svc_config(p_seguradora text)
RETURNS TABLE (tenant_id uuid, versao integer, valores_fixos jsonb)
LANGUAGE sql STABLE {_OPCOES} AS $$
    SELECT g.tenant_id, g.versao, g.valores_fixos
      FROM public.seguradora_config g WHERE g.seguradora = p_seguradora ORDER BY g.tenant_id
$$
"""

FUNCOES = {
    "robo_svc_reivindicar(text, text, uuid, integer)": _REIVINDICAR,
    "robo_svc_renovar(uuid, uuid)": _RENOVAR,
    "robo_svc_snapshot(uuid, uuid)": _SNAPSHOT,
    "robo_svc_documentos(uuid, uuid)": _DOCUMENTOS,
    "robo_svc_concluir_preparo(uuid, uuid, text, text, jsonb, bytea, bytea, integer, text[],"
    " jsonb, jsonb)": _CONCLUIR,
    "robo_svc_config(text)": _CONFIG,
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
