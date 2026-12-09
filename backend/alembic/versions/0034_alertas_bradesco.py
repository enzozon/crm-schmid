"""Alertas comerciais e cálculo local à transação de publicação."""

from alembic import op

revision = "0034"
down_revision = "0032"
branch_labels = None
depends_on = None

TABELAS = """
CREATE TYPE tipo_alerta AS ENUM (
    'parada', 'queda_mes_ano_anterior', 'queda_acumulado_ano', 'renovacao_baixa_auto',
    'renovacao_baixa_re', 'renovacao_valor_alto', 'sinistralidade_alta'
);
CREATE TYPE situacao_alerta AS ENUM ('aberto', 'visto', 'tratado', 'descartado', 'resolvido');
CREATE TYPE urgencia_alerta AS ENUM ('normal', 'alta');

CREATE TABLE alertas_limiares (
    tenant_id uuid NOT NULL REFERENCES inquilinos(id),
    tipo tipo_alerta NOT NULL,
    ativo boolean NOT NULL DEFAULT true,
    limiar numeric(14,4) CHECK (limiar >= 0 AND (tipo = 'renovacao_valor_alto' OR limiar <= 1)),
    base_minima numeric(14,2) CHECK (base_minima >= 0),
    janela_meses integer CHECK (janela_meses BETWEEN 1 AND 24),
    marcos_dias integer[] CHECK (
        marcos_dias IS NULL OR (tipo = 'renovacao_valor_alto'
        AND cardinality(marcos_dias) > 0 AND array_position(marcos_dias, NULL) IS NULL
        AND 1 <= ALL(marcos_dias) AND 365 >= ALL(marcos_dias))
    ),
    atualizado_por uuid,
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, tipo),
    FOREIGN KEY (tenant_id, atualizado_por) REFERENCES usuarios(tenant_id, id),
    CHECK (NOT ativo OR CASE tipo
        WHEN 'parada' THEN janela_meses IS NOT NULL
        WHEN 'queda_mes_ano_anterior' THEN limiar IS NOT NULL AND base_minima IS NOT NULL
        WHEN 'queda_acumulado_ano' THEN limiar IS NOT NULL AND base_minima IS NOT NULL
        ELSE false END)
);

CREATE TABLE alertas_comerciais (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos(id),
    corretor_id uuid NOT NULL,
    tipo tipo_alerta NOT NULL,
    competencia date NOT NULL CHECK (extract(day FROM competencia) = 1),
    urgencia urgencia_alerta NOT NULL DEFAULT 'normal',
    referencia_renovacao text,
    vencimento date,
    marco_dias integer CHECK (marco_dias BETWEEN 1 AND 365),
    valor_atual numeric(14,4),
    valor_referencia numeric(14,4),
    limiar_aplicado jsonb NOT NULL,
    fonte_importacao_id uuid,
    situacao situacao_alerta NOT NULL DEFAULT 'aberto',
    motivo text CHECK (motivo IN ('sazonal', 'ja_em_tratativa', 'corretora_encerrada',
                                  'dado_errado', 'outro')),
    acao text CHECK (acao IN ('ligou', 'visitou', 'enviou_proposta', 'outro')),
    gerado_em timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    atualizado_por uuid,
    CHECK ((motivo IS NOT NULL) = (situacao = 'descartado')),
    CHECK ((acao IS NOT NULL) = (situacao = 'tratado')),
    CHECK (CASE WHEN tipo = 'renovacao_valor_alto'
        THEN urgencia = 'alta' AND referencia_renovacao IS NOT NULL AND vencimento IS NOT NULL
             AND marco_dias IS NOT NULL AND competencia = date_trunc('month', vencimento)::date
        ELSE urgencia = 'normal' AND referencia_renovacao IS NULL AND vencimento IS NULL
             AND marco_dias IS NULL END),
    FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores(tenant_id, id),
    FOREIGN KEY (tenant_id, atualizado_por) REFERENCES usuarios(tenant_id, id),
    FOREIGN KEY (tenant_id, fonte_importacao_id) REFERENCES importacoes_producao(tenant_id, id)
        ON DELETE SET NULL (fonte_importacao_id),
    UNIQUE NULLS NOT DISTINCT (tenant_id, corretor_id, tipo, competencia,
                               referencia_renovacao, marco_dias)
);
CREATE UNIQUE INDEX alerta_um_pendente ON alertas_comerciais
    (tenant_id, corretor_id, tipo, referencia_renovacao, marco_dias) NULLS NOT DISTINCT
    WHERE situacao IN ('aberto', 'visto');
CREATE INDEX alertas_lista ON alertas_comerciais (tenant_id, situacao, urgencia, competencia);

CREATE TABLE auditoria_alertas (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES inquilinos(id),
    usuario_id uuid,
    evento text NOT NULL,
    tipo tipo_alerta,
    alerta_id uuid,
    antes jsonb,
    depois jsonb,
    criado_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios(tenant_id, id)
);
CREATE INDEX auditoria_alertas_tenant ON auditoria_alertas (tenant_id, criado_em);
"""

