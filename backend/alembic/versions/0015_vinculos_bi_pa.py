"""Aprende o de-para do BI ao publicar o Prêmio Aceito."""

from pathlib import Path

from alembic import op, util

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

# Reutiliza as últimas definições das funções e restaura essas versões no downgrade.
_VERSOES = str(Path(__file__).parent)
_FUNCOES: str = util.load_python_file(_VERSOES, "0004_producao.py").FUNCOES
_PORTAL = util.load_python_file(_VERSOES, "0007_portal_corretor.py")
_PUBLICAR: str = _PORTAL.PRODUCAO_PUBLICAR
_VINCULAR: str = _PORTAL.PRODUCAO_VINCULAR.replace(
    "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1
)

_APRENDER = """
    IF v_imp.fonte = 'premio_aceito_xls' THEN
        -- Serializa publicações de competências diferentes do mesmo tenant.
        PERFORM pg_advisory_xact_lock(hashtextextended('producao:pa:' || v_tenant::text, 0));
        -- O BI corta o nome de origem antes de o banco normalizar a chave.
        FOR v_vinculo_pa IN
        WITH atuais AS (
            SELECT DISTINCT public.producao_chave(left(btrim(p.nome_corretor), 32)) AS chave,
                   p.corretor_id
              FROM public.premio_aceito_parcelas p
             WHERE p.tenant_id = v_tenant AND p.importacao_id = p_importacao
        ), chaves AS (
            SELECT chave FROM atuais WHERE chave IS NOT NULL
            UNION
            SELECT v.chave_origem FROM public.vinculos_producao v
             WHERE v.tenant_id = v_tenant AND v.automatico_pa
        ), candidatos AS (
            SELECT chave, c.id
              FROM public.premio_aceito_parcelas p
              JOIN public.importacoes_producao i
                ON (i.tenant_id, i.id) = (p.tenant_id, p.importacao_id)
              JOIN public.corretores c
                ON c.tenant_id = p.tenant_id AND c.documento = p.documento_corretor
              JOIN chaves ON chave = public.producao_chave(left(btrim(p.nome_corretor), 32))
             WHERE p.tenant_id = v_tenant AND c.anonimizado_em IS NULL
               AND i.situacao IN ('ativo', 'substituido')
            UNION
            SELECT chave, c.id
              FROM public.corretores c
              JOIN chaves ON chave = public.producao_chave(left(btrim(c.nome), 32))
             WHERE c.tenant_id = v_tenant AND c.anonimizado_em IS NULL
        ), resolvidos AS (
            SELECT chave, array_agg(id) AS ids FROM candidatos GROUP BY chave
        )
        SELECT ch.chave, r.ids[1] AS corretor_id,
               cardinality(r.ids) = 1 AS unico,
               EXISTS (SELECT 1 FROM atuais a
                        WHERE a.chave = ch.chave AND a.corretor_id = r.ids[1]) AS confirmado
          FROM chaves ch LEFT JOIN resolvidos r USING (chave)
         ORDER BY ch.chave
        LOOP
            IF v_vinculo_pa.unico AND v_vinculo_pa.confirmado THEN
                INSERT INTO public.vinculos_producao AS v
                    (tenant_id, chave_origem, corretor_id, criado_por, automatico_pa)
                VALUES (v_tenant, v_vinculo_pa.chave, v_vinculo_pa.corretor_id, v_usuario, true)
                ON CONFLICT (tenant_id, chave_origem) DO UPDATE
                    SET corretor_id = EXCLUDED.corretor_id,
                        criado_por = EXCLUDED.criado_por,
                        criado_em = now()
                  WHERE v.automatico_pa AND v.corretor_id <> EXCLUDED.corretor_id;
            ELSE
                DELETE FROM public.vinculos_producao v
                 WHERE v.tenant_id = v_tenant AND v.chave_origem = v_vinculo_pa.chave
                   AND v.automatico_pa
                   AND (v_vinculo_pa.unico IS NOT TRUE
                        OR v.corretor_id <> v_vinculo_pa.corretor_id);
            END IF;
        END LOOP;
    END IF;
"""


