"""Spec 039 / #355: cinco perguntas novas no pedido, para todas as corretoras.

- relacao_youse (e tipo, nome, área): relacionamento com funcionário da Youse ou da CNP.
- producao_zurich, dispensa_judicial, ranking_seguradoras e patrimonio_liquido: usadas na Zurich.
- Coluna nula = não respondida. ranking_seguradoras = [] é resposta: "ainda não tem ranking".
- Entram só no snapshot da seguradora que usa: as prévias prontas das outras não caem.
- O link "completar" responde o que está em aberto, sem reabrir os sócios nem trocar resposta dada.

As funções são alteradas por troca exata de trechos sobre a definição vigente: se a base mudou, a
migração falha em vez de desfazer o trabalho de outra.
"""

import os
from pathlib import Path

from sqlalchemy import Connection, text

from alembic import op, util

revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None

_0053 = util.load_python_file(str(Path(__file__).parent), "0053_socios_dados_cadastro.py")

_VALIDAR = """        -- Perguntas da spec 039: chave nula ou ausente = não mudou
        v_campo := 'relacao_youse';
        IF coalesce(jsonb_typeof(p_dados -> 'relacao_youse'), 'null') <> 'null' THEN
            IF jsonb_typeof(p_dados -> 'relacao_youse') IS DISTINCT FROM 'boolean' THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_patch := v_patch || jsonb_build_object(
                'relacao_youse', (p_dados ->> 'relacao_youse')::boolean);
            FOREACH v_txt IN ARRAY ARRAY['relacao_youse_tipo', 'relacao_youse_nome',
                                         'relacao_youse_area'] LOOP
                v_campo := v_txt;
                v_patch := v_patch || jsonb_build_object(v_txt,
                    CASE WHEN (p_dados ->> 'relacao_youse')::boolean THEN
                        public.cadastro_complemento_texto(p_dados, v_txt, true, 200) END);
            END LOOP;
        ELSIF p_modo <> 'criar' AND jsonb_strip_nulls(p_dados)
              ?| ARRAY['relacao_youse_tipo', 'relacao_youse_nome', 'relacao_youse_area'] THEN
            RAISE EXCEPTION 'valor';
        END IF;
        FOREACH v_txt IN ARRAY ARRAY['producao_zurich', 'patrimonio_liquido'] LOOP
            v_campo := v_txt;
            IF coalesce(jsonb_typeof(p_dados -> v_txt), 'null') <> 'null' THEN
                IF jsonb_typeof(p_dados -> v_txt) <> 'number' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_num := round((p_dados ->> v_txt)::numeric, 2);
                IF v_num < 0 OR v_num >= 1e13 THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_patch := v_patch || jsonb_build_object(v_txt, v_num);
            END IF;
        END LOOP;
        v_campo := 'dispensa_judicial';
        IF coalesce(jsonb_typeof(p_dados -> v_campo), 'null') <> 'null' THEN
            IF jsonb_typeof(p_dados -> v_campo) <> 'boolean' THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_patch := v_patch || jsonb_build_object(v_campo, p_dados -> v_campo);
        END IF;
        v_campo := 'ranking_seguradoras';
        IF coalesce(jsonb_typeof(p_dados -> v_campo), 'null') <> 'null' THEN
            DECLARE
                v_ranking jsonb := '[]';
                v_nomes text[] := '{}';
            BEGIN
                IF jsonb_typeof(p_dados -> 'ranking_seguradoras') <> 'array'
                   OR jsonb_array_length(p_dados -> 'ranking_seguradoras') > 10 THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                FOR v_s IN SELECT e FROM jsonb_array_elements(p_dados -> 'ranking_seguradoras') e
                LOOP
                    v_campo := 'ranking_seguradoras';
                    IF jsonb_typeof(v_s) <> 'object' OR EXISTS (
                        SELECT 1 FROM jsonb_object_keys(v_s) k
                         WHERE k NOT IN ('seguradora', 'percentual')) THEN
                        RAISE EXCEPTION 'valor';
                    END IF;
                    v_p := 'ranking_seguradoras.' || jsonb_array_length(v_ranking) || '.';
                    v_campo := v_p || 'seguradora';
                    v_txt := public.cadastro_complemento_texto(v_s, 'seguradora', true, 100);
                    -- mesmo nome com outra caixa, acento ou espaço é repetição
                    v_tipo := btrim(regexp_replace(regexp_replace(lower(normalize(v_txt, NFKD)),
                                    '[\\u0300-\\u036f]', '', 'g'), '\\s+', ' ', 'g'));
                    IF v_tipo = ANY (v_nomes) THEN
                        RAISE EXCEPTION 'valor';
                    END IF;
                    v_nomes := v_nomes || v_tipo;
                    v_campo := v_p || 'percentual';
                    IF jsonb_typeof(v_s -> 'percentual') IS DISTINCT FROM 'number' THEN
                        RAISE EXCEPTION 'valor';
                    END IF;
                    v_num := round((v_s ->> 'percentual')::numeric, 2);
                    IF v_num <= 0 OR v_num > 100 THEN
                        RAISE EXCEPTION 'valor';
                    END IF;
                    v_ranking := v_ranking || jsonb_build_array(
                        jsonb_build_object('seguradora', v_txt, 'percentual', v_num));
                END LOOP;
                v_campo := 'ranking_seguradoras';
                IF v_ranking <> '[]' AND (SELECT sum((e ->> 'percentual')::numeric)
                                            FROM jsonb_array_elements(v_ranking) e) <> 100 THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_patch := v_patch || jsonb_build_object('ranking_seguradoras', v_ranking);
            END;
        END IF;

        -- Sócios: valida todos antes de gravar
"""

