"""Funções do preparo dos robôs para o papel crm_robo (spec 057, parte 3, #414)

Revision ID: 0112
Revises: 0103
Create Date: 2026-12-25

- Seis funções robo_svc_* (SECURITY DEFINER do crm_owner): reivindicar, renovar, snapshot,
  documentos, concluir_preparo e config. EXECUTE só para o crm_robo, que segue sem direito em
  tabela. As que recebem a execução exigem a trava viva do próprio dono (senão, lease_perdida).
- A regra é a de app.robos.excelsior e app.robos.finalizar (fila, pausa, tentativas, vencidas); as
  funções antigas não mudam e o crm_robo não as executa. Nenhum robô usa estas funções ainda.
- Uma função interna, robo_diagnostico_conferido, só aceita o diagnóstico no formato que os robôs
  gravam e a tela lê. O crm_robo não a executa: quem a chama são as robo_svc_*.
- Só aditiva; a descida remove as sete funções e não mexe no papel, que é do cluster.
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

# Devolve o diagnóstico sem o `em`, que é a hora do banco. As chaves são as que os robôs gravam
# (app.robos.diagnostico e campos, gravar_diagnostico, MetLife e Zurich); os limites de 300 e 200
# são os de lá, e o nome do elemento não tem limite no código. Documento é uma sequência de 5 ou
# mais dígitos, e não de 4 como no _mascarar: o catálogo cita "matriz (0001)" e "porta 9223". O
# protocolo da Bradesco é a única sequência longa aceita. O tamanho vem antes de qualquer regex.
_CONFERIDO = r"""
CREATE FUNCTION public.robo_diagnostico_conferido(p_diagnostico jsonb) RETURNS jsonb
LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_diag jsonb;
    v_elemento jsonb;
    v_itens jsonb;
BEGIN
    IF (jsonb_typeof(p_diagnostico) = 'object' AND pg_column_size(p_diagnostico) <= 200000)
       IS NOT TRUE THEN
        RAISE EXCEPTION 'parametro_invalido' USING ERRCODE = 'P0001';
    END IF;
    v_diag := p_diagnostico - 'em';
    -- com causa, a tela mostra: precisa ter tudo o que ela lê
    IF (v_diag ?& ARRAY['causa', 'explicacao_pt', 'confianca']
        OR (v_diag->>'estado' = 'erro' AND NOT v_diag ? 'causa')) IS NOT TRUE
       OR EXISTS (
        SELECT 1 FROM jsonb_each(v_diag) c(chave, valor)
         WHERE (CASE
            WHEN chave = 'estado' THEN valor IN ('"ok"', '"erro"')
            WHEN chave = 'causa' THEN valor IN ('"layout_mudou"', '"lentidao"', '"login"',
                '"captcha"', '"site_fora"', '"dado_invalido"', '"outro"')
            WHEN chave = 'explicacao_pt' THEN jsonb_typeof(valor) = 'string'
            WHEN chave = 'seletor_sugerido' THEN jsonb_typeof(valor) IN ('string', 'null')
            WHEN chave = 'confianca' THEN
                CASE WHEN jsonb_typeof(valor) = 'number' THEN valor::numeric BETWEEN 0 AND 1 END
            WHEN chave = 'elemento_provavel' THEN jsonb_typeof(valor) IN ('object', 'null')
            WHEN chave IN ('campos', 'pendencias') THEN jsonb_typeof(valor) = 'array'
            WHEN chave IN ('anexos_orfaos', 'zeros_perdidos') THEN jsonb_typeof(valor) = 'boolean'
            WHEN chave = 'protocolo_lido' THEN
                jsonb_typeof(valor) = 'string' AND valor#>>'{}' ~ '^[0-9]{1,40}$'
         END) IS NOT TRUE) THEN
        RAISE EXCEPTION 'parametro_invalido' USING ERRCODE = 'P0001';
    END IF;
    v_elemento := nullif(v_diag->'elemento_provavel', 'null');
    v_itens := coalesce(v_diag->'campos', '[]') || coalesce(v_diag->'pendencias', '[]');
    IF (v_elemento IS NULL
        OR (v_elemento - ARRAY['nome', 'tipo', 'alerta_envio'] = '{}'
            AND jsonb_typeof(v_elemento->'nome') = 'string'
            AND v_elemento->'tipo' IN ('"botao"', '"link"', '"campo"', '"lista"', '"marcacao"',
                                       '"arquivo"')
            AND jsonb_typeof(v_elemento->'alerta_envio') = 'boolean')) IS NOT TRUE
       OR EXISTS (
        SELECT 1 FROM jsonb_array_elements(v_itens) i(item)
         WHERE CASE WHEN jsonb_typeof(item) = 'object' THEN
                    (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(item) k) IN (
                        ARRAY['campo', 'como_corrigir', 'problema', 'rotulo'],
                        ARRAY['campo', 'codigo'])
                    AND NOT EXISTS (SELECT 1 FROM jsonb_each(item) c(chave, valor)
                                     WHERE jsonb_typeof(valor) <> 'string')
               END IS NOT TRUE) THEN
        RAISE EXCEPTION 'parametro_invalido' USING ERRCODE = 'P0001';
    END IF;
    IF EXISTS (
        SELECT 1 FROM (
            SELECT v_diag->>'explicacao_pt', 300
            UNION ALL SELECT v_diag->>'seletor_sugerido', 200
            UNION ALL SELECT v_elemento->>'nome', 1000
            UNION ALL SELECT c.value, 300
              FROM jsonb_array_elements(v_itens) i(item), jsonb_each_text(item) c
        ) t(texto, limite)
         WHERE CASE WHEN length(texto) > limite THEN true
                    ELSE texto ~ '@|[0-9]([-./ ]*[0-9]){4}' END) THEN
        RAISE EXCEPTION 'parametro_invalido' USING ERRCODE = 'P0001';
    END IF;
    RETURN v_diag;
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
    IF p_diagnostico IS NOT NULL THEN
        p_diagnostico := public.robo_diagnostico_conferido(p_diagnostico);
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

INTERNA = "robo_diagnostico_conferido(jsonb)"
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
    op.execute(_CONFERIDO)
    op.execute(
        f"REVOKE ALL ON FUNCTION public.{INTERNA} FROM PUBLIC, crm_app, crm_auth, crm_publico"
    )
    for assinatura, sql in FUNCOES.items():
        op.execute(sql)
        op.execute(
            f"REVOKE ALL ON FUNCTION public.{assinatura}"
            " FROM PUBLIC, crm_app, crm_auth, crm_publico"
        )
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_robo")


def downgrade() -> None:
    for assinatura in (*FUNCOES, INTERNA):
        op.execute(f"DROP FUNCTION public.{assinatura}")
