"""Justos: atualização automática dos meses abertos (spec 046, regra 10, #434)

Revision ID: 0085
Revises: 0084
Create Date: 2026-12-22

- justos_renda_publicar_meses: a publicação da 0083, agora comum às duas entradas. Nenhum papel do
  app a executa: chega nela justos_renda_publicar (editor) ou a coleta, que roda como crm_owner.
- publicar_automatico: ligado quando o editor publica uma posição do portal do titular configurado;
  desligado ao despublicar esse titular, trocar o titular ou desligar a coleta. suspensa_por guarda
  o motivo e meses_pulados, o que a última publicação do titular deixou de fora.
- A descida devolve as funções anteriores, lidas dos arquivos delas, e zera publicar_automatico:
  as funções antigas não o desligariam ao despublicar.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

from alembic import op

revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None


def _migracao(arquivo: str) -> ModuleType:
    caminho = Path(__file__).with_name(arquivo)
    spec = importlib.util.spec_from_file_location(f"migracao_{caminho.stem}", caminho)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


M0083 = _migracao("0083_justos_exclusao_mes_a_mes.py")
M0084 = _migracao("0084_justos_coleta.py")
ABERTURA = M0083.ABERTURA

DDL = f"""
ALTER TABLE justos_coleta_config
    ADD COLUMN suspensa_por text
        CHECK (suspensa_por IN ('despublicada', 'titular_trocado', 'coleta_desligada')),
    ADD COLUMN meses_pulados jsonb CHECK (jsonb_typeof(meses_pulados) = 'object');

-- Devolve os meses abertos que ficaram de fora: {{"AAAA-MM-DD": motivo}}. Na automática, NULL quer
-- dizer suspensa. Quem chama já conferiu a permissão.
CREATE FUNCTION public.justos_renda_publicar_meses(
    p_tenant uuid, p_usuario uuid, p_id uuid, p_automatica boolean) RETURNS jsonb
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    r public.justos_renda_importacoes%ROWTYPE;
    v_meses date[];
    v_gravados date[];
    v_puladas jsonb;
    v_antes jsonb;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('justos:' || p_tenant, 0));
    SELECT * INTO r FROM public.justos_renda_importacoes
     WHERE id = p_id AND tenant_id = p_tenant;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Posição não encontrada' USING ERRCODE = 'CR404';
    END IF;
    IF p_automatica AND NOT EXISTS (SELECT 1 FROM public.justos_coleta_config c
        WHERE c.tenant_id = p_tenant AND c.titular_id = r.usuario_id
          AND c.ligada AND c.publicar_automatico) THEN
        RETURN NULL;
    END IF;
    IF NOT r.ativa THEN
        RAISE EXCEPTION 'Posição substituída' USING ERRCODE = 'CR409';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.metas_usuarios m WHERE m.tenant_id = p_tenant
        AND m.usuario_id = r.usuario_id AND m.comercial_ativo) THEN
        RAISE EXCEPTION 'Titular não está ativo nas Metas' USING ERRCODE = 'CR409';
    END IF;
    IF coalesce(r.payload->>'state', '') <> 'homologado'
       OR coalesce(r.payload->>'coverage', '') <> 'homologada'
       OR NOT coalesce((r.payload->'blockers') ?& ARRAY[
          'documents', 'unlinked_movements', 'source_absences', 'technical_errors'], false)
       OR EXISTS (SELECT 1 FROM jsonb_each_text(r.payload->'blockers') b
                   WHERE b.value <> '0') THEN
        RAISE EXCEPTION 'Posição em conferência: homologação pendente' USING ERRCODE = 'CR409';
    END IF;
    SELECT array_agg(m::date) INTO v_meses
      FROM generate_series(greatest(date_trunc('month', r.inicio)::date, {ABERTURA})::timestamp,
                           date_trunc('month', r.fim)::timestamp, interval '1 month') m;
    IF v_meses IS NULL THEN
        RAISE EXCEPTION 'Todas as competências da posição estão fechadas nas Metas'
            USING ERRCODE = 'CR409';
    END IF;
    IF p_automatica THEN
        -- Só o mês já publicado para o titular ou o seguinte a um publicado; o resto é do editor.
        v_meses := ARRAY(SELECT m FROM unnest(v_meses) m
            WHERE EXISTS (SELECT 1 FROM public.justos_renda_competencias c
                JOIN public.justos_renda_importacoes i
                  ON i.tenant_id = c.tenant_id AND i.id = c.importacao_id
               WHERE c.tenant_id = p_tenant AND i.usuario_id = r.usuario_id
                 AND c.competencia IN (m, (m - interval '1 month')::date)));
    END IF;
    SELECT coalesce(jsonb_object_agg(x.mes, x.motivo), '{{}}'::jsonb) INTO v_puladas
      FROM (SELECT m AS mes, CASE
              WHEN EXISTS (SELECT 1 FROM public.justos_renda_competencias c
                    JOIN public.justos_renda_importacoes i
                      ON i.tenant_id = c.tenant_id AND i.id = c.importacao_id
                   WHERE c.tenant_id = p_tenant AND c.competencia = m
                     AND i.usuario_id <> r.usuario_id) THEN 'outro_titular'
              WHEN EXISTS (SELECT 1 FROM public.metas_vendas v
                   WHERE v.tenant_id = p_tenant AND v.seguradora_codigo = 'justos'
                     AND date_trunc('month', v.data)::date = m)
                OR EXISTS (SELECT 1 FROM public.metas_acumulados a
                   WHERE a.tenant_id = p_tenant AND a.seguradora_codigo = 'justos'
                     AND date_trunc('month', a.data)::date = m) THEN 'lancamento_manual'
              END AS motivo
              FROM unnest(v_meses) m) x
     WHERE x.motivo IS NOT NULL;
    v_meses := ARRAY(SELECT m FROM unnest(v_meses) m
                      WHERE NOT v_puladas ? m::text ORDER BY m);
    IF cardinality(v_meses) = 0 THEN
        IF p_automatica THEN
            RETURN v_puladas;
        END IF;
        RAISE EXCEPTION 'Nenhum mês pode ser publicado: %', (
            SELECT string_agg(left(p.key, 7) || CASE p.value
                       WHEN 'outro_titular'
                           THEN ' (publicado para outro titular; despublique antes)'
                       ELSE ' (tem lançamento manual)' END, ', ' ORDER BY p.key)
              FROM jsonb_each_text(v_puladas) p) USING ERRCODE = 'CR409';
    END IF;
    SELECT jsonb_object_agg(c.competencia, c.importacao_id) INTO v_antes
      FROM public.justos_renda_competencias c
     WHERE c.tenant_id = p_tenant AND c.competencia = ANY (v_meses) AND c.importacao_id <> p_id;
    WITH gravadas AS (
        INSERT INTO public.justos_renda_competencias AS c
            (tenant_id, competencia, importacao_id, publicado_por)
        SELECT p_tenant, m, p_id, p_usuario FROM unnest(v_meses) m
        ON CONFLICT (tenant_id, competencia) DO UPDATE
           SET importacao_id = EXCLUDED.importacao_id, publicado_em = EXCLUDED.publicado_em,
               publicado_por = EXCLUDED.publicado_por
         WHERE c.importacao_id <> EXCLUDED.importacao_id
        RETURNING c.competencia)
    SELECT array_agg(competencia ORDER BY competencia) INTO v_gravados FROM gravadas;
    IF v_gravados IS NULL THEN
        RETURN v_puladas;  -- já publicada: repetir não audita de novo
    END IF;
    INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, antes, depois)
    VALUES (p_tenant, r.usuario_id,
            CASE WHEN p_automatica THEN 'coleta-justos' ELSE 'editor:' || p_usuario END, v_antes,
            jsonb_build_object('justos_publicada',
                jsonb_build_object('importacao', p_id, 'competencias', to_jsonb(v_gravados),
                                   'puladas', v_puladas)));
    RETURN v_puladas;
