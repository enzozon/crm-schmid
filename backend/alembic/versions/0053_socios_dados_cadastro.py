"""sócios, perguntas novas e dados da Receita no pedido de cadastro (spec 026)

- pedidos_cadastro ganha data_fundacao, capital_social, nome_fantasia (Receita), retem_inss(+
  seguradora, cnpj) e outra_corretora(+ outras_corretoras_cnpj).
- pedido_socios: ENABLE + FORCE RLS, política do dono; crm_app lê só o resumo (sem CPF, RG,
  nascimento, contatos e endereço), no tenant e só gestor/administrativo. O resto só pela
  cadastro_ler_socios (auditada). Escrita só pelas funções.
- pedido_documentos.socio_id: documentos socio_rg/socio_cpf/socio_susep ligados ao sócio.
- pedido_dados_bancarios.agencia_digito (opcional, 0-9 ou X; o Bradesco exige para 001, 237 e
  041): gravado pela publico_criar_pedido e pela cadastro_editar_bancarios; lido pelas duas
  funções de leitura de bancários.
- cadastro_gravar_complemento (interna): valida e grava; falha = P0001 'pedido_invalido' com
  DETAIL só com o nome do campo (nunca o valor).
- publico_criar_pedido (mesma assinatura da 0036) grava o complemento depois do pedido.
- publico_completar_situacao / publico_completar_dados: link "completar" de pedido sem sócios.
- publico_registrar_documento com 7 argumentos (sócio pela ordem); a de 6 fica interna.
- cadastro_documento_tipos soma declaracao_simples, declaracao_isencoes e socio_*; a cota de
  arquivos por pedido passa de 20 para 40.
- cadastro_ler_socios / cadastro_editar_complemento (crm_app); cadastro_expurgar_socios (dono).

Revision ID: 0053
Revises: 0052
"""

import os
from pathlib import Path
from textwrap import indent

from sqlalchemy import text

from alembic import op, util

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None

_PASTA = str(Path(__file__).parent)
_0026 = util.load_python_file(_PASTA, "0026_comprovante_bancario.py")
_0035 = util.load_python_file(_PASTA, "0035_saude_robos.py")
_0036 = util.load_python_file(_PASTA, "0036_funil_cadastro.py")
_0049 = util.load_python_file(_PASTA, "0049_publico_remover_documento.py")

ACOES_0035: str = _0035.anterior["ACOES"] + ", 'robo_pedir'"
ACOES = ACOES_0035 + ", 'ler_socios', 'editar_complemento'"
check_auditoria = _0035.check_auditoria

REGISTRAR = "publico_registrar_documento(bytea, text, text, text, bigint, bytea, integer)"
PUBLICAS = (
    "publico_completar_situacao(bytea)",
    "publico_completar_dados(bytea, jsonb)",
    REGISTRAR,
)
APP = ("cadastro_ler_socios(uuid)", "cadastro_editar_complemento(uuid, jsonb)")
INTERNAS = (
    "cadastro_complemento_texto(jsonb, text, boolean, integer)",
    "cadastro_gravar_complemento(uuid, uuid, jsonb, text)",
    "cadastro_expurgar_socios(integer, integer)",
)
REGISTRAR_6 = "publico_registrar_documento(bytea, text, text, text, bigint, bytea)"
VAGA = "public.cadastro_documento_vaga(bytea, text, bigint, boolean)"
COTA_ANTIGA, COTA_NOVA = "v_total >= 20", "v_total >= 40"

_ITEM = "'public.publico_listar_documentos(bytea)'::regprocedure::text"
assert _0049.INVENTARIO.count(_ITEM) == 1, "inventário da 0049 mudou: ajuste a 0053"
INVENTARIO = _0049.INVENTARIO.replace(
    _ITEM, _ITEM + "".join(f", 'public.{a}'::regprocedure::text" for a in PUBLICAS)
)

COLUNAS_NOVAS = (
    "data_fundacao, capital_social, nome_fantasia, retem_inss, retem_inss_seguradora,"
    " retem_inss_cnpj, outra_corretora, outras_corretoras_cnpj, socios_expurgados_em"
)
# o resumo que o crm_app lê; CPF, RG, nascimento, contatos e endereço só pela função auditada
COLUNAS_SOCIO_APP = (
    "id, tenant_id, pedido_id, ordem, tipo, responsavel, nome, quota, susep, criado_em,"
    " atualizado_em"
)

