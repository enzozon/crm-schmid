"""cadastro nas seguradoras (spec 017a, F1a): tabelas, máquina de estados, funções e crm_publico

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-07

- Pedido do portal público (corretora × seguradoras), um par por seguradora com status próprio,
  histórico append-only, aceite próprio (regra 14), dados bancários só por função auditada,
  documentos (só metadados nesta fase), eventos agregados do portal e configuração versionada.
- Todas com FORCE RLS; crm_app só lê (por coluna em pedidos_cadastro, sem o hash do token) e
  escreve só pelas cadastro_* (SECURITY DEFINER, papel de app_current_papel()).
- crm_publico (papel do cluster, criado fora das migrações como o crm_auth) só executa as
  publico_*; o inventário no fim do upgrade confere a ACL efetiva.
"""

from collections.abc import Sequence

from alembic import op
from app.db import exige_papel

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FINAIS = "('concluido', 'recusado', 'cancelado')"
# regra 14: códigos dos itens obrigatórios do aceite (spec 017a)
ITENS_ACEITE = "'termo', 'ia_anthropic', 'envio_seguradoras', 'exclusao_12_meses'"

TABELAS = f"""
CREATE TYPE status_pedido_seguradora AS ENUM (
    'pendente', 'documentacao_incompleta', 'em_analise', 'pronto_para_envio', 'enviado',
    'envio_indeterminado', 'concluido', 'recusado', 'cancelado'
);

CREATE TABLE seguradora_config (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    seguradora text NOT NULL REFERENCES seguradoras (codigo),
    valores_fixos jsonb NOT NULL DEFAULT '{{}}' CHECK (jsonb_typeof(valores_fixos) = 'object'),
    requisitos jsonb NOT NULL DEFAULT '{{"campos": [], "documentos": []}}'
        CHECK (jsonb_typeof(requisitos) = 'object'),
    versao integer NOT NULL DEFAULT 1 CHECK (versao >= 1),
    disparo_automatico boolean NOT NULL DEFAULT false,
    envio_real_ativo boolean NOT NULL DEFAULT false,
    atualizado_por uuid,
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, seguradora),
    FOREIGN KEY (tenant_id, atualizado_por) REFERENCES usuarios (tenant_id, id)
);

CREATE TABLE seguradora_config_versoes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL,
    seguradora text NOT NULL,
    versao integer NOT NULL,
    valores_fixos jsonb NOT NULL,
    requisitos jsonb NOT NULL,
    disparo_automatico boolean NOT NULL,
    envio_real_ativo boolean NOT NULL,
    substituida_por uuid NOT NULL,
    substituida_em timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, seguradora, versao),
    FOREIGN KEY (tenant_id, seguradora) REFERENCES seguradora_config (tenant_id, seguradora),
    FOREIGN KEY (tenant_id, substituida_por) REFERENCES usuarios (tenant_id, id)
);

-- uma linha: o tenant que o portal público usa
CREATE TABLE portal_inquilino (
    unica boolean PRIMARY KEY DEFAULT true CHECK (unica),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id)
);

CREATE TABLE pedidos_cadastro (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    protocolo text NOT NULL CHECK (protocolo ~ '^[0-9A-F]{{10}}$'),
    cnpj text NOT NULL CHECK (cnpj ~ '^\\d{{14}}$' AND cnpj_valido(cnpj)),
    razao_social text NOT NULL CHECK (btrim(razao_social) <> ''),
    susep text,
    cep text CHECK (cep ~ '^\\d{{8}}$'),
    logradouro text,
    numero text,
    complemento text,
    bairro text,
    cidade text,
    uf text CHECK (uf ~ '^[A-Z]{{2}}$'),
    contato_nome text,
    email text CHECK (email ~ '^[^@\\s]+@[^@\\s]+$'),
    telefone text,
    whatsapp text,
    multicalculo text[] NOT NULL DEFAULT '{{}}',
    foco text[] NOT NULL DEFAULT '{{}}',
    producao_ano numeric CHECK (producao_ano >= 0),
    simples boolean,
    aliquota_iss numeric CHECK (aliquota_iss BETWEEN 0.01 AND 5),
    inscricao_municipal text,
    origem text NOT NULL CHECK (origem IN ('portal', 'importado')),
    duplicado_de uuid,
    autopreenchimento_falhou boolean NOT NULL DEFAULT false,
    requisitos_versao jsonb NOT NULL DEFAULT '{{}}',
    corretor_id uuid,
    responsavel_id uuid,
    token_hash bytea UNIQUE CHECK (octet_length(token_hash) = 32),
    token_expira_em timestamptz,
    token_revogado_em timestamptz,
    criado_em timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, id, cnpj),
    UNIQUE (tenant_id, protocolo),
    FOREIGN KEY (tenant_id, duplicado_de) REFERENCES pedidos_cadastro (tenant_id, id),
    FOREIGN KEY (tenant_id, corretor_id) REFERENCES corretores (tenant_id, id),
    FOREIGN KEY (tenant_id, responsavel_id) REFERENCES usuarios (tenant_id, id)
);

CREATE TABLE pedido_aceites (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    pedido_id uuid NOT NULL,
    termo_versao text NOT NULL CHECK (btrim(termo_versao) <> ''),
    itens text[] NOT NULL CHECK (cardinality(itens) > 0),
    texto_sha256 bytea NOT NULL CHECK (octet_length(texto_sha256) = 32),
    seguradoras_ciencia text[] NOT NULL,
    aceito_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, pedido_id) REFERENCES pedidos_cadastro (tenant_id, id)
);

CREATE TABLE pedido_dados_bancarios (
    tenant_id uuid NOT NULL,
    pedido_id uuid NOT NULL,
    banco_codigo text,
    agencia text,
    conta text,
    digito text,
    pix_tipo text CHECK (pix_tipo IN ('cpf', 'cnpj', 'email', 'telefone', 'aleatoria')),
    pix_chave text,
    PRIMARY KEY (tenant_id, pedido_id),
    FOREIGN KEY (tenant_id, pedido_id) REFERENCES pedidos_cadastro (tenant_id, id),
    CHECK ((banco_codigo IS NOT NULL AND agencia IS NOT NULL AND conta IS NOT NULL
            AND digito IS NOT NULL)
           OR (pix_tipo IS NOT NULL AND pix_chave IS NOT NULL))
);

CREATE TABLE pedido_seguradoras (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    pedido_id uuid NOT NULL,
    seguradora text NOT NULL REFERENCES seguradoras (codigo),
    cnpj text NOT NULL,
    status status_pedido_seguradora NOT NULL DEFAULT 'pendente',
    responsavel_id uuid,
    protocolo_seguradora text,
    corretor_avisado_em timestamptz,
    corretor_avisado_obs text,
    criado_em timestamptz NOT NULL DEFAULT now(),
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, pedido_id, seguradora),
    -- o CNPJ do par é sempre o do pedido
    FOREIGN KEY (tenant_id, pedido_id, cnpj) REFERENCES pedidos_cadastro (tenant_id, id, cnpj),
    FOREIGN KEY (tenant_id, responsavel_id) REFERENCES usuarios (tenant_id, id)
);
-- regra 3: no máximo um par ativo por (tenant, CNPJ, seguradora)
CREATE UNIQUE INDEX pedido_seguradoras_ativo ON pedido_seguradoras (tenant_id, cnpj, seguradora)
    WHERE status NOT IN {FINAIS};

CREATE TABLE pedido_historico (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL,
    par_id uuid NOT NULL,
    de status_pedido_seguradora,
    para status_pedido_seguradora NOT NULL,
    usuario_id uuid,
    origem text NOT NULL CHECK (origem IN ('interno', 'portal', 'robo', 'importacao')),
    observacao text,
    criado_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, par_id) REFERENCES pedido_seguradoras (tenant_id, id),
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)
);
CREATE INDEX pedido_historico_par ON pedido_historico (tenant_id, par_id, id);

CREATE TABLE pedido_documentos (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    pedido_id uuid NOT NULL,
    tipo text NOT NULL CHECK (btrim(tipo) <> ''),
    storage_chave text NOT NULL UNIQUE,
    mime text NOT NULL,
    tamanho bigint NOT NULL CHECK (tamanho > 0),
    sha256 bytea NOT NULL CHECK (octet_length(sha256) = 32),
    situacao text NOT NULL DEFAULT 'quarentena'
        CHECK (situacao IN ('quarentena', 'ok', 'recusado')),
    excluir_em timestamptz,
    criado_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, pedido_id) REFERENCES pedidos_cadastro (tenant_id, id)
);

-- só contagem diária: sem IP nem dado pessoal
CREATE TABLE eventos_portal (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    tipo text NOT NULL CHECK (tipo IN ('abriu_landing', 'comecou_cadastro', 'enviou_cadastro')),
    utm_source text CHECK (length(utm_source) <= 100),
    dia date NOT NULL,
    total integer NOT NULL DEFAULT 0 CHECK (total >= 0),
    UNIQUE NULLS NOT DISTINCT (tenant_id, tipo, utm_source, dia)
);

CREATE TABLE auditoria_cadastro (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    usuario_id uuid,
    acao text NOT NULL
        CHECK (acao IN ('ler_bancarios', 'ler_documento', 'mudar_status', 'salvar_config')),
    pedido_id uuid,
    par_id uuid,
    seguradora text,
    em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES usuarios (tenant_id, id)
);
"""

