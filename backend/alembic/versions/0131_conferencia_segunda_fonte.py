"""Resultados da segunda fonte de produção (spec 066)."""

import os

from sqlalchemy import text

from alembic import op

revision = "0131"
# 0129 e 0130 estão em PRs abertas.
down_revision = "0128"
branch_labels = None
depends_on = None

DDL = """
CREATE TABLE public.conferencia_segunda_fonte (
    tenant_id uuid NOT NULL REFERENCES public.inquilinos (id),
    seguradora text NOT NULL CHECK (seguradora IN ('bradesco', 'justos', 'youse')),
    fonte text NOT NULL CHECK (fonte ~ '^[a-z0-9_]{1,60}$'),
    mes date NOT NULL CHECK (extract(day FROM mes) = 1),
    item_tipo text NOT NULL CHECK (item_tipo IN ('mes', 'dia', 'corretora', 'apolice')),
    item text NOT NULL CHECK (item <> ''),
    dia date,
    medida text NOT NULL CHECK (medida ~ '^[a-z0-9_]{1,60}$'),
    valor_crm bigint,
    valor_fonte bigint,
    situacao text NOT NULL
        CHECK (situacao IN ('confere', 'explicada', 'sem_explicacao', 'sem_prova')),
    motivo text CHECK (motivo ~ '^[a-z0-9_]{1,60}$'),
    precisao_reais boolean NOT NULL DEFAULT false,
    -- nome repetido no PDF (e não só no BI): a recomparação precisa saber o lado
    ambigua_no_pdf boolean NOT NULL DEFAULT false,
    fonte_tem_centavos boolean NOT NULL DEFAULT false,
    corte date NOT NULL,
    base text NOT NULL CHECK (base <> ''),
    lida_em timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, seguradora, mes, fonte, item_tipo, item, medida),
    CONSTRAINT segunda_fonte_dia_no_mes CHECK (
        CASE
            WHEN item_tipo <> 'dia' THEN true
            WHEN item ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' AND pg_input_is_valid(item, 'date')
                THEN date_trunc('month', item::date) = mes
            ELSE false
        END
    ),
    CHECK (item_tipo <> 'apolice' OR item ~ '^[a-f0-9]{64}$'),
    CHECK (dia IS NULL OR (item_tipo = 'apolice' AND date_trunc('month', dia) = mes)),
    CHECK ((situacao = 'confere') = (motivo IS NULL)),
    CONSTRAINT segunda_fonte_quantidade_exata CHECK (
        NOT precisao_reais OR medida NOT IN (
            'quantidade', 'itens', 'emissoes', 'linhas', 'premio_aceito_parcelas',
            'apolices_ativas', 'vendas_realizadas', 'cotacoes_realizadas',
            'renovacoes', 'cancelamentos_qtd'
        )
    ),
    CONSTRAINT segunda_fonte_confere_valores CHECK (
        situacao <> 'confere' OR (
            valor_crm IS NOT NULL AND valor_fonte IS NOT NULL AND
            CASE WHEN precisao_reais
                 THEN round(valor_crm::numeric / 100) = round(valor_fonte::numeric / 100)
                 ELSE valor_crm = valor_fonte
            END
        )
    ),
    CHECK (situacao <> 'explicada' OR
           (seguradora, motivo) IN (('justos', 'fora_do_historico'),
                                     ('youse', 'linhas_fora_do_indicador')))
);
ALTER TABLE public.conferencia_segunda_fonte ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.conferencia_segunda_fonte FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON public.conferencia_segunda_fonte TO crm_owner
    USING (true) WITH CHECK (true);
CREATE POLICY leitura ON public.conferencia_segunda_fonte FOR SELECT TO crm_app USING (
    tenant_id = (SELECT public.app_current_tenant()) AND CASE WHEN seguradora = 'justos' THEN
        (SELECT public.app_current_editor_metas()) OR EXISTS (
            SELECT 1 FROM public.justos_renda_importacoes i
              WHERE i.tenant_id = conferencia_segunda_fonte.tenant_id AND i.ativa
                AND i.usuario_id = (SELECT public.app_current_usuario())
                AND i.id::text = conferencia_segunda_fonte.base
        )
    ELSE (SELECT public.app_current_papel()) = 'gestor' END
);
REVOKE ALL ON public.conferencia_segunda_fonte
    FROM PUBLIC, crm_app, crm_auth, crm_publico, crm_robo;
GRANT SELECT ON public.conferencia_segunda_fonte TO crm_app;

CREATE FUNCTION public.trocar_conferencia_segunda_fonte(
    p_tenant uuid, p_seguradora text, p_fonte text, p_mes date, p_corte date, p_base text,
    p_lida_em timestamptz, p_itens jsonb
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    ultima_leitura timestamptz;
    ultimo_corte date;
BEGIN
    IF session_user <> 'crm_owner' AND (
        p_tenant IS DISTINCT FROM public.app_current_tenant()
        OR p_seguradora IS DISTINCT FROM 'bradesco'
        OR NOT coalesce(public.app_current_papel() IN ('gestor', 'administrativo'), false)
    ) THEN
        RAISE EXCEPTION 'Sem acesso para gravar segunda fonte' USING ERRCODE = '42501';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'conferencia_segunda_fonte:' || p_tenant || ':' || p_seguradora || ':' || p_mes, 0));
    IF jsonb_typeof(p_itens) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'Segunda fonte: lista inválida' USING ERRCODE = '22023';
    END IF;
    IF jsonb_array_length(p_itens) = 0 THEN
        RAISE EXCEPTION 'Segunda fonte: lista vazia' USING ERRCODE = '22023';
    END IF;
    SELECT max(lida_em), max(corte) INTO ultima_leitura, ultimo_corte
      FROM public.conferencia_segunda_fonte
      WHERE (tenant_id, seguradora, mes) = (p_tenant, p_seguradora, p_mes);
    IF p_lida_em < ultima_leitura THEN
        RAISE EXCEPTION 'Segunda fonte: leitura anterior à gravada' USING ERRCODE = '22023';
    END IF;
    IF p_corte < ultimo_corte THEN
        RAISE EXCEPTION 'Segunda fonte: corte anterior ao gravado' USING ERRCODE = '22023';
    END IF;
    DELETE FROM public.conferencia_segunda_fonte
      WHERE (tenant_id, seguradora, mes) = (p_tenant, p_seguradora, p_mes);
    INSERT INTO public.conferencia_segunda_fonte (
        tenant_id, seguradora, fonte, mes, item_tipo, item, dia, medida, valor_crm, valor_fonte,
        situacao, motivo, precisao_reais, ambigua_no_pdf, fonte_tem_centavos, corte, base, lida_em
    )
    SELECT p_tenant, p_seguradora, p_fonte, p_mes, i.item_tipo, i.item, i.dia, i.medida,
           i.valor_crm,
           i.valor_fonte, i.situacao, i.motivo, coalesce(i.precisao_reais, false),
           coalesce(i.ambigua_no_pdf, false), coalesce(i.fonte_tem_centavos, false),
           p_corte, p_base, p_lida_em
      FROM jsonb_to_recordset(p_itens) AS i(
        item_tipo text, item text, dia date, medida text, valor_crm bigint, valor_fonte bigint,
        situacao text, motivo text, precisao_reais boolean, ambigua_no_pdf boolean,
        fonte_tem_centavos boolean
    );
END
$$;
REVOKE ALL ON FUNCTION public.trocar_conferencia_segunda_fonte(
    uuid, text, text, date, date, text, timestamptz, jsonb
) FROM PUBLIC, crm_auth, crm_publico, crm_robo;
GRANT EXECUTE ON FUNCTION public.trocar_conferencia_segunda_fonte(
    uuid, text, text, date, date, text, timestamptz, jsonb
) TO crm_app;

-- Recomparar o PDF guardado quando o BI chega: devolve só o que o PDF disse, nunca o
-- resultado. O administrativo publica o BI, mas não lê a tabela (RLS).
CREATE FUNCTION public.ler_pdf_segunda_fonte_bradesco(p_tenant uuid, p_mes date, p_corte date)
RETURNS TABLE (
    item_tipo text, item text, medida text, valor_fonte bigint, ambigua_no_pdf boolean,
    fonte_tem_centavos boolean, lida_em timestamptz
) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF session_user <> 'crm_owner' AND (
        p_tenant IS DISTINCT FROM public.app_current_tenant()
        OR NOT coalesce(public.app_current_papel() IN ('gestor', 'administrativo'), false)
    ) THEN
        RAISE EXCEPTION 'Sem acesso para ler a segunda fonte' USING ERRCODE = '42501';
    END IF;
    RETURN QUERY
    SELECT c.item_tipo, c.item, c.medida, c.valor_fonte, c.ambigua_no_pdf,
           c.fonte_tem_centavos, c.lida_em
      FROM public.conferencia_segunda_fonte c
      WHERE (c.tenant_id, c.seguradora, c.fonte, c.mes, c.corte)
          = (p_tenant, 'bradesco', 'mapa_pdf', p_mes, p_corte)
        AND (c.valor_fonte IS NOT NULL OR c.ambigua_no_pdf);
END
$$;
REVOKE ALL ON FUNCTION public.ler_pdf_segunda_fonte_bradesco(uuid, date, date)
    FROM PUBLIC, crm_auth, crm_publico, crm_robo;
GRANT EXECUTE ON FUNCTION public.ler_pdf_segunda_fonte_bradesco(uuid, date, date) TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    com_youse = op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM conferencia_segunda_fonte WHERE seguradora = 'youse')")
    )
    if com_youse and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0131 recusado: apagaria resultados da Youse "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(
        "DROP FUNCTION public.trocar_conferencia_segunda_fonte"
        "(uuid, text, text, date, date, text, timestamptz, jsonb)"
    )
    op.execute("DROP FUNCTION public.ler_pdf_segunda_fonte_bradesco(uuid, date, date)")
    op.execute("DROP TABLE public.conferencia_segunda_fonte")