DDL = r"""
ALTER TABLE pedidos_cadastro
    ADD COLUMN data_fundacao date,
    ADD COLUMN capital_social numeric(15,2) CHECK (capital_social >= 0),
    ADD COLUMN nome_fantasia text,
    ADD COLUMN retem_inss boolean,
    ADD COLUMN retem_inss_seguradora text,
    ADD COLUMN retem_inss_cnpj text
        CHECK (retem_inss_cnpj IS NULL
               OR (retem_inss_cnpj ~ '^\d{14}$' AND cnpj_valido(retem_inss_cnpj))),
    ADD COLUMN outra_corretora boolean,
    ADD COLUMN outras_corretoras_cnpj text[] NOT NULL DEFAULT '{}'
        CHECK (cardinality(outras_corretoras_cnpj) <= 3),
    -- sócios expurgados (LGPD): o link "completar" não pede de novo
    ADD COLUMN socios_expurgados_em timestamptz,
    ADD CONSTRAINT pedidos_cadastro_retem_inss_check CHECK (
        retem_inss IS TRUE OR (retem_inss_seguradora IS NULL AND retem_inss_cnpj IS NULL)),
    ADD CONSTRAINT pedidos_cadastro_outra_corretora_check CHECK (
        outra_corretora IS TRUE OR cardinality(outras_corretoras_cnpj) = 0);

CREATE TABLE pedido_socios (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    pedido_id uuid NOT NULL,
    ordem smallint NOT NULL CHECK (ordem BETWEEN 1 AND 10),
    tipo text NOT NULL CHECK (tipo IN ('sem_susep', 'com_susep', 'responsavel_tecnico')),
    responsavel boolean NOT NULL DEFAULT false,
    cpf text NOT NULL CHECK (cpf ~ '^\d{11}$' AND cpf_valido(cpf)),
    nome text NOT NULL CHECK (btrim(nome) <> ''),
    nascimento date NOT NULL,
    rg text NOT NULL CHECK (btrim(rg) <> ''),
    rg_orgao text NOT NULL CHECK (btrim(rg_orgao) <> ''),
    rg_uf text NOT NULL CHECK (rg_uf ~ '^[A-Z]{2}$'),
    rg_emissao date NOT NULL,
    quota numeric(15,2) NOT NULL CHECK (quota >= 0),
    celular text NOT NULL,
    telefone_fixo text,
    email text NOT NULL CHECK (email ~ '^[^@\s]+@[^@\s]+$'),
    cep text NOT NULL CHECK (cep ~ '^\d{8}$'),
    logradouro text NOT NULL,
    numero text NOT NULL,
    complemento text,
    bairro text NOT NULL,
    cidade text NOT NULL,
    uf text NOT NULL CHECK (uf ~ '^[A-Z]{2}$'),
    susep text,
    criado_em timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    CHECK ((tipo = 'sem_susep') = (susep IS NULL)),
    CHECK (tipo = 'responsavel_tecnico' OR quota > 0),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, pedido_id, ordem),
    UNIQUE (tenant_id, pedido_id, cpf),
    FOREIGN KEY (tenant_id, pedido_id) REFERENCES pedidos_cadastro (tenant_id, id)
);
CREATE UNIQUE INDEX pedido_socios_um_responsavel
    ON pedido_socios (tenant_id, pedido_id) WHERE responsavel;

ALTER TABLE pedido_documentos
    ADD COLUMN socio_id uuid,
    ADD CONSTRAINT pedido_documentos_socio_fk FOREIGN KEY (tenant_id, socio_id)
        REFERENCES pedido_socios (tenant_id, id) ON DELETE SET NULL (socio_id),
    ADD CONSTRAINT pedido_documentos_socio_check
        CHECK (socio_id IS NULL OR tipo IN ('socio_rg', 'socio_cpf', 'socio_susep'));
ALTER TABLE pedido_dados_bancarios
    ADD COLUMN agencia_digito text CHECK (agencia_digito ~ '^[0-9X]$');
CREATE INDEX pedido_documentos_socio ON pedido_documentos (tenant_id, socio_id)
    WHERE socio_id IS NOT NULL;

ALTER TABLE pedido_socios ENABLE ROW LEVEL SECURITY;
ALTER TABLE pedido_socios FORCE ROW LEVEL SECURITY;
CREATE POLICY pedido_socios_operador ON pedido_socios TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY pedido_socios_ver ON pedido_socios FOR SELECT TO crm_app
    USING (tenant_id = (SELECT app_current_tenant())
           AND (SELECT app_current_papel()) IN ('gestor', 'administrativo'));
REVOKE ALL ON pedido_socios FROM crm_app;
"""

SD = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
SP = "SET search_path = pg_catalog, public, pg_temp"
FONE = r"^\+?[0-9 ()-]+$"
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

