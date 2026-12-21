"""Spec 042: alias e código do Bradesco no casamento da produção, nome do prêmio aceito, coleta
parcial.

- producao_documentos / producao_candidatos (internas): fonte única dos candidatos da prévia, da
  publicação e do `producao-revincular`. Alias (`auto`/`aprovado`) e código da seguradora são
  `ampliado`: não disputam com o de-para manual.
- producao_preparar_previa: o de-para manual vence os candidatos; a chave repetida segue por
  ocorrência (spec 007, 9.4).
- producao_nomes_premio: nome mais recente no prêmio aceito, com a regra de carteira da RLS;
  crm_app continua sem ler premio_aceito_parcelas.
- coletas_bradesco aceita `parcial`; a descida converte em `erro`.

As duas funções vigentes (0025) são alteradas por troca exata de trechos: se a base mudou, a
migração falha em vez de desfazer o trabalho de outra. A descida recria as da 0025.
"""

from pathlib import Path

from sqlalchemy import text

from alembic import op, util

revision = "0069"
down_revision = "0066"
branch_labels = None
depends_on = None

_M25 = util.load_python_file(str(Path(__file__).parent), "0025_previa_blocos_bi.py")
SITUACOES = ("pendente", "rodando", "concluida", "precisa_login", "erro")

FUNCOES = r"""
CREATE FUNCTION public.producao_documentos(p_tenant uuid)
RETURNS TABLE (documento text, corretor_id uuid, por_codigo boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT c.documento, c.id, false
      FROM public.corretores c
     WHERE c.tenant_id = p_tenant AND c.documento IS NOT NULL AND c.anonimizado_em IS NULL
    UNION ALL
    -- só CNPJ: o código de CPF é um hash e não casa; o documento do cadastro vem primeiro
    SELECT v.codigo_na_seguradora, (array_agg(c.id))[1], true
      FROM public.vinculos_seguradora v
      JOIN public.corretores c ON (c.tenant_id, c.id) = (v.tenant_id, v.corretor_id)
     WHERE v.tenant_id = p_tenant AND v.seguradora = 'bradesco'
       AND v.status_verificado IN ('cadastrado', 'filial', 'produtor', 'em_processo')
       AND v.codigo_na_seguradora ~ '^\d{14}$' AND c.anonimizado_em IS NULL
       AND NOT EXISTS (SELECT 1 FROM public.corretores d
                        WHERE d.tenant_id = p_tenant AND d.documento = v.codigo_na_seguradora)
     GROUP BY v.codigo_na_seguradora
    HAVING count(*) = 1
$$;

-- p_corta: o BI corta o nome de origem em 32 antes de o banco normalizar a chave
CREATE FUNCTION public.producao_candidatos(p_tenant uuid, p_corta boolean)
RETURNS TABLE (chave text, corretor_id uuid, ampliado boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    WITH nomes_pa AS MATERIALIZED (
        SELECT DISTINCT p.nome_corretor, p.documento_corretor
          FROM public.premio_aceito_parcelas p
          JOIN public.importacoes_producao i
            ON (i.tenant_id, i.id) = (p.tenant_id, p.importacao_id)
         WHERE p.tenant_id = p_tenant AND i.situacao IN ('ativo', 'substituido')
    ), nomes (nome, corretor_id, ampliado) AS (
        SELECT c.nome, c.id, false
          FROM public.corretores c
         WHERE c.tenant_id = p_tenant AND c.anonimizado_em IS NULL
        UNION ALL
        SELECT p.nome_corretor, d.corretor_id, d.por_codigo
          FROM nomes_pa p
          JOIN public.producao_documentos(p_tenant) d ON d.documento = p.documento_corretor
        UNION ALL
        SELECT a.nome_na_seguradora, c.id, true
          FROM public.aliases_seguradora a
          JOIN public.corretores c ON (c.tenant_id, c.id) = (a.tenant_id, a.corretor_id)
         WHERE a.tenant_id = p_tenant AND a.seguradora = 'bradesco'
           AND a.status_revisao IN ('auto', 'aprovado') AND c.anonimizado_em IS NULL
    ), chaves AS (
        SELECT public.producao_chave(CASE WHEN p_corta THEN left(btrim(n.nome), 32)
                                          ELSE n.nome END) AS chave, n.corretor_id, n.ampliado
          FROM nomes n
    )
    SELECT c.chave, c.corretor_id, bool_and(c.ampliado)
      FROM chaves c WHERE c.chave IS NOT NULL
     GROUP BY c.chave, c.corretor_id
$$;

CREATE FUNCTION public.producao_nomes_premio()
RETURNS TABLE (corretor_id uuid, nome text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT c.id, u.nome_corretor
      FROM public.corretores c
      CROSS JOIN LATERAL (
        SELECT p.nome_corretor
          FROM public.premio_aceito_parcelas p
          JOIN public.importacoes_producao i
            ON (i.tenant_id, i.id) = (p.tenant_id, p.importacao_id) AND i.situacao = 'ativo'
         WHERE p.tenant_id = c.tenant_id AND p.corretor_id = c.id
         ORDER BY p.competencia DESC, p.id DESC LIMIT 1
      ) u
     WHERE c.tenant_id = (SELECT public.app_current_tenant()) AND c.anonimizado_em IS NULL
       AND ((SELECT public.app_current_papel()) IN ('gestor', 'administrativo')
            OR ((SELECT public.app_current_papel()) = 'comercial'
                AND c.responsavel_id = (SELECT public.app_current_usuario())))
$$;

REVOKE ALL ON FUNCTION public.producao_documentos(uuid),
    public.producao_candidatos(uuid, boolean), public.producao_nomes_premio() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.producao_nomes_premio() TO crm_app;
"""