NOVAS = (
    "seguradora_config",
    "seguradora_config_versoes",
    "portal_inquilino",
    "pedidos_cadastro",
    "pedido_aceites",
    "pedido_dados_bancarios",
    "pedido_seguradoras",
    "pedido_historico",
    "pedido_documentos",
    "eventos_portal",
    "auditoria_cadastro",
)
COM_SEQUENCIA = (
    "seguradora_config_versoes",
    "pedido_historico",
    "eventos_portal",
    "auditoria_cadastro",
)
# D4: leitura pelo crm_app sob RLS (o resto só por função)
LEITURA = {
    "pedido_seguradoras": "('gestor', 'administrativo', 'comercial')",
    "pedido_historico": "('gestor', 'administrativo', 'comercial')",
    "seguradora_config": "('gestor', 'administrativo', 'comercial')",
    "seguradora_config_versoes": "('gestor', 'administrativo', 'comercial')",
    "eventos_portal": "('gestor', 'administrativo', 'comercial')",
    "pedidos_cadastro": "('gestor', 'administrativo', 'comercial')",
    "pedido_aceites": "('gestor', 'administrativo')",
    "pedido_documentos": "('gestor', 'administrativo')",
}
# o hash do token "completar cadastro" (regra 5) nunca sai para o app
COLUNAS_PEDIDO = (
    "id, tenant_id, protocolo, cnpj, razao_social, susep, cep, logradouro, numero, complemento,"
    " bairro, cidade, uf, contato_nome, email, telefone, whatsapp, multicalculo, foco,"
    " producao_ano, simples, aliquota_iss, inscricao_municipal, origem, duplicado_de,"
    " autopreenchimento_falhou, requisitos_versao, corretor_id, responsavel_id,"
    " token_expira_em, token_revogado_em, criado_em"
)