FUNCOES = r"""
-- Texto do jsonb: string ou null; vazio vira null. Falha sem DETAIL: quem chama dá o campo.
CREATE FUNCTION public.cadastro_complemento_texto(
    p jsonb, p_chave text, p_obrigatorio boolean, p_max integer)
RETURNS text LANGUAGE plpgsql IMMUTABLE @SP@ AS $$
DECLARE
    v text;
BEGIN
    IF coalesce(jsonb_typeof(p -> p_chave), 'null') NOT IN ('string', 'null') THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v := nullif(btrim(p ->> p_chave), '');
    IF (p_obrigatorio AND v IS NULL) OR length(v) > p_max THEN
        RAISE EXCEPTION 'valor';
    END IF;
    RETURN v;
END;
$$;

-- Spec 026: grava sócios, perguntas e dados da Receita. Chave ausente não muda; `socios`
-- substitui a lista inteira (no modo interno, o `id` mantém o sócio e os documentos dele).
-- p_modo: criar (função do portal), completar (link) ou interno (CRM). Devolve os campos
-- alterados. Toda falha: P0001 'pedido_invalido' com DETAIL = campo, nunca o valor.
CREATE FUNCTION public.cadastro_gravar_complemento(
    p_tenant uuid, p_pedido uuid, p_dados jsonb, p_modo text)
RETURNS text[] LANGUAGE plpgsql @SP@ AS $$
DECLARE
    v_campo text := 'dados';
    v_chaves text[] := ARRAY['socios', 'retem_inss', 'retem_inss_seguradora',
        'retem_inss_cnpj', 'outra_corretora', 'outras_corretoras_cnpj'];
    v_receita text[] := ARRAY['data_fundacao', 'capital_social', 'nome_fantasia'];
    v_atual public.pedidos_cadastro;
    v_novo public.pedidos_cadastro;
    v_patch jsonb := '{}';
    v_alterados text[];
    v_antes jsonb;
    v_depois jsonb;
    v_criados jsonb;
    v_links jsonb;
    v_s jsonb;
    v_i integer;
    v_max integer;
    v_p text;
    v_tipo text;
    v_txt text;
    v_data date;
    v_nasc date;
    v_num numeric;
    v_id uuid;
    v_ids uuid[] := '{}';
    v_cpfs text[] := '{}';
    v_lista text[];
    v_linhas jsonb := '[]';
    v_soma numeric;
BEGIN
    IF jsonb_typeof(p_dados) IS DISTINCT FROM 'object'
       OR p_modo IS NULL OR p_modo NOT IN ('criar', 'completar', 'interno') THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'dados';
    END IF;
    BEGIN
        IF p_modo <> 'criar' THEN
            -- no criar o jsonb é o do pedido inteiro; aqui só as chaves do complemento
            IF EXISTS (SELECT 1 FROM jsonb_object_keys(p_dados) k
                        WHERE NOT k = ANY (v_chaves || CASE WHEN p_modo = 'interno'
                                                       THEN v_receita ELSE '{}' END)) THEN
                RAISE EXCEPTION 'valor';  -- a chave vem do cliente: não ecoar
            END IF;
        END IF;
        SELECT * INTO STRICT v_atual FROM public.pedidos_cadastro
         WHERE tenant_id = p_tenant AND id = p_pedido FOR UPDATE;

        -- dados da Receita (nunca pelo link "completar")
        IF p_modo <> 'completar' THEN
            v_campo := 'data_fundacao';
            IF p_dados ? v_campo THEN
                v_data := public.cadastro_complemento_texto(p_dados, v_campo, false, 10)::date;
                IF v_data > current_date OR v_data < date '1800-01-01' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_patch := v_patch || jsonb_build_object(v_campo, v_data);
            END IF;
            v_campo := 'capital_social';
            IF p_dados ? v_campo THEN
                IF coalesce(jsonb_typeof(p_dados -> v_campo), 'null') NOT IN ('number', 'null')
                THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_num := round((p_dados ->> v_campo)::numeric, 2);
                IF v_num < 0 OR v_num >= 1e13 THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_patch := v_patch || jsonb_build_object(v_campo, v_num);
            END IF;
            v_campo := 'nome_fantasia';
            IF p_dados ? v_campo THEN
                v_patch := v_patch || jsonb_build_object(v_campo,
                    public.cadastro_complemento_texto(p_dados, v_campo, false, 200));
            END IF;
        END IF;

        -- Retém INSS em outra seguradora?
        v_campo := 'retem_inss';
        IF p_dados ? 'retem_inss' THEN
            IF jsonb_typeof(p_dados -> 'retem_inss') IS DISTINCT FROM 'boolean' THEN
                RAISE EXCEPTION 'valor';
            END IF;
            IF (p_dados ->> 'retem_inss')::boolean THEN
                v_campo := 'retem_inss_seguradora';
                v_txt := public.cadastro_complemento_texto(p_dados, v_campo, true, 200);
                v_campo := 'retem_inss_cnpj';
                v_p := regexp_replace(
                    public.cadastro_complemento_texto(p_dados, v_campo, true, 30), '\D', '', 'g');
                IF v_p !~ '^\d{14}$' OR NOT public.cnpj_valido(v_p) THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_patch := v_patch || jsonb_build_object('retem_inss', true,
                    'retem_inss_seguradora', v_txt, 'retem_inss_cnpj', v_p);
            ELSE
                v_patch := v_patch || jsonb_build_object('retem_inss', false,
                    'retem_inss_seguradora', NULL, 'retem_inss_cnpj', NULL);
            END IF;
        ELSIF p_modo <> 'criar'
              AND (p_dados ? 'retem_inss_seguradora' OR p_dados ? 'retem_inss_cnpj') THEN
            RAISE EXCEPTION 'valor';
        END IF;

        -- Outra corretora nas seguradoras escolhidas? (até 3 CNPJs)
        v_campo := 'outra_corretora';
        IF p_dados ? 'outra_corretora' THEN
            IF jsonb_typeof(p_dados -> 'outra_corretora') IS DISTINCT FROM 'boolean' THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_lista := '{}';
            IF (p_dados ->> 'outra_corretora')::boolean THEN
                v_campo := 'outras_corretoras_cnpj';
                IF jsonb_typeof(p_dados -> v_campo) IS DISTINCT FROM 'array'
                   OR jsonb_array_length(p_dados -> v_campo) NOT BETWEEN 1 AND 3 THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                FOR v_s IN SELECT e FROM jsonb_array_elements(p_dados -> v_campo) e LOOP
                    IF jsonb_typeof(v_s) IS DISTINCT FROM 'string' THEN
                        RAISE EXCEPTION 'valor';
                    END IF;
                    v_p := regexp_replace(v_s #>> '{}', '\D', '', 'g');
                    IF v_p !~ '^\d{14}$' OR NOT public.cnpj_valido(v_p) OR v_p = v_atual.cnpj
                       OR v_p = ANY (v_lista) THEN
                        RAISE EXCEPTION 'valor';
                    END IF;
                    v_lista := v_lista || v_p;
                END LOOP;
            END IF;
            v_patch := v_patch || jsonb_build_object('outra_corretora',
                (p_dados ->> 'outra_corretora')::boolean, 'outras_corretoras_cnpj', v_lista);
        ELSIF p_modo <> 'criar' AND p_dados ? 'outras_corretoras_cnpj' THEN
            RAISE EXCEPTION 'valor';
        END IF;

        -- Sócios: valida todos antes de gravar
        v_campo := 'socios';
        IF p_dados ? 'socios' THEN
            IF jsonb_typeof(p_dados -> 'socios') IS DISTINCT FROM 'array'
               OR jsonb_array_length(p_dados -> 'socios') NOT BETWEEN 1 AND 10 THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_i := 0;
            FOR v_s IN SELECT e FROM jsonb_array_elements(p_dados -> 'socios') e LOOP
                v_p := 'socios.' || v_i || '.';
                v_campo := 'socios';
                IF jsonb_typeof(v_s) IS DISTINCT FROM 'object' OR EXISTS (
                    SELECT 1 FROM jsonb_object_keys(v_s) k WHERE k NOT IN ('id', 'tipo',
                        'responsavel', 'cpf', 'nome', 'nascimento', 'rg', 'rg_orgao', 'rg_uf',
                        'rg_emissao', 'quota', 'celular', 'telefone_fixo', 'email', 'cep',
                        'logradouro', 'numero', 'complemento', 'bairro', 'cidade', 'uf',
                        'susep')) THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_campo := v_p || 'id';
                v_id := NULL;
                IF p_modo = 'interno' THEN
                    v_id := public.cadastro_complemento_texto(v_s, 'id', false, 36)::uuid;
                    IF v_id IS NOT NULL AND (v_id = ANY (v_ids) OR NOT EXISTS (
                        SELECT 1 FROM public.pedido_socios s
                         WHERE s.tenant_id = p_tenant AND s.pedido_id = p_pedido
                           AND s.id = v_id)) THEN
                        RAISE EXCEPTION 'valor';
                    END IF;
                ELSIF v_s ? 'id' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_id := coalesce(v_id, gen_random_uuid());
                v_ids := v_ids || v_id;
                v_campo := v_p || 'tipo';
                v_tipo := public.cadastro_complemento_texto(v_s, 'tipo', true, 30);
                IF v_tipo NOT IN ('sem_susep', 'com_susep', 'responsavel_tecnico') THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_campo := v_p || 'responsavel';
                IF jsonb_typeof(v_s -> 'responsavel') IS DISTINCT FROM 'boolean' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_campo := v_p || 'cpf';
                v_txt := public.cadastro_complemento_texto(v_s, 'cpf', true, 20);
                IF v_txt !~ '^[0-9. -]+$' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_txt := regexp_replace(v_txt, '\D', '', 'g');
                IF v_txt !~ '^\d{11}$' OR NOT public.cpf_valido(v_txt) OR v_txt = ANY (v_cpfs)
                THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_cpfs := v_cpfs || v_txt;
                v_campo := v_p || 'nascimento';
                v_nasc := public.cadastro_complemento_texto(v_s, 'nascimento', true, 10)::date;
                IF v_nasc >= current_date OR v_nasc < date '1900-01-01' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_campo := v_p || 'rg_emissao';
                v_data := public.cadastro_complemento_texto(v_s, 'rg_emissao', true, 10)::date;
                IF v_data > current_date OR v_data < v_nasc THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_campo := v_p || 'quota';
                IF jsonb_typeof(v_s -> 'quota') IS DISTINCT FROM 'number' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_num := round((v_s ->> 'quota')::numeric, 2);
                IF v_num < 0 OR v_num >= 1e13 OR (v_num = 0 AND v_tipo <> 'responsavel_tecnico')
                THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_linhas := v_linhas || jsonb_build_array(jsonb_build_object(
                    'id', v_id, 'ordem', v_i + 1, 'tipo', v_tipo,
                    'responsavel', (v_s ->> 'responsavel')::boolean, 'cpf', v_txt,
                    'nascimento', v_nasc, 'rg_emissao', v_data, 'quota', v_num));
                -- textos: (chave, obrigatório, tamanho)
                FOR v_txt, v_max IN SELECT * FROM (VALUES ('nome', 200), ('rg', 20),
                        ('rg_orgao', 20), ('logradouro', 200), ('numero', 20),
                        ('bairro', 200), ('cidade', 200)) t LOOP
                    v_campo := v_p || v_txt;
                    v_linhas := jsonb_set(v_linhas, ARRAY[v_i::text, v_txt],
                        to_jsonb(public.cadastro_complemento_texto(v_s, v_txt, true, v_max)));
                END LOOP;
                v_campo := v_p || 'complemento';
                v_linhas := jsonb_set(v_linhas, ARRAY[v_i::text, 'complemento'], coalesce(
                    to_jsonb(public.cadastro_complemento_texto(v_s, 'complemento', false, 200)),
                    'null'));
                FOREACH v_txt IN ARRAY ARRAY['rg_uf', 'uf'] LOOP
                    v_campo := v_p || v_txt;
                    v_tipo := upper(public.cadastro_complemento_texto(v_s, v_txt, true, 2));
                    IF v_tipo !~ '^[A-Z]{2}$' THEN
                        RAISE EXCEPTION 'valor';
                    END IF;
                    v_linhas := jsonb_set(v_linhas, ARRAY[v_i::text, v_txt], to_jsonb(v_tipo));
                END LOOP;
                FOREACH v_txt IN ARRAY ARRAY['celular', 'telefone_fixo'] LOOP
                    v_campo := v_p || v_txt;
                    v_tipo := public.cadastro_complemento_texto(v_s, v_txt, v_txt = 'celular', 30);
                    IF v_tipo !~ '@FONE@'
                       OR length(regexp_replace(v_tipo, '\D', '', 'g')) NOT BETWEEN 10 AND 13
                    THEN
                        RAISE EXCEPTION 'valor';
                    END IF;
                    v_linhas := jsonb_set(v_linhas, ARRAY[v_i::text, v_txt],
                        coalesce(to_jsonb(v_tipo), 'null'));
                END LOOP;
                v_campo := v_p || 'email';
                v_tipo := public.cadastro_complemento_texto(v_s, 'email', true, 200);
                IF v_tipo !~ '@EMAIL@' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_linhas := jsonb_set(v_linhas, ARRAY[v_i::text, 'email'], to_jsonb(v_tipo));
                v_campo := v_p || 'cep';
                v_tipo := public.cadastro_complemento_texto(v_s, 'cep', true, 10);
                IF v_tipo !~ '^[0-9.-]+$' OR translate(v_tipo, '.-', '') !~ '^[0-9]{8}$' THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_linhas := jsonb_set(v_linhas, ARRAY[v_i::text, 'cep'],
                    to_jsonb(translate(v_tipo, '.-', '')));
                v_campo := v_p || 'susep';
                v_tipo := public.cadastro_complemento_texto(v_s, 'susep', false, 30);
                IF v_linhas -> v_i ->> 'tipo' = 'sem_susep' THEN
                    v_tipo := NULL;  -- sem SUSEP: o campo não vale
                ELSIF v_tipo IS NULL THEN
                    RAISE EXCEPTION 'valor';
                END IF;
                v_linhas := jsonb_set(v_linhas, ARRAY[v_i::text, 'susep'],
                    coalesce(to_jsonb(v_tipo), 'null'));
                v_i := v_i + 1;
            END LOOP;
            v_campo := 'socios';
            IF NOT EXISTS (SELECT 1 FROM jsonb_array_elements(v_linhas) e
                            WHERE e ->> 'tipo' IN ('com_susep', 'responsavel_tecnico')) THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_campo := 'socios.responsavel';
            IF (SELECT count(*) FROM jsonb_array_elements(v_linhas) e
                 WHERE (e ->> 'responsavel')::boolean) <> 1 THEN
                RAISE EXCEPTION 'valor';
            END IF;
        END IF;

        -- grava o pedido
        v_campo := 'pedido';
        v_novo := jsonb_populate_record(v_atual, v_patch);
        v_alterados := ARRAY(
            SELECT k FROM jsonb_object_keys(v_patch) k
             WHERE to_jsonb(v_atual) -> k IS DISTINCT FROM to_jsonb(v_novo) -> k ORDER BY k);
        IF cardinality(v_alterados) > 0 THEN
            UPDATE public.pedidos_cadastro
               SET data_fundacao = v_novo.data_fundacao, capital_social = v_novo.capital_social,
                   nome_fantasia = v_novo.nome_fantasia, retem_inss = v_novo.retem_inss,
                   retem_inss_seguradora = v_novo.retem_inss_seguradora,
                   retem_inss_cnpj = v_novo.retem_inss_cnpj,
                   outra_corretora = v_novo.outra_corretora,
                   outras_corretoras_cnpj = v_novo.outras_corretoras_cnpj
             WHERE tenant_id = p_tenant AND id = p_pedido;
        END IF;

        -- grava os sócios: apaga e recria com os mesmos ids; os documentos voltam ao sócio
        v_campo := 'socios';
        IF p_dados ? 'socios' THEN
            SELECT coalesce(jsonb_agg(to_jsonb(s) - 'criado_em' - 'atualizado_em' - 'tenant_id'
                                      - 'pedido_id' ORDER BY s.ordem), '[]'),
                   coalesce(jsonb_object_agg(s.id, s.criado_em), '{}')
              INTO v_antes, v_criados
              FROM public.pedido_socios s
             WHERE s.tenant_id = p_tenant AND s.pedido_id = p_pedido;
            SELECT coalesce(jsonb_object_agg(d.id, d.socio_id), '{}') INTO v_links
              FROM public.pedido_documentos d
             WHERE d.tenant_id = p_tenant AND d.pedido_id = p_pedido AND d.socio_id IS NOT NULL;
            DELETE FROM public.pedido_socios
             WHERE tenant_id = p_tenant AND pedido_id = p_pedido;
            INSERT INTO public.pedido_socios (id, tenant_id, pedido_id, ordem, tipo, responsavel,
                cpf, nome, nascimento, rg, rg_orgao, rg_uf, rg_emissao, quota, celular,
                telefone_fixo, email, cep, logradouro, numero, complemento, bairro, cidade, uf,
                susep, criado_em)
            SELECT r.id, p_tenant, p_pedido, r.ordem, r.tipo, r.responsavel, r.cpf, r.nome,
                   r.nascimento, r.rg, r.rg_orgao, r.rg_uf, r.rg_emissao, r.quota, r.celular,
                   r.telefone_fixo, r.email, r.cep, r.logradouro, r.numero, r.complemento,
                   r.bairro, r.cidade, r.uf, r.susep,
                   coalesce((v_criados ->> r.id::text)::timestamptz, now())
              FROM jsonb_populate_recordset(NULL::public.pedido_socios, v_linhas) r;
            UPDATE public.pedido_documentos d
               SET socio_id = (v_links ->> d.id::text)::uuid
             WHERE d.tenant_id = p_tenant AND d.pedido_id = p_pedido
               AND (v_links ->> d.id::text)::uuid = ANY (v_ids);
            SELECT coalesce(jsonb_agg(to_jsonb(s) - 'criado_em' - 'atualizado_em' - 'tenant_id'
                                      - 'pedido_id' ORDER BY s.ordem), '[]')
              INTO v_depois
              FROM public.pedido_socios s
             WHERE s.tenant_id = p_tenant AND s.pedido_id = p_pedido;
            IF v_antes IS DISTINCT FROM v_depois THEN
                v_alterados := v_alterados || 'socios'::text;
            END IF;
        END IF;

        -- regra 4: soma das quotas = capital social (capital nulo não confere)
        v_campo := 'socios.quota';
        SELECT sum(s.quota) INTO v_soma FROM public.pedido_socios s
         WHERE s.tenant_id = p_tenant AND s.pedido_id = p_pedido;
        IF v_soma IS NOT NULL AND v_novo.capital_social IS NOT NULL
           AND abs(v_soma - v_novo.capital_social) > 0.005 THEN
            RAISE EXCEPTION 'valor';
        END IF;
    EXCEPTION WHEN OTHERS THEN
        IF SQLSTATE LIKE '40%' THEN
            RAISE;  -- serialização/deadlock: quem chama repete (503 no portal)
        END IF;
        -- nunca repassar a mensagem original: cast e constraint trazem o valor
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
    END;
    RETURN v_alterados;
END;
$$;

-- 0036 + spec 026: o complemento entra na mesma transação do pedido.
CREATE OR REPLACE FUNCTION public.publico_criar_pedido(
    p_dados jsonb, p_token_hash bytea, p_rascunho_hash bytea DEFAULT NULL)
RETURNS text LANGUAGE plpgsql @SD@ AS $$
DECLARE
    v_protocolo text;
    v_pedido public.pedidos_cadastro;
    v_lead public.cadastro_leads;
    v_digito jsonb;
BEGIN
    v_protocolo := public.cadastro_criar_pedido_portal(p_dados, p_token_hash);
    SELECT * INTO v_pedido FROM public.pedidos_cadastro c WHERE c.token_hash = p_token_hash;
    PERFORM public.cadastro_gravar_complemento(v_pedido.tenant_id, v_pedido.id, p_dados,
                                               'criar');
    -- dígito da agência (Bradesco: 001, 237, 041); opcional
    v_digito := p_dados #> '{bancario,agencia_digito}';
    IF coalesce(jsonb_typeof(v_digito), 'null') NOT IN ('string', 'null')
       OR upper(btrim(v_digito #>> '{}')) !~ '^[0-9X]?$' THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'agencia_digito';
    END IF;
    UPDATE public.pedido_dados_bancarios
       SET agencia_digito = nullif(upper(btrim(v_digito #>> '{}')), '')
     WHERE tenant_id = v_pedido.tenant_id AND pedido_id = v_pedido.id;
    IF p_rascunho_hash IS NULL THEN
        RETURN v_protocolo;
    END IF;
    SELECT * INTO v_lead FROM public.cadastro_leads l
     WHERE l.tenant_id = v_pedido.tenant_id AND l.token_hash = p_rascunho_hash
       AND l.cnpj = v_pedido.cnpj AND l.pedido_id IS NULL AND l.token_expira_em > now()
       FOR UPDATE;
    IF FOUND THEN
        UPDATE public.cadastro_leads SET pedido_id = v_pedido.id, status = 'retomou',
            dados = '{}', razao_social = NULL, contato_nome = NULL, email = NULL,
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

-- Link "completar": só a contagem de sócios, nunca os dados (017f, regra 5).
CREATE FUNCTION public.publico_completar_situacao(p_token_hash bytea)
RETURNS TABLE (socios integer, faltam_dados boolean, socios_susep integer[])
LANGUAGE plpgsql STABLE @SD@ AS $$
BEGIN
    RETURN QUERY
    SELECT count(s.id)::integer, count(s.id) = 0 AND c.socios_expurgados_em IS NULL,
           coalesce(array_agg(s.ordem::integer ORDER BY s.ordem)
                    FILTER (WHERE s.tipo <> 'sem_susep'), '{}')
      FROM public.portal_inquilino p
      JOIN public.pedidos_cadastro c ON c.tenant_id = p.tenant_id
      LEFT JOIN public.pedido_socios s ON s.tenant_id = c.tenant_id AND s.pedido_id = c.id
     WHERE c.token_hash = p_token_hash
       AND c.token_revogado_em IS NULL AND c.token_expira_em > now()
     GROUP BY c.id, c.socios_expurgados_em;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
END;
$$;

-- Pedido antigo pelo link: sócios e perguntas uma vez só (depois, só a equipe corrige).
CREATE FUNCTION public.publico_completar_dados(p_token_hash bytea, p_dados jsonb)
RETURNS void LANGUAGE plpgsql @SD@ AS $$
DECLARE
    v_campo text := 'portal';
    v_estado text;
    v_detalhe text;
    v_tenant uuid;
    v_pedido uuid;
    v_cnpj text;
BEGIN
    SELECT p.tenant_id INTO v_tenant FROM public.portal_inquilino p;
    IF v_tenant IS NULL THEN
        RAISE EXCEPTION 'portal sem inquilino';
    END IF;
    v_campo := 'token';
    SELECT c.id, c.cnpj INTO v_pedido, v_cnpj FROM public.pedidos_cadastro c
     WHERE c.tenant_id = v_tenant AND c.token_hash = p_token_hash;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'token';
    END IF;
    -- mesma trava do complemento (0021) e do upload (0022)
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', v_tenant, v_cnpj), 0));
    PERFORM 1 FROM public.pedidos_cadastro c
     WHERE c.tenant_id = v_tenant AND c.id = v_pedido FOR UPDATE;
    PERFORM 1 FROM public.pedidos_cadastro c
     WHERE c.tenant_id = v_tenant AND c.id = v_pedido AND c.token_hash = p_token_hash
       AND c.token_revogado_em IS NULL AND c.token_expira_em > clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'token';
    END IF;
    v_campo := 'ja_preenchido';
    IF EXISTS (SELECT 1 FROM public.pedido_socios s
                WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido) THEN
        RAISE EXCEPTION 'ja_preenchido';
    END IF;
    -- sócios expurgados (LGPD): não voltam pelo link
    v_campo := 'expurgado';
    IF EXISTS (SELECT 1 FROM public.pedidos_cadastro c
                WHERE c.tenant_id = v_tenant AND c.id = v_pedido
                  AND c.socios_expurgados_em IS NOT NULL) THEN
        RAISE EXCEPTION 'expurgado';
    END IF;
    v_campo := 'dados';
    IF jsonb_typeof(p_dados) IS DISTINCT FROM 'object'
       OR NOT p_dados ?& ARRAY['socios', 'retem_inss', 'outra_corretora'] THEN
        RAISE EXCEPTION 'dados';
    END IF;
    PERFORM public.cadastro_gravar_complemento(v_tenant, v_pedido, p_dados, 'completar');
    v_campo := 'pedido';
    INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem, observacao)
    SELECT s.tenant_id, s.id, s.status, s.status, 'portal',
           'dados dos sócios enviados pelo portal'
      FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido;
EXCEPTION WHEN OTHERS THEN
    GET STACKED DIAGNOSTICS v_estado = RETURNED_SQLSTATE, v_detalhe = PG_EXCEPTION_DETAIL;
    IF v_estado LIKE '40%' THEN
        RAISE EXCEPTION 'pedido_repetir' USING ERRCODE = v_estado, DETAIL = v_campo;
    END IF;
    IF v_estado = 'P0001' AND v_detalhe ~ '^[a-z_]+(\.[a-z0-9_]+)*$' THEN
        v_campo := v_detalhe;  -- campo de cadastro_gravar_complemento
    END IF;
    RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
END;
$$;

-- Upload com o sócio pela ordem (1..10): socio_rg até 2 (frente e verso), socio_cpf 1,
-- socio_susep 1 (só sócio com SUSEP ou responsável técnico).
CREATE FUNCTION public.publico_registrar_documento(
    p_token_hash bytea, p_tipo text, p_chave text, p_mime text, p_tamanho bigint,
    p_sha256 bytea, p_socio integer)
RETURNS uuid LANGUAGE plpgsql @SD@ AS $$
DECLARE
    v_id uuid;
    v_doc public.pedido_documentos;
    v_socio uuid;
BEGIN
    IF (p_tipo IN ('socio_rg', 'socio_cpf', 'socio_susep')) IS DISTINCT FROM (p_socio IS NOT NULL)
    THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'socio';
    END IF;
    v_id := public.publico_registrar_documento(p_token_hash, p_tipo, p_chave, p_mime,
                                               p_tamanho, p_sha256);
    IF p_socio IS NULL THEN
        RETURN v_id;
    END IF;
    -- a trava do pedido já foi tomada pela função de 6 argumentos (até o fim da transação)
    SELECT * INTO v_doc FROM public.pedido_documentos d WHERE d.id = v_id;
    SELECT s.id INTO v_socio FROM public.pedido_socios s
     WHERE s.tenant_id = v_doc.tenant_id AND s.pedido_id = v_doc.pedido_id
       AND s.ordem = p_socio AND (p_tipo <> 'socio_susep' OR s.tipo <> 'sem_susep');
    IF v_socio IS NULL THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'socio';
    END IF;
    IF (SELECT count(*) FROM public.pedido_documentos d
         WHERE d.tenant_id = v_doc.tenant_id AND d.socio_id = v_socio AND d.tipo = p_tipo)
       >= (CASE p_tipo WHEN 'socio_rg' THEN 2 ELSE 1 END) THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'cota';
    END IF;
    UPDATE public.pedido_documentos SET socio_id = v_socio WHERE id = v_id;
    RETURN v_id;
END;
$$;

-- D4: sócio completo só para gestor e administrativo, cada leitura auditada.
CREATE FUNCTION public.cadastro_ler_socios(p_pedido uuid)
RETURNS SETOF public.pedido_socios
LANGUAGE plpgsql @SD@ AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
BEGIN
    IF v_tenant IS NULL OR v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para sócios' USING ERRCODE = '42501';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.pedidos_cadastro c
                    WHERE c.tenant_id = v_tenant AND c.id = p_pedido) THEN
        RAISE EXCEPTION 'pedido não encontrado' USING ERRCODE = 'P0002';
    END IF;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id)
    VALUES (v_tenant, v_usuario, 'ler_socios', p_pedido);
    RETURN QUERY SELECT * FROM public.pedido_socios s
                  WHERE s.tenant_id = v_tenant AND s.pedido_id = p_pedido ORDER BY s.ordem;
END;
$$;

-- Edição pela equipe (017m): mesma trava e mesmo 409 com o robô rodando.
CREATE FUNCTION public.cadastro_editar_complemento(p_pedido uuid, p_dados jsonb)
RETURNS text[] LANGUAGE plpgsql @SD@ AS $$
DECLARE
    v_usuario uuid := public.app_current_usuario();
    v_tenant uuid;
    v_alterados text[];
BEGIN
    v_tenant := public.cadastro_travar_pedido(p_pedido, v_usuario);
    v_alterados := public.cadastro_gravar_complemento(v_tenant, p_pedido, p_dados, 'interno');
    IF cardinality(v_alterados) > 0 THEN
        INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, campos)
        VALUES (v_tenant, v_usuario, 'editar_complemento', p_pedido, v_alterados);
    END IF;
    RETURN v_alterados;
END;
$$;

-- Operador (crm_owner). Pedido abandonado (D9, como os documentos) ou com todos os pares
-- finais há p_meses_retencao (regra 16, como robo_expurgar_execucoes). Apaga os sócios, os
-- documentos deles (socio_rg, socio_cpf, socio_susep) e marca o pedido; devolve as chaves
-- dos arquivos para o expurgo apagar do disco (como cadastro_expurgar_documentos).
CREATE FUNCTION public.cadastro_expurgar_socios(p_meses_abandono integer,
                                                p_meses_retencao integer)
RETURNS SETOF text LANGUAGE plpgsql @SP@ AS $$
DECLARE
    v_alvo uuid[];
BEGIN
    IF p_meses_abandono IS NULL OR p_meses_abandono < 1
       OR p_meses_retencao IS NULL OR p_meses_retencao < 1 THEN
        RAISE EXCEPTION 'meses inválido' USING ERRCODE = '22023';
    END IF;
    SELECT coalesce(array_agg(c.id), '{}') INTO v_alvo
      FROM public.pedidos_cadastro c
     WHERE EXISTS (SELECT 1 FROM public.pedido_socios x
                    WHERE x.tenant_id = c.tenant_id AND x.pedido_id = c.id)
       AND ((NOT EXISTS (SELECT 1 FROM public.pedido_seguradoras s
                          WHERE s.tenant_id = c.tenant_id AND s.pedido_id = c.id
                            AND s.status NOT IN ('solicitado', 'pendente',
                                                 'documentacao_incompleta'))
             AND greatest(
                   c.criado_em,
                   (SELECT max(h.criado_em) FROM public.pedido_historico h
                      JOIN public.pedido_seguradoras s
                        ON s.tenant_id = h.tenant_id AND s.id = h.par_id
                     WHERE s.tenant_id = c.tenant_id AND s.pedido_id = c.id),
                   (SELECT max(d.criado_em) FROM public.pedido_documentos d
                     WHERE d.tenant_id = c.tenant_id AND d.pedido_id = c.id),
                   (SELECT max(x.atualizado_em) FROM public.pedido_socios x
                     WHERE x.tenant_id = c.tenant_id AND x.pedido_id = c.id)
                 ) < now() - make_interval(months => p_meses_abandono))
         OR (SELECT bool_and(s.status IN ('concluido', 'recusado', 'cancelado'))
                    AND max(s.atualizado_em) < now() - make_interval(months => p_meses_retencao)
               FROM public.pedido_seguradoras s
              WHERE s.tenant_id = c.tenant_id AND s.pedido_id = c.id));
    RETURN QUERY
        DELETE FROM public.pedido_documentos d
         WHERE d.pedido_id = ANY (v_alvo) AND d.tipo IN ('socio_rg', 'socio_cpf', 'socio_susep')
        RETURNING d.storage_chave;
    DELETE FROM public.pedido_socios x WHERE x.pedido_id = ANY (v_alvo);
    UPDATE public.pedidos_cadastro c SET socios_expurgados_em = now() WHERE c.id = ANY (v_alvo);
END;
$$;
"""
FUNCOES = (
    FUNCOES.replace("@SD@", SD).replace("@SP@", SP).replace("@FONE@", FONE)
    .replace("@EMAIL@", EMAIL)
)  # fmt: skip