# (função, [(antes, depois)])
TROCAS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "cadastro_gravar_complemento(uuid,uuid,jsonb,text)",
        [
            (
                "'retem_inss_cnpj', 'outra_corretora', 'outras_corretoras_cnpj'];",
                "'retem_inss_cnpj', 'outra_corretora', 'outras_corretoras_cnpj',"
                "\n        'relacao_youse', 'relacao_youse_tipo', 'relacao_youse_nome',"
                "\n        'relacao_youse_area', 'producao_zurich', 'dispensa_judicial',"
                "\n        'ranking_seguradoras', 'patrimonio_liquido'];",
            ),
            ("        -- Sócios: valida todos antes de gravar\n", _VALIDAR),
            (
                "                   outras_corretoras_cnpj = v_novo.outras_corretoras_cnpj\n",
                "                   outras_corretoras_cnpj = v_novo.outras_corretoras_cnpj,"
                "\n                   relacao_youse = v_novo.relacao_youse,"
                "\n                   relacao_youse_tipo = v_novo.relacao_youse_tipo,"
                "\n                   relacao_youse_nome = v_novo.relacao_youse_nome,"
                "\n                   relacao_youse_area = v_novo.relacao_youse_area,"
                "\n                   producao_zurich = v_novo.producao_zurich,"
                "\n                   dispensa_judicial = v_novo.dispensa_judicial,"
                "\n                   ranking_seguradoras = v_novo.ranking_seguradoras,"
                "\n                   patrimonio_liquido = v_novo.patrimonio_liquido\n",
            ),
        ],
    ),
    (
        "robo_snapshot(uuid,uuid)",
        [
            (
                "- 'responsavel_id' - 'corretor_id',\n",
                """- 'responsavel_id' - 'corretor_id'
                  - CASE WHEN s.seguradora = 'youse' THEN '{}'::text[] ELSE ARRAY[
                       'relacao_youse', 'relacao_youse_tipo', 'relacao_youse_nome',
                       'relacao_youse_area'] END
                  - CASE WHEN s.seguradora = 'zurich' THEN '{}'::text[] ELSE ARRAY[
                       'producao_zurich', 'dispensa_judicial', 'ranking_seguradoras',
                       'patrimonio_liquido'] END,
""",
            )
        ],
    ),
    (  # o link sem sócios não troca resposta já dada (false, 0 e [] são respostas)
        "publico_completar_dados(bytea,jsonb)",
        [
            (
                "    PERFORM public.cadastro_gravar_complemento("
                "v_tenant, v_pedido, p_dados, 'completar');\n",
                """    SELECT p_dados - (
               CASE WHEN c.relacao_youse IS NOT NULL THEN ARRAY['relacao_youse',
                    'relacao_youse_tipo', 'relacao_youse_nome', 'relacao_youse_area']
                    ELSE '{}'::text[] END
               || CASE WHEN c.producao_zurich IS NOT NULL THEN ARRAY['producao_zurich']
                    ELSE '{}'::text[] END
               || CASE WHEN c.dispensa_judicial IS NOT NULL THEN ARRAY['dispensa_judicial']
                    ELSE '{}'::text[] END
               || CASE WHEN c.ranking_seguradoras IS NOT NULL THEN ARRAY['ranking_seguradoras']
                    ELSE '{}'::text[] END
               || CASE WHEN c.patrimonio_liquido IS NOT NULL THEN ARRAY['patrimonio_liquido']
                    ELSE '{}'::text[] END) INTO p_dados
      FROM public.pedidos_cadastro c WHERE c.tenant_id = v_tenant AND c.id = v_pedido;
    PERFORM public.cadastro_gravar_complemento(v_tenant, v_pedido, p_dados, 'completar');
""",
            )
        ],
    ),
    (  # o nome do funcionário é dado pessoal de terceiro: sai com os sócios, e também sem eles
        "cadastro_expurgar_socios(integer,integer)",
        [
            (
                "     WHERE EXISTS (SELECT 1 FROM public.pedido_socios x\n"
                "                    WHERE x.tenant_id = c.tenant_id AND x.pedido_id = c.id)\n",
                "     WHERE (c.relacao_youse_nome IS NOT NULL\n"
                "            OR EXISTS (SELECT 1 FROM public.pedido_socios x\n"
                "                    WHERE x.tenant_id = c.tenant_id AND x.pedido_id = c.id))\n",
            ),
            (
                "SET socios_expurgados_em = now() WHERE",
                "SET socios_expurgados_em = now(),\n           relacao_youse_nome = NULL WHERE",
            ),
        ],
    ),
]