SEMENTE = """
CREATE FUNCTION public.alertas_semear(p_tenant uuid) RETURNS void
LANGUAGE sql SET search_path = pg_catalog, public, pg_temp AS $$
    INSERT INTO public.alertas_limiares
        (tenant_id, tipo, ativo, limiar, base_minima, janela_meses, marcos_dias)
    VALUES
        (p_tenant, 'parada', true, NULL, NULL, 2, NULL),
        (p_tenant, 'queda_mes_ano_anterior', true, 0.20, 1000, NULL, NULL),
        (p_tenant, 'queda_acumulado_ano', true, 0.20, 1000, NULL, NULL),
        (p_tenant, 'renovacao_baixa_auto', false, 0.60, NULL, 1, NULL),
        (p_tenant, 'renovacao_baixa_re', false, 0.60, NULL, 1, NULL),
        (p_tenant, 'renovacao_valor_alto', false, 20000, NULL, NULL, ARRAY[90,60,30]),
        (p_tenant, 'sinistralidade_alta', false, 0.70, 20000, NULL, NULL)
    ON CONFLICT (tenant_id, tipo) DO NOTHING
$$;

CREATE FUNCTION public.alertas_novo_tenant() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    PERFORM public.alertas_semear(NEW.id);
    RETURN NEW;
END
$$;
CREATE TRIGGER alertas_novo_tenant AFTER INSERT ON inquilinos
    FOR EACH ROW EXECUTE FUNCTION public.alertas_novo_tenant();
SELECT public.alertas_semear(id) FROM public.inquilinos;
"""