_TIPOS = """\
          UNION ALL
          SELECT 'comprovante_bancario', 1
          UNION ALL
          SELECT 'declaracao_isencoes', 1
          UNION ALL
          SELECT 'declaracao_simples', 1 FROM public.pedidos_cadastro c
           WHERE c.tenant_id = p_tenant AND c.id = p_pedido AND c.simples
          UNION ALL
          SELECT x.tipo, x.por * CASE WHEN x.tipo = 'socio_susep' THEN n.com_susep ELSE n.total END
            FROM (SELECT count(*)::integer AS total,
                         count(*) FILTER (WHERE s.tipo <> 'sem_susep')::integer AS com_susep
                    FROM public.pedido_socios s
                   WHERE s.tenant_id = p_tenant AND s.pedido_id = p_pedido) n
           CROSS JOIN (VALUES ('socio_rg', 2), ('socio_cpf', 1), ('socio_susep', 1)) x (tipo, por)
           WHERE CASE WHEN x.tipo = 'socio_susep' THEN n.com_susep ELSE n.total END > 0"""
TIPOS = f"""{_0026.FUNCAO}
    SELECT t.tipo, max(t.maximo)
      FROM (
{indent(_0026.TIPOS_CONFIGURADOS, "          ")}
{_TIPOS}
      ) t
     GROUP BY t.tipo;
$$;
"""
TIPOS_0026 = f"""{_0026.FUNCAO}
    SELECT t.tipo, max(t.maximo)
      FROM (
{indent(_0026.TIPOS_CONFIGURADOS, "          ")}
          UNION ALL
          SELECT 'comprovante_bancario', 1
      ) t
     GROUP BY t.tipo;
$$;
"""


