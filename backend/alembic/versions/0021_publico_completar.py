"""portal público (spec 017f, F2b2): link "completar" (ler e adicionar seguradoras)

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-08

- publico_completar_ler(bytea): token válido (não expirado nem revogado) -> só a data de
  expiração. Nunca devolve dado do pedido (regra 5).
- publico_completar_pedido(bytea, jsonb): só adiciona seguradoras ao pedido do token, com
  aceite próprio (os 4 itens e a Ciência exatamente das seguradoras pedidas, regra 14). Cria par
  só para seguradora sem par ativo no CNPJ e sem par neste pedido (regras 3 e 4), sob a mesma
  trava por tenant e CNPJ da publico_criar_pedido. Resposta igual em qualquer caso.
- Falhas: P0001 'pedido_invalido' com DETAIL = campo; token inválido = DETAIL 'token'.
- publico_criar_pedido (0017) passa a exigir em p_dados.requisitos_versao a matriz que a API
  validou: confere com seguradora_config travada (FOR SHARE) depois da trava do CNPJ e grava essa
  mesma versão; divergência = SQLSTATE 40001 (503 repetir). CREATE OR REPLACE mantém os GRANTs.
- publico_completar_pedido revalida o token depois da trava (clock_timestamp, FOR UPDATE).
- Grava as Ciências na sequência usada pela API para conferir o hash.
- crm_publico ganha só EXECUTE nas duas; o inventário da 0017 roda de novo com elas na lista.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FINAIS = "('concluido', 'recusado', 'cancelado')"
ITENS_ACEITE = "'termo', 'ia_anthropic', 'envio_seguradoras', 'exclusao_12_meses'"
ASSINATURAS = ("publico_completar_ler(bytea)", "publico_completar_pedido(bytea, jsonb)")

CIENCIA_0017 = """    v_campo := 'aceite.seguradoras_ciencia';
    v_ciencia := ARRAY(SELECT DISTINCT jsonb_array_elements_text(
        v_aceite -> 'seguradoras_ciencia') ORDER BY 1);
    IF v_ciencia IS DISTINCT FROM v_segs THEN
        RAISE EXCEPTION 'valor';
    END IF;"""
VALIDAR_CIENCIA = """    v_campo := 'aceite.seguradoras_ciencia';
    v_ciencia := ARRAY(SELECT e.codigo FROM jsonb_array_elements_text(
        v_aceite -> 'seguradoras_ciencia') WITH ORDINALITY AS e(codigo, posicao)
        ORDER BY e.posicao);
    IF ARRAY(SELECT DISTINCT unnest(v_ciencia) ORDER BY 1) IS DISTINCT FROM v_segs THEN
        RAISE EXCEPTION 'valor';
    END IF;"""

FUNCOES = f"""
CREATE FUNCTION public.publico_completar_ler(p_token_hash bytea)
RETURNS timestamptz
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_expira timestamptz;
BEGIN
    SELECT c.token_expira_em INTO v_expira
      FROM public.portal_inquilino p
      JOIN public.pedidos_cadastro c ON c.tenant_id = p.tenant_id
     WHERE c.token_hash = p_token_hash
       AND c.token_revogado_em IS NULL AND c.token_expira_em > now();
    IF v_expira IS NULL THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
    RETURN v_expira;
END;
$$;

CREATE FUNCTION public.publico_completar_pedido(p_token_hash bytea, p_dados jsonb)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_campo text := 'portal';
    v_estado text;
    v_tenant uuid;
    v_pedido uuid;
    v_cnpj text;
    v_segs text[];
    v_itens text[];
    v_ciencia text[];
    v_aceite jsonb;
    v_texto text;
    v_seg text;
    v_par uuid;