MUTACOES = """
CREATE FUNCTION public.alerta_atualizar(
    p_id uuid, p_situacao situacao_alerta, p_acao text, p_motivo text
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    anterior public.alertas_comerciais;
    papel text := public.app_current_papel();
BEGIN
    IF papel IS NULL OR papel NOT IN ('gestor', 'comercial') THEN
        RAISE EXCEPTION 'Sem permissão' USING ERRCODE = 'AL403';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('alertas:' || public.app_current_tenant(), 0));
    SELECT a.* INTO anterior FROM public.alertas_comerciais a
    JOIN public.corretores c ON (c.tenant_id, c.id) = (a.tenant_id, a.corretor_id)
    WHERE a.id = p_id AND a.tenant_id = public.app_current_tenant()
      AND (papel = 'gestor' OR c.responsavel_id = public.app_current_usuario())
    FOR UPDATE OF a FOR SHARE OF c;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Alerta não encontrado' USING ERRCODE = 'AL404';
    END IF;
    IF p_situacao IS NULL OR NOT (
        (anterior.situacao = 'aberto' AND p_situacao = 'visto') OR
        (anterior.situacao = 'visto' AND p_situacao IN ('tratado', 'descartado'))
    ) THEN
        RAISE EXCEPTION 'Transição inválida' USING ERRCODE = 'AL409';
    END IF;
    UPDATE public.alertas_comerciais
    SET situacao = p_situacao, acao = p_acao, motivo = p_motivo,
        atualizado_por = public.app_current_usuario(), atualizado_em = now()
    WHERE id = p_id;
    INSERT INTO public.auditoria_alertas (tenant_id, usuario_id, evento, tipo, alerta_id,
                                          antes, depois)
    VALUES (anterior.tenant_id, public.app_current_usuario(), 'situacao', anterior.tipo, p_id,
            jsonb_build_object('situacao', anterior.situacao),
            jsonb_build_object('situacao', p_situacao, 'acao', p_acao, 'motivo', p_motivo));
END
$$;

CREATE FUNCTION public.alertas_atualizar_limiar(
    p_tipo tipo_alerta, p_config jsonb
) RETURNS public.alertas_limiares
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    anterior public.alertas_limiares;
    posterior public.alertas_limiares;
BEGIN
    IF public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'Sem permissão' USING ERRCODE = 'AL403';
    END IF;
    IF jsonb_typeof(p_config) IS DISTINCT FROM 'object' OR NOT p_config ? 'ativo'
       OR p_config - ARRAY['ativo', 'limiar', 'base_minima', 'janela_meses', 'marcos_dias']
            <> '{}'::jsonb THEN
        RAISE EXCEPTION 'Configuração inválida' USING ERRCODE = 'AL422';
    END IF;
    IF (p_config->>'ativo')::boolean
       AND p_tipo NOT IN ('parada', 'queda_mes_ano_anterior', 'queda_acumulado_ano') THEN
        RAISE EXCEPTION 'Aguardando relatório do Bradesco' USING ERRCODE = 'AL409';
    END IF;
    SELECT * INTO STRICT anterior FROM public.alertas_limiares
     WHERE tenant_id = public.app_current_tenant() AND tipo = p_tipo FOR UPDATE;
    posterior := jsonb_populate_record(anterior, p_config);
    UPDATE public.alertas_limiares
    SET ativo = posterior.ativo, limiar = posterior.limiar, base_minima = posterior.base_minima,
        janela_meses = posterior.janela_meses, marcos_dias = posterior.marcos_dias,
        atualizado_em = now(), atualizado_por = public.app_current_usuario()
    WHERE tenant_id = anterior.tenant_id AND tipo = p_tipo RETURNING * INTO posterior;
    INSERT INTO public.auditoria_alertas (tenant_id, usuario_id, evento, tipo, antes, depois)
    VALUES (anterior.tenant_id, posterior.atualizado_por, 'limiar', p_tipo,
            to_jsonb(anterior), to_jsonb(posterior));
    RETURN posterior;
END
$$;
"""