FUNCOES_INTERNAS = (
    "cadastro_mudar_status(uuid, public.status_pedido_seguradora, text)",
    "cadastro_registrar_aviso(uuid, timestamptz, text)",
    "cadastro_salvar_config(text, jsonb, jsonb)",
    "cadastro_ler_bancarios(uuid)",
)
FUNCOES_PUBLICAS = ("publico_requisitos()", "publico_criar_pedido(jsonb, bytea)")

FUNCOES = f"""
-- Regra 2. enviado/envio_indeterminado só pelo robô (F4); finais não saem daqui.
CREATE FUNCTION public.cadastro_mudar_status(
    p_par uuid, p_para public.status_pedido_seguradora, p_obs text)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_cnpj text;
    v_de public.status_pedido_seguradora;
    v_pedido uuid;
    v_ok boolean;
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para mudar status' USING ERRCODE = '42501';
    END IF;
    IF p_para IS NULL OR p_para IN ('enviado', 'envio_indeterminado') THEN
        RAISE EXCEPTION 'transição reservada ao robô' USING ERRCODE = '22023';
    END IF;
    SELECT s.cnpj INTO v_cnpj FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.id = p_par;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    -- Mesma trava do portal, antes da trava da linha.
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', v_tenant, v_cnpj), 0));
    SELECT s.status, s.pedido_id INTO v_de, v_pedido FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.id = p_par FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    v_ok := CASE v_de
        WHEN 'pendente' THEN p_para IN ('documentacao_incompleta', 'em_analise', 'cancelado')
        WHEN 'documentacao_incompleta' THEN p_para IN ('em_analise', 'cancelado')
        WHEN 'em_analise' THEN p_para IN (
            'documentacao_incompleta', 'pronto_para_envio', 'recusado', 'cancelado')
        WHEN 'pronto_para_envio' THEN p_para IN ('em_analise', 'cancelado')
        WHEN 'enviado' THEN p_para IN ('concluido', 'recusado')
        -- reconciliação humana: exige o registro do que foi visto na seguradora
        WHEN 'envio_indeterminado' THEN p_para = 'pronto_para_envio'
            AND coalesce(btrim(p_obs), '') <> ''
        ELSE false
    END;
    IF NOT v_ok THEN
        RAISE EXCEPTION 'transição inválida: % -> %', v_de, p_para USING ERRCODE = '22023';
    END IF;
    UPDATE public.pedido_seguradoras SET status = p_para, atualizado_em = now()
     WHERE tenant_id = v_tenant AND id = p_par;
    INSERT INTO public.pedido_historico
        (tenant_id, par_id, de, para, usuario_id, origem, observacao)
    VALUES (v_tenant, p_par, v_de, p_para, v_usuario, 'interno', p_obs);
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, par_id)
    VALUES (v_tenant, v_usuario, 'mudar_status', v_pedido, p_par);
END;
$$;

-- Regra 15: "corretor avisado em" (sem notificação automática).
CREATE FUNCTION public.cadastro_registrar_aviso(p_par uuid, p_em timestamptz, p_obs text)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_status public.status_pedido_seguradora;
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para registrar aviso' USING ERRCODE = '42501';
    END IF;
    IF p_em IS NULL THEN
        RAISE EXCEPTION 'data do aviso obrigatória' USING ERRCODE = '22023';
    END IF;
    UPDATE public.pedido_seguradoras
       SET corretor_avisado_em = p_em, corretor_avisado_obs = p_obs, atualizado_em = now()
     WHERE tenant_id = v_tenant AND id = p_par
    RETURNING status INTO v_status;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'par não encontrado' USING ERRCODE = 'P0002';
    END IF;
    INSERT INTO public.pedido_historico
        (tenant_id, par_id, de, para, usuario_id, origem, observacao)
    VALUES (v_tenant, p_par, v_status, v_status, v_usuario, 'interno',
            'corretor avisado em ' || to_char(p_em, 'DD/MM/YYYY')
            || coalesce(' — ' || p_obs, ''));
END;
$$;

-- Regra 10: só gestor; a versão anterior vai para seguradora_config_versoes.
CREATE FUNCTION public.cadastro_salvar_config(
    p_seguradora text, p_valores_fixos jsonb, p_requisitos jsonb)
RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_atual public.seguradora_config;
    v_versao integer;
BEGIN
    IF v_papel IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'só o gestor edita a configuração' USING ERRCODE = '42501';
    END IF;
    IF jsonb_typeof(p_valores_fixos) IS DISTINCT FROM 'object'
       OR jsonb_typeof(p_requisitos) IS DISTINCT FROM 'object'
       OR jsonb_typeof(p_requisitos -> 'campos') IS DISTINCT FROM 'array'
       OR jsonb_typeof(p_requisitos -> 'documentos') IS DISTINCT FROM 'array'
       OR EXISTS (SELECT 1 FROM jsonb_array_elements(p_requisitos -> 'campos') e
                   WHERE jsonb_typeof(e) <> 'string')
       OR EXISTS (SELECT 1 FROM jsonb_array_elements(p_requisitos -> 'documentos') e
                   WHERE jsonb_typeof(e) <> 'object'
                      OR jsonb_typeof(e -> 'tipo') IS DISTINCT FROM 'string'
                      OR jsonb_typeof(e -> 'max') IS DISTINCT FROM 'number'
                      OR (e ->> 'max')::numeric < 1) THEN
        RAISE EXCEPTION 'configuração malformada' USING ERRCODE = '22023';
    END IF;
    SELECT * INTO v_atual FROM public.seguradora_config c
     WHERE c.tenant_id = v_tenant AND c.seguradora = p_seguradora FOR UPDATE;
    IF FOUND THEN
        INSERT INTO public.seguradora_config_versoes (tenant_id, seguradora, versao, valores_fixos,
            requisitos, disparo_automatico, envio_real_ativo, substituida_por)
        VALUES (v_tenant, p_seguradora, v_atual.versao, v_atual.valores_fixos,
            v_atual.requisitos, v_atual.disparo_automatico, v_atual.envio_real_ativo, v_usuario);
        UPDATE public.seguradora_config
           SET valores_fixos = p_valores_fixos, requisitos = p_requisitos,
               versao = versao + 1, atualizado_por = v_usuario, atualizado_em = now()
         WHERE tenant_id = v_tenant AND seguradora = p_seguradora
        RETURNING versao INTO v_versao;
    ELSE
        INSERT INTO public.seguradora_config (tenant_id, seguradora, valores_fixos, requisitos,
            atualizado_por)
        VALUES (v_tenant, p_seguradora, p_valores_fixos, p_requisitos, v_usuario)
        RETURNING versao INTO v_versao;
    END IF;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, seguradora)
    VALUES (v_tenant, v_usuario, 'salvar_config', p_seguradora);
    RETURN v_versao;
END;
$$;

-- Dados bancários: só por aqui, gestor e administrativo, cada leitura auditada.
CREATE FUNCTION public.cadastro_ler_bancarios(p_pedido uuid)
RETURNS TABLE (banco_codigo text, agencia text, conta text, digito text, pix_tipo text,
               pix_chave text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
BEGIN
    IF v_papel IS NULL OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para dados bancários' USING ERRCODE = '42501';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.pedido_dados_bancarios b
                    WHERE b.tenant_id = v_tenant AND b.pedido_id = p_pedido) THEN
        RETURN;
    END IF;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id)
    VALUES (v_tenant, v_usuario, 'ler_bancarios', p_pedido);
    RETURN QUERY
        SELECT b.banco_codigo, b.agencia, b.conta, b.digito, b.pix_tipo, b.pix_chave
          FROM public.pedido_dados_bancarios b
         WHERE b.tenant_id = v_tenant AND b.pedido_id = p_pedido;
END;
$$;

-- Portal: seguradoras habilitadas (com configuração no tenant do portal), sem valores_fixos.
CREATE FUNCTION public.publico_requisitos()
RETURNS TABLE (seguradora text, nome text, requisitos jsonb, versao integer)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT c.seguradora, s.nome, c.requisitos, c.versao
      FROM public.portal_inquilino p
      JOIN public.seguradora_config c ON c.tenant_id = p.tenant_id
      JOIN public.seguradoras s ON s.codigo = c.seguradora
     ORDER BY s.ordem NULLS LAST, s.codigo
$$;

-- Regras 3, 4, 6, 8, 9 e 14. Devolve só o protocolo (mesmo formato com ou sem duplicado).
-- Toda falha sai como P0001 'pedido_invalido' com DETAIL = nome do campo, nunca o valor.
CREATE FUNCTION public.publico_criar_pedido(p_dados jsonb, p_token_hash bytea)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_campo text := 'portal';
    v_estado text;
    v_tenant uuid;
    v_cnpj text;
    v_segs text[];
    v_itens text[];
    v_ciencia text[];
    v_banco jsonb;
    v_aceite jsonb;
    v_pix_tipo text;
    v_pix text;
    v_texto text;
    v_cep text;
    v_iss numeric;
    v_producao numeric;
    v_sha bytea;
    v_pedido uuid;
    v_protocolo text;
    v_duplicado uuid;
    v_par uuid;
    v_seg text;
BEGIN
    SELECT p.tenant_id INTO v_tenant FROM public.portal_inquilino p;
    IF v_tenant IS NULL THEN
        RAISE EXCEPTION 'portal sem inquilino';
    END IF;

    -- tipos JSON antes de qualquer conversão
    v_campo := 'dados';
    IF jsonb_typeof(p_dados) IS DISTINCT FROM 'object' THEN
        RAISE EXCEPTION 'tipo';
    END IF;
    FOREACH v_campo IN ARRAY ARRAY['cnpj', 'razao_social', 'susep', 'cep', 'logradouro',
        'numero', 'complemento', 'bairro', 'cidade', 'uf', 'contato_nome', 'email',
        'telefone', 'whatsapp', 'inscricao_municipal'] LOOP
        IF coalesce(jsonb_typeof(p_dados -> v_campo), 'null') NOT IN ('string', 'null') THEN
            RAISE EXCEPTION 'tipo';
        END IF;
    END LOOP;
    FOREACH v_campo IN ARRAY ARRAY['aliquota_iss', 'producao_ano'] LOOP
        IF coalesce(jsonb_typeof(p_dados -> v_campo), 'null') NOT IN ('number', 'null') THEN
            RAISE EXCEPTION 'tipo';
        END IF;
    END LOOP;
    FOREACH v_campo IN ARRAY ARRAY['simples', 'autopreenchimento_falhou'] LOOP
        IF coalesce(jsonb_typeof(p_dados -> v_campo), 'null') NOT IN ('boolean', 'null') THEN
            RAISE EXCEPTION 'tipo';
        END IF;
    END LOOP;
    FOREACH v_campo IN ARRAY ARRAY['seguradoras', 'multicalculo', 'foco'] LOOP
        IF coalesce(jsonb_typeof(p_dados -> v_campo), 'null') NOT IN ('array', 'null')
           OR EXISTS (SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(
                          p_dados -> v_campo) = 'array' THEN p_dados -> v_campo END) e
                       WHERE jsonb_typeof(e) <> 'string') THEN
            RAISE EXCEPTION 'tipo';
        END IF;
    END LOOP;
    v_campo := 'bancario';
    v_banco := p_dados -> 'bancario';
    IF jsonb_typeof(v_banco) IS DISTINCT FROM 'object' THEN
        RAISE EXCEPTION 'tipo';
    END IF;
    FOREACH v_campo IN ARRAY ARRAY['banco_codigo', 'agencia', 'conta', 'digito', 'pix_tipo',
        'pix_chave'] LOOP
        IF coalesce(jsonb_typeof(v_banco -> v_campo), 'null') NOT IN ('string', 'null') THEN
            RAISE EXCEPTION 'tipo';
        END IF;
    END LOOP;
    v_campo := 'aceite';
    v_aceite := p_dados -> 'aceite';
    IF jsonb_typeof(v_aceite) IS DISTINCT FROM 'object'
       OR jsonb_typeof(v_aceite -> 'termo_versao') IS DISTINCT FROM 'string'
       OR jsonb_typeof(v_aceite -> 'texto_sha256') IS DISTINCT FROM 'string' THEN
        RAISE EXCEPTION 'tipo';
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

    -- valores
    v_campo := 'cnpj';
    v_cnpj := regexp_replace(coalesce(p_dados ->> 'cnpj', ''), '\\D', '', 'g');
    IF v_cnpj !~ '^\\d{{14}}$' OR NOT public.cnpj_valido(v_cnpj) THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'razao_social';
    IF coalesce(btrim(p_dados ->> 'razao_social'), '') = '' THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'token';
    IF octet_length(p_token_hash) IS DISTINCT FROM 32 THEN
        RAISE EXCEPTION 'valor';
    END IF;
    -- seguradoras: ao menos uma, todas habilitadas (com configuração) no tenant do portal
    v_campo := 'seguradoras';
    v_segs := ARRAY(SELECT DISTINCT jsonb_array_elements_text(p_dados -> 'seguradoras') ORDER BY 1);
    IF cardinality(v_segs) = 0
       OR (SELECT count(*) FROM public.seguradora_config c
            WHERE c.tenant_id = v_tenant AND c.seguradora = ANY (v_segs)) <> cardinality(v_segs)
    THEN
        RAISE EXCEPTION 'valor';
    END IF;
    -- Simples/ISS (regra 8) e produção (número JSON: sempre finito)
    v_campo := 'aliquota_iss';
    v_iss := (p_dados ->> 'aliquota_iss')::numeric;
    IF v_iss NOT BETWEEN 0.01 AND 5 THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'producao_ano';
    v_producao := (p_dados ->> 'producao_ano')::numeric;
    IF v_producao < 0 THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'cep';
    v_texto := p_dados ->> 'cep';
    v_cep := translate(v_texto, '.-', '');
    IF v_texto !~ '^[0-9.-]+$' OR v_cep !~ '^[0-9]{{8}}$' THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'uf';
    IF nullif(upper(btrim(p_dados ->> 'uf')), '') !~ '^[A-Z]{{2}}$' THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'email';
    IF nullif(btrim(p_dados ->> 'email'), '') !~ '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$' THEN
        RAISE EXCEPTION 'valor';
    END IF;
    FOREACH v_campo IN ARRAY ARRAY['telefone', 'whatsapp'] LOOP
        v_texto := nullif(btrim(p_dados ->> v_campo), '');
        IF v_texto !~ '^\\+?[0-9 ()-]+$'
           OR length(regexp_replace(v_texto, '\\D', '', 'g')) NOT BETWEEN 10 AND 13 THEN
            RAISE EXCEPTION 'valor';
        END IF;
    END LOOP;
    -- pagamento (regra 9): conta completa ou PIX completo, chave compatível com o tipo
    v_campo := 'bancario';
    IF NOT ((coalesce(btrim(v_banco ->> 'banco_codigo'), '') <> ''
             AND coalesce(btrim(v_banco ->> 'agencia'), '') <> ''
             AND coalesce(btrim(v_banco ->> 'conta'), '') <> ''
             AND coalesce(btrim(v_banco ->> 'digito'), '') <> '')
            OR (coalesce(btrim(v_banco ->> 'pix_tipo'), '') <> ''
                AND coalesce(btrim(v_banco ->> 'pix_chave'), '') <> '')) THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_pix_tipo := nullif(btrim(v_banco ->> 'pix_tipo'), '');
    v_pix := nullif(btrim(v_banco ->> 'pix_chave'), '');
    v_campo := 'pix_tipo';
    IF (v_pix IS NOT NULL AND v_pix_tipo IS NULL)
       OR v_pix_tipo NOT IN ('cpf', 'cnpj', 'email', 'telefone', 'aleatoria') THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'pix_chave';
    IF v_pix_tipo IS NOT NULL AND (v_pix IS NULL OR NOT CASE v_pix_tipo
        WHEN 'cpf' THEN v_pix ~ '^[0-9. -]+$'
            AND length(regexp_replace(v_pix, '\\D', '', 'g')) = 11
        WHEN 'cnpj' THEN v_pix ~ '^[0-9./ -]+$'
            AND length(regexp_replace(v_pix, '\\D', '', 'g')) = 14
        WHEN 'email' THEN v_pix ~ '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$'
        WHEN 'telefone' THEN v_pix ~ '^\\+?[0-9 ()-]+$'
            AND length(regexp_replace(v_pix, '\\D', '', 'g')) BETWEEN 10 AND 13
        ELSE v_pix ~* '^[0-9a-f]{{8}}-([0-9a-f]{{4}}-){{3}}[0-9a-f]{{12}}$'
    END) THEN
        RAISE EXCEPTION 'valor';
    END IF;
    -- aceite (regra 14): exatamente os itens obrigatórios e a Ciência de cada seguradora
    v_campo := 'aceite';
    IF btrim(v_aceite ->> 'termo_versao') = ''
       OR v_aceite ->> 'texto_sha256' !~ '^[0-9a-f]{{64}}$' THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'aceite.itens';
    v_itens := ARRAY(SELECT jsonb_array_elements_text(v_aceite -> 'itens'));
    IF cardinality(v_itens) <> 4 OR NOT v_itens @> ARRAY[{ITENS_ACEITE}]
       OR NOT v_itens <@ ARRAY[{ITENS_ACEITE}] THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'aceite.seguradoras_ciencia';
    v_ciencia := ARRAY(SELECT DISTINCT jsonb_array_elements_text(
        v_aceite -> 'seguradoras_ciencia') ORDER BY 1);
    IF v_ciencia IS DISTINCT FROM v_segs THEN
        RAISE EXCEPTION 'valor';
    END IF;
    v_sha := decode(v_aceite ->> 'texto_sha256', 'hex');

    -- Regras 3 e 4: serializa todos os pedidos do CNPJ no tenant até o fim da transação.
    v_campo := 'seguradoras';
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', v_tenant, v_cnpj), 0));
    -- regra 4: CNPJ com par ativo -> pedido novo "duplicado", nada antigo muda
    SELECT s.pedido_id INTO v_duplicado FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.cnpj = v_cnpj AND s.status NOT IN {FINAIS}
     ORDER BY s.criado_em, s.id LIMIT 1;
    LOOP
        v_protocolo := upper(left(replace(gen_random_uuid()::text, '-', ''), 10));
        EXIT WHEN NOT EXISTS (SELECT 1 FROM public.pedidos_cadastro c
                               WHERE c.tenant_id = v_tenant AND c.protocolo = v_protocolo);
    END LOOP;
    v_campo := 'pedido';
    INSERT INTO public.pedidos_cadastro (tenant_id, protocolo, cnpj, razao_social, susep, cep,
        logradouro, numero, complemento, bairro, cidade, uf, contato_nome, email, telefone,
        whatsapp, multicalculo, foco, producao_ano, simples, aliquota_iss, inscricao_municipal,
        origem, duplicado_de, autopreenchimento_falhou, requisitos_versao, token_hash,
        token_expira_em)
    VALUES (v_tenant, v_protocolo, v_cnpj, btrim(p_dados ->> 'razao_social'),
        nullif(btrim(p_dados ->> 'susep'), ''),
        v_cep,
        nullif(btrim(p_dados ->> 'logradouro'), ''), nullif(btrim(p_dados ->> 'numero'), ''),
        nullif(btrim(p_dados ->> 'complemento'), ''), nullif(btrim(p_dados ->> 'bairro'), ''),
        nullif(btrim(p_dados ->> 'cidade'), ''), nullif(upper(btrim(p_dados ->> 'uf')), ''),
        nullif(btrim(p_dados ->> 'contato_nome'), ''), nullif(btrim(p_dados ->> 'email'), ''),
        nullif(btrim(p_dados ->> 'telefone'), ''), nullif(btrim(p_dados ->> 'whatsapp'), ''),
        ARRAY(SELECT jsonb_array_elements_text(
            coalesce(nullif(p_dados -> 'multicalculo', 'null'), '[]'))),
        ARRAY(SELECT jsonb_array_elements_text(coalesce(nullif(p_dados -> 'foco', 'null'), '[]'))),
        v_producao, (p_dados ->> 'simples')::boolean, v_iss,
        nullif(btrim(p_dados ->> 'inscricao_municipal'), ''),
        'portal', v_duplicado, coalesce((p_dados ->> 'autopreenchimento_falhou')::boolean, false),
        (SELECT jsonb_object_agg(c.seguradora, c.versao) FROM public.seguradora_config c
          WHERE c.tenant_id = v_tenant AND c.seguradora = ANY (v_segs)),
        p_token_hash, now() + interval '30 days')
    RETURNING id INTO v_pedido;
    v_campo := 'bancario';
    INSERT INTO public.pedido_dados_bancarios (tenant_id, pedido_id, banco_codigo, agencia, conta,
        digito, pix_tipo, pix_chave)
    VALUES (v_tenant, v_pedido, nullif(btrim(v_banco ->> 'banco_codigo'), ''),
        nullif(btrim(v_banco ->> 'agencia'), ''), nullif(btrim(v_banco ->> 'conta'), ''),
        nullif(btrim(v_banco ->> 'digito'), ''), v_pix_tipo, v_pix);
    v_campo := 'aceite';
    INSERT INTO public.pedido_aceites (tenant_id, pedido_id, termo_versao, itens, texto_sha256,
        seguradoras_ciencia)
    VALUES (v_tenant, v_pedido, btrim(v_aceite ->> 'termo_versao'), v_itens, v_sha, v_ciencia);
    -- um par por seguradora sem par ativo; o índice único parcial continua como garantia
    v_campo := 'seguradoras';
    FOREACH v_seg IN ARRAY v_segs LOOP
        IF NOT EXISTS (SELECT 1 FROM public.pedido_seguradoras s
                        WHERE s.tenant_id = v_tenant AND s.cnpj = v_cnpj AND s.seguradora = v_seg
                          AND s.status NOT IN {FINAIS}) THEN
            INSERT INTO public.pedido_seguradoras (tenant_id, pedido_id, seguradora, cnpj)
            VALUES (v_tenant, v_pedido, v_seg, v_cnpj)
            RETURNING id INTO v_par;
            INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem)
            VALUES (v_tenant, v_par, NULL, 'pendente', 'portal');
        END IF;
    END LOOP;
    RETURN v_protocolo;
EXCEPTION WHEN OTHERS THEN
    -- nunca repassar a mensagem original: cast e constraint trazem o valor ou a linha
    GET STACKED DIAGNOSTICS v_estado = RETURNED_SQLSTATE;
    IF v_estado LIKE '40%' THEN  -- deadlock/serialização: o cliente pode repetir
        RAISE EXCEPTION 'pedido_repetir' USING ERRCODE = v_estado, DETAIL = v_campo;
    END IF;
    RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
END;
$$;
"""

