"""robô Excelsior: confirmar, finalizar, envio_indeterminado e canário (spec 017j, F4b)

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-08

- robo_execucoes ganha a aprovação do gestor (presa ao hash da prévia), a intenção de clique
  (gravada em COMMIT próprio antes de "Finalizar"), o protocolo e a reconciliação humana.
  A aprovação e a intenção são imutáveis depois de gravadas (evidência preservada).
- robo_canario_execucoes: canário por tenant e seguradora (D-F4b-3, decisão de 08/12), com RLS.
- robo_motivo_finalizar: as pré-condições comuns (status, envio real, canário, prazo, hash).
- robo_confirmar_envio: só gestor; cria a execução 'finalizar'; audita 'confirmar_envio'.
- robo_alterar_ativacao: só gestor; liga/desliga envio_real_ativo (versionado e auditado);
  desligar cancela na hora as 'finalizar' pendentes sem intenção.
- cadastro_reconciliar_envio: só gestor (D-F4b-1); envio_indeterminado -> enviado|pronto, com
  observação; marca as execuções como reconciliadas, sem apagar nada. Par cancelado durante a
  finalização também reconcilia: continua cancelado e o histórico registra o desfecho externo.
- cadastro_ler_finalizacao / cadastro_canario: leituras para a tela.
- cadastro_ler_previa passa a olhar só a etapa 'preparar'.
- Do worker (só crm_owner): robo_registrar_intencao_clique, robo_concluir_finalizacao,
  robo_marcar_indeterminado, robo_registrar_canario e robo_expurgar_execucoes (regra 16).
"""

import importlib.util
import os
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from sqlalchemy import text