CALCULO = """
CREATE FUNCTION public.alertas_ultimo_mes_fechado(p_hoje date) RETURNS date
LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT (date_trunc('month', p_hoje::timestamp) -
            CASE WHEN extract(day FROM p_hoje) >= 10 THEN interval '1 month'
                 ELSE interval '2 months' END)::date
$$;

CREATE FUNCTION public.alertas_calcular(p_tenant uuid, p_competencia date, p_esperar boolean,
    p_hoje date DEFAULT (now() AT TIME ZONE 'America/Sao_Paulo')::date
)
RETURNS TABLE (gerados bigint, atualizados bigint, resolvidos bigint)
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    limite date := public.alertas_ultimo_mes_fechado(p_hoje);
    mes date;
    chave bigint := hashtextextended('alertas:' || p_tenant::text, 0);
    importacao_pa uuid;
BEGIN
    IF p_tenant IS NULL THEN
        RAISE EXCEPTION 'Tenant obrigatório' USING ERRCODE = 'AL422';
    END IF;
    IF p_competencia IS NOT NULL
       AND (extract(day FROM p_competencia) <> 1 OR p_competencia > limite) THEN
        RAISE EXCEPTION 'Competência deve ser um mês fechado' USING ERRCODE = 'AL422';
    END IF;
    IF p_esperar THEN
        PERFORM pg_advisory_xact_lock(chave);
    ELSIF NOT pg_try_advisory_xact_lock(chave) THEN
        RAISE EXCEPTION 'Cálculo já em andamento' USING ERRCODE = 'AL409';
    END IF;
    SELECT i.id, i.referencia INTO importacao_pa, mes FROM public.importacoes_producao i
    WHERE i.tenant_id = p_tenant AND i.fonte = 'premio_aceito_xls' AND i.situacao = 'ativo'
      AND i.referencia <= limite AND (p_competencia IS NULL OR i.referencia = p_competencia)
    ORDER BY i.referencia DESC LIMIT 1;
    mes := coalesce(p_competencia, mes);

    DELETE FROM public.alertas_comerciais a WHERE a.tenant_id = p_tenant
      AND a.situacao IN ('tratado', 'descartado', 'resolvido')
      AND a.atualizado_em < now() - interval '24 months';

    IF mes IS NULL THEN
        RETURN QUERY SELECT 0::bigint, 0::bigint, 0::bigint;
        RETURN;
    END IF;

    RETURN QUERY
    WITH pa AS MATERIALIZED (
        SELECT p.corretor_id, p.competencia,
               coalesce(sum(p.premio) FILTER (WHERE p.produto = 'total'), sum(p.premio)) AS premio
        FROM public.premio_aceito_corretor p
        JOIN public.importacoes_producao i ON (i.tenant_id, i.id) = (p.tenant_id, p.importacao_id)
        WHERE p.tenant_id = p_tenant AND i.situacao = 'ativo' AND i.fonte = 'premio_aceito_xls'
          AND p.corretor_id IS NOT NULL AND p.competencia = i.referencia
          AND p.competencia BETWEEN mes - interval '35 months' AND mes
        GROUP BY p.corretor_id, p.competencia
    ), bi_importacoes AS (
        SELECT DISTINCT ON (date_trunc('month', i.referencia)) i.id,
               date_trunc('month', i.referencia)::date AS competencia
        FROM public.importacoes_producao i
        WHERE i.tenant_id = p_tenant AND i.fonte = 'bi_xlsx' AND i.situacao = 'ativo'
          AND date_trunc('month', i.referencia)::date IN (mes, (mes - interval '1 year')::date)
        ORDER BY date_trunc('month', i.referencia), i.referencia DESC, i.confirmado_em DESC, i.id
    ), bi AS MATERIALIZED (
        SELECT p.corretor_id, i.competencia, i.id, sum(p.realizado) AS premio
        FROM bi_importacoes i JOIN public.producao_corretor p ON p.importacao_id = i.id
        WHERE p.tenant_id = p_tenant AND p.corretor_id IS NOT NULL
          AND p.periodo = 'ano' AND p.produto = 'total'
        GROUP BY p.corretor_id, i.competencia, i.id
    ), candidatos AS MATERIALIZED (
        SELECT c.id AS corretor_id, l.tipo, coalesce(atual.premio, 0) AS valor_atual,
               anterior.premio AS valor_referencia, to_jsonb(l) AS limiar_aplicado,
               CASE WHEN l.tipo = 'queda_acumulado_ano' THEN atual.fonte
                    ELSE importacao_pa END AS fonte
        FROM public.corretores c
        JOIN public.alertas_limiares l ON l.tenant_id = c.tenant_id AND l.ativo
        LEFT JOIN LATERAL (
            SELECT p.premio, NULL::uuid AS fonte FROM pa p
             WHERE l.tipo <> 'queda_acumulado_ano'
               AND p.corretor_id = c.id AND p.competencia = mes
            UNION ALL
            SELECT b.premio, b.id FROM bi b
             WHERE l.tipo = 'queda_acumulado_ano'
               AND b.corretor_id = c.id AND b.competencia = mes
        ) atual ON true
        LEFT JOIN LATERAL (
            SELECT p.premio FROM pa p WHERE l.tipo = 'queda_mes_ano_anterior'
              AND p.corretor_id = c.id AND p.competencia = mes - interval '1 year'
            UNION ALL
            SELECT b.premio FROM bi b WHERE l.tipo = 'queda_acumulado_ano'
              AND b.corretor_id = c.id AND b.competencia = mes - interval '1 year'
        ) anterior ON true
        WHERE c.tenant_id = p_tenant AND c.etapa = 'ativo' AND c.anonimizado_em IS NULL
          AND CASE l.tipo
              WHEN 'parada' THEN importacao_pa IS NOT NULL AND NOT EXISTS (
                  SELECT 1 FROM pa p WHERE p.corretor_id = c.id AND p.premio > 0
                    AND p.competencia > mes - make_interval(months => l.janela_meses)
              ) AND EXISTS (
                  SELECT 1 FROM pa p WHERE p.corretor_id = c.id AND p.premio > 0
                    AND p.competencia BETWEEN mes - make_interval(months => l.janela_meses + 11)
                                          AND mes - make_interval(months => l.janela_meses)
              )
              WHEN 'queda_mes_ano_anterior' THEN importacao_pa IS NOT NULL
                  AND anterior.premio >= l.base_minima AND anterior.premio > 0
                  AND coalesce(atual.premio, 0) <= anterior.premio * (1 - l.limiar)
              WHEN 'queda_acumulado_ano' THEN atual.premio IS NOT NULL
                  AND anterior.premio >= l.base_minima AND anterior.premio > 0
                  AND atual.premio <= anterior.premio * (1 - l.limiar)
              ELSE false END
    ), movidos AS (
        UPDATE public.alertas_comerciais a
        SET competencia = mes, valor_atual = c.valor_atual, valor_referencia = c.valor_referencia,
            limiar_aplicado = CASE WHEN a.competencia < mes THEN c.limiar_aplicado
                                   ELSE a.limiar_aplicado END,
            fonte_importacao_id = c.fonte, atualizado_em = now(), atualizado_por = NULL
        FROM candidatos c WHERE a.tenant_id = p_tenant
          AND a.corretor_id = c.corretor_id AND a.tipo = c.tipo
          AND a.situacao IN ('aberto', 'visto') AND a.competencia <= mes
          AND NOT EXISTS (
              SELECT 1 FROM public.alertas_comerciais existente
              WHERE existente.tenant_id = p_tenant AND existente.corretor_id = a.corretor_id
                AND existente.tipo = a.tipo AND existente.competencia = mes AND existente.id <> a.id
          )
          AND (a.competencia, a.valor_atual, a.valor_referencia, a.fonte_importacao_id)
              IS DISTINCT FROM (mes, c.valor_atual, c.valor_referencia, c.fonte)
        RETURNING a.id
    ), novos AS (
        INSERT INTO public.alertas_comerciais
            (tenant_id, corretor_id, tipo, competencia, valor_atual, valor_referencia,
             limiar_aplicado, fonte_importacao_id)
        SELECT p_tenant, c.corretor_id, c.tipo, mes, c.valor_atual, c.valor_referencia,
               c.limiar_aplicado, c.fonte
        FROM candidatos c WHERE NOT EXISTS (
            SELECT 1 FROM public.alertas_comerciais a WHERE a.tenant_id = p_tenant
              AND a.corretor_id = c.corretor_id AND a.tipo = c.tipo
              AND (a.competencia >= mes OR a.situacao IN ('aberto', 'visto'))
        )
        RETURNING id
    ), encerrados AS (
        UPDATE public.alertas_comerciais a
        SET situacao = 'resolvido', atualizado_em = now(), atualizado_por = NULL
        WHERE a.tenant_id = p_tenant AND a.competencia <= mes AND a.situacao IN ('aberto', 'visto')
          AND a.tipo IN ('parada', 'queda_mes_ano_anterior', 'queda_acumulado_ano')
          -- Recálculo explícito de um mês sem Prêmio Aceito ainda pode avaliar o BI.
          AND (importacao_pa IS NOT NULL OR a.tipo = 'queda_acumulado_ano')
          AND NOT EXISTS (
              SELECT 1 FROM candidatos c WHERE c.corretor_id = a.corretor_id AND c.tipo = a.tipo
          )
        RETURNING a.id
    )
    SELECT (SELECT count(*) FROM novos), (SELECT count(*) FROM movidos),
           (SELECT count(*) FROM encerrados);
END
$$;

CREATE FUNCTION public.alertas_gerar(p_competencia date DEFAULT NULL)
RETURNS TABLE (gerados bigint, atualizados bigint, resolvidos bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    tenant uuid := public.app_current_tenant();
    resultado record;
BEGIN
    IF session_user = 'crm_owner' THEN
        tenant := nullif(current_setting('app.tenant', true), '')::uuid;
    ELSIF public.app_current_papel() IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'Sem permissão' USING ERRCODE = 'AL403';
    END IF;
    SELECT * INTO resultado FROM public.alertas_calcular(tenant, p_competencia, false);
    INSERT INTO public.auditoria_alertas (tenant_id, usuario_id, evento, depois)
    VALUES (tenant, public.app_current_usuario(), 'recalcular',
            to_jsonb(resultado) || jsonb_build_object('competencia', p_competencia));
    RETURN QUERY SELECT resultado.gerados, resultado.atualizados, resultado.resolvidos;
END
$$;

CREATE FUNCTION public.alertas_apos_publicacao() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    PERFORM public.alertas_calcular(NEW.tenant_id, NULL, true);
    RETURN NEW;
END
$$;
CREATE TRIGGER alertas_apos_publicacao AFTER UPDATE OF situacao ON importacoes_producao
    FOR EACH ROW WHEN (NEW.situacao = 'ativo' AND OLD.situacao IS DISTINCT FROM NEW.situacao)
    EXECUTE FUNCTION public.alertas_apos_publicacao();
"""