_CANDIDATOS_PREVIA = """
    FOR v_linha, v_chave, v_repetida, v_cands IN
        WITH nomes_pa AS (
            SELECT DISTINCT pp.nome_corretor, pp.documento_corretor
              FROM public.premio_aceito_parcelas pp
              JOIN public.importacoes_producao i
                ON (i.tenant_id, i.id) = (pp.tenant_id, pp.importacao_id)
             WHERE pp.tenant_id = v_tenant AND i.situacao IN ('ativo', 'substituido')
        ), candidatos AS (
            SELECT public.producao_chave(CASE WHEN v_imp.fonte = 'bi_xlsx'
                       THEN left(btrim(c.nome), 32) ELSE c.nome END) AS chave, c.id
              FROM public.corretores c
             WHERE c.tenant_id = v_tenant AND c.anonimizado_em IS NULL
            UNION
            SELECT public.producao_chave(CASE WHEN v_imp.fonte = 'bi_xlsx'
                       THEN left(btrim(p.nome_corretor), 32) ELSE p.nome_corretor END), c.id
              FROM nomes_pa p
              JOIN public.corretores c ON c.tenant_id = v_tenant
                                     AND c.documento = p.documento_corretor
             WHERE c.anonimizado_em IS NULL
        ), por_chave AS (
            SELECT chave, array_agg(id ORDER BY id) AS ids FROM candidatos GROUP BY chave
        ), linhas AS (
            SELECT pc.linha_origem, min(pc.chave_origem) AS chave,
                   bool_or(EXISTS (
                       SELECT 1 FROM public.producao_corretor o
                        WHERE o.importacao_id = p_importacao AND o.chave_origem = pc.chave_origem
                          AND o.produto = pc.produto AND o.periodo = pc.periodo
                          AND o.linha_origem <> pc.linha_origem)) AS repetida
              FROM public.producao_corretor pc
             WHERE pc.tenant_id = v_tenant AND pc.importacao_id = p_importacao
             GROUP BY pc.linha_origem
        )
        SELECT l.linha_origem, l.chave, l.repetida, coalesce(p.ids, ARRAY[]::uuid[])
          FROM linhas l LEFT JOIN por_chave p USING (chave)
         ORDER BY l.linha_origem
    LOOP
"""


def _previa_original() -> str:
    inicio = _FUNCOES.index("CREATE FUNCTION public.producao_preparar_previa(")
    fim = _FUNCOES.index("$$;", inicio) + len("$$;")
    return _FUNCOES[inicio:fim].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE public.vinculos_producao"
        " ADD COLUMN automatico_pa boolean NOT NULL DEFAULT false"
    )
    previa = _previa_original()
    previa = previa.replace(
        "    v_depara uuid;", "    v_depara uuid;\n    v_automatico_pa boolean;"
    )
    inicio = previa.index("    FOR v_linha, v_chave, v_repetida IN")
    fim = previa.index("        SELECT v.corretor_id INTO", inicio)
    previa = previa[:inicio] + _CANDIDATOS_PREVIA + previa[fim:]
    previa = previa.replace(
        "SELECT v.corretor_id INTO v_depara",
        "SELECT v.corretor_id, v.automatico_pa INTO v_depara, v_automatico_pa",
    ).replace(
        "        IF v_repetida THEN\n",
        """        IF v_imp.fonte = 'bi_xlsx' AND cardinality(v_cands) > 1
           AND (v_repetida OR v_automatico_pa) THEN
            v_motivo := 'ambiguo';
        ELSIF v_repetida AND (v_imp.fonte <> 'bi_xlsx'
              OR (v_depara IS NULL AND cardinality(v_cands) = 0)) THEN
""",
    )
    op.execute(previa)
    publicar = _PUBLICAR.replace(
        "    v_imp public.importacoes_producao;",
        "    v_imp public.importacoes_producao;\n    v_vinculo_pa record;",
    ).replace(
        "                   criado_em = now();",
        "                   criado_em = now(), automatico_pa = false;",
    )
    op.execute(publicar.replace("    RETURN v_atual;", _APRENDER + "    RETURN v_atual;"))
    op.execute(
        _VINCULAR.replace(
            "           criado_em = now();",
            "           criado_em = now(), automatico_pa = false;",
        )
    )


def downgrade() -> None:
    op.execute(_previa_original())
    op.execute(_PUBLICAR)
    op.execute(_VINCULAR)
    op.execute("DELETE FROM public.vinculos_producao WHERE automatico_pa")
    op.execute("ALTER TABLE public.vinculos_producao DROP COLUMN automatico_pa")