def _trecho(sql: str, inicio: str, fim: str) -> str:
    return sql[sql.index(inicio) : sql.index(fim)]


CRIAR_0036 = _trecho(
    _0036.FUNCOES,
    "CREATE FUNCTION public.publico_criar_pedido(",
    "-- Lead do tenant da sessão",
).replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


def _trocar_cota(antiga: str, nova: str) -> None:
    funcao = str(
        op.get_bind().scalar(text("SELECT pg_get_functiondef(to_regprocedure(:f))"), {"f": VAGA})
    )
    if funcao.count(antiga) != 1:
        raise RuntimeError("Revisar a cota de arquivos em cadastro_documento_vaga")
    op.execute(funcao.replace(antiga, nova))


# agencia_digito nas funções de bancários (0017 e 0033): troca exata, desfeita no downgrade
BANCARIOS = (
    (
        "public.cadastro_ler_bancarios(uuid)",
        True,
        (
            ("pix_chave text)", "pix_chave text, agencia_digito text)"),
            ("b.pix_tipo, b.pix_chave\n", "b.pix_tipo, b.pix_chave, b.agencia_digito\n"),
        ),
    ),
    (
        "public.cadastro_bancarios_mascarados(uuid)",
        True,
        (
            ("pix_chave text)", "pix_chave text, agencia_digito text)"),
            (
                "public.cadastro_mascarar(b.pix_chave)\n",
                "public.cadastro_mascarar(b.pix_chave), b.agencia_digito\n",
            ),
        ),
    ),
    (
        "public.cadastro_editar_bancarios(uuid, jsonb)",
        False,
        (
            ("'pix_chave'];", "'pix_chave', 'agencia_digito'];"),
            ("ARRAY[10, 20, 30, 5, 20, 100];", "ARRAY[10, 20, 30, 5, 20, 100, 1];"),
            (
                "        v_pix_tipo := v_novo ->> 'pix_tipo';\n",
                "        v_campo := 'agencia_digito';\n"
                "        IF upper(v_novo ->> 'agencia_digito') !~ '^[0-9X]$' THEN\n"
                "            RAISE EXCEPTION 'valor';\n"
                "        END IF;\n"
                "        v_novo := jsonb_set(v_novo, '{agencia_digito}',\n"
                "            coalesce(to_jsonb(upper(v_novo ->> 'agencia_digito')), 'null'));\n"
                "        v_pix_tipo := v_novo ->> 'pix_tipo';\n",
            ),
            (
                "digito, pix_tipo, pix_chave)\n",
                "digito, pix_tipo, pix_chave, agencia_digito)\n",
            ),
            (
                "v_novo ->> 'digito', v_pix_tipo, v_pix)",
                "v_novo ->> 'digito', v_pix_tipo, v_pix,\n"
                "                v_novo ->> 'agencia_digito')",
            ),
            (
                "pix_chave = EXCLUDED.pix_chave;",
                "pix_chave = EXCLUDED.pix_chave,\n"
                "                   agencia_digito = EXCLUDED.agencia_digito;",
            ),
        ),
    ),
)


