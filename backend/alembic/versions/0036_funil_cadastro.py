"""funil do cadastro com dados parciais (spec 020, T20-1)

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-10

- cadastro_leads (rascunho + lead), cadastro_lead_historico e funil_etapas_dia: ENABLE + FORCE
  RLS, política _operador para crm_owner e leitura do crm_app só no tenant e só para gestor e
  administrativo. crm_app: só SELECT; crm_publico: nada. Escrita só pelas funções.
- Nunca há dado bancário no rascunho: lista fechada na função (funil_validar_dados) e CHECK.
- publico_rascunho_*: localizam o rascunho só pelo SHA-256 do token (24 h desde a última gravação;
  link "continuar": 7 dias). Vencido = inexistente (DETAIL 'token').
- publico_funil_evento: contagem anônima por dia × etapa × ação (campo de lista fechada).
- publico_criar_pedido ganha p_rascunho_hash (DEFAULT NULL): a versão da 0021 vira a interna
  cadastro_criar_pedido_portal (sem EXECUTE para ninguém) e a nova só acrescenta o vínculo (regra
  7): mesmo CNPJ, token vigente e lead sem pedido; senão ignora em silêncio.
- funil_lead_atualizar / funil_lead_gerar_link (crm_app): conferem tenant e papel por dentro.
- funil_expurgar_leads (crm_owner): 90 dias sem retomada, sem link vigente (regra 11).
- Falhas: P0001 'pedido_invalido' com DETAIL = campo (nunca o valor), como na 0017.
- Numeração: a 0036 da t194 (019 Delta 1) ainda não está na main; ao mesclar, renumerar para 0037
  com down_revision = '0036'.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROIBIDOS = ("banco_codigo", "agencia", "conta", "digito", "pix_tipo", "pix_chave", "pagamento")
CONTATO = ("cnpj", "razao_social", "contato_nome", "email", "telefone", "whatsapp")
TEXTOS = (
    *CONTATO, "susep", "cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf",
    "inscricao_municipal",
)  # fmt: skip
# nomes (nunca valores) dos campos do assistente; fora da lista vira 'outro'
CAMPOS_FUNIL = (
    *TEXTOS, "multicalculo", "foco", "producao_ano", "simples", "aliquota_iss", "seguradoras",
    "documentos", *PROIBIDOS[:-1], "aceite",
)  # fmt: skip


def _lista(nomes: Sequence[str]) -> str:
    return ", ".join(f"'{n}'" for n in nomes)


TABELAS = ("cadastro_leads", "cadastro_lead_historico", "funil_etapas_dia")
PUBLICAS = (
    "publico_rascunho_criar(bytea, jsonb, text, bytea)",
    "publico_rascunho_salvar(bytea, integer, jsonb)",
    "publico_rascunho_ler(bytea)",
    "publico_rascunho_descartar(bytea)",
    "publico_funil_evento(integer, text, text, integer)",
    "publico_criar_pedido(jsonb, bytea, bytea)",
)
APP = ("funil_lead_atualizar(uuid, jsonb)", "funil_lead_gerar_link(uuid, bytea)")
INTERNAS = ("funil_validar_dados(jsonb)", "funil_expurgar_leads(integer)")

DDL = rf"""
CREATE TABLE cadastro_leads (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    token_hash bytea UNIQUE CHECK (octet_length(token_hash) = 32),
    token_expira_em timestamptz,
    cnpj text NOT NULL CHECK (cnpj ~ '^\d{{14}}$'),
    razao_social text CHECK (length(razao_social) <= 200),
    contato_nome text CHECK (length(contato_nome) <= 200),
    email text CHECK (email ~ '^[^@\s]+@[^@\s]+$' AND length(email) <= 200),
    telefone text CHECK (length(telefone) <= 200),
    whatsapp text CHECK (length(whatsapp) <= 200),
    dados jsonb NOT NULL DEFAULT '{{}}' CHECK (jsonb_typeof(dados) = 'object'),
    etapa_concluida smallint NOT NULL CHECK (etapa_concluida BETWEEN 1 AND 4),
    aviso_versao text NOT NULL CHECK (btrim(aviso_versao) <> ''),
    aviso_hash bytea NOT NULL CHECK (octet_length(aviso_hash) = 32),
    status text NOT NULL DEFAULT 'a_ligar'
        CHECK (status IN ('a_ligar', 'liguei', 'retomou', 'nao_quer', 'sem_resposta')),
    responsavel_id uuid,
    observacao text CHECK (length(observacao) <= 1000),
    pedido_id uuid REFERENCES pedidos_cadastro (id) ON DELETE SET NULL,
    criado_em timestamptz NOT NULL DEFAULT now(),
    retomado_em timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, responsavel_id) REFERENCES usuarios (tenant_id, id),
    CONSTRAINT cadastro_leads_sem_bancario CHECK (NOT dados ?| array[{_lista(PROIBIDOS)}]),
    CONSTRAINT cadastro_leads_dados_tamanho CHECK (pg_column_size(dados) <= 8192),
    CONSTRAINT cadastro_leads_telefone
        CHECK (pedido_id IS NOT NULL OR telefone IS NOT NULL OR whatsapp IS NOT NULL)
);
CREATE INDEX cadastro_leads_cnpj ON cadastro_leads (tenant_id, cnpj);
CREATE INDEX cadastro_leads_retomado ON cadastro_leads (retomado_em);