BEGIN
    SELECT p.tenant_id INTO v_tenant FROM public.portal_inquilino p;
    IF v_tenant IS NULL THEN
        RAISE EXCEPTION 'portal sem inquilino';
    END IF;
    v_campo := 'token';
    SELECT c.id, c.cnpj INTO v_pedido, v_cnpj FROM public.pedidos_cadastro c
     WHERE c.tenant_id = v_tenant AND c.token_hash = p_token_hash
       AND c.token_revogado_em IS NULL AND c.token_expira_em > now();
    IF v_pedido IS NULL THEN
        RAISE EXCEPTION 'token';
    END IF;

    v_campo := 'dados';
    IF jsonb_typeof(p_dados) IS DISTINCT FROM 'object' THEN
        RAISE EXCEPTION 'tipo';
    END IF;
    v_campo := 'seguradoras';
    IF jsonb_typeof(p_dados -> 'seguradoras') IS DISTINCT FROM 'array'
       OR EXISTS (SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(
                      p_dados -> 'seguradoras') = 'array' THEN p_dados -> 'seguradoras' END) e
                   WHERE jsonb_typeof(e) <> 'string') THEN
        RAISE EXCEPTION 'tipo';
    END IF;
    v_segs := ARRAY(SELECT DISTINCT jsonb_array_elements_text(p_dados -> 'seguradoras') ORDER BY 1);
    IF cardinality(v_segs) = 0
       OR (SELECT count(*) FROM public.seguradora_config c
            WHERE c.tenant_id = v_tenant AND c.seguradora = ANY (v_segs)) <> cardinality(v_segs)
    THEN
        RAISE EXCEPTION 'valor';
    END IF;

    v_campo := 'aceite';
    v_aceite := p_dados -> 'aceite';
    IF jsonb_typeof(v_aceite) IS DISTINCT FROM 'object'
       OR jsonb_typeof(v_aceite -> 'termo_versao') IS DISTINCT FROM 'string'
       OR jsonb_typeof(v_aceite -> 'texto_sha256') IS DISTINCT FROM 'string'
       OR btrim(v_aceite ->> 'termo_versao') = ''
       OR v_aceite ->> 'texto_sha256' !~ '^[0-9a-f]{{64}}$' THEN
        RAISE EXCEPTION 'valor';
    END IF;
    FOREACH v_texto IN ARRAY ARRAY['itens', 'seguradoras_ciencia'] LOOP
        v_campo := 'aceite.' || v_texto;
        IF jsonb_typeof(v_aceite -> v_texto) IS DISTINCT FROM 'array'
           OR EXISTS (SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(
                          v_aceite -> v_texto) = 'array' THEN v_aceite -> v_texto END) e
                       WHERE jsonb_typeof(e) <> 'string') THEN
            RAISE EXCEPTION 'tipo';
        END IF;
    END LOOP;
    v_campo := 'aceite.itens';
    v_itens := ARRAY(SELECT jsonb_array_elements_text(v_aceite -> 'itens'));
    IF cardinality(v_itens) <> 4 OR NOT v_itens @> ARRAY[{ITENS_ACEITE}]
       OR NOT v_itens <@ ARRAY[{ITENS_ACEITE}] THEN
        RAISE EXCEPTION 'valor';
    END IF;
{VALIDAR_CIENCIA}

    -- mesma trava da publico_criar_pedido e da cadastro_mudar_status (regras 3 e 4)
    v_campo := 'seguradoras';
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', v_tenant, v_cnpj), 0));
    -- Trava pela identidade. Os predicados do token só são avaliados após a espera.
    v_campo := 'token';
    PERFORM 1 FROM public.pedidos_cadastro c
     WHERE c.tenant_id = v_tenant AND c.id = v_pedido FOR UPDATE;
    PERFORM 1 FROM public.pedidos_cadastro c
     WHERE c.tenant_id = v_tenant AND c.id = v_pedido AND c.token_hash = p_token_hash
       AND c.token_revogado_em IS NULL AND c.token_expira_em > clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'token';
    END IF;
    v_campo := 'aceite';
    INSERT INTO public.pedido_aceites (tenant_id, pedido_id, termo_versao, itens, texto_sha256,
        seguradoras_ciencia)
    VALUES (v_tenant, v_pedido, btrim(v_aceite ->> 'termo_versao'), v_itens,
        decode(v_aceite ->> 'texto_sha256', 'hex'), v_ciencia);
    v_campo := 'seguradoras';
    FOREACH v_seg IN ARRAY v_segs LOOP
        IF NOT EXISTS (SELECT 1 FROM public.pedido_seguradoras s
                        WHERE s.tenant_id = v_tenant AND s.cnpj = v_cnpj AND s.seguradora = v_seg
                          AND (s.status NOT IN {FINAIS} OR s.pedido_id = v_pedido)) THEN
            INSERT INTO public.pedido_seguradoras (tenant_id, pedido_id, seguradora, cnpj)
            VALUES (v_tenant, v_pedido, v_seg, v_cnpj)
            RETURNING id INTO v_par;
            INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem, observacao)
            VALUES (v_tenant, v_par, NULL, 'pendente', 'portal', 'completar');
            -- regra 6: a versão da matriz que valia quando a seguradora entrou no pedido
            UPDATE public.pedidos_cadastro c
               SET requisitos_versao = c.requisitos_versao || jsonb_build_object(v_seg,
                   (SELECT g.versao FROM public.seguradora_config g
                     WHERE g.tenant_id = v_tenant AND g.seguradora = v_seg))
             WHERE c.tenant_id = v_tenant AND c.id = v_pedido;
        END IF;
    END LOOP;