def _bancarios(desfazer: bool) -> None:
    for assinatura, dropar, trocas in BANCARIOS:
        funcao = str(
            op.get_bind().scalar(
                text("SELECT pg_get_functiondef(to_regprocedure(:f))"), {"f": assinatura}
            )
        )
        for antigo, novo in trocas:
            antigo, novo = (novo, antigo) if desfazer else (antigo, novo)
            if funcao.count(antigo) != 1:
                raise RuntimeError(f"Revisar {assinatura} (agencia_digito)")
            funcao = funcao.replace(antigo, novo)
        if dropar:  # o tipo de retorno muda: DROP, CREATE e as permissões de novo
            op.execute(f"DROP FUNCTION {assinatura}")
        op.execute(funcao)
        if dropar:
            op.execute(f"REVOKE EXECUTE ON FUNCTION {assinatura} FROM PUBLIC")
            op.execute(f"GRANT EXECUTE ON FUNCTION {assinatura} TO crm_app")


def upgrade() -> None:
    op.execute(DDL)
    op.execute(f"GRANT SELECT ({COLUNAS_SOCIO_APP}) ON pedido_socios TO crm_app")
    op.execute(f"GRANT SELECT ({COLUNAS_NOVAS}) ON pedidos_cadastro TO crm_app")
    op.execute("GRANT SELECT (socio_id) ON pedido_documentos TO crm_app")
    op.execute(check_auditoria(ACOES))
    op.execute(FUNCOES)
    op.execute(TIPOS)
    _trocar_cota(COTA_ANTIGA, COTA_NOVA)
    _bancarios(desfazer=False)
    for assinatura in (*PUBLICAS, *APP, *INTERNAS):
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in PUBLICAS:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_publico")
    for assinatura in APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")
    # a de 6 argumentos vira interna: o upload passa a dizer o sócio
    op.execute(f"REVOKE EXECUTE ON FUNCTION public.{REGISTRAR_6} FROM crm_publico")
    op.execute(INVENTARIO)