CREATE TABLE cadastro_lead_historico (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL,
    lead_id uuid NOT NULL,
    autor_id uuid,
    tipo text NOT NULL CHECK (tipo IN ('status', 'responsavel', 'observacao', 'link',
                                       'retomada', 'conversao')),
    de text,
    para text,
    criado_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, lead_id) REFERENCES cadastro_leads (tenant_id, id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, autor_id) REFERENCES usuarios (tenant_id, id)
);
CREATE INDEX cadastro_lead_historico_lead ON cadastro_lead_historico (lead_id);

CREATE TABLE funil_etapas_dia (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    dia date NOT NULL,
    etapa smallint NOT NULL CHECK (etapa BETWEEN 1 AND 5),
    acao text NOT NULL CHECK (acao IN ('entrou', 'concluiu', 'saiu')),
    campo text NOT NULL DEFAULT '' CHECK (campo IN ('', 'outro', {_lista(CAMPOS_FUNIL)})),
    faixa smallint NOT NULL DEFAULT 0 CHECK (faixa BETWEEN 0 AND 5),
    total bigint NOT NULL DEFAULT 0,
    segundos_soma bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (tenant_id, dia, etapa, acao, campo, faixa)
);
"""

POLITICAS = "".join(
    f"""
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
CREATE POLICY {t}_operador ON {t} TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY {t}_ver ON {t} FOR SELECT TO crm_app USING (
    tenant_id = (SELECT app_current_tenant())
    AND (SELECT app_current_papel()) IN ('gestor', 'administrativo'));
REVOKE ALL ON {t} FROM PUBLIC, crm_app, crm_publico;
GRANT SELECT ON {t} TO crm_app;
"""
    for t in TABELAS
) + ("REVOKE ALL ON SEQUENCE cadastro_lead_historico_id_seq FROM PUBLIC, crm_app, crm_publico;\n")

# Repassa P0001 'pedido_invalido' (DETAIL já é o campo) e 40* (o app repete); o resto vira
# P0001 com o campo corrente: cast e constraint trazem o valor na mensagem original.
REPASSE = """
EXCEPTION WHEN OTHERS THEN
    IF SQLSTATE LIKE '40%' OR SQLERRM = 'pedido_invalido' THEN
        RAISE;
    END IF;
    RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
END;
$$;
"""
SD = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"

FUNCOES = rf"""
-- Valida as chaves do rascunho (CAMPOS_RASCUNHO) e normaliza textos (btrim, vazio = null).
CREATE FUNCTION public.funil_validar_dados(p_dados jsonb) RETURNS jsonb
LANGUAGE plpgsql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_campo text := 'dados';
    v_valor jsonb;
    v_tipo text;
    v_texto text;
    v_saida jsonb := '{{}}';
