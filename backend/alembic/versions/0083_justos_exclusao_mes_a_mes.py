"""Justos: excluir lançamento manual em mês aberto e publicar mês a mês (spec 045, #430)

Revision ID: 0083
Revises: 0082
Create Date: 2026-12-22

- justos_manual_excluir: o editor apaga venda ou acumulado manual Justos de qualquer comercial do
  tenant, só em competência aberta e só se data e valor ainda forem os que ele viu, com o registro
  antigo em auditoria_metas. O crm_app continua sem DELETE nas duas tabelas.
- justos_renda_publicar: grava os meses abertos sem conflito e devolve os que pulou, com o motivo.
- A descida devolve a função de publicar da 0082, lida do próprio arquivo dela.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

from alembic import op

revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None


def _migracao_0082() -> ModuleType:
    caminho = Path(__file__).with_name("0082_renda_justos.py")
    spec = importlib.util.spec_from_file_location("migracao_0082", caminho)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


ANTERIOR = _migracao_0082()
ABERTURA = ANTERIOR.ABERTURA

PERMISSOES_PUBLICAR = """
REVOKE ALL ON FUNCTION public.justos_renda_publicar(uuid)
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT EXECUTE ON FUNCTION public.justos_renda_publicar(uuid) TO crm_app;
"""

DDL = f"""
DROP FUNCTION public.justos_renda_publicar(uuid);
-- Devolve os meses abertos que ficaram de fora: {{"AAAA-MM-DD": motivo}}.
CREATE FUNCTION public.justos_renda_publicar(p_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    r public.justos_renda_importacoes%ROWTYPE;
    v_meses date[];
    v_gravados date[];
    v_puladas jsonb;
    v_antes jsonb;
BEGIN
    IF NOT coalesce(public.app_current_editor_metas(), false) THEN
        RAISE EXCEPTION 'Exige editor de metas' USING ERRCODE = 'CR403';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('justos:' || v_tenant, 0));
    SELECT * INTO r FROM public.justos_renda_importacoes
     WHERE id = p_id AND tenant_id = v_tenant;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Posição não encontrada' USING ERRCODE = 'CR404';
    END IF;
    IF NOT r.ativa THEN
        RAISE EXCEPTION 'Posição substituída' USING ERRCODE = 'CR409';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.metas_usuarios m WHERE m.tenant_id = v_tenant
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
    SELECT coalesce(jsonb_object_agg(x.mes, x.motivo), '{{}}'::jsonb) INTO v_puladas
      FROM (SELECT m AS mes, CASE
              WHEN EXISTS (SELECT 1 FROM public.justos_renda_competencias c
                    JOIN public.justos_renda_importacoes i
                      ON i.tenant_id = c.tenant_id AND i.id = c.importacao_id
                   WHERE c.tenant_id = v_tenant AND c.competencia = m
                     AND i.usuario_id <> r.usuario_id) THEN 'outro_titular'
              WHEN EXISTS (SELECT 1 FROM public.metas_vendas v
                   WHERE v.tenant_id = v_tenant AND v.seguradora_codigo = 'justos'
                     AND date_trunc('month', v.data)::date = m)
                OR EXISTS (SELECT 1 FROM public.metas_acumulados a
                   WHERE a.tenant_id = v_tenant AND a.seguradora_codigo = 'justos'
                     AND date_trunc('month', a.data)::date = m) THEN 'lancamento_manual'
              END AS motivo
              FROM unnest(v_meses) m) x
     WHERE x.motivo IS NOT NULL;
    v_meses := ARRAY(SELECT m FROM unnest(v_meses) m
                      WHERE NOT v_puladas ? m::text ORDER BY m);
    IF cardinality(v_meses) = 0 THEN
        RAISE EXCEPTION 'Nenhum mês pode ser publicado: %', (
            SELECT string_agg(left(p.key, 7) || CASE p.value
                       WHEN 'outro_titular'
                           THEN ' (publicado para outro titular; despublique antes)'
                       ELSE ' (tem lançamento manual)' END, ', ' ORDER BY p.key)
              FROM jsonb_each_text(v_puladas) p) USING ERRCODE = 'CR409';
    END IF;
    SELECT jsonb_object_agg(c.competencia, c.importacao_id) INTO v_antes
      FROM public.justos_renda_competencias c
     WHERE c.tenant_id = v_tenant AND c.competencia = ANY (v_meses) AND c.importacao_id <> p_id;
    WITH gravadas AS (
        INSERT INTO public.justos_renda_competencias AS c
            (tenant_id, competencia, importacao_id, publicado_por)
        SELECT v_tenant, m, p_id, v_usuario FROM unnest(v_meses) m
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
    VALUES (v_tenant, r.usuario_id, 'editor:' || v_usuario, v_antes,
            jsonb_build_object('justos_publicada',
                jsonb_build_object('importacao', p_id, 'competencias', to_jsonb(v_gravados),
                                   'puladas', v_puladas)));
    RETURN v_puladas;
END $$;
{PERMISSOES_PUBLICAR}

-- Quem chama pela API já trouxe as travas de venda e competência (importar.py); a do tenant vem
-- por último, como no gatilho justos_renda_sem_mistura.
CREATE FUNCTION public.justos_manual_excluir(
    p_tipo text, p_id uuid, p_data date, p_valor bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_antes jsonb;
    v_valor bigint;
BEGIN
    IF NOT coalesce(public.app_current_editor_metas(), false) THEN
        RAISE EXCEPTION 'Exige editor de metas' USING ERRCODE = 'CR403';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('justos:' || v_tenant, 0));
    IF p_tipo = 'venda' THEN
        SELECT to_jsonb(v), v.valor INTO v_antes, v_valor FROM public.metas_vendas v
         WHERE v.id = p_id AND v.tenant_id = v_tenant AND v.seguradora_codigo = 'justos'
           FOR UPDATE;
    ELSIF p_tipo = 'acumulado' THEN
        SELECT to_jsonb(a), (SELECT coalesce(sum(p.value::numeric), 0)::bigint
                               FROM jsonb_each_text(a.produtos) p)
          INTO v_antes, v_valor FROM public.metas_acumulados a
         WHERE a.id = p_id AND a.tenant_id = v_tenant AND a.seguradora_codigo = 'justos'
           FOR UPDATE;
    END IF;
    IF v_antes IS NULL THEN
        RAISE EXCEPTION 'Lançamento manual Justos não encontrado' USING ERRCODE = 'CR404';
    END IF;
    IF (v_antes->>'data')::date < {ABERTURA} THEN
        RAISE EXCEPTION 'Competência fechada' USING ERRCODE = 'CR409';
    END IF;
    IF (v_antes->>'data')::date IS DISTINCT FROM p_data OR v_valor IS DISTINCT FROM p_valor THEN
        RAISE EXCEPTION 'O lançamento mudou; confira de novo' USING ERRCODE = 'CR409';
    END IF;
    IF p_tipo = 'venda' THEN
        DELETE FROM public.metas_vendas WHERE id = p_id AND tenant_id = v_tenant;
    ELSE
        DELETE FROM public.metas_acumulados WHERE id = p_id AND tenant_id = v_tenant;
    END IF;
    INSERT INTO public.auditoria_metas (tenant_id, alvo_id, operador, antes, depois)
    VALUES (v_tenant, (v_antes->>'usuario_id')::uuid, 'editor:' || v_usuario, v_antes,
            jsonb_build_object('justos_manual_excluido',
                jsonb_build_object('tipo', p_tipo, 'id', p_id)));
END $$;
REVOKE ALL ON FUNCTION public.justos_manual_excluir(text, uuid, date, bigint)
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT EXECUTE ON FUNCTION public.justos_manual_excluir(text, uuid, date, bigint) TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    inicio = ANTERIOR.DDL.index("CREATE FUNCTION public.justos_renda_publicar")
    fim = ANTERIOR.DDL.index("CREATE FUNCTION public.justos_renda_despublicar")
    op.execute(
        "DROP FUNCTION public.justos_manual_excluir(text, uuid, date, bigint);"
        " DROP FUNCTION public.justos_renda_publicar(uuid);"
        + ANTERIOR.DDL[inicio:fim]
        + PERMISSOES_PUBLICAR
    )