# Inventário do crm_publico: sem atributo nem membership, e nada executável/legível fora das
# publico_* em esquema de usuário (catálogos do sistema à parte). Exceção explícita: funções de
# extensão (pg_depend 'e', ex.: pgvector), que não tocam tabela de cliente.
INVENTARIO = """
DO $$
DECLARE
    v_nome text;
BEGIN
    SELECT rolname INTO v_nome FROM pg_roles
     WHERE rolname = 'crm_publico'
       AND (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication);
    IF FOUND THEN
        RAISE EXCEPTION 'ACL do portal: crm_publico com atributo de papel privilegiado';
    END IF;
    FOR v_nome IN
        SELECT g.rolname FROM pg_auth_members m
          JOIN pg_roles g ON g.oid = m.roleid JOIN pg_roles r ON r.oid = m.member
         WHERE r.rolname = 'crm_publico'
    LOOP
        RAISE EXCEPTION 'ACL do portal: crm_publico é membro de %', v_nome;
    END LOOP;
    FOR v_nome IN
        SELECT n.nspname FROM pg_namespace n
         WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND n.nspname NOT LIKE 'pg\\_%'
           AND has_schema_privilege('crm_publico', n.oid, 'CREATE')
    LOOP
        RAISE EXCEPTION 'ACL do portal: crm_publico cria objetos no esquema %', v_nome;
    END LOOP;
    FOR v_nome IN
        SELECT c.oid::regclass::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND n.nspname NOT LIKE 'pg\\_%'
           AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
           AND (has_table_privilege('crm_publico', c.oid,
                    'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                OR has_any_column_privilege('crm_publico', c.oid,
                    'SELECT,INSERT,UPDATE,REFERENCES'))
    LOOP
        RAISE EXCEPTION 'ACL do portal: crm_publico acessa %', v_nome;
    END LOOP;
    FOR v_nome IN
        SELECT c.oid::regclass::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND n.nspname NOT LIKE 'pg\\_%'
           AND CASE WHEN c.relkind = 'S'
                    THEN has_sequence_privilege('crm_publico', c.oid, 'USAGE,SELECT,UPDATE') END
    LOOP
        RAISE EXCEPTION 'ACL do portal: crm_publico usa a sequência %', v_nome;
    END LOOP;
    FOR v_nome IN
        SELECT p.oid::regprocedure::text FROM pg_proc p
          JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND n.nspname NOT LIKE 'pg\\_%'
           AND has_function_privilege('crm_publico', p.oid, 'EXECUTE')
           AND p.oid::regprocedure::text NOT IN (
               'public.publico_requisitos()'::regprocedure::text,
               'public.publico_criar_pedido(jsonb, bytea)'::regprocedure::text)
           AND NOT EXISTS (SELECT 1 FROM pg_depend d
                            WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid
                              AND d.deptype = 'e')
    LOOP
        RAISE EXCEPTION 'ACL do portal: crm_publico executa %', v_nome;
    END LOOP;
END;
$$;
"""


