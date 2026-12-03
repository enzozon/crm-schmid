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
        WITH chaves AS (
            SELECT DISTINCT public.producao_chave(left(btrim(p.nome_corretor), 32)) AS chave
              FROM public.premio_aceito_parcelas p
             WHERE p.tenant_id = v_tenant AND p.importacao_id = p_importacao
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
        ), invalidos AS (
            DELETE FROM public.vinculos_producao v
             USING resolvidos r
             WHERE v.tenant_id = v_tenant AND v.chave_origem = r.chave
               AND v.automatico_pa
               AND (cardinality(r.ids) > 1 OR v.corretor_id <> r.ids[1])
        )
        INSERT INTO public.vinculos_producao
            (tenant_id, chave_origem, corretor_id, criado_por, automatico_pa)
        SELECT DISTINCT v_tenant, r.chave, r.ids[1], v_usuario, true
          FROM resolvidos r
          JOIN public.premio_aceito_parcelas p
            ON r.chave = public.producao_chave(left(btrim(p.nome_corretor), 32))
           AND p.corretor_id = r.ids[1]
         WHERE p.tenant_id = v_tenant AND p.importacao_id = p_importacao
           AND cardinality(r.ids) = 1
           AND NOT EXISTS (
               SELECT 1 FROM public.vinculos_producao v
                WHERE v.tenant_id = v_tenant AND v.chave_origem = r.chave
           )
         ON CONFLICT (tenant_id, chave_origem) DO NOTHING;
    END IF;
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
    previa = (
        previa.replace(
            "public.producao_chave(c.nome) = v_chave",
            """public.producao_chave(CASE WHEN v_imp.fonte = 'bi_xlsx'
                               THEN left(btrim(c.nome), 32)
                               ELSE c.nome END) = v_chave""",
        )
        .replace(
            "public.producao_chave(pp.nome_corretor) = v_chave",
            """public.producao_chave(CASE WHEN v_imp.fonte = 'bi_xlsx'
                               THEN left(btrim(pp.nome_corretor), 32)
                               ELSE pp.nome_corretor END) = v_chave""",
        )
        .replace(
            "SELECT v.corretor_id INTO v_depara",
            "SELECT v.corretor_id, v.automatico_pa INTO v_depara, v_automatico_pa",
        )
        .replace(
            "        IF v_repetida THEN\n",
            """        IF v_imp.fonte = 'bi_xlsx' AND cardinality(v_cands) > 1
           AND (v_repetida OR v_automatico_pa) THEN
            v_motivo := 'ambiguo';
        ELSIF v_repetida AND (v_imp.fonte <> 'bi_xlsx'
              OR (v_depara IS NULL AND cardinality(v_cands) = 0)) THEN
""",
        )
    )
    op.execute(previa)
    publicar = _PUBLICAR.replace(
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