from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _anterior() -> ModuleType:
    caminho = Path(__file__).with_name("0029_robo_excelsior.py")
    spec = importlib.util.spec_from_file_location("migracao_0023", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


M0023 = _anterior()
ACOES = M0023.ACOES + ", 'confirmar_envio', 'reconciliar_envio', 'alterar_envio_real'"
SITUACOES = M0023.SITUACOES + ", 'enviado', 'envio_indeterminado', 'abortada', 'cancelada'"
LER_PREVIA_0023 = M0023.FUNCOES[
    M0023.FUNCOES.index("CREATE FUNCTION public.cadastro_ler_previa") :
].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
FILTRO = "WHERE e.tenant_id = v_tenant AND e.par_id = p_par"
assert LER_PREVIA_0023.count(FILTRO) == 1
LER_PREVIA = LER_PREVIA_0023.replace(FILTRO, FILTRO + " AND e.etapa = 'preparar'")

APP = (
    "robo_confirmar_envio(uuid, uuid, bytea)",
    "robo_alterar_ativacao(text, boolean)",
    "cadastro_reconciliar_envio(uuid, status_pedido_seguradora, text, text)",
    "cadastro_ler_finalizacao(uuid)",
    "cadastro_canario(text)",
)
OPERADOR = (
    "robo_canario_ok(uuid, text)",
    "robo_motivo_finalizar(uuid, uuid, bytea)",
    "robo_registrar_intencao_clique(uuid, uuid, bytea)",
    "robo_concluir_finalizacao(uuid, uuid, text)",
    "robo_marcar_indeterminado(uuid, text)",
    "robo_registrar_canario(uuid, text, text, boolean, boolean, text[], text)",
    "robo_expurgar_execucoes(integer)",
    "robo_finalizacao_imutavel()",
)

TABELAS = f"""
ALTER TABLE robo_execucoes
    DROP CONSTRAINT robo_execucoes_situacao_check,
    ADD CONSTRAINT robo_execucoes_situacao_check CHECK (situacao IN ({SITUACOES})),
    ADD CONSTRAINT robo_execucoes_tenant_id UNIQUE (tenant_id, id),
    ADD COLUMN previa_execucao_id uuid,
    ADD COLUMN aprovada_por uuid,
    ADD COLUMN aprovada_em timestamptz,
    ADD COLUMN aprovada_hash bytea CHECK (octet_length(aprovada_hash) = 32),
    ADD COLUMN intencao_clique_em timestamptz,
    ADD COLUMN protocolo_seguradora text CHECK (length(protocolo_seguradora) <= 100),
    ADD COLUMN reconciliada_em timestamptz,
    ADD COLUMN reconciliada_por uuid,
    ADD FOREIGN KEY (tenant_id, previa_execucao_id) REFERENCES robo_execucoes (tenant_id, id),
    ADD FOREIGN KEY (tenant_id, aprovada_por) REFERENCES usuarios (tenant_id, id),
    ADD FOREIGN KEY (tenant_id, reconciliada_por) REFERENCES usuarios (tenant_id, id),
    ADD CONSTRAINT robo_execucoes_aprovacao CHECK ((etapa = 'finalizar') = (
        previa_execucao_id IS NOT NULL AND aprovada_por IS NOT NULL
        AND aprovada_em IS NOT NULL AND aprovada_hash IS NOT NULL)),
    -- regra 12.7: enviado ou indeterminado só depois da intenção gravada
    ADD CONSTRAINT robo_execucoes_intencao CHECK (
        situacao NOT IN ('enviado', 'envio_indeterminado') OR intencao_clique_em IS NOT NULL),
    ADD CONSTRAINT robo_execucoes_reconciliada CHECK (
        (reconciliada_em IS NULL) = (reconciliada_por IS NULL));
-- clique sem desfecho conhecido bloqueia o par até a reconciliação humana
CREATE UNIQUE INDEX robo_execucoes_sem_reconciliar ON robo_execucoes (tenant_id, par_id)
    WHERE intencao_clique_em IS NOT NULL AND reconciliada_em IS NULL AND situacao <> 'enviado';

CREATE FUNCTION public.robo_finalizacao_imutavel() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF NEW.previa_execucao_id IS DISTINCT FROM OLD.previa_execucao_id
       OR NEW.aprovada_por IS DISTINCT FROM OLD.aprovada_por
       OR NEW.aprovada_em IS DISTINCT FROM OLD.aprovada_em
       OR NEW.aprovada_hash IS DISTINCT FROM OLD.aprovada_hash
       OR (OLD.intencao_clique_em IS NOT NULL
           AND NEW.intencao_clique_em IS DISTINCT FROM OLD.intencao_clique_em)
       OR (OLD.reconciliada_em IS NOT NULL
           AND (NEW.reconciliada_em, NEW.reconciliada_por)
               IS DISTINCT FROM (OLD.reconciliada_em, OLD.reconciliada_por)) THEN
        RAISE EXCEPTION 'aprovação e intenção são imutáveis' USING ERRCODE = '55000';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER robo_finalizacao_imutavel BEFORE UPDATE ON robo_execucoes
    FOR EACH ROW EXECUTE FUNCTION public.robo_finalizacao_imutavel();

-- D-F4b-3 (08/12): um resultado por tenant; a falha de um tenant não bloqueia os outros
CREATE TABLE robo_canario_execucoes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    seguradora text NOT NULL REFERENCES seguradoras (codigo),
    situacao text NOT NULL CHECK (situacao IN ('ok', 'falha')),
    etapa1_ok boolean NOT NULL,
    fixtures_ok boolean NOT NULL,
    -- só nomes de seletores, nunca dados
    seletores_falhos text[] NOT NULL DEFAULT '{{}}',
    erro_resumo text CHECK (length(erro_resumo) <= 200),
    executado_em timestamptz NOT NULL DEFAULT now(),
    CHECK ((situacao = 'ok') = (etapa1_ok AND fixtures_ok))
);
CREATE INDEX robo_canario_ultima
    ON robo_canario_execucoes (tenant_id, seguradora, executado_em DESC, id);
"""

FUNCOES = """
CREATE FUNCTION public.robo_canario_ok(p_tenant uuid, p_seguradora text)
RETURNS boolean
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
    -- nunca rodou = não saudável (conservador)
    SELECT coalesce((SELECT c.situacao = 'ok' FROM public.robo_canario_execucoes c
                      WHERE c.tenant_id = p_tenant AND c.seguradora = p_seguradora
                      ORDER BY c.executado_em DESC, c.id DESC LIMIT 1), false)
$$;

-- NULL = pode finalizar; senão o código curto da recusa
CREATE FUNCTION public.robo_motivo_finalizar(p_tenant uuid, p_previa uuid, p_hash bytea)
RETURNS text
LANGUAGE plpgsql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_previa public.robo_execucoes;
    v_status public.status_pedido_seguradora;
    v_seguradora text;
BEGIN
    SELECT * INTO v_previa FROM public.robo_execucoes
     WHERE tenant_id = p_tenant AND id = p_previa AND etapa = 'preparar'
       AND situacao = 'previa_pronta';
    IF NOT FOUND THEN
        RETURN 'hash_divergente';
    END IF;
    SELECT s.status, s.seguradora INTO v_status, v_seguradora FROM public.pedido_seguradoras s
     WHERE s.tenant_id = p_tenant AND s.id = v_previa.par_id;
    IF v_status <> 'pronto_para_envio' THEN
        RETURN 'transicao_invalida';
    END IF;
    IF NOT coalesce((SELECT g.envio_real_ativo FROM public.seguradora_config g
                      WHERE g.tenant_id = p_tenant AND g.seguradora = v_seguradora), false) THEN
        RETURN 'envio_real_desligado';
    END IF;
    IF NOT public.robo_canario_ok(p_tenant, v_seguradora) THEN
        RETURN 'canario_falhou';
    END IF;
    IF NOT coalesce((public.robo_snapshot(p_tenant, v_previa.par_id)
                     -> 'aceite' ->> 'ciencia')::boolean, false) THEN
        RETURN 'sem_aceite_seguradora';
    END IF;
    IF v_previa.expira_em <= now() THEN
        RETURN 'previa_expirada';
    END IF;
    IF p_hash IS DISTINCT FROM v_previa.previa_sha256
       OR v_previa.dados_sha256 IS DISTINCT FROM public.robo_dados_sha256(p_tenant, v_previa.par_id)
    THEN
        RETURN 'hash_divergente';
    END IF;
    RETURN NULL;
END;
$$;

CREATE FUNCTION public.robo_confirmar_envio(p_par uuid, p_previa uuid, p_hash bytea)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_par public.pedido_seguradoras;
    v_motivo text;
    v_id uuid;
BEGIN
    IF v_papel IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'só o gestor confirma o envio' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO v_par FROM public.pedido_seguradoras WHERE tenant_id = v_tenant AND id = p_par;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    -- mesma trava de cadastro_mudar_status: duas confirmações do par entram em fila
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', v_tenant, v_par.cnpj), 0));
    PERFORM 1 FROM public.pedido_seguradoras WHERE tenant_id = v_tenant AND id = p_par FOR UPDATE;
    IF NOT EXISTS (SELECT 1 FROM public.robo_execucoes
                    WHERE tenant_id = v_tenant AND id = p_previa AND par_id = p_par) THEN
        RAISE EXCEPTION 'prévia não encontrada' USING ERRCODE = 'P0002';
    END IF;
    IF EXISTS (SELECT 1 FROM public.robo_execucoes
                WHERE tenant_id = v_tenant AND par_id = p_par
                  AND (situacao IN ('pendente', 'rodando')
                       OR (intencao_clique_em IS NOT NULL AND reconciliada_em IS NULL
                           AND situacao <> 'enviado'))) THEN
        RAISE EXCEPTION 'execucao_em_andamento' USING ERRCODE = 'P0001';
    END IF;
    v_motivo := public.robo_motivo_finalizar(v_tenant, p_previa, p_hash);
    IF v_motivo IS NOT NULL THEN
        RAISE EXCEPTION '%', v_motivo USING ERRCODE = 'P0001';
    END IF;
    INSERT INTO public.robo_execucoes (tenant_id, par_id, etapa, pedido_por, previa_execucao_id,
                                       aprovada_por, aprovada_em, aprovada_hash)
    VALUES (v_tenant, p_par, 'finalizar', v_usuario, p_previa, v_usuario, now(), p_hash)
    RETURNING id INTO v_id;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, par_id,
                                           seguradora)
    VALUES (v_tenant, v_usuario, 'confirmar_envio', v_par.pedido_id, p_par, v_par.seguradora);
    RETURN v_id;
END;
$$;

CREATE FUNCTION public.robo_alterar_ativacao(p_seguradora text, p_ativo boolean)
RETURNS TABLE (versao integer, canceladas integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_atual public.seguradora_config;
    v_versao integer;
    v_canceladas integer := 0;
BEGIN
    IF v_papel IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'só o gestor liga o envio real' USING ERRCODE = '42501';
    END IF;
    IF p_ativo IS NULL THEN
        RAISE EXCEPTION 'p_ativo obrigatório' USING ERRCODE = '22023';
    END IF;
    -- a barreira pré-clique lê esta linha com FOR SHARE: desligar e clicar não se cruzam
    SELECT * INTO v_atual FROM public.seguradora_config c
     WHERE c.tenant_id = v_tenant AND c.seguradora = p_seguradora FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'configuração não encontrada' USING ERRCODE = 'P0002';
    END IF;
    v_versao := v_atual.versao;
    IF v_atual.envio_real_ativo IS DISTINCT FROM p_ativo THEN
        INSERT INTO public.seguradora_config_versoes (tenant_id, seguradora, versao,
            valores_fixos, requisitos, disparo_automatico, envio_real_ativo, substituida_por)
        VALUES (v_tenant, p_seguradora, v_atual.versao, v_atual.valores_fixos,
            v_atual.requisitos, v_atual.disparo_automatico, v_atual.envio_real_ativo, v_usuario);
        UPDATE public.seguradora_config c
           SET envio_real_ativo = p_ativo, versao = c.versao + 1, atualizado_por = v_usuario,
               atualizado_em = now()
         WHERE c.tenant_id = v_tenant AND c.seguradora = p_seguradora
        RETURNING c.versao INTO v_versao;
        INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, seguradora)
        VALUES (v_tenant, v_usuario, 'alterar_envio_real', p_seguradora);
    END IF;
    IF NOT p_ativo THEN
        -- desligar imediato: as que já gravaram a intenção seguem até enviado/indeterminado
        WITH canceladas AS (
            UPDATE public.robo_execucoes e
               SET situacao = 'cancelada', motivo = 'envio_desligado', concluido_em = now()
              FROM public.pedido_seguradoras s
             WHERE e.tenant_id = v_tenant AND e.etapa = 'finalizar'
               AND e.situacao = 'pendente' AND e.intencao_clique_em IS NULL
               AND s.tenant_id = e.tenant_id AND s.id = e.par_id
               AND s.seguradora = p_seguradora
            RETURNING e.par_id
        ), historico AS (
            INSERT INTO public.pedido_historico
                (tenant_id, par_id, de, para, usuario_id, origem, observacao)
            SELECT v_tenant, s.id, s.status, s.status, v_usuario, 'robo',
                   'envio pelo robô cancelado: envio real desligado'
              FROM canceladas c
              JOIN public.pedido_seguradoras s ON s.tenant_id = v_tenant AND s.id = c.par_id
            RETURNING 1
        )
        SELECT count(*) INTO v_canceladas FROM historico;
    END IF;
    RETURN QUERY SELECT v_versao, v_canceladas;
END;
$$;

-- regra 12.7: COMMIT próprio antes do clique; recusa = o clique não acontece
CREATE FUNCTION public.robo_registrar_intencao_clique(p_execucao uuid, p_dono uuid, p_hash bytea)
RETURNS void
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_exec public.robo_execucoes;
    v_motivo text;
BEGIN
    SELECT * INTO v_exec FROM public.robo_execucoes
     WHERE id = p_execucao AND etapa = 'finalizar' FOR UPDATE;
    IF NOT FOUND OR v_exec.situacao <> 'rodando' OR v_exec.trava_dono IS DISTINCT FROM p_dono
       OR v_exec.trava_ate <= now() OR v_exec.intencao_clique_em IS NOT NULL THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    IF p_hash IS DISTINCT FROM v_exec.aprovada_hash THEN
        RAISE EXCEPTION 'hash_divergente' USING ERRCODE = 'P0001';
    END IF;
    -- mesma trava das transições de status (cadastro_mudar_status): cancelar ou devolver o
    -- par para em_analise depois da confirmação faz o robô abortar sem clicar
    PERFORM 1 FROM public.pedido_seguradoras
     WHERE tenant_id = v_exec.tenant_id AND id = v_exec.par_id FOR UPDATE;
    -- espera um desligar em curso e lê o valor já gravado
    PERFORM 1 FROM public.seguradora_config g
      JOIN public.pedido_seguradoras s ON s.tenant_id = g.tenant_id AND s.seguradora = g.seguradora
     WHERE s.tenant_id = v_exec.tenant_id AND s.id = v_exec.par_id
       FOR SHARE OF g;
    v_motivo := public.robo_motivo_finalizar(v_exec.tenant_id, v_exec.previa_execucao_id, p_hash);
    IF v_motivo IS NOT NULL THEN
        RAISE EXCEPTION '%', v_motivo USING ERRCODE = 'P0001';
    END IF;
    UPDATE public.robo_execucoes SET intencao_clique_em = now() WHERE id = p_execucao;
END;
$$;

CREATE FUNCTION public.robo_concluir_finalizacao(p_execucao uuid, p_dono uuid, p_protocolo text)
RETURNS void
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_exec public.robo_execucoes;
    v_de public.status_pedido_seguradora;
BEGIN
    SELECT * INTO v_exec FROM public.robo_execucoes WHERE id = p_execucao FOR UPDATE;
    IF NOT FOUND OR v_exec.situacao <> 'rodando' OR v_exec.trava_dono IS DISTINCT FROM p_dono
       OR v_exec.intencao_clique_em IS NULL THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    SELECT status INTO v_de FROM public.pedido_seguradoras
     WHERE tenant_id = v_exec.tenant_id AND id = v_exec.par_id FOR UPDATE;
    IF v_de <> 'pronto_para_envio' THEN
        -- o par mudou durante o envio: humano confere
        PERFORM public.robo_marcar_indeterminado(p_execucao, 'status_mudou');
        RETURN;
    END IF;
    UPDATE public.robo_execucoes
       SET situacao = 'enviado', protocolo_seguradora = p_protocolo, trava_dono = NULL,
           trava_ate = NULL, concluido_em = now()
     WHERE id = p_execucao;
    UPDATE public.pedido_seguradoras
       SET status = 'enviado', protocolo_seguradora = p_protocolo, atualizado_em = now()
     WHERE tenant_id = v_exec.tenant_id AND id = v_exec.par_id;
    INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem, observacao)
    VALUES (v_exec.tenant_id, v_exec.par_id, v_de, 'enviado', 'robo',
            'enviado pelo robô; protocolo ' || p_protocolo);
END;
$$;

CREATE FUNCTION public.robo_marcar_indeterminado(p_execucao uuid, p_motivo text)
RETURNS void
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_exec public.robo_execucoes;
    v_de public.status_pedido_seguradora;
BEGIN
    SELECT * INTO v_exec FROM public.robo_execucoes WHERE id = p_execucao FOR UPDATE;
    IF NOT FOUND OR v_exec.situacao <> 'rodando' OR v_exec.intencao_clique_em IS NULL THEN
        RAISE EXCEPTION 'sem intenção de clique' USING ERRCODE = 'P0001';
    END IF;
    UPDATE public.robo_execucoes
       SET situacao = 'envio_indeterminado', motivo = p_motivo, trava_dono = NULL,
           trava_ate = NULL, concluido_em = now()
     WHERE id = p_execucao;
    SELECT status INTO v_de FROM public.pedido_seguradoras
     WHERE tenant_id = v_exec.tenant_id AND id = v_exec.par_id FOR UPDATE;
    IF v_de IN ('pronto_para_envio', 'em_analise') THEN
        UPDATE public.pedido_seguradoras SET status = 'envio_indeterminado', atualizado_em = now()
         WHERE tenant_id = v_exec.tenant_id AND id = v_exec.par_id;
        INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem, observacao)
        VALUES (v_exec.tenant_id, v_exec.par_id, v_de, 'envio_indeterminado', 'robo',
                'o robô clicou em Finalizar sem confirmação do site: conferir na seguradora');
    END IF;
END;
$$;

CREATE FUNCTION public.robo_registrar_canario(
    p_tenant uuid, p_seguradora text, p_situacao text, p_etapa1_ok boolean, p_fixtures_ok boolean,
    p_seletores text[], p_erro text)
RETURNS bigint
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_id bigint;
BEGIN
    INSERT INTO public.robo_canario_execucoes (tenant_id, seguradora, situacao, etapa1_ok,
                                               fixtures_ok, seletores_falhos, erro_resumo)
    VALUES (p_tenant, p_seguradora, p_situacao, p_etapa1_ok, p_fixtures_ok,
            coalesce(p_seletores, '{}'), left(p_erro, 200))
    RETURNING id INTO v_id;
    IF p_situacao = 'falha' THEN
        -- regra 13: a fila do tenant volta para o manual (as que já clicaram seguem o desfecho)
        WITH canceladas AS (
            UPDATE public.robo_execucoes e
               SET situacao = 'cancelada', motivo = 'canario_falhou', concluido_em = now()
              FROM public.pedido_seguradoras s
             WHERE e.tenant_id = p_tenant
               AND e.situacao = 'pendente' AND e.intencao_clique_em IS NULL
               AND s.tenant_id = e.tenant_id AND s.id = e.par_id
               AND s.seguradora = p_seguradora
            RETURNING e.tenant_id, e.par_id
        )
        INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem, observacao)
        SELECT s.tenant_id, s.id, s.status, s.status, 'robo',
               'robô bloqueado: o canário viu o site mudar; seguir pelo envio manual'
          FROM canceladas c
          JOIN public.pedido_seguradoras s ON s.tenant_id = c.tenant_id AND s.id = c.par_id;
    END IF;
    RETURN v_id;
END;
$$;

-- regra 16: prévias e evidências saem 12 meses depois do último par do pedido ficar final
CREATE FUNCTION public.robo_expurgar_execucoes(p_meses integer)
RETURNS integer
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_total integer;
BEGIN
    IF p_meses IS NULL OR p_meses < 1 THEN
        RAISE EXCEPTION 'p_meses inválido' USING ERRCODE = '22023';
    END IF;
    WITH vencidos AS (
        SELECT s.tenant_id, s.pedido_id
          FROM public.pedido_seguradoras s
         GROUP BY s.tenant_id, s.pedido_id
        HAVING bool_and(s.status IN ('concluido', 'recusado', 'cancelado'))
           AND max(s.atualizado_em) < now() - make_interval(months => p_meses)
    ), apagadas AS (
        DELETE FROM public.robo_execucoes e
         USING public.pedido_seguradoras s, vencidos v
         WHERE s.tenant_id = e.tenant_id AND s.id = e.par_id
           AND v.tenant_id = s.tenant_id AND v.pedido_id = s.pedido_id
        RETURNING 1
    )
    SELECT count(*) INTO v_total FROM apagadas;
    RETURN v_total;
END;
$$;

-- D-F4b-1 (provisória): só o gestor reconcilia
CREATE FUNCTION public.cadastro_reconciliar_envio(
    p_par uuid, p_para public.status_pedido_seguradora, p_obs text, p_protocolo text)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_par public.pedido_seguradoras;
    v_pendentes integer;
    v_para public.status_pedido_seguradora;
    v_obs text := 'reconciliação: ' || p_obs;
BEGIN
    IF v_papel IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'só o gestor reconcilia' USING ERRCODE = '42501';
    END IF;
    IF p_para IS NULL OR p_para NOT IN ('enviado', 'pronto_para_envio')
       OR coalesce(btrim(p_obs), '') = '' THEN
        RAISE EXCEPTION 'reconciliação inválida' USING ERRCODE = '22023';
    END IF;
    SELECT * INTO v_par FROM public.pedido_seguradoras WHERE tenant_id = v_tenant AND id = p_par;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', v_tenant, v_par.cnpj), 0));
    SELECT * INTO v_par FROM public.pedido_seguradoras
     WHERE tenant_id = v_tenant AND id = p_par FOR UPDATE;
    -- o robô não pode estar no meio de um envio deste par
    IF EXISTS (SELECT 1 FROM public.robo_execucoes
                WHERE tenant_id = v_tenant AND par_id = p_par
                  AND situacao IN ('pendente', 'rodando')) THEN
        RAISE EXCEPTION 'execução em andamento' USING ERRCODE = '22023';
    END IF;
    WITH marcadas AS (
        UPDATE public.robo_execucoes
           SET reconciliada_em = now(), reconciliada_por = v_usuario,
               protocolo_seguradora = CASE WHEN p_para = 'enviado'
                   THEN coalesce(nullif(btrim(p_protocolo), ''), protocolo_seguradora)
                   ELSE protocolo_seguradora END
         WHERE tenant_id = v_tenant AND par_id = p_par AND intencao_clique_em IS NOT NULL
           AND reconciliada_em IS NULL AND situacao <> 'enviado'
        RETURNING 1
    )
    SELECT count(*) INTO v_pendentes FROM marcadas;
    -- par já devolvido por cadastro_mudar_status (0017): só registra a reconciliação
    IF NOT (v_par.status = 'envio_indeterminado'
            OR (v_par.status = 'pronto_para_envio' AND p_para = 'pronto_para_envio'
                AND v_pendentes > 0)
            OR (v_par.status = 'cancelado' AND v_pendentes > 0)) THEN
        RAISE EXCEPTION 'transição inválida' USING ERRCODE = '22023';
    END IF;
    v_para := p_para;
    -- par cancelado durante a finalização: continua cancelado; o histórico conta o desfecho
    IF v_par.status = 'cancelado' THEN
        v_para := 'cancelado';
        v_obs := 'reconciliação (par cancelado; envio externo '
                 || CASE WHEN p_para = 'enviado' THEN 'ocorreu' ELSE 'não ocorreu' END
                 || '): ' || p_obs;
    END IF;
    UPDATE public.pedido_seguradoras
       SET status = v_para, atualizado_em = now(),
           protocolo_seguradora = CASE WHEN p_para = 'enviado'
               THEN coalesce(nullif(btrim(p_protocolo), ''), protocolo_seguradora)
               ELSE protocolo_seguradora END
     WHERE tenant_id = v_tenant AND id = p_par;
    INSERT INTO public.pedido_historico
        (tenant_id, par_id, de, para, usuario_id, origem, observacao)
    VALUES (v_tenant, p_par, v_par.status, v_para, v_usuario, 'interno', v_obs);
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, par_id,
                                           seguradora)
    VALUES (v_tenant, v_usuario, 'reconciliar_envio', v_par.pedido_id, p_par, v_par.seguradora);
END;
$$;

CREATE FUNCTION public.cadastro_ler_finalizacao(p_par uuid)
RETURNS TABLE (id uuid, situacao text, motivo text, aprovada_em timestamptz,
               aprovada_por_nome text, intencao_clique_em timestamptz,
               protocolo_seguradora text, reconciliada_em timestamptz,
               criado_em timestamptz, concluido_em timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_papel public.papel_usuario := public.app_current_papel();
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.pedido_seguradoras s
                    WHERE s.tenant_id = v_tenant AND s.id = p_par) THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    RETURN QUERY
        SELECT e.id, e.situacao, e.motivo, e.aprovada_em, u.nome, e.intencao_clique_em,
               e.protocolo_seguradora, e.reconciliada_em, e.criado_em, e.concluido_em
          FROM public.robo_execucoes e
          LEFT JOIN public.usuarios u ON u.tenant_id = e.tenant_id AND u.id = e.aprovada_por
         WHERE e.tenant_id = v_tenant AND e.par_id = p_par AND e.etapa = 'finalizar'
         ORDER BY e.criado_em DESC, e.id DESC
         LIMIT 1;
END;
$$;

CREATE FUNCTION public.cadastro_canario(p_seguradora text)
RETURNS TABLE (saudavel boolean, situacao text, etapa1_ok boolean, fixtures_ok boolean,
               seletores_falhos text[], executado_em timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
BEGIN
    IF public.app_current_papel() IS NULL OR v_tenant IS NULL THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    RETURN QUERY
        SELECT public.robo_canario_ok(v_tenant, p_seguradora), c.situacao, c.etapa1_ok,
               c.fixtures_ok, c.seletores_falhos, c.executado_em
          FROM (SELECT 1) um
          LEFT JOIN LATERAL (
              SELECT * FROM public.robo_canario_execucoes x
               WHERE x.tenant_id = v_tenant AND x.seguradora = p_seguradora
               ORDER BY x.executado_em DESC, x.id DESC LIMIT 1) c ON true;
END;
$$;
"""


def _check(acoes: str) -> str:
    return (
        "ALTER TABLE auditoria_cadastro DROP CONSTRAINT auditoria_cadastro_acao_check,"
        f" ADD CONSTRAINT auditoria_cadastro_acao_check CHECK (acao IN ({acoes}))"
    )


def upgrade() -> None:
    op.execute(TABELAS)
    op.execute("ALTER TABLE robo_canario_execucoes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE robo_canario_execucoes FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY robo_canario_operador ON robo_canario_execucoes TO crm_owner"
        " USING (true) WITH CHECK (true)"
    )
    op.execute("REVOKE ALL ON robo_canario_execucoes FROM crm_app")
    op.execute("REVOKE ALL ON SEQUENCE robo_canario_execucoes_id_seq FROM crm_app")
    # leitura do app só do próprio tenant (a tela usa cadastro_canario)
    op.execute(
        "CREATE POLICY robo_canario_ver ON robo_canario_execucoes FOR SELECT TO crm_app"
        " USING (tenant_id = (SELECT app_current_tenant()))"
    )
    op.execute("GRANT SELECT ON robo_canario_execucoes TO crm_app")
    op.execute(_check(ACOES))
    op.execute(FUNCOES)
    op.execute(LER_PREVIA)
    for assinatura in OPERADOR:
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in APP:
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")


def downgrade() -> None:
    if (
        os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1"
        and op.get_bind()
        .execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM robo_execucoes WHERE etapa = 'finalizar')"
                " OR EXISTS (SELECT 1 FROM robo_canario_execucoes)"
                " OR EXISTS (SELECT 1 FROM auditoria_cadastro WHERE acao IN"
                " ('confirmar_envio', 'reconciliar_envio', 'alterar_envio_real'))"
            )
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Downgrade da 0024 recusado: apagaria finalizações, canário e auditoria "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(LER_PREVIA_0023)
    for assinatura in (*APP, *OPERADOR[:-1]):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute(
        "DELETE FROM auditoria_cadastro WHERE acao IN"
        " ('confirmar_envio', 'reconciliar_envio', 'alterar_envio_real')"
    )
    op.execute(_check(M0023.ACOES))
    op.execute("DROP TABLE robo_canario_execucoes")
    op.execute("DELETE FROM robo_execucoes WHERE etapa = 'finalizar'")
    op.execute("DROP TRIGGER robo_finalizacao_imutavel ON robo_execucoes")
    op.execute("DROP FUNCTION public.robo_finalizacao_imutavel()")
    op.execute("DROP INDEX robo_execucoes_sem_reconciliar")
    op.execute(
        "ALTER TABLE robo_execucoes"
        " DROP CONSTRAINT robo_execucoes_aprovacao, DROP CONSTRAINT robo_execucoes_intencao,"
        " DROP CONSTRAINT robo_execucoes_reconciliada,"
        " DROP COLUMN previa_execucao_id, DROP COLUMN aprovada_por, DROP COLUMN aprovada_em,"
        " DROP COLUMN aprovada_hash, DROP COLUMN intencao_clique_em,"
        " DROP COLUMN protocolo_seguradora, DROP COLUMN reconciliada_em,"
        " DROP COLUMN reconciliada_por, DROP CONSTRAINT robo_execucoes_tenant_id,"
        " DROP CONSTRAINT robo_execucoes_situacao_check,"
        f" ADD CONSTRAINT robo_execucoes_situacao_check CHECK (situacao IN ({M0023.SITUACOES}))"
    )