def upgrade() -> None:
    exige_papel(op.get_bind(), "crm_publico")
    op.execute(TABELAS)
    for tabela in NOVAS:
        op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tabela}_operador ON {tabela} TO crm_owner"
            " USING (true) WITH CHECK (true)"
        )
        # o default privileges da 0001 concede DML ao crm_app
        op.execute(f"REVOKE ALL ON {tabela} FROM crm_app")
    for tabela in COM_SEQUENCIA:
        op.execute(f"REVOKE ALL ON SEQUENCE {tabela}_id_seq FROM crm_app")
    for tabela, papeis in LEITURA.items():
        op.execute(f"""
            CREATE POLICY {tabela}_ver ON {tabela} FOR SELECT TO crm_app
            USING (tenant_id = (SELECT app_current_tenant())
                   AND (SELECT app_current_papel()) IN {papeis})
        """)
        if tabela != "pedidos_cadastro":
            op.execute(f"GRANT SELECT ON {tabela} TO crm_app")
    op.execute(f"GRANT SELECT ({COLUNAS_PEDIDO}) ON pedidos_cadastro TO crm_app")
    op.execute(FUNCOES)
    for assinatura in FUNCOES_INTERNAS + FUNCOES_PUBLICAS:
        op.execute(f"REVOKE EXECUTE ON FUNCTION public.{assinatura} FROM PUBLIC")
    for assinatura in FUNCOES_INTERNAS:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_app")
    for assinatura in FUNCOES_PUBLICAS:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_publico")
    op.execute(INVENTARIO)


def downgrade() -> None:
    for assinatura in FUNCOES_PUBLICAS + FUNCOES_INTERNAS:
        op.execute(f"DROP FUNCTION public.{assinatura}")
    for tabela in reversed(NOVAS):
        op.execute(f"DROP TABLE {tabela}")
    op.execute("DROP TYPE status_pedido_seguradora")