# (função, [(início do trecho, fim exclusivo, trecho novo)])
TROCAS: dict[str, list[tuple[str, str, str]]] = {
    "producao_preparar_previa(uuid)": [
        (
            "    v_cands uuid[];\n",
            "    v_depara uuid;",
            "    v_cands uuid[];\n    v_base uuid[];\n    v_manual boolean;\n",
        ),
        (
            "           SET corretor_id = (SELECT c.id FROM public.corretores c",
            "        DELETE FROM public.premio_aceito_corretor r",
            """           SET corretor_id = d.corretor_id
          FROM (SELECT x.documento_corretor, m.corretor_id
                  FROM (SELECT DISTINCT q.documento_corretor
                          FROM public.premio_aceito_parcelas q
                         WHERE q.tenant_id = v_tenant AND q.importacao_id = p_importacao) x
                  LEFT JOIN public.producao_documentos(v_tenant) m
                    ON m.documento = x.documento_corretor) d
         WHERE d.documento_corretor = p.documento_corretor
           AND p.tenant_id = v_tenant AND p.importacao_id = p_importacao;
""",
        ),
        ("v_repetida, v_cands IN", "\n", "v_repetida, v_cands, v_base IN"),
        (
            "        WITH nomes_pa AS (",
            "        ), linhas AS (",
            """        WITH por_chave AS (
            SELECT c.chave, array_agg(c.corretor_id ORDER BY c.corretor_id) AS ids,
                   array_agg(c.corretor_id ORDER BY c.corretor_id)
                       FILTER (WHERE NOT c.ampliado) AS base
              FROM public.producao_candidatos(v_tenant, v_imp.fonte = 'bi_xlsx') c
             GROUP BY c.chave
""",
        ),
        (
            "coalesce(p.ids, ARRAY[]::uuid[])",
            "\n",
            "coalesce(p.ids, ARRAY[]::uuid[]),\n               coalesce(p.base, ARRAY[]::uuid[])",
        ),
        (
            "        v_escolhido := NULL;\n",
            "            v_motivo := 'ambiguo';\n        ELSIF v_repetida",
            """        v_escolhido := NULL;
        v_motivo := NULL;
        v_manual := v_depara IS NOT NULL AND NOT v_automatico_pa;
        IF v_manual THEN
            v_cands := v_base;  -- alias e código só entram sem de-para manual
        END IF;
        IF v_manual AND NOT v_repetida THEN
            v_escolhido := v_depara;
        ELSIF v_imp.fonte = 'bi_xlsx' AND cardinality(v_cands) > 1
           AND (v_repetida OR v_automatico_pa) THEN
""",
        ),
    ],
    "producao_publicar(uuid,uuid,text,date,jsonb)": [
        (
            "        ), candidatos AS (",
            "        SELECT ch.chave, r.ids[1]",
            """        ), resolvidos AS (
            SELECT c.chave, array_agg(c.corretor_id) AS ids
              FROM public.producao_candidatos(v_tenant, true) c GROUP BY c.chave
        )
""",
        )
    ],
}


def upgrade() -> None:
    op.execute(FUNCOES)
    conn = op.get_bind()
    for funcao, trocas in TROCAS.items():
        corpo = str(
            conn.execute(
                text("SELECT pg_get_functiondef(to_regprocedure('public.' || :f))"), {"f": funcao}
            ).scalar_one()
        )
        for de, ate, novo in trocas:
            if corpo.count(de) != 1:
                raise RuntimeError(f"{funcao} mudou; revisar a migração 0069")
            inicio = corpo.index(de)
            corpo = corpo[:inicio] + novo + corpo[corpo.index(ate, inicio) :]
        op.execute(corpo)
    _situacoes((*SITUACOES, "parcial"))


def downgrade() -> None:
    op.execute("UPDATE public.coletas_bradesco SET situacao = 'erro' WHERE situacao = 'parcial'")
    _situacoes(SITUACOES)
    _M25.upgrade()
    op.execute(
        "DROP FUNCTION public.producao_nomes_premio(),"
        " public.producao_candidatos(uuid, boolean), public.producao_documentos(uuid)"
    )


def _situacoes(valores: tuple[str, ...]) -> None:
    lista = ", ".join(f"'{v}'" for v in valores)
    op.execute(
        "ALTER TABLE public.coletas_bradesco"
        " DROP CONSTRAINT coletas_bradesco_situacao_check,"
        f" ADD CONSTRAINT coletas_bradesco_situacao_check CHECK (situacao IN ({lista}))"
    )