DDL = """
ALTER TABLE pedidos_cadastro
    ADD COLUMN relacao_youse boolean,
    ADD COLUMN relacao_youse_tipo text CHECK (length(relacao_youse_tipo) <= 200),
    ADD COLUMN relacao_youse_nome text CHECK (length(relacao_youse_nome) <= 200),
    ADD COLUMN relacao_youse_area text CHECK (length(relacao_youse_area) <= 200),
    ADD COLUMN producao_zurich numeric(15,2) CHECK (producao_zurich >= 0),
    ADD COLUMN dispensa_judicial boolean,
    ADD COLUMN ranking_seguradoras jsonb CHECK (jsonb_typeof(ranking_seguradoras) = 'array'),
    ADD COLUMN patrimonio_liquido numeric(15,2) CHECK (patrimonio_liquido >= 0),
    ADD CONSTRAINT pedidos_cadastro_relacao_youse CHECK (relacao_youse IS TRUE
        OR num_nonnulls(relacao_youse_tipo, relacao_youse_nome, relacao_youse_area) = 0);
COMMENT ON COLUMN pedidos_cadastro.ranking_seguradoras IS
    'nulo = não respondida; [] = a corretora declarou que ainda não tem ranking';
GRANT SELECT (relacao_youse, relacao_youse_tipo, relacao_youse_nome, relacao_youse_area,
    producao_zurich, dispensa_judicial, ranking_seguradoras, patrimonio_liquido)
    ON pedidos_cadastro TO crm_app;
"""

# nomes das perguntas sem resposta de um pedido com par aberto; do pedido, nada mais sai
FALTANDO = """
CREATE FUNCTION public.publico_completar_perguntas_faltando(p_token_hash bytea) RETURNS text[]
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_faltam text[];
BEGIN
    SELECT CASE WHEN c.socios_expurgados_em IS NOT NULL OR NOT EXISTS (
                     SELECT 1 FROM public.pedido_seguradoras s
                      WHERE s.tenant_id = c.tenant_id AND s.pedido_id = c.id
                        AND s.status NOT IN ('concluido', 'recusado', 'cancelado'))
                THEN '{}'
                ELSE array_remove(ARRAY[
                    CASE WHEN c.relacao_youse IS NULL THEN 'relacao_youse' END,
                    CASE WHEN c.producao_zurich IS NULL THEN 'producao_zurich' END,
                    CASE WHEN c.dispensa_judicial IS NULL THEN 'dispensa_judicial' END,
                    CASE WHEN c.ranking_seguradoras IS NULL THEN 'ranking_seguradoras' END,
                    CASE WHEN c.patrimonio_liquido IS NULL THEN 'patrimonio_liquido' END], NULL)
           END INTO v_faltam
      FROM public.portal_inquilino p
      JOIN public.pedidos_cadastro c ON c.tenant_id = p.tenant_id
     WHERE c.token_hash = p_token_hash
       AND c.token_revogado_em IS NULL AND c.token_expira_em > clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
    RETURN v_faltam;
END $$
"""