def downgrade() -> None:
    com_dados = op.get_bind().scalar(
        text(
            "SELECT EXISTS (SELECT 1 FROM pedido_socios) OR EXISTS (SELECT 1 FROM"
            " pedidos_cadastro WHERE data_fundacao IS NOT NULL OR capital_social IS NOT NULL"
            " OR nome_fantasia IS NOT NULL OR retem_inss IS NOT NULL"
            " OR outra_corretora IS NOT NULL OR socios_expurgados_em IS NOT NULL)"
            " OR EXISTS (SELECT 1 FROM auditoria_cadastro"
            " WHERE acao IN ('ler_socios', 'editar_complemento'))"
            " OR EXISTS (SELECT 1 FROM pedido_dados_bancarios WHERE agencia_digito IS NOT NULL)"
            " OR EXISTS (SELECT 1 FROM pedido_documentos WHERE tipo IN ('socio_rg', 'socio_cpf',"
            " 'socio_susep',"
            " 'declaracao_simples', 'declaracao_isencoes'))"
        )
    )
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0053 recusado: apagaria sócios e dados do cadastro "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{REGISTRAR_6} TO crm_publico")
    op.execute(CRIAR_0036)
    for assinatura in (*PUBLICAS, *APP, *INTERNAS):
        op.execute(f"DROP FUNCTION public.{assinatura}")
    _trocar_cota(COTA_NOVA, COTA_ANTIGA)
    _bancarios(desfazer=True)
    op.execute(TIPOS_0026)
    op.execute("DELETE FROM auditoria_cadastro WHERE acao IN ('ler_socios', 'editar_complemento')")
    op.execute(check_auditoria(ACOES_0035))
    op.execute("""
        ALTER TABLE pedido_documentos DROP COLUMN socio_id;
        ALTER TABLE pedido_dados_bancarios DROP COLUMN agencia_digito;
        DROP TABLE pedido_socios;
        ALTER TABLE pedidos_cadastro
            DROP CONSTRAINT pedidos_cadastro_retem_inss_check,
            DROP CONSTRAINT pedidos_cadastro_outra_corretora_check,
            DROP COLUMN data_fundacao, DROP COLUMN capital_social, DROP COLUMN nome_fantasia,
            DROP COLUMN retem_inss, DROP COLUMN retem_inss_seguradora,
            DROP COLUMN retem_inss_cnpj, DROP COLUMN outra_corretora,
            DROP COLUMN outras_corretoras_cnpj, DROP COLUMN socios_expurgados_em;
    """)
    op.execute(_0049.INVENTARIO)