INTERNAS = (
    "alertas_semear(uuid)",
    "alertas_novo_tenant()",
    "alertas_ultimo_mes_fechado(date)",
    "alertas_calcular(uuid, date, boolean, date)",
    "alertas_apos_publicacao()",
)
PUBLICAS = (
    "alerta_atualizar(uuid, situacao_alerta, text, text)",
    "alertas_atualizar_limiar(tipo_alerta, jsonb)",
    "alertas_gerar(date)",
)


def upgrade() -> None:
    op.execute(TABELAS)
    for tabela in ("alertas_comerciais", "alertas_limiares", "auditoria_alertas"):
        op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY alertas_owner ON {tabela} TO crm_owner USING (true)")
        op.execute(f"REVOKE ALL ON {tabela} FROM PUBLIC, crm_app")
    op.execute("""
        CREATE POLICY alertas_leitura ON alertas_comerciais FOR SELECT TO crm_app USING (
            tenant_id = (SELECT app_current_tenant()) AND (
                (SELECT app_current_papel()) IN ('gestor', 'administrativo') OR (
                    (SELECT app_current_papel()) = 'comercial' AND EXISTS (
                        SELECT 1 FROM corretores c
                        WHERE (c.tenant_id, c.id) = (alertas_comerciais.tenant_id, corretor_id)
                          AND c.responsavel_id = (SELECT app_current_usuario())
                    )
                )
            )
        );
        CREATE POLICY limiares_leitura ON alertas_limiares FOR SELECT TO crm_app USING (
            tenant_id = (SELECT app_current_tenant())
            AND (SELECT app_current_papel()) IN ('gestor', 'administrativo', 'comercial')
        );
        GRANT SELECT ON alertas_comerciais, alertas_limiares TO crm_app;
        REVOKE ALL ON SEQUENCE auditoria_alertas_id_seq FROM PUBLIC, crm_app;
    """)
    op.execute(SEMENTE)
    op.execute(MUTACOES)
    op.execute(CALCULO)
    for funcao in INTERNAS + PUBLICAS:
        op.execute(f"REVOKE ALL ON FUNCTION {funcao} FROM PUBLIC, crm_app")
    for funcao in PUBLICAS:
        op.execute(f"GRANT EXECUTE ON FUNCTION {funcao} TO crm_app")


def downgrade() -> None:
    op.execute("DROP TRIGGER alertas_apos_publicacao ON importacoes_producao")
    op.execute("DROP TRIGGER alertas_novo_tenant ON inquilinos")
    for funcao in (*reversed(PUBLICAS), *reversed(INTERNAS)):
        op.execute(f"DROP FUNCTION {funcao}")
    op.execute("DROP TABLE auditoria_alertas, alertas_comerciais, alertas_limiares")
    op.execute("DROP TYPE urgencia_alerta, situacao_alerta, tipo_alerta")
