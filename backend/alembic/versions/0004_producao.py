"""produção Bradesco: importações (prévia/ativo), produção por corretor, prêmio aceito e RLS

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-30

Spec 007. Mesmo padrão da 0003: identidade só por app_current_usuario()/app_current_papel()
(sessão validada), FORCE RLS com política extra TO crm_owner para as funções SECURITY DEFINER,
grants por coluna e EXECUTE mínimo.

Leitura operacional (comercial) só de importações 'ativo' e só de corretores visíveis pela
política de corretores; gestor e administrativo leem também prévias, histórico, não vinculados
e producao_grupo. crm_app grava só linhas de prévia (INSERT); corretor_id, situação e limpeza
só pelas funções. premio_aceito_parcelas (segurado) sem SELECT para crm_app: só por
producao_parcelas_ler, auditada. producao_anonimizar_vencidos só para crm_owner (CLI).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Ordem de criação; o downgrade derruba na ordem inversa.
TABELAS = (
    "importacoes_producao",
    "producao_grupo",
    "producao_corretor",
    "premio_aceito_parcelas",
    "premio_aceito_corretor",
    "vinculos_producao",
    "auditoria_producao",
    "ramos_internos",
)

# Erros de negócio: CR404 -> 404, CR409 -> 409, CR422 -> 422, 42501 -> 403 (app/auth/deps.py).

FUNCOES_BASE = """
-- Chave do nome (Mapa/BI cortam em 32): sem acento, maiúsculas, espaços colapsados, 32 chars.
CREATE FUNCTION public.producao_chave(p text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT nullif(btrim(left(regexp_replace(upper(translate(btrim(p),
        'áàâãäéèêëíìîïóòôõöúùûüçñÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑ',
        'aaaaaeeeeiiiiooooouuuucnAAAAAEEEEIIIIOOOOOUUUUCN')), '\\s+', ' ', 'g'), 32)), '')
$$;

-- resumo->'total_confere': 'nao_aplicavel' (PA) ou objeto (aninhado) de booleanos por
-- período/produto; confere só com ao menos um true e nenhum false/não booleano.
CREATE FUNCTION public.producao_total_confere(p jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT CASE jsonb_typeof(p)
        WHEN 'string' THEN p #>> '{}' = 'nao_aplicavel'
        WHEN 'object' THEN jsonb_path_exists(p, 'strict $.** ? (@ == true)')
            AND NOT jsonb_path_exists(p,
                'strict $.** ? ((@.type() != "object" && @.type() != "boolean") || @ == false)')
        ELSE false END
$$;
"""

FUNCOES = """
CREATE FUNCTION public.producao_exige_gestao() RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.app_current_usuario();
BEGIN
    IF v_usuario IS NULL
       OR public.app_current_papel() NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'requer gestor ou administrativo' USING ERRCODE = '42501';
    END IF;
    RETURN v_usuario;
END;
$$;

-- Trava a prévia do tenant da sessão; p_valida exige que não tenha expirado.
CREATE FUNCTION public.producao_travar_previa(p_importacao uuid, p_valida boolean)
RETURNS public.importacoes_producao
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_imp public.importacoes_producao;
BEGIN
    SELECT * INTO v_imp FROM public.importacoes_producao i
     WHERE i.tenant_id = public.app_current_tenant() AND i.id = p_importacao
       FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'importação não encontrada' USING ERRCODE = 'CR404';
    END IF;
    IF v_imp.situacao <> 'previa' THEN
        RAISE EXCEPTION 'importação não é prévia' USING ERRCODE = 'CR409';
    END IF;
    IF p_valida AND v_imp.expira_em <= now() THEN
        RAISE EXCEPTION 'prévia expirada' USING ERRCODE = 'CR409';
    END IF;
    RETURN v_imp;
END;
$$;

CREATE FUNCTION public.producao_apagar_linhas(p_importacoes uuid[]) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DELETE FROM public.producao_grupo WHERE importacao_id = ANY (p_importacoes);
    DELETE FROM public.producao_corretor WHERE importacao_id = ANY (p_importacoes);
    DELETE FROM public.premio_aceito_corretor WHERE importacao_id = ANY (p_importacoes);
    DELETE FROM public.premio_aceito_parcelas WHERE importacao_id = ANY (p_importacoes);
$$;

-- Depois de gravar as linhas da prévia: liga PA por documento e gera o resumo sem dado
-- pessoal; liga Mapa/BI pela união de candidatos + de-para (regra 9). Devolve as ocorrências
-- não vinculadas (motivo: sem_candidato, ambiguo, depara_em_conflito, chave_repetida,
-- documento_fora_da_carteira). Idempotente: pode rodar de novo na mesma prévia.
CREATE FUNCTION public.producao_preparar_previa(p_importacao uuid)
RETURNS TABLE (linha_origem integer, chave_origem text, documento text,
               motivo text, candidatos uuid[])
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_imp public.importacoes_producao;
    v_linha integer;
    v_chave text;
    v_repetida boolean;
    v_cands uuid[];
    v_depara uuid;
    v_escolhido uuid;
    v_motivo text;
BEGIN
    PERFORM public.producao_exige_gestao();
    v_imp := public.producao_travar_previa(p_importacao, true);

    IF v_imp.fonte = 'premio_aceito_xls' THEN
        UPDATE public.premio_aceito_parcelas p
           SET corretor_id = (SELECT c.id FROM public.corretores c
                               WHERE c.tenant_id = v_tenant
                                 AND c.documento = p.documento_corretor)
         WHERE p.tenant_id = v_tenant AND p.importacao_id = p_importacao;
        DELETE FROM public.premio_aceito_corretor r
         WHERE r.tenant_id = v_tenant AND r.importacao_id = p_importacao;
        INSERT INTO public.premio_aceito_corretor (
            tenant_id, importacao_id, corretor_id, documento_corretor, competencia, produto,
            premio, parcelas, apolices
        )
        SELECT v_tenant, p_importacao, x.corretor_id, x.documento_corretor, x.competencia,
               x.produto, sum(x.premio), count(*), count(DISTINCT x.apolice)
          FROM (
            SELECT p.corretor_id, p.documento_corretor, p.competencia, p.premio, p.apolice,
                   CASE WHEN upper(btrim(p.ramo)) = 'AUT' THEN 'auto'::public.produto_producao
                        ELSE coalesce(
                            (SELECT ri.produto FROM public.ramos_internos ri
                              WHERE ri.tenant_id = v_tenant
                                AND ri.codigo = CASE WHEN p.ramo_interno ~ '^\\d{1,9}$'
                                                     THEN p.ramo_interno::integer END),
                            're_sem_classificacao') END AS produto
              FROM public.premio_aceito_parcelas p
             WHERE p.tenant_id = v_tenant AND p.importacao_id = p_importacao
          ) x
         GROUP BY x.corretor_id, x.documento_corretor, x.competencia, x.produto;
        RETURN QUERY
        SELECT min(p.linha_origem), NULL::text, p.documento_corretor,
               'documento_fora_da_carteira'::text, ARRAY[]::uuid[]
          FROM public.premio_aceito_parcelas p
         WHERE p.tenant_id = v_tenant AND p.importacao_id = p_importacao
           AND p.corretor_id IS NULL
         GROUP BY p.documento_corretor
         ORDER BY 1;
        RETURN;
    END IF;

    FOR v_linha, v_chave, v_repetida IN
        SELECT pc.linha_origem, min(pc.chave_origem),
               bool_or(EXISTS (
                   SELECT 1 FROM public.producao_corretor o
                    WHERE o.importacao_id = p_importacao AND o.chave_origem = pc.chave_origem
                      AND o.produto = pc.produto AND o.periodo = pc.periodo
                      AND o.linha_origem <> pc.linha_origem))
          FROM public.producao_corretor pc
         WHERE pc.tenant_id = v_tenant AND pc.importacao_id = p_importacao
         GROUP BY pc.linha_origem
         ORDER BY pc.linha_origem
    LOOP
        v_cands := ARRAY(
            SELECT c.id FROM public.corretores c
             WHERE c.tenant_id = v_tenant AND c.anonimizado_em IS NULL
               AND (public.producao_chave(c.nome) = v_chave
                    OR c.documento IN (
                        SELECT pp.documento_corretor
                          FROM public.premio_aceito_parcelas pp
                          JOIN public.importacoes_producao i
                            ON i.tenant_id = pp.tenant_id AND i.id = pp.importacao_id
                         WHERE pp.tenant_id = v_tenant
                           AND i.situacao IN ('ativo', 'substituido')
                           AND public.producao_chave(pp.nome_corretor) = v_chave))
             ORDER BY c.id);
        SELECT v.corretor_id INTO v_depara FROM public.vinculos_producao v
         WHERE v.tenant_id = v_tenant AND v.chave_origem = v_chave;
        v_escolhido := NULL;
        v_motivo := NULL;
        IF v_repetida THEN
            v_motivo := 'chave_repetida';  -- cada ocorrência é escolhida à mão (regra 9.4)
        ELSIF v_depara IS NOT NULL THEN
            IF cardinality(v_cands) = 0 OR v_depara = ANY (v_cands) THEN
                v_escolhido := v_depara;
            ELSE
                v_motivo := 'depara_em_conflito';
            END IF;
        ELSIF cardinality(v_cands) = 1 THEN
            v_escolhido := v_cands[1];
        ELSIF cardinality(v_cands) = 0 THEN
            v_motivo := 'sem_candidato';
        ELSE
            v_motivo := 'ambiguo';
        END IF;
        UPDATE public.producao_corretor pc SET corretor_id = v_escolhido
         WHERE pc.tenant_id = v_tenant AND pc.importacao_id = p_importacao
           AND pc.linha_origem = v_linha;
        IF v_motivo IS NOT NULL THEN
            linha_origem := v_linha;
            chave_origem := v_chave;
            documento := NULL;
            motivo := v_motivo;
            candidatos := v_cands;
            RETURN NEXT;
        END IF;
    END LOOP;
END;
$$;

-- Publicação atômica (regra 4.2). p_referencia: só quando a prévia não tem data (BI);
-- p_vinculos: [{"linha_origem": int, "corretor_id": uuid}] escolhidos na prévia (grava o
-- de-para quando a chave é única no lote). Devolve o ativo substituído (ou NULL).
CREATE FUNCTION public.producao_publicar(
    p_importacao uuid, p_substitui_esperado uuid, p_forcar_motivo text,
    p_referencia date DEFAULT NULL, p_vinculos jsonb DEFAULT '[]'
) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.producao_exige_gestao();
    v_tenant uuid := public.app_current_tenant();
    v_imp public.importacoes_producao;
    v_ref date;
    v_atual uuid;
    v_motivo text;
    v_vinc jsonb;
    v_linha integer;
    v_corretor uuid;
    v_chave text;
BEGIN
    v_imp := public.producao_travar_previa(p_importacao, true);
    IF p_referencia IS NOT NULL AND v_imp.referencia IS NOT NULL
       AND p_referencia <> v_imp.referencia THEN
        RAISE EXCEPTION 'referência diferente da prévia' USING ERRCODE = 'CR422';
    END IF;
    v_ref := coalesce(v_imp.referencia, p_referencia);
    IF v_ref IS NULL THEN
        RAISE EXCEPTION 'referência obrigatória' USING ERRCODE = 'CR422';
    END IF;
    IF v_imp.fonte = 'premio_aceito_xls' AND v_ref <> date_trunc('month', v_ref)::date THEN
        RAISE EXCEPTION 'competência deve ser o 1º dia do mês' USING ERRCODE = 'CR422';
    END IF;
    IF (v_imp.resumo ->> 'estrutura_completa') IS DISTINCT FROM 'true' THEN
        RAISE EXCEPTION 'lote estruturalmente incompleto' USING ERRCODE = 'CR422';
    END IF;
    IF NOT public.producao_total_confere(v_imp.resumo -> 'total_confere') THEN
        v_motivo := nullif(btrim(p_forcar_motivo), '');
        IF v_motivo IS NULL OR char_length(v_motivo) < 10 THEN
            RAISE EXCEPTION 'total não confere' USING ERRCODE = 'CR409';
        END IF;
    END IF;
    -- prévia antiga: o ativo informado tem de ser o que a prévia viu
    IF v_imp.referencia IS NOT NULL
       AND p_substitui_esperado IS DISTINCT FROM v_imp.substitui_esperado THEN
        RAISE EXCEPTION 'a produção mudou desde a prévia' USING ERRCODE = 'CR409';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(
        'producao:' || v_tenant::text || ':' || v_imp.fonte::text || ':' || v_ref::text, 0));
    SELECT i.id INTO v_atual FROM public.importacoes_producao i
     WHERE i.tenant_id = v_tenant AND i.fonte = v_imp.fonte AND i.referencia = v_ref
       AND i.situacao = 'ativo';
    IF v_atual IS DISTINCT FROM p_substitui_esperado THEN
        RAISE EXCEPTION 'a produção mudou desde a prévia' USING ERRCODE = 'CR409';
    END IF;

    IF jsonb_typeof(coalesce(p_vinculos, '[]')) <> 'array' THEN
        RAISE EXCEPTION 'vínculos inválidos' USING ERRCODE = 'CR422';
    END IF;
    IF v_imp.fonte = 'premio_aceito_xls' THEN
        IF jsonb_array_length(coalesce(p_vinculos, '[]')) > 0 THEN
            RAISE EXCEPTION 'Prêmio Aceito vincula pelo documento do corretor'
                USING ERRCODE = 'CR422';
        END IF;
        IF v_imp.referencia IS NULL THEN
            UPDATE public.premio_aceito_parcelas
               SET competencia = v_ref,
                   segurado_nome = CASE WHEN v_ref > (current_date - interval '5 years')::date
                                       THEN segurado_nome END
             WHERE tenant_id = v_tenant AND importacao_id = p_importacao;
            UPDATE public.premio_aceito_corretor
               SET competencia = v_ref
             WHERE tenant_id = v_tenant AND importacao_id = p_importacao;
        END IF;
    END IF;
    FOR v_vinc IN SELECT value FROM jsonb_array_elements(coalesce(p_vinculos, '[]')) LOOP
        BEGIN
            v_linha := (v_vinc ->> 'linha_origem')::integer;
            v_corretor := (v_vinc ->> 'corretor_id')::uuid;
        EXCEPTION WHEN invalid_text_representation OR numeric_value_out_of_range THEN
            RAISE EXCEPTION 'vínculos inválidos' USING ERRCODE = 'CR422';
        END;
        IF v_linha IS NULL OR v_corretor IS NULL THEN
            RAISE EXCEPTION 'vínculos inválidos' USING ERRCODE = 'CR422';
        END IF;
        PERFORM 1 FROM public.corretores c
         WHERE c.tenant_id = v_tenant AND c.id = v_corretor AND c.anonimizado_em IS NULL;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'corretor não encontrado' USING ERRCODE = 'CR404';
        END IF;
        UPDATE public.producao_corretor pc SET corretor_id = v_corretor
         WHERE pc.tenant_id = v_tenant AND pc.importacao_id = p_importacao
           AND pc.linha_origem = v_linha;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'linha inexistente na prévia' USING ERRCODE = 'CR422';
        END IF;
        SELECT min(pc.chave_origem) INTO v_chave FROM public.producao_corretor pc
         WHERE pc.importacao_id = p_importacao AND pc.linha_origem = v_linha;
        IF (SELECT count(DISTINCT pc.linha_origem) FROM public.producao_corretor pc
             WHERE pc.importacao_id = p_importacao AND pc.chave_origem = v_chave) = 1 THEN
            INSERT INTO public.vinculos_producao AS v (tenant_id, chave_origem, corretor_id,
                                                      criado_por)
            VALUES (v_tenant, v_chave, v_corretor, v_usuario)
            ON CONFLICT (tenant_id, chave_origem) DO UPDATE
               SET corretor_id = EXCLUDED.corretor_id, criado_por = EXCLUDED.criado_por,
                   criado_em = now();
        END IF;
        INSERT INTO public.auditoria_producao (tenant_id, usuario_id, acao, alvo, detalhe)
        VALUES (v_tenant, v_usuario, 'vincular', p_importacao, jsonb_build_object(
            'chave_origem', v_chave, 'linha_origem', v_linha, 'corretor_novo', v_corretor,
            'escopo', 'previa'));
    END LOOP;

    IF v_atual IS NOT NULL THEN
        UPDATE public.importacoes_producao i
           SET situacao = 'substituido', substituido_por = p_importacao
         WHERE i.tenant_id = v_tenant AND i.id = v_atual;
    END IF;
    UPDATE public.importacoes_producao i
       SET situacao = 'ativo', referencia = v_ref, confirmado_em = now(),
           forcar_motivo = v_motivo
     WHERE i.tenant_id = v_tenant AND i.id = p_importacao;
    INSERT INTO public.auditoria_producao (tenant_id, usuario_id, acao, alvo, detalhe)
    VALUES (v_tenant, v_usuario, CASE WHEN v_motivo IS NULL THEN 'publicar' ELSE 'forcar' END,
            p_importacao, jsonb_build_object('fonte', v_imp.fonte, 'referencia', v_ref,
                                             'substituiu', v_atual, 'motivo', v_motivo));
    RETURN v_atual;
END;
$$;

-- Descarta uma prévia (mesmo expirada): apaga as linhas na hora, guarda os metadados.
CREATE FUNCTION public.producao_descartar(p_importacao uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.producao_exige_gestao();
BEGIN
    PERFORM public.producao_travar_previa(p_importacao, false);
    PERFORM public.producao_apagar_linhas(ARRAY[p_importacao]);
    UPDATE public.importacoes_producao i SET situacao = 'descartado'
     WHERE i.tenant_id = public.app_current_tenant() AND i.id = p_importacao;
    INSERT INTO public.auditoria_producao (tenant_id, usuario_id, acao, alvo)
    VALUES (public.app_current_tenant(), v_usuario, 'descartar', p_importacao);
END;
$$;

-- Prévias expiradas viram 'descartado' sem linhas (regra 4.5). Pelo app: só o tenant da
-- sessão (gestor/administrativo). Pela CLI (sessão crm_owner): todos os tenants.
CREATE FUNCTION public.producao_limpar_previas() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_todos boolean := session_user = 'crm_owner';
    v_tenant uuid;
    v_ids uuid[];
BEGIN
    IF NOT v_todos THEN
        PERFORM public.producao_exige_gestao();
        v_tenant := public.app_current_tenant();
    END IF;
    SELECT coalesce(array_agg(x.id), '{}') INTO v_ids FROM (
        SELECT i.id FROM public.importacoes_producao i
         WHERE (v_todos OR i.tenant_id = v_tenant)
           AND ((i.situacao = 'previa' AND i.expira_em <= now())
                OR (i.situacao = 'descartado' AND (
                    EXISTS (SELECT 1 FROM public.producao_corretor l
                             WHERE l.importacao_id = i.id)
                    OR EXISTS (SELECT 1 FROM public.producao_grupo l
                                WHERE l.importacao_id = i.id)
                    OR EXISTS (SELECT 1 FROM public.premio_aceito_parcelas l
                                WHERE l.importacao_id = i.id))))
         ORDER BY i.id
           FOR UPDATE
    ) x;
    PERFORM public.producao_apagar_linhas(v_ids);
    UPDATE public.importacoes_producao i SET situacao = 'descartado'
     WHERE i.id = ANY (v_ids) AND i.situacao = 'previa';
    RETURN cardinality(v_ids);
END;
$$;

-- De-para nome -> corretor e remapeamento só das importações listadas (regra 9.6).
CREATE FUNCTION public.producao_vincular(p_chave text, p_corretor uuid, p_importacoes uuid[])
RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.producao_exige_gestao();
    v_tenant uuid := public.app_current_tenant();
    v_importacoes uuid[] := coalesce(p_importacoes, '{}');
    v_anterior uuid;
    v_antes uuid[];
    v_linhas integer;
BEGIN
    IF p_chave IS NULL OR p_chave IS DISTINCT FROM public.producao_chave(p_chave) THEN
        RAISE EXCEPTION 'chave inválida' USING ERRCODE = 'CR422';
    END IF;
    PERFORM 1 FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.id = p_corretor AND c.anonimizado_em IS NULL;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'corretor não encontrado' USING ERRCODE = 'CR404';
    END IF;
    IF (SELECT count(*) FROM public.importacoes_producao i
         WHERE i.tenant_id = v_tenant AND i.id = ANY (v_importacoes)
           AND i.situacao <> 'descartado')
       <> cardinality(ARRAY(SELECT DISTINCT unnest(v_importacoes))) THEN
        RAISE EXCEPTION 'importação não encontrada' USING ERRCODE = 'CR404';
    END IF;
    SELECT v.corretor_id INTO v_anterior FROM public.vinculos_producao v
     WHERE v.tenant_id = v_tenant AND v.chave_origem = p_chave FOR UPDATE;
    INSERT INTO public.vinculos_producao AS v (tenant_id, chave_origem, corretor_id, criado_por)
    VALUES (v_tenant, p_chave, p_corretor, v_usuario)
    ON CONFLICT (tenant_id, chave_origem) DO UPDATE
       SET corretor_id = EXCLUDED.corretor_id, criado_por = EXCLUDED.criado_por,
           criado_em = now();
    SELECT coalesce(array_agg(DISTINCT pc.corretor_id), '{}') INTO v_antes
      FROM public.producao_corretor pc
     WHERE pc.tenant_id = v_tenant AND pc.chave_origem = p_chave
       AND pc.importacao_id = ANY (v_importacoes)
       AND pc.corretor_id IS DISTINCT FROM p_corretor;
    UPDATE public.producao_corretor pc SET corretor_id = p_corretor
     WHERE pc.tenant_id = v_tenant AND pc.chave_origem = p_chave
       AND pc.importacao_id = ANY (v_importacoes)
       AND pc.corretor_id IS DISTINCT FROM p_corretor;
    GET DIAGNOSTICS v_linhas = ROW_COUNT;
    INSERT INTO public.auditoria_producao (tenant_id, usuario_id, acao, alvo, detalhe)
    VALUES (v_tenant, v_usuario, 'vincular', p_corretor, jsonb_build_object(
        'chave_origem', p_chave, 'depara_anterior', v_anterior, 'corretores_anteriores',
        v_antes, 'corretor_novo', p_corretor, 'importacoes', v_importacoes,
        'linhas', v_linhas));
    RETURN v_linhas;
END;
$$;

-- PA pendente: liga parcelas e resumos do documento ao corretor cadastrado depois (9.7).
CREATE FUNCTION public.producao_revincular_documento(p_documento text) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_usuario uuid := public.producao_exige_gestao();
    v_tenant uuid := public.app_current_tenant();
    v_corretor uuid;
    v_parcelas integer;
    v_resumos integer;
BEGIN
    IF p_documento IS NULL OR p_documento !~ '^(\\d{11}|\\d{14})$' THEN
        RAISE EXCEPTION 'documento inválido' USING ERRCODE = 'CR422';
    END IF;
    SELECT c.id INTO v_corretor FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.documento = p_documento AND c.anonimizado_em IS NULL;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'corretor não encontrado' USING ERRCODE = 'CR404';
    END IF;
    UPDATE public.premio_aceito_parcelas p SET corretor_id = v_corretor
     WHERE p.tenant_id = v_tenant AND p.documento_corretor = p_documento
       AND p.corretor_id IS NULL;
    GET DIAGNOSTICS v_parcelas = ROW_COUNT;
    UPDATE public.premio_aceito_corretor r SET corretor_id = v_corretor
     WHERE r.tenant_id = v_tenant AND r.documento_corretor = p_documento
       AND r.corretor_id IS NULL;
    GET DIAGNOSTICS v_resumos = ROW_COUNT;
    INSERT INTO public.auditoria_producao (tenant_id, usuario_id, acao, alvo, detalhe)
    VALUES (v_tenant, v_usuario, 'revincular', v_corretor,
            jsonb_build_object('parcelas', v_parcelas, 'resumos', v_resumos));
    RETURN v_parcelas + v_resumos;
END;
$$;

-- Única leitura do segurado (padrão dados_bancarios_ler): corretor visível (mesma regra de
-- corretores_ver), só importação ativa, no máximo 50 linhas; audita sem o termo de busca.
CREATE FUNCTION public.producao_parcelas_ler(
    p_corretor uuid, p_competencia date, p_busca text, p_limite integer, p_offset integer,
    p_resumo boolean DEFAULT false
)
RETURNS TABLE (
    id bigint, competencia date, sucursal text, ramo text, ramo_interno text, apolice text,
    item text, sub_fatura text, endosso text, endosso_certificado text, proposta text,
    parcela text, premio numeric, segurado_nome text, total bigint,
    apolices bigint, premio_total numeric
)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_busca text := nullif(btrim(p_busca), '');
    v_limite integer := least(greatest(coalesce(p_limite, 50), 1), 50);
    v_offset integer := greatest(coalesce(p_offset, 0), 0);
BEGIN
    IF v_usuario IS NULL OR v_papel NOT IN ('gestor', 'administrativo', 'comercial') THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    PERFORM 1 FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.id = p_corretor
       AND (v_papel IN ('gestor', 'administrativo') OR c.responsavel_id = v_usuario);
    IF NOT FOUND THEN
        RAISE EXCEPTION 'corretor não encontrado' USING ERRCODE = 'CR404';
    END IF;
    INSERT INTO public.auditoria_producao (tenant_id, usuario_id, acao, alvo, detalhe)
    VALUES (v_tenant, v_usuario, 'ler_parcelas', p_corretor,
            jsonb_build_object('competencia', p_competencia, 'com_busca', v_busca IS NOT NULL));
    RETURN QUERY
    WITH filtradas AS (
        SELECT p.*
          FROM public.premio_aceito_parcelas p
          JOIN public.importacoes_producao i
            ON i.tenant_id = p.tenant_id AND i.id = p.importacao_id AND i.situacao = 'ativo'
         WHERE p.tenant_id = v_tenant AND p.corretor_id = p_corretor
           AND (p_competencia IS NULL OR p.competencia = p_competencia)
           AND (v_busca IS NULL
                OR strpos(lower(coalesce(p.segurado_nome, '')), lower(v_busca)) > 0
                OR strpos(coalesce(p.apolice, ''), v_busca) > 0)
    ), resumo AS (
        SELECT count(*) AS total, count(DISTINCT apolice) AS apolices,
               coalesce(sum(premio), 0) AS premio_total FROM filtradas
    )
    SELECT p.id, p.competencia, p.sucursal, p.ramo, p.ramo_interno, p.apolice, p.item,
           p.sub_fatura, p.endosso, p.endosso_certificado, p.proposta, p.parcela,
           p.premio::numeric, p.segurado_nome, r.total, r.apolices, r.premio_total
      FROM resumo r LEFT JOIN LATERAL (
          SELECT * FROM filtradas
           ORDER BY competencia DESC, apolice, linha_origem
           LIMIT v_limite OFFSET v_offset
      ) p ON true
     WHERE p_resumo OR p.id IS NOT NULL
     ORDER BY p.competencia DESC, p.apolice, p.linha_origem;
END;
$$;

-- Retenção (decisão 6): segurado vencido (5 anos após a competência) nem entra.
CREATE FUNCTION public.premio_aceito_parcelas_antes_inserir() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF NEW.competencia <= (current_date - interval '5 years')::date THEN
        NEW.segurado_nome := NULL;
    END IF;
    RETURN NEW;
END;
$$;

-- Retenção: anula segurado_nome vencido em qualquer situação do lote. Só crm_owner (CLI).
CREATE FUNCTION public.producao_anonimizar_vencidos() RETURNS integer
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_total integer;
BEGIN
    WITH alvo AS (
        UPDATE public.premio_aceito_parcelas p SET segurado_nome = NULL
         WHERE p.segurado_nome IS NOT NULL
           AND p.competencia <= (current_date - interval '5 years')::date
        RETURNING p.tenant_id
    ), por_tenant AS (
        SELECT a.tenant_id, count(*) AS n FROM alvo a GROUP BY a.tenant_id
    ), auditado AS (
        INSERT INTO public.auditoria_producao (tenant_id, usuario_id, acao, detalhe)
        SELECT t.tenant_id, NULL, 'anonimizar', jsonb_build_object('linhas', t.n)
          FROM por_tenant t
    )
    SELECT coalesce(sum(t.n), 0) INTO v_total FROM por_tenant t;
    RETURN v_total;
END;
$$;
"""

FUNCOES_APP = (
    "producao_preparar_previa(uuid)",
    "producao_publicar(uuid, uuid, text, date, jsonb)",
    "producao_descartar(uuid)",
    "producao_limpar_previas()",
    "producao_vincular(text, uuid, uuid[])",
    "producao_revincular_documento(text)",
    "producao_parcelas_ler(uuid, date, text, integer, integer, boolean)",
)
FUNCOES_INTERNAS = (
    "producao_exige_gestao()",
    "producao_travar_previa(uuid, boolean)",
    "producao_apagar_linhas(uuid[])",
    "producao_anonimizar_vencidos()",
    "premio_aceito_parcelas_antes_inserir()",
)
# Imutáveis, sem dados (producao_chave alimenta a coluna gerada): executáveis por todos.
FUNCOES_VALIDACAO = ("producao_chave(text)", "producao_total_confere(jsonb)")

# Expressões das políticas: initplan, avaliadas uma vez por consulta.
TENANT = "tenant_id = (SELECT app_current_tenant())"
GESTAO = "(SELECT app_current_papel()) IN ('gestor', 'administrativo')"
INTERNOS = "(SELECT app_current_papel()) IN ('gestor', 'administrativo', 'comercial')"


def importacao(tabela: str, situacao: str) -> str:
    return (
        "EXISTS (SELECT 1 FROM importacoes_producao i"
        f" WHERE i.tenant_id = {tabela}.tenant_id AND i.id = {tabela}.importacao_id"
        f" AND {situacao})"
    )


# Comercial não lê importacoes_producao (resumo traz totais do grupo, arquivo e importado_por):
# só estes metadados das ativas, por esta visão do dono (filtro explícito de tenant e papel).
VISAO_ATIVAS = f"""
CREATE VIEW importacoes_producao_ativas WITH (security_barrier = true) AS
SELECT tenant_id, id, fonte, referencia, situacao, importado_em, confirmado_em
  FROM importacoes_producao
 WHERE {TENANT} AND {INTERNOS} AND situacao = 'ativo'
"""


def ve_linha_de_corretor(tabela: str) -> str:
    """Gestão vê tudo; comercial só ativo e corretor visível pela política de corretores."""
    ativo = (
        "EXISTS (SELECT 1 FROM importacoes_producao_ativas i"
        f" WHERE i.tenant_id = {tabela}.tenant_id AND i.id = {tabela}.importacao_id)"
    )
    return (
        f"{TENANT} AND ({GESTAO} OR ((SELECT app_current_papel()) = 'comercial'"
        f" AND corretor_id IS NOT NULL AND {ativo}"
        " AND EXISTS (SELECT 1 FROM corretores c"
        f" WHERE c.tenant_id = {tabela}.tenant_id AND c.id = {tabela}.corretor_id)))"
    )


def insere_em_previa(tabela: str) -> str:
    previa = "i.situacao = 'previa' AND i.expira_em > now()"
    return f"{TENANT} AND {GESTAO} AND {importacao(tabela, previa)}"


METRICAS = "realizado, objetivo, pct_real_obj, itens, pct_cresc_itens, pct_cresc_real"
# Só combine ocorrências cuja identidade seja inequívoca nos dois snapshots.
_CHAVES_VIGENTES = ("tenant_id", "referencia", "periodo", "produto", "identidade")
_VISAO_METRICAS = ", ".join(
    f"coalesce(m.{campo}, b.{campo}) AS {campo}, "
    f"CASE WHEN m.{campo} IS NOT NULL THEN 'mapa_pdf' "
    f"WHEN b.{campo} IS NOT NULL THEN 'bi_xlsx' END AS fonte_{campo}"
    for campo in METRICAS.split(", ")
)
VISAO_VIGENTE = f"""
CREATE VIEW producao_vigente WITH (security_invoker = true) AS
WITH ocorrencias AS (
    SELECT c.*, i.referencia, i.fonte,
           count(*) OVER (
               PARTITION BY c.importacao_id, c.periodo, c.produto,
                            c.corretor_id, CASE WHEN c.corretor_id IS NULL THEN c.chave_origem END
           ) AS ocorrencias
      FROM producao_corretor c
      JOIN importacoes_producao_ativas i
        ON (i.tenant_id, i.id) = (c.tenant_id, c.importacao_id)
     WHERE i.fonte IN ('mapa_pdf', 'bi_xlsx')
), ambiguas AS (
    SELECT importacao_id, chave_origem
      FROM ocorrencias
     WHERE corretor_id IS NULL
     GROUP BY importacao_id, chave_origem
    HAVING count(DISTINCT linha_origem_corretor) > 1 OR max(ocorrencias) > 1
), identificadas AS (
    SELECT o.*,
           CASE WHEN o.corretor_id IS NOT NULL THEN o.corretor_id::text
                WHEN a.chave_origem IS NOT NULL THEN
                     concat('ocorrencia:', o.fonte, ':', o.chave_origem, ':',
                            coalesce(o.linha_origem_corretor, o.linha_origem))
                ELSE 'nome:' || o.chave_origem END AS identidade
      FROM ocorrencias o LEFT JOIN ambiguas a USING (importacao_id, chave_origem)
)
SELECT {", ".join(f"coalesce(m.{c}, b.{c}) AS {c}" for c in _CHAVES_VIGENTES)},
       coalesce(m.corretor_id, b.corretor_id) AS corretor_id,
       coalesce(m.chave_origem, b.chave_origem) AS chave_origem,
       coalesce(m.nome_origem, b.nome_origem) AS nome_origem,
       coalesce(m.linha_origem, b.linha_origem) AS linha_origem,
       coalesce(m.linha_origem_corretor, b.linha_origem_corretor) AS linha_origem_corretor,
       coalesce(m.fonte, b.fonte)::text AS fonte,
       b.pct_obj_grupo_bi, {_VISAO_METRICAS}
  FROM (SELECT * FROM identificadas WHERE fonte = 'mapa_pdf') m
  FULL JOIN (SELECT * FROM identificadas WHERE fonte = 'bi_xlsx') b
    ON {" AND ".join(f"m.{c} = b.{c}" for c in _CHAVES_VIGENTES)}
   AND m.ocorrencias = 1 AND b.ocorrencias = 1
   AND m.identidade NOT LIKE 'ocorrencia:%'
"""

GRANTS = (
    "GRANT SELECT ON importacoes_producao TO crm_app",
    "GRANT INSERT (tenant_id, fonte, referencia, substitui_esperado, arquivo_nome,"
    " arquivo_sha256, arquivo_bytes, resumo) ON importacoes_producao TO crm_app",
    "GRANT SELECT ON producao_grupo TO crm_app",
    f"GRANT INSERT (tenant_id, importacao_id, produto, periodo, {METRICAS})"
    " ON producao_grupo TO crm_app",
    "GRANT SELECT ON producao_corretor TO crm_app",
    "GRANT INSERT (tenant_id, importacao_id, linha_origem, nome_origem, produto, periodo,"
    f" {METRICAS}, pct_obj_grupo_bi) ON producao_corretor TO crm_app",
    # sem SELECT: segurado só por producao_parcelas_ler; corretor_id só pelas funções
    "GRANT INSERT (tenant_id, importacao_id, linha_origem, competencia, documento_corretor,"
    " bp_corretor, nome_corretor, sucursal, ramo, ramo_interno, apolice, item, sub_fatura,"
    " endosso, endosso_certificado, proposta, parcela, premio, segurado_nome)"
    " ON premio_aceito_parcelas TO crm_app",
    "GRANT SELECT ON premio_aceito_corretor TO crm_app",
    "GRANT SELECT ON vinculos_producao TO crm_app",
    "GRANT SELECT, INSERT (tenant_id, codigo, produto), UPDATE (produto)"
    " ON ramos_internos TO crm_app",
)


def upgrade() -> None:
    op.execute(
        "CREATE TYPE fonte_producao AS ENUM ('mapa_pdf', 'bi_xlsx', 'premio_aceito_xls',"
        " 'api_bradesco')"
    )
    op.execute(
        "CREATE TYPE situacao_importacao AS ENUM ('previa', 'ativo', 'substituido', 'descartado')"
    )
    op.execute(
        "CREATE TYPE produto_producao AS ENUM ('auto', 'residencial', 'demais_re', 'total',"
        " 're_sem_classificacao')"
    )
    op.execute("CREATE TYPE periodo_producao AS ENUM ('mes', 'ano')")
    op.execute(FUNCOES_BASE)
    op.execute(
        """
        CREATE TABLE importacoes_producao (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES inquilinos (id),
            fonte fonte_producao NOT NULL,
            referencia date,
            situacao situacao_importacao NOT NULL DEFAULT 'previa',
            substitui_esperado uuid,
            arquivo_nome text CHECK (char_length(arquivo_nome) BETWEEN 1 AND 255),
            arquivo_sha256 text CHECK (arquivo_sha256 ~ '^[0-9a-f]{64}$'),
            arquivo_bytes integer CHECK (arquivo_bytes >= 0),
            resumo jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(resumo) = 'object'),
            forcar_motivo text CHECK (char_length(btrim(forcar_motivo)) >= 10),
            importado_por uuid NOT NULL DEFAULT app_current_usuario(),
            importado_em timestamptz NOT NULL DEFAULT now(),
            expira_em timestamptz NOT NULL DEFAULT now() + interval '24 hours',
            confirmado_em timestamptz,
            substituido_por uuid,
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, importado_por) REFERENCES usuarios (tenant_id, id),
            FOREIGN KEY (tenant_id, substitui_esperado)
                REFERENCES importacoes_producao (tenant_id, id),
            FOREIGN KEY (tenant_id, substituido_por)
                REFERENCES importacoes_producao (tenant_id, id),
            CHECK (situacao IN ('previa', 'descartado')
                   OR (referencia IS NOT NULL AND confirmado_em IS NOT NULL)),
            CHECK (fonte <> 'premio_aceito_xls'
                   OR referencia = date_trunc('month', referencia)::date)
        )
        """
    )
    # última barreira da publicação: um único ativo por (tenant, fonte, referência)
    op.execute(
        "CREATE UNIQUE INDEX importacoes_producao_ativo ON importacoes_producao"
        " (tenant_id, fonte, referencia) WHERE situacao = 'ativo'"
    )
    op.execute(
        "CREATE INDEX importacoes_producao_situacao ON importacoes_producao"
        " (tenant_id, situacao, fonte, referencia)"
    )
    metricas = """
            realizado numeric(14,2){nulo},
            objetivo numeric(14,2),
            pct_real_obj numeric(9,2),
            itens integer,
            pct_cresc_itens numeric(9,2),
            pct_cresc_real numeric(9,2),"""
    origem = (
        "FOREIGN KEY (tenant_id, importacao_id) REFERENCES importacoes_producao (tenant_id, id)"
        " ON DELETE CASCADE"
    )
    op.execute(
        f"""
        CREATE TABLE producao_grupo (
            tenant_id uuid NOT NULL,
            importacao_id uuid NOT NULL,
            produto produto_producao NOT NULL,
            periodo periodo_producao NOT NULL,{metricas.format(nulo=" NOT NULL")}
            PRIMARY KEY (importacao_id, produto, periodo),
            {origem}
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE producao_corretor (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tenant_id uuid NOT NULL,
            importacao_id uuid NOT NULL,
            linha_origem integer NOT NULL CHECK (linha_origem >= 0),
            corretor_id uuid,
            nome_origem text NOT NULL,
            chave_origem text NOT NULL GENERATED ALWAYS AS (producao_chave(nome_origem)) STORED,
            produto produto_producao NOT NULL,
            periodo periodo_producao NOT NULL,{metricas.format(nulo="")}
            pct_obj_grupo_bi numeric(9,2),
            UNIQUE (importacao_id, linha_origem, produto, periodo),
            {origem},
            FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id)
        )
        """
    )
    op.execute(
        "CREATE INDEX producao_corretor_corretor ON producao_corretor (tenant_id, corretor_id)"
    )
    op.execute(
        "CREATE INDEX producao_corretor_chave ON producao_corretor (tenant_id, chave_origem)"
    )
    op.execute(
        f"""
        CREATE TABLE premio_aceito_parcelas (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tenant_id uuid NOT NULL,
            importacao_id uuid NOT NULL,
            corretor_id uuid,
            linha_origem integer NOT NULL CHECK (linha_origem >= 0),
            -- Prévia sem data: a competência é preenchida na publicação.
            competencia date
                CHECK (competencia = date_trunc('month', competencia)::date),
            documento_corretor text CHECK (documento_corretor ~ '^(\\d{{11}}|\\d{{14}})$'),
            bp_corretor text,
            nome_corretor text,
            sucursal text,
            ramo text,
            ramo_interno text,
            apolice text,
            item text,
            sub_fatura text,
            endosso text,
            endosso_certificado text,
            proposta text,
            parcela text,
            premio numeric(14,2) NOT NULL,
            segurado_nome text,
            UNIQUE (importacao_id, linha_origem),
            {origem},
            FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id)
        )
        """
    )
    op.execute(
        "CREATE INDEX premio_aceito_parcelas_corretor"
        " ON premio_aceito_parcelas (tenant_id, corretor_id, competencia)"
    )
    op.execute(
        "CREATE INDEX premio_aceito_parcelas_documento"
        " ON premio_aceito_parcelas (tenant_id, documento_corretor)"
    )
    op.execute(
        f"""
        CREATE TABLE premio_aceito_corretor (
            tenant_id uuid NOT NULL,
            importacao_id uuid NOT NULL,
            linha bigint GENERATED ALWAYS AS IDENTITY,
            corretor_id uuid,
            documento_corretor text,
            competencia date,
            produto produto_producao NOT NULL,
            premio numeric(14,2) NOT NULL,
            parcelas integer NOT NULL,
            apolices integer NOT NULL,
            PRIMARY KEY (importacao_id, linha),
            {origem},
            FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id)
        )
        """
    )
    op.execute(
        "CREATE INDEX premio_aceito_corretor_corretor"
        " ON premio_aceito_corretor (tenant_id, corretor_id, competencia)"
    )
    op.execute(
        "CREATE INDEX premio_aceito_corretor_documento"
        " ON premio_aceito_corretor (tenant_id, documento_corretor)"
    )
    op.execute(
        """
        CREATE TABLE vinculos_producao (
            tenant_id uuid NOT NULL REFERENCES inquilinos (id),
            chave_origem text NOT NULL CHECK (btrim(chave_origem) <> ''),
            corretor_id uuid NOT NULL,
            criado_por uuid NOT NULL,
            criado_em timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, chave_origem),
            FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id),
            FOREIGN KEY (tenant_id, criado_por) REFERENCES usuarios (tenant_id, id)
        )
        """
    )
    # usuario_id nulo só para a rotina de retenção (não há usuário).
    op.execute(
        """
        CREATE TABLE auditoria_producao (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tenant_id uuid NOT NULL REFERENCES inquilinos (id),
            usuario_id uuid,
            acao text NOT NULL CHECK (acao IN ('publicar', 'forcar', 'descartar', 'vincular',
                                               'revincular', 'ler_parcelas', 'anonimizar')),
            alvo uuid,
            detalhe jsonb NOT NULL DEFAULT '{}',
            criado_em timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id),
            CHECK (usuario_id IS NOT NULL OR acao = 'anonimizar')
        )
        """
    )
    op.execute(
        "CREATE INDEX auditoria_producao_tenant ON auditoria_producao (tenant_id, criado_em DESC)"
    )
    op.execute(
        """
        CREATE TABLE ramos_internos (
            tenant_id uuid NOT NULL REFERENCES inquilinos (id),
            codigo integer NOT NULL CHECK (codigo >= 0),
            produto produto_producao NOT NULL
                CHECK (produto IN ('auto', 'residencial', 'demais_re', 're_sem_classificacao')),
            PRIMARY KEY (tenant_id, codigo)
        )
        """
    )

    op.execute(FUNCOES)
    op.execute(
        "CREATE TRIGGER premio_aceito_parcelas_antes_inserir BEFORE INSERT"
        " ON premio_aceito_parcelas FOR EACH ROW"
        " EXECUTE FUNCTION premio_aceito_parcelas_antes_inserir()"
    )

    for tabela in TABELAS:
        op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tabela}_funcoes ON {tabela} TO crm_owner "
            "USING (true) WITH CHECK (true)"
        )
        op.execute(f"REVOKE ALL ON {tabela} FROM crm_app")

    op.execute(
        "CREATE POLICY importacoes_producao_ver ON importacoes_producao FOR SELECT"
        f" USING ({TENANT} AND {GESTAO})"
    )
    op.execute(VISAO_ATIVAS)
    op.execute("GRANT SELECT ON importacoes_producao_ativas TO crm_app")
    op.execute(
        "CREATE POLICY importacoes_producao_inserir ON importacoes_producao FOR INSERT"
        f" WITH CHECK ({TENANT} AND {GESTAO} AND situacao = 'previa'"
        " AND importado_por = (SELECT app_current_usuario()))"
    )
    op.execute(
        "CREATE POLICY producao_grupo_ver ON producao_grupo FOR SELECT"
        f" USING ({TENANT} AND {GESTAO})"
    )
    for tabela in ("producao_corretor", "premio_aceito_corretor"):
        op.execute(
            f"CREATE POLICY {tabela}_ver ON {tabela} FOR SELECT"
            f" USING ({ve_linha_de_corretor(tabela)})"
        )
    for tabela in ("producao_grupo", "producao_corretor", "premio_aceito_parcelas"):
        op.execute(
            f"CREATE POLICY {tabela}_inserir ON {tabela} FOR INSERT"
            f" WITH CHECK ({insere_em_previa(tabela)})"
        )
    op.execute(
        "CREATE POLICY vinculos_producao_ver ON vinculos_producao FOR SELECT"
        f" USING ({TENANT} AND {GESTAO})"
    )
    op.execute(
        f"CREATE POLICY ramos_internos_ver ON ramos_internos FOR SELECT USING ({TENANT}"
        f" AND {INTERNOS})"
    )
    so_gestor = f"{TENANT} AND (SELECT app_current_papel()) = 'gestor'"
    op.execute(
        f"CREATE POLICY ramos_internos_inserir ON ramos_internos FOR INSERT"
        f" WITH CHECK ({so_gestor})"
    )
    op.execute(
        f"CREATE POLICY ramos_internos_alterar ON ramos_internos FOR UPDATE"
        f" USING ({so_gestor}) WITH CHECK ({so_gestor})"
    )
    op.execute("ALTER TABLE producao_corretor ADD COLUMN linha_origem_corretor integer")
    op.execute("GRANT INSERT (linha_origem_corretor) ON producao_corretor TO crm_app")
    op.execute(VISAO_VIGENTE)
    op.execute("GRANT SELECT ON producao_vigente TO crm_app")
    for grant in GRANTS:
        op.execute(grant)
    # identity: o INSERT não precisa de USAGE; sem isso crm_app não lê last_value (volume)
    op.execute(
        "REVOKE ALL ON SEQUENCE producao_corretor_id_seq, premio_aceito_parcelas_id_seq,"
        " premio_aceito_corretor_linha_seq, auditoria_producao_id_seq FROM crm_app"
    )

    for assinatura in (*FUNCOES_APP, *FUNCOES_INTERNAS):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in FUNCOES_APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS producao_vigente")
    # CASCADE: as políticas *_ver de producao_corretor/premio_aceito_corretor usam a visão
    op.execute("DROP VIEW IF EXISTS importacoes_producao_ativas CASCADE")
    op.execute("DROP FUNCTION IF EXISTS producao_parcelas_ler(uuid, date, text, integer, integer)")
    # funções que usam o tipo-linha da tabela caem antes; a do trigger e producao_chave
    # (coluna gerada) só depois das tabelas
    gatilho = "premio_aceito_parcelas_antes_inserir()"
    for assinatura in (*FUNCOES_APP, *FUNCOES_INTERNAS):
        if assinatura != gatilho:
            tolera_ausencia = (
                " IF EXISTS" if assinatura.startswith("producao_parcelas_ler(") else ""
            )
            op.execute(f"DROP FUNCTION{tolera_ausencia} public.{assinatura}")
    op.execute(f"DROP TABLE {', '.join(reversed(TABELAS))}")
    for assinatura in (gatilho, *FUNCOES_VALIDACAO):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute("DROP TYPE periodo_producao, produto_producao, situacao_importacao, fonte_producao")