RESPONDER = """
CREATE FUNCTION public.publico_completar_perguntas(p_token_hash bytea, p_dados jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_campo text := 'token';
    v_estado text;
    v_detalhe text;
    v_tenant uuid;
    v_pedido uuid;
    v_cnpj text;
    v_faltam text[];
    v_dados jsonb;
BEGIN
    SELECT c.tenant_id, c.id, c.cnpj INTO v_tenant, v_pedido, v_cnpj
      FROM public.portal_inquilino p
      JOIN public.pedidos_cadastro c ON c.tenant_id = p.tenant_id
     WHERE c.token_hash = p_token_hash;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'token';
    END IF;
    -- mesma trava do complemento e do upload
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', v_tenant, v_cnpj), 0));
    PERFORM 1 FROM public.pedidos_cadastro c
     WHERE c.tenant_id = v_tenant AND c.id = v_pedido FOR UPDATE;
    v_faltam := public.publico_completar_perguntas_faltando(p_token_hash);
    v_campo := 'ja_preenchido';
    IF cardinality(v_faltam) = 0 THEN
        RAISE EXCEPTION 'ja_preenchido';
    END IF;
    -- o link só responde o que está em aberto: resposta já dada não é trocada
    v_campo := 'dados';
    SELECT coalesce(jsonb_object_agg(d.key, d.value), '{}') INTO v_dados
      FROM jsonb_each(p_dados) d
     WHERE d.key = ANY (v_faltam)
        OR ('relacao_youse' = ANY (v_faltam) AND d.key LIKE 'relacao\\_youse\\_%');
    FOREACH v_campo IN ARRAY v_faltam LOOP
        IF coalesce(jsonb_typeof(v_dados -> v_campo), 'null') = 'null' THEN
            RAISE EXCEPTION 'falta';
        END IF;
    END LOOP;
    PERFORM public.cadastro_gravar_complemento(v_tenant, v_pedido, v_dados, 'completar');
    v_campo := 'pedido';
    INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem, observacao)
    SELECT s.tenant_id, s.id, s.status, s.status, 'portal',
           'perguntas do cadastro respondidas pelo portal'
      FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido;
EXCEPTION WHEN OTHERS THEN
    GET STACKED DIAGNOSTICS v_estado = RETURNED_SQLSTATE, v_detalhe = PG_EXCEPTION_DETAIL;
    IF v_estado LIKE '40%' THEN
        RAISE EXCEPTION 'pedido_repetir' USING ERRCODE = v_estado, DETAIL = v_campo;
    END IF;
    IF v_estado = 'P0001' AND v_detalhe ~ '^[a-z_]+(\\.[a-z0-9_]+)*$' THEN
        v_campo := v_detalhe;  -- campo de cadastro_gravar_complemento
    END IF;
    RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
END $$
"""

NOVAS = (
    "publico_completar_perguntas_faltando(bytea)",
    "publico_completar_perguntas(bytea, jsonb)",
)
# o inventário do crm_publico passa a listar as duas funções novas (a lista da 0053 + elas)
_ITEM = "'public.publico_completar_dados(bytea, jsonb)'::regprocedure::text"
assert _0053.INVENTARIO.count(_ITEM) == 1, "inventário da 0053 mudou: ajuste a 0063"
INVENTARIO = _0053.INVENTARIO.replace(
    _ITEM, _ITEM + "".join(f", 'public.{f}'::regprocedure::text" for f in NOVAS)
)
COLUNAS = (
    "relacao_youse",
    "relacao_youse_tipo",
    "relacao_youse_nome",
    "relacao_youse_area",
    "producao_zurich",
    "dispensa_judicial",
    "ranking_seguradoras",
    "patrimonio_liquido",
)


def _aplicar(conn: Connection, *, descer: bool) -> None:
    for funcao, trocas in TROCAS:
        corpo = str(
            conn.execute(
                text("SELECT pg_get_functiondef(to_regprocedure('public.' || :f))"), {"f": funcao}
            ).scalar_one()
        )
        for antes, depois in reversed(trocas) if descer else trocas:
            de, para = (depois, antes) if descer else (antes, depois)
            if corpo.count(de) != 1:
                raise RuntimeError(f"{funcao} mudou; revisar a migração 0063")
            corpo = corpo.replace(de, para)
        op.execute(corpo)


def upgrade() -> None:
    op.execute(DDL)
    _aplicar(op.get_bind(), descer=False)
    op.execute(FALTANDO)
    op.execute(RESPONDER)
    for funcao in NOVAS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{funcao} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{funcao} TO crm_publico")
    op.execute(INVENTARIO)


def downgrade() -> None:
    conn = op.get_bind()
    com_dados = conn.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM pedidos_cadastro"
            f" WHERE num_nonnulls({', '.join(COLUNAS)}) > 0)"
        )
    ).scalar_one()
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "há perguntas respondidas; defina CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para descer"
        )
    for funcao in NOVAS:
        op.execute(f"DROP FUNCTION public.{funcao}")
    op.execute(_0053.INVENTARIO)
    _aplicar(conn, descer=True)
    op.execute("ALTER TABLE pedidos_cadastro DROP CONSTRAINT pedidos_cadastro_relacao_youse")
    op.execute("ALTER TABLE pedidos_cadastro " + ", ".join(f"DROP COLUMN {c}" for c in COLUNAS))