BEGIN
    IF jsonb_typeof(p_dados) IS DISTINCT FROM 'object' THEN
        RAISE EXCEPTION 'valor';
    END IF;
    FOR v_campo, v_valor IN SELECT e.key, e.value FROM jsonb_each(p_dados) e ORDER BY e.key LOOP
        IF v_campo IN ({_lista(PROIBIDOS)}) THEN
            RAISE EXCEPTION 'valor';  -- DETAIL = a chave bancária (nome fixo, nunca o valor)
        END IF;
        v_tipo := CASE
            WHEN v_campo IN ({_lista(TEXTOS)}) THEN 'string'
            WHEN v_campo IN ('multicalculo', 'foco', 'seguradoras') THEN 'array'
            WHEN v_campo IN ('producao_ano', 'aliquota_iss') THEN 'number'
            WHEN v_campo IN ('simples', 'autopreenchimento_falhou') THEN 'boolean' END;
        IF v_tipo IS NULL THEN
            v_campo := 'dados';  -- a chave vem do cliente: não ecoar
            RAISE EXCEPTION 'valor';
        END IF;
        IF jsonb_typeof(v_valor) = 'null' THEN
            v_saida := v_saida || jsonb_build_object(v_campo, NULL);
            CONTINUE;
        END IF;
        IF jsonb_typeof(v_valor) <> v_tipo THEN
            RAISE EXCEPTION 'valor';
        END IF;
        IF v_tipo = 'string' THEN
            v_texto := nullif(btrim(v_valor #>> '{{}}'), '');
            IF length(v_texto) > 200
               OR (v_campo = 'cnpj'
                   AND (v_texto !~ '^\d{{14}}$' OR NOT public.cnpj_valido(v_texto)))
               OR (v_campo = 'email' AND v_texto !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$')
               OR (v_campo IN ('telefone', 'whatsapp') AND (v_texto !~ '^\+?[0-9 ()-]+$'
                   OR length(regexp_replace(v_texto, '\D', '', 'g')) NOT BETWEEN 10 AND 13))
               OR (v_campo = 'uf' AND upper(v_texto) !~ '^[A-Z]{{2}}$')
               OR (v_campo = 'cep' AND translate(v_texto, '.-', '') !~ '^[0-9]{{8}}$') THEN
                RAISE EXCEPTION 'valor';
            END IF;
            IF v_campo = 'uf' THEN
                v_texto := upper(v_texto);
            ELSIF v_campo = 'cep' THEN
                v_texto := translate(v_texto, '.-', '');
            END IF;
            v_saida := v_saida || jsonb_build_object(v_campo, v_texto);
        ELSIF v_tipo = 'array' THEN
            IF jsonb_array_length(v_valor) > 30
               OR EXISTS (SELECT 1 FROM jsonb_array_elements(v_valor) e
                           WHERE jsonb_typeof(e) <> 'string' OR length(e #>> '{{}}') > 100) THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_saida := v_saida || jsonb_build_object(v_campo, v_valor);
        ELSIF v_tipo = 'number' THEN
            IF (v_valor::text)::numeric < 0
               OR (v_campo = 'aliquota_iss' AND (v_valor::text)::numeric > 5) THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_saida := v_saida || jsonb_build_object(v_campo, v_valor);
        ELSE
            v_saida := v_saida || jsonb_build_object(v_campo, v_valor);
        END IF;
    END LOOP;
    RETURN v_saida;
EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
END;
$$;

CREATE FUNCTION public.publico_rascunho_criar(
    p_hash bytea, p_dados jsonb, p_aviso_versao text, p_aviso_hash bytea)
RETURNS void LANGUAGE plpgsql {SD} AS $$
DECLARE
    v_campo text := 'portal';
    v_tenant uuid;
    v_d jsonb;
BEGIN
    SELECT p.tenant_id INTO v_tenant FROM public.portal_inquilino p;
    IF v_tenant IS NULL THEN
        RAISE EXCEPTION 'sem portal';
    END IF;
    v_campo := 'aviso';
    IF coalesce(btrim(p_aviso_versao), '') = '' OR length(p_aviso_versao) > 40
       OR octet_length(p_aviso_hash) IS DISTINCT FROM 32 THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'token';
    IF octet_length(p_hash) IS DISTINCT FROM 32 THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_d := public.funil_validar_dados(p_dados);
    FOREACH v_campo IN ARRAY ARRAY['cnpj', 'contato_nome', 'email'] LOOP
        IF v_d ->> v_campo IS NULL THEN
            RAISE EXCEPTION 'valor';
        END IF;
    END LOOP;
    v_campo := 'telefone';
    IF v_d ->> 'telefone' IS NULL AND v_d ->> 'whatsapp' IS NULL THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'dados';
    IF pg_column_size(v_d - ARRAY[{_lista(CONTATO)}]) > 8192 THEN
        RAISE EXCEPTION 'valor';
    END IF;
    INSERT INTO public.cadastro_leads (tenant_id, token_hash, token_expira_em, cnpj,
        razao_social, contato_nome, email, telefone, whatsapp, dados, etapa_concluida,
        aviso_versao, aviso_hash)
    VALUES (v_tenant, p_hash, now() + interval '24 hours', v_d ->> 'cnpj',
        v_d ->> 'razao_social', v_d ->> 'contato_nome', v_d ->> 'email', v_d ->> 'telefone',
        v_d ->> 'whatsapp', v_d - ARRAY[{_lista(CONTATO)}], 1, btrim(p_aviso_versao),
        p_aviso_hash);
{REPASSE}
CREATE FUNCTION public.publico_rascunho_salvar(p_hash bytea, p_etapa integer, p_dados jsonb)
RETURNS void LANGUAGE plpgsql {SD} AS $$
DECLARE
    v_campo text := 'token';
    v_lead public.cadastro_leads;
    v_d jsonb;
    v_resto jsonb;
BEGIN
    SELECT l.* INTO v_lead FROM public.cadastro_leads l
      JOIN public.portal_inquilino p ON p.tenant_id = l.tenant_id
     WHERE l.token_hash = p_hash AND l.token_expira_em > now()
       FOR UPDATE OF l;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'etapa';
    IF p_etapa IS NULL OR p_etapa NOT BETWEEN 1 AND 4 THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_d := public.funil_validar_dados(p_dados);
    v_campo := 'cnpj';  -- imutável: outro CNPJ = rascunho novo, com novo aceite (regra 2)
    IF v_d ? 'cnpj' AND v_d ->> 'cnpj' IS DISTINCT FROM v_lead.cnpj THEN
        RAISE EXCEPTION 'valor';
    END IF;
    FOREACH v_campo IN ARRAY ARRAY['contato_nome', 'email'] LOOP
        IF v_d ? v_campo AND v_d ->> v_campo IS NULL THEN
            RAISE EXCEPTION 'valor';
        END IF;
    END LOOP;
    v_campo := 'telefone';
    -- o enviado (inclusive null) sobrepõe o gravado; sobra ao menos um dos dois?
    IF NOT jsonb_strip_nulls(jsonb_build_object('telefone', v_lead.telefone,
            'whatsapp', v_lead.whatsapp) || v_d) ?| ARRAY['telefone', 'whatsapp'] THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'dados';
    v_resto := v_lead.dados || (v_d - ARRAY[{_lista(CONTATO)}]);
    IF pg_column_size(v_resto) > 8192 THEN
        RAISE EXCEPTION 'valor';
    END IF;
    -- contato sempre nas colunas (a razão social também é editável na etapa 3)
    UPDATE public.cadastro_leads l SET
        razao_social = CASE WHEN v_d ? 'razao_social' THEN v_d ->> 'razao_social'
                            ELSE l.razao_social END,
        contato_nome = coalesce(v_d ->> 'contato_nome', l.contato_nome),
        email = coalesce(v_d ->> 'email', l.email),
        telefone = CASE WHEN v_d ? 'telefone' THEN v_d ->> 'telefone' ELSE l.telefone END,
        whatsapp = CASE WHEN v_d ? 'whatsapp' THEN v_d ->> 'whatsapp' ELSE l.whatsapp END,
        dados = v_resto,
        etapa_concluida = GREATEST(l.etapa_concluida, p_etapa),
        token_expira_em = GREATEST(l.token_expira_em, now() + interval '24 hours'),
        retomado_em = now(),
        status = CASE WHEN l.status IN ('a_ligar', 'retomou') THEN l.status ELSE 'retomou' END
     WHERE l.id = v_lead.id;
    IF v_lead.status NOT IN ('a_ligar', 'retomou') THEN
        INSERT INTO public.cadastro_lead_historico (tenant_id, lead_id, tipo, de, para)
        VALUES (v_lead.tenant_id, v_lead.id, 'status', v_lead.status, 'retomou');
    END IF;
    INSERT INTO public.cadastro_lead_historico (tenant_id, lead_id, tipo, para)
    VALUES (v_lead.tenant_id, v_lead.id, 'retomada', p_etapa::text);
{REPASSE}
CREATE FUNCTION public.publico_rascunho_ler(p_hash bytea) RETURNS jsonb
LANGUAGE plpgsql STABLE {SD} AS $$
DECLARE
    v_saida jsonb;
BEGIN
    SELECT jsonb_build_object(
        'etapa_concluida', l.etapa_concluida,
        'contato', jsonb_build_object('cnpj', l.cnpj, 'razao_social', l.razao_social,
            'contato_nome', l.contato_nome, 'email', l.email, 'telefone', l.telefone,
            'whatsapp', l.whatsapp),
        'dados', l.dados,
        'expira_em', l.token_expira_em) INTO v_saida
      FROM public.cadastro_leads l
      JOIN public.portal_inquilino p ON p.tenant_id = l.tenant_id
     WHERE l.token_hash = p_hash AND l.token_expira_em > now();
    IF v_saida IS NULL THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
    RETURN v_saida;
END;
$$;

-- Revogação pelo corretor (D-20-10): some com o histórico; nada muda se o token não existe.
CREATE FUNCTION public.publico_rascunho_descartar(p_hash bytea) RETURNS void
LANGUAGE sql {SD} AS $$
    DELETE FROM public.cadastro_leads l USING public.portal_inquilino p
     WHERE l.tenant_id = p.tenant_id AND l.token_hash = p_hash
$$;

CREATE FUNCTION public.publico_funil_evento(
    p_etapa integer, p_acao text, p_campo text, p_segundos integer)
RETURNS void LANGUAGE plpgsql {SD} AS $$
DECLARE
    v_campo text := 'portal';
    v_tenant uuid;
    v_segundos integer := 0;
    v_nome text := '';
BEGIN
    SELECT p.tenant_id INTO v_tenant FROM public.portal_inquilino p;
    IF v_tenant IS NULL THEN
        RAISE EXCEPTION 'sem portal';
    END IF;
    v_campo := 'etapa';
    IF p_etapa IS NULL OR p_etapa NOT BETWEEN 1 AND 5 THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'acao';
    IF p_acao IS NULL OR p_acao NOT IN ('entrou', 'concluiu', 'saiu') THEN
        RAISE EXCEPTION 'valor';
    END IF;
    IF p_acao = 'concluiu' THEN  -- só concluiu leva tempo, com o teto de 1 hora
        v_segundos := LEAST(GREATEST(coalesce(p_segundos, 0), 0), 3600);
    ELSIF p_acao = 'saiu' AND p_campo IS NOT NULL THEN
        v_nome := CASE WHEN p_campo IN ({_lista(CAMPOS_FUNIL)}) THEN p_campo ELSE 'outro' END;
    END IF;
    v_campo := 'portal';
    INSERT INTO public.funil_etapas_dia AS f
        (tenant_id, dia, etapa, acao, campo, faixa, total, segundos_soma)
    VALUES (v_tenant, (now() AT TIME ZONE 'America/Sao_Paulo')::date, p_etapa, p_acao, v_nome,
        CASE WHEN p_acao <> 'concluiu' THEN 0 WHEN v_segundos <= 30 THEN 1
             WHEN v_segundos <= 120 THEN 2 WHEN v_segundos <= 600 THEN 3
             WHEN v_segundos <= 1800 THEN 4 ELSE 5 END,
        1, v_segundos)
    ON CONFLICT (tenant_id, dia, etapa, acao, campo, faixa)
    DO UPDATE SET total = f.total + 1, segundos_soma = f.segundos_soma + v_segundos;
{REPASSE}
-- Regra 7: o pedido vale mais que o vínculo. Token ausente, vencido, de outro CNPJ ou de lead já
-- convertido: o pedido sai igual e nenhum lead muda.
CREATE FUNCTION public.publico_criar_pedido(
    p_dados jsonb, p_token_hash bytea, p_rascunho_hash bytea DEFAULT NULL)
RETURNS text LANGUAGE plpgsql {SD} AS $$
DECLARE
    v_protocolo text;
    v_pedido public.pedidos_cadastro;
    v_lead public.cadastro_leads;
BEGIN
    v_protocolo := public.cadastro_criar_pedido_portal(p_dados, p_token_hash);
    IF p_rascunho_hash IS NULL THEN
        RETURN v_protocolo;
    END IF;
    SELECT * INTO v_pedido FROM public.pedidos_cadastro c WHERE c.token_hash = p_token_hash;
    SELECT * INTO v_lead FROM public.cadastro_leads l
     WHERE l.tenant_id = v_pedido.tenant_id AND l.token_hash = p_rascunho_hash
       AND l.cnpj = v_pedido.cnpj AND l.pedido_id IS NULL AND l.token_expira_em > now()
       FOR UPDATE;
    IF FOUND THEN
        UPDATE public.cadastro_leads SET pedido_id = v_pedido.id, status = 'retomou',
            dados = '{{}}', razao_social = NULL, contato_nome = NULL, email = NULL,
            telefone = NULL, whatsapp = NULL, token_hash = NULL, token_expira_em = NULL
         WHERE id = v_lead.id;
        IF v_lead.status <> 'retomou' THEN
            INSERT INTO public.cadastro_lead_historico (tenant_id, lead_id, tipo, de, para)
            VALUES (v_lead.tenant_id, v_lead.id, 'status', v_lead.status, 'retomou');
        END IF;
        INSERT INTO public.cadastro_lead_historico (tenant_id, lead_id, tipo, para)
        VALUES (v_lead.tenant_id, v_lead.id, 'conversao', v_protocolo);
    END IF;
    RETURN v_protocolo;
END;
$$;

-- Lead do tenant da sessão, só gestor e administrativo (42501 = 403; P0002 = 404).
CREATE FUNCTION public.funil_lead_atualizar(p_id uuid, p_mudancas jsonb) RETURNS void
LANGUAGE plpgsql {SD} AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_papel public.papel_usuario := public.app_current_papel();
    v_autor uuid := public.app_current_usuario();
    v_lead public.cadastro_leads;
    v_campo text := 'dados';
    v_status text;
    v_resp uuid;
    v_obs text;
BEGIN
    IF v_tenant IS NULL OR v_autor IS NULL OR v_papel IS NULL
       OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO v_lead FROM public.cadastro_leads
     WHERE tenant_id = v_tenant AND id = p_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lead não encontrado' USING ERRCODE = 'P0002';
    END IF;
    v_status := v_lead.status;
    v_resp := v_lead.responsavel_id;
    v_obs := v_lead.observacao;
    BEGIN
        IF jsonb_typeof(p_mudancas) IS DISTINCT FROM 'object'
           OR NOT p_mudancas ?| ARRAY['status', 'responsavel_id', 'observacao']
           OR EXISTS (SELECT 1 FROM jsonb_object_keys(p_mudancas) k
                       WHERE k NOT IN ('status', 'responsavel_id', 'observacao')) THEN
            RAISE EXCEPTION 'valor';
        END IF;
        IF p_mudancas ? 'status' THEN
            v_campo := 'status';
            v_status := p_mudancas ->> 'status';
            IF jsonb_typeof(p_mudancas -> 'status') IS DISTINCT FROM 'string'
               OR v_status NOT IN ('a_ligar', 'liguei', 'retomou', 'nao_quer', 'sem_resposta')
            THEN
                RAISE EXCEPTION 'valor';
            END IF;
        END IF;
        IF p_mudancas ? 'responsavel_id' THEN
            v_campo := 'responsavel_id';
            v_resp := (p_mudancas ->> 'responsavel_id')::uuid;
            IF v_resp IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM public.usuarios u
                 WHERE u.tenant_id = v_tenant AND u.id = v_resp AND u.ativo AND NOT u.pendente
                   AND u.papel IN ('gestor', 'administrativo')) THEN
                RAISE EXCEPTION 'valor';
            END IF;
        END IF;
        IF p_mudancas ? 'observacao' THEN
            v_campo := 'observacao';
            IF jsonb_typeof(p_mudancas -> 'observacao') NOT IN ('string', 'null') THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_obs := nullif(btrim(p_mudancas ->> 'observacao'), '');
            IF length(v_obs) > 1000 THEN
                RAISE EXCEPTION 'valor';
            END IF;
        END IF;
    EXCEPTION WHEN OTHERS THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
    END;
    UPDATE public.cadastro_leads SET status = v_status, responsavel_id = v_resp,
        observacao = v_obs
     WHERE id = v_lead.id;
    INSERT INTO public.cadastro_lead_historico (tenant_id, lead_id, autor_id, tipo, de, para)
    SELECT v_tenant, v_lead.id, v_autor, m.tipo, m.de, m.para
      FROM (VALUES ('status', v_lead.status, v_status),
                   ('responsavel', v_lead.responsavel_id::text, v_resp::text),
                   ('observacao', NULL, v_obs)) AS m (tipo, de, para)
     WHERE CASE m.tipo WHEN 'observacao' THEN v_lead.observacao IS DISTINCT FROM v_obs
                       ELSE m.de IS DISTINCT FROM m.para END;
END;
$$;

CREATE FUNCTION public.funil_lead_gerar_link(p_id uuid, p_hash bytea) RETURNS timestamptz
LANGUAGE plpgsql {SD} AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_papel public.papel_usuario := public.app_current_papel();
    v_autor uuid := public.app_current_usuario();
    v_lead public.cadastro_leads;
    v_expira timestamptz := now() + interval '7 days';
BEGIN
    IF v_tenant IS NULL OR v_autor IS NULL OR v_papel IS NULL
       OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO v_lead FROM public.cadastro_leads
     WHERE tenant_id = v_tenant AND id = p_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lead não encontrado' USING ERRCODE = 'P0002';
    END IF;
    IF octet_length(p_hash) IS DISTINCT FROM 32 THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
    -- convertido ou vencido (90 dias sem retomada): não há o que continuar (regra 5)
    IF v_lead.pedido_id IS NOT NULL OR v_lead.retomado_em <= now() - interval '90 days' THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'lead';
    END IF;
    UPDATE public.cadastro_leads SET token_hash = p_hash, token_expira_em = v_expira
     WHERE id = v_lead.id;
    INSERT INTO public.cadastro_lead_historico (tenant_id, lead_id, autor_id, tipo)
    VALUES (v_tenant, v_lead.id, v_autor, 'link');
    RETURN v_expira;
END;
$$;

-- Operador (crm_owner), manual. Regra 11: não convertido some com o histórico; convertido é
-- anonimizado (sem observação), mantém pedido_id; link vigente espera vencer. Devolve a soma.
CREATE FUNCTION public.funil_expurgar_leads(p_dias integer) RETURNS integer
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_corte timestamptz := now() - make_interval(days => p_dias);
    v_apagados integer;
    v_anonimizados integer;
BEGIN
    IF p_dias IS NULL OR p_dias < 1 THEN
        RAISE EXCEPTION 'dias inválido';
    END IF;
    DELETE FROM public.cadastro_leads
     WHERE retomado_em < v_corte AND pedido_id IS NULL
       AND (token_expira_em IS NULL OR token_expira_em <= now());
    GET DIAGNOSTICS v_apagados = ROW_COUNT;
    WITH alvo AS (
        SELECT l.id FROM public.cadastro_leads l
         WHERE l.retomado_em < v_corte AND l.pedido_id IS NOT NULL
           AND (l.observacao IS NOT NULL OR EXISTS (
                SELECT 1 FROM public.cadastro_lead_historico h
                 WHERE h.lead_id = l.id AND h.tipo = 'observacao'))
    ), limpo AS (
        UPDATE public.cadastro_leads l SET observacao = NULL, dados = '{{}}',
            razao_social = NULL, contato_nome = NULL, email = NULL, telefone = NULL,
            whatsapp = NULL
          FROM alvo WHERE l.id = alvo.id RETURNING l.id
    ), historico AS (
        DELETE FROM public.cadastro_lead_historico h USING alvo
         WHERE h.lead_id = alvo.id AND h.tipo = 'observacao'
    )
    SELECT count(*) INTO v_anonimizados FROM limpo;
    RETURN v_apagados + v_anonimizados;
END;
$$;
"""


def _migracao(arquivo: str):  # type: ignore[no-untyped-def]
    caminho = Path(__file__).with_name(arquivo)
    spec = importlib.util.spec_from_file_location(f"migracao_{caminho.stem}", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


INVENTARIO_0022: str = _migracao("0022_publico_documentos.py").INVENTARIO


def _inventario() -> str:
    """Inventário da 0022: publico_criar_pedido com a assinatura nova e as funções do rascunho."""
    antigo = "'public.publico_criar_pedido(jsonb, bytea)'::regprocedure::text"
    novas = ", ".join(f"'public.{a}'::regprocedure::text" for a in PUBLICAS)
    if INVENTARIO_0022.count(antigo) != 1:
        raise RuntimeError("inventário da 0022 mudou: ajuste a 0036")
    return INVENTARIO_0022.replace(antigo, novas)


INVENTARIO = _inventario()


def upgrade() -> None:
    op.execute(DDL)
    op.execute(POLITICAS)
    op.execute(
        "ALTER FUNCTION public.publico_criar_pedido(jsonb, bytea)"
        " RENAME TO cadastro_criar_pedido_portal"
    )
    op.execute(
        "REVOKE EXECUTE ON FUNCTION public.cadastro_criar_pedido_portal(jsonb, bytea)"
        " FROM PUBLIC, crm_publico"
    )
    op.execute(FUNCOES)
    for assinatura in (*PUBLICAS, *APP, *INTERNAS):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in PUBLICAS:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_publico")
    for assinatura in APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")
    op.execute(INVENTARIO)


def downgrade() -> None:
    for assinatura in (*PUBLICAS, *APP, *INTERNAS):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute(
        "ALTER FUNCTION public.cadastro_criar_pedido_portal(jsonb, bytea)"
        " RENAME TO publico_criar_pedido"
    )
    op.execute("GRANT EXECUTE ON FUNCTION public.publico_criar_pedido(jsonb, bytea) TO crm_publico")
    op.execute("DROP TABLE cadastro_lead_historico, cadastro_leads, funil_etapas_dia")
    op.execute(INVENTARIO_0022)