EXCEPTION WHEN OTHERS THEN
    -- nunca repassar a mensagem original: cast e constraint trazem o valor ou a linha
    GET STACKED DIAGNOSTICS v_estado = RETURNED_SQLSTATE;
    IF v_estado LIKE '40%' THEN
        RAISE EXCEPTION 'pedido_repetir' USING ERRCODE = v_estado, DETAIL = v_campo;
    END IF;
    RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
END;
$$;
"""


def _migracao(arquivo: str) -> Any:
    caminho = Path(__file__).with_name(arquivo)
    spec = importlib.util.spec_from_file_location(f"migracao_{caminho.stem}", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _trocar(sql: str, antigo: str, novo: str) -> str:
    if sql.count(antigo) != 1:
        raise RuntimeError("publico_criar_pedido da 0017 mudou: ajuste a 0021")
    return sql.replace(antigo, novo)


def _criar_pedido() -> tuple[str, str]:
    """(original da 0017, versão da 0021). A 0021 confere, depois da trava, que a matriz validada
    pela API (`requisitos_versao` em p_dados) é a vigente, trava essas linhas (FOR SHARE) e grava
    exatamente essa versão: validação e gravação saem do mesmo snapshot (regra 6)."""
    funcoes: str = _migracao("0017_cadastro_seguradoras.py").FUNCOES
    inicio = funcoes.index("CREATE FUNCTION public.publico_criar_pedido(")
    original = funcoes[inicio : funcoes.index("\n$$;\n", inicio) + len("\n$$;\n")]
    original = _trocar(original, "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION")
    novo = _trocar(
        original, "    v_seg text;\nBEGIN", "    v_seg text;\n    v_versoes jsonb;\nBEGIN"
    )
    novo = _trocar(
        novo,
        "    -- regra 4: CNPJ com par ativo",
        """    v_campo := 'requisitos';
    SELECT jsonb_object_agg(g.seguradora, g.versao) INTO v_versoes FROM (
        SELECT c.seguradora, c.versao FROM public.seguradora_config c
         WHERE c.tenant_id = v_tenant AND c.seguradora = ANY (v_segs) FOR SHARE) g;
    IF v_versoes IS DISTINCT FROM p_dados -> 'requisitos_versao' THEN
        -- a matriz mudou depois da validação: o cliente repete (503 Retry-After)
        RAISE EXCEPTION 'matriz_mudou' USING ERRCODE = '40001';
    END IF;
    -- regra 4: CNPJ com par ativo""",
    )
    novo = _trocar(
        novo,
        """        (SELECT jsonb_object_agg(c.seguradora, c.versao) FROM public.seguradora_config c
          WHERE c.tenant_id = v_tenant AND c.seguradora = ANY (v_segs)),""",
        "        v_versoes,",
    )
    novo = _trocar(novo, CIENCIA_0017, VALIDAR_CIENCIA)
    return original, novo


CRIAR_PEDIDO_0017, CRIAR_PEDIDO = _criar_pedido()


def _inventario() -> str:
    """Inventário da 0019 com as duas funções novas na lista do que o crm_publico executa."""
    modulo = _migracao("0019_publico_evento.py")
    antigo = "'public.publico_evento(text, text)'::regprocedure::text)"
    novas = "".join(f", 'public.{a}'::regprocedure::text" for a in ASSINATURAS)
    novo = f"'public.publico_evento(text, text)'::regprocedure::text{novas})"
    sql: str = modulo.INVENTARIO
    if sql.count(antigo) != 1:
        raise RuntimeError("inventário da 0019 mudou: ajuste a 0021")
    return sql.replace(antigo, novo)


INVENTARIO = _inventario()


def upgrade() -> None:
    op.execute(CRIAR_PEDIDO)
    op.execute(FUNCOES)
    for assinatura in ASSINATURAS:
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_publico")
    op.execute(INVENTARIO)


def downgrade() -> None:
    for assinatura in ASSINATURAS:
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute(CRIAR_PEDIDO_0017)