END $$;
REVOKE ALL ON FUNCTION public.justos_renda_publicar_meses(uuid, uuid, uuid, boolean)
    FROM PUBLIC, crm_app, crm_auth, crm_publico;

CREATE OR REPLACE FUNCTION public.justos_renda_publicar(p_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_puladas jsonb;
    c public.justos_coleta_config%ROWTYPE;
BEGIN
    IF NOT coalesce(public.app_current_editor_metas(), false) THEN
        RAISE EXCEPTION 'Exige editor de metas' USING ERRCODE = 'CR403';
    END IF;
    v_puladas := public.justos_renda_publicar_meses(v_tenant, v_usuario, p_id, false);
    -- Publicar a posição do portal do titular configurado, com a coleta ligada, liga a automática.
    SELECT f.* INTO c FROM public.justos_coleta_config f
      JOIN public.justos_renda_importacoes i
        ON i.tenant_id = f.tenant_id AND i.usuario_id = f.titular_id
     WHERE f.tenant_id = v_tenant AND f.ligada AND i.id = p_id AND i.origem = 'portal';
    IF FOUND THEN
        UPDATE public.justos_coleta_config
           SET publicar_automatico = true, suspensa_por = NULL, meses_pulados = v_puladas
         WHERE tenant_id = v_tenant;
        IF NOT c.publicar_automatico THEN
            INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, antes, depois)
            VALUES (v_tenant, c.titular_id, 'editor:' || v_usuario,
                    jsonb_build_object('justos_automatica', false),
                    jsonb_build_object('justos_automatica', true));
        END IF;
    END IF;
    RETURN v_puladas;
END $$;

CREATE OR REPLACE FUNCTION public.justos_renda_despublicar(p_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_titular uuid;
    v_meses date[];
BEGIN
    IF NOT coalesce(public.app_current_editor_metas(), false) THEN
        RAISE EXCEPTION 'Exige editor de metas' USING ERRCODE = 'CR403';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('justos:' || v_tenant, 0));
    SELECT usuario_id INTO v_titular FROM public.justos_renda_importacoes
     WHERE id = p_id AND tenant_id = v_tenant;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Posição não encontrada' USING ERRCODE = 'CR404';
    END IF;
    WITH apagadas AS (
        DELETE FROM public.justos_renda_competencias
         WHERE tenant_id = v_tenant AND importacao_id = p_id AND competencia >= {ABERTURA}
        RETURNING competencia)
    SELECT array_agg(competencia ORDER BY competencia) INTO v_meses FROM apagadas;
    IF v_meses IS NULL THEN
        RAISE EXCEPTION 'A posição não está publicada em competência aberta'
            USING ERRCODE = 'CR409';
    END IF;
    INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, depois)
    VALUES (v_tenant, v_titular, 'editor:' || v_usuario,
            jsonb_build_object('justos_despublicada',
                jsonb_build_object('importacao', p_id, 'competencias', to_jsonb(v_meses))));
    -- Despublicar um titular anterior, para liberar o mês, não suspende a do atual.
    UPDATE public.justos_coleta_config
       SET publicar_automatico = false, suspensa_por = 'despublicada', meses_pulados = NULL
     WHERE tenant_id = v_tenant AND titular_id = v_titular AND publicar_automatico;
    IF FOUND THEN
        INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, antes, depois)
        VALUES (v_tenant, v_titular, 'editor:' || v_usuario,
                jsonb_build_object('justos_automatica', true),
                jsonb_build_object('justos_automatica', false));
    END IF;
END $$;

CREATE OR REPLACE FUNCTION public.justos_coleta_configurar(p_titular uuid, p_ligada boolean)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    a public.justos_coleta_config%ROWTYPE;
    v_antes jsonb;
BEGIN
    IF NOT coalesce(public.app_current_editor_metas(), false) THEN
        RAISE EXCEPTION 'Exige editor de metas' USING ERRCODE = 'CR403';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('justos:' || v_tenant, 0));
    SELECT * INTO a FROM public.justos_coleta_config WHERE tenant_id = v_tenant;
    IF FOUND THEN
        IF a.titular_id = p_titular AND a.ligada = p_ligada THEN
            RETURN;  -- nada mudou: não audita
        END IF;
        v_antes := jsonb_build_object('justos_coleta',
            jsonb_build_object('titular', a.titular_id, 'ligada', a.ligada));
    END IF;
    -- Desligar com o mesmo titular vale mesmo depois de ele sair das Metas.
    IF (p_ligada OR a.titular_id IS DISTINCT FROM p_titular)
       AND NOT EXISTS (SELECT 1 FROM public.metas_usuarios m WHERE m.tenant_id = v_tenant
            AND m.usuario_id = p_titular AND m.comercial_ativo) THEN
        RAISE EXCEPTION 'O titular precisa ser um comercial ativo nas Metas'
            USING ERRCODE = 'CR422';
    END IF;
    -- Qualquer mudança aqui (titular, desligar ou religar) deixa a automática suspensa.
    INSERT INTO public.justos_coleta_config AS c (tenant_id, titular_id, ligada, atualizado_por)
    VALUES (v_tenant, p_titular, p_ligada, v_usuario)
    ON CONFLICT (tenant_id) DO UPDATE
       SET titular_id = EXCLUDED.titular_id, ligada = EXCLUDED.ligada,
           atualizado_por = EXCLUDED.atualizado_por, atualizado_em = clock_timestamp(),
           publicar_automatico = false, meses_pulados = NULL,
           suspensa_por = CASE WHEN c.titular_id <> EXCLUDED.titular_id THEN 'titular_trocado'
                               WHEN c.publicar_automatico THEN 'coleta_desligada'
                               ELSE c.suspensa_por END;
    IF a.titular_id IS DISTINCT FROM p_titular THEN
        -- O resultado guardado era do titular anterior: o novo recebe uma coleta ainda hoje.
        UPDATE public.justos_coleta_config
           SET ultima_coleta_em = NULL, ultima_tentativa_em = NULL, tentativas_dia = 0,
               falha = NULL, pendencias = NULL
         WHERE tenant_id = v_tenant;
    END IF;
    INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, antes, depois)
    VALUES (v_tenant, p_titular, 'editor:' || v_usuario, v_antes,
            jsonb_build_object('justos_coleta',
                jsonb_build_object('titular', p_titular, 'ligada', p_ligada)));
END $$;
"""


def upgrade() -> None:
    op.execute(DDL)


def _anterior(ddl: str, nome: str) -> str:
    inicio = ddl.index(f"CREATE FUNCTION public.{nome}(")
    return ddl[inicio : ddl.index("END $$;", inicio) + len("END $$;")].replace(
        "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1
    )


def downgrade() -> None:
    op.execute(
        _anterior(M0083.DDL, "justos_renda_publicar")
        + _anterior(M0083.ANTERIOR.DDL, "justos_renda_despublicar")
        + _anterior(M0084.DDL, "justos_coleta_configurar")
        + """
    DROP FUNCTION public.justos_renda_publicar_meses(uuid, uuid, uuid, boolean);
    UPDATE justos_coleta_config SET publicar_automatico = false;
    ALTER TABLE justos_coleta_config DROP COLUMN suspensa_por, DROP COLUMN meses_pulados;
    """
    )
