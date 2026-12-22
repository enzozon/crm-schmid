"""spec 044: pedido de cadastro criado pela equipe, com aceite da corretora pelo link

- pedidos_cadastro.origem aceita `equipe`; cadastro_criar_pedido_equipe cria a partir da ficha.
- cadastro_trava_equipe diz por que um par não pode andar (enviado_por_fora, sem_aceite,
  divergencia_bloqueia). É usada pelo robo_snapshot (todo robô e o disparo exigem a ciência que
  sai dali), por um gatilho que barra `pronto_para_envio` e pela vistoria. A extração por IA tem
  gatilho próprio, que exige o item ia_anthropic.
- O link "completar" aceita só os pares do pedido que aguardam aceite; não adiciona seguradora,
  não vê nem apaga documento anexado pela equipe.
- A equipe pode remover um documento do pedido `equipe` enquanto ele não valeu para um par liberado.
- Comercial não lê pedido `equipe` (políticas RESTRICTIVE).

Downgrade: recusa se houver pedido `equipe` ou divergência conferida; recusa também se a
trilha tiver ação nova, porque o CHECK anterior não a aceita (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1
apaga essas linhas, como na 0067).

As funções vigentes são alteradas por troca exata de trechos (como na 0066): se a base mudou, a
migração falha em vez de desfazer o trabalho de outra.
"""

import os
from pathlib import Path

from sqlalchemy import Connection, text

from alembic import op, util

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None

_SP = "SET search_path TO 'pg_catalog', 'public', 'pg_temp'"

# (função, [(antes, depois)])
TROCAS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "robo_snapshot(uuid,uuid)",
        [
            (
                "'ciencia', s.seguradora = ANY (a.seguradoras_ciencia) OR (",
                "'ciencia', (s.seguradora = ANY (a.seguradoras_ciencia)"
                " AND public.cadastro_trava_equipe(s.tenant_id, s.pedido_id, s.seguradora,"
                " s.enviado_por_fora_em) IS NULL) OR (",
            ),
            # aceite parcial em duas vezes: o segundo não desfaz a ciência do primeiro
            (
                "                    ORDER BY a.aceito_em DESC, a.id DESC\n",
                "                    ORDER BY (c.origem = 'equipe'"
                " AND s.seguradora = ANY (a.seguradoras_ciencia)) DESC,\n"
                "                             a.aceito_em DESC, a.id DESC\n",
            ),
        ],
    ),
    (
        "publico_completar_pedido(bytea,jsonb)",
        [
            ("    v_par uuid;\nBEGIN\n", "    v_par uuid;\n    v_origem text;\nBEGIN\n"),
            (
                "    v_campo := 'aceite';\n    INSERT INTO public.pedido_aceites",
                "    SELECT c.origem INTO v_origem FROM public.pedidos_cadastro c\n"
                "     WHERE c.tenant_id = v_tenant AND c.id = v_pedido;\n"
                "    v_campo := 'seguradoras';\n"
                "    IF v_origem = 'equipe'"
                " AND NOT v_segs <@ public.cadastro_aguardam_aceite(v_tenant, v_pedido) THEN\n"
                "        RAISE EXCEPTION 'valor';\n"
                "    END IF;\n"
                "    v_campo := 'aceite';\n    INSERT INTO public.pedido_aceites",
            ),
            (
                "    END LOOP;\nEXCEPTION WHEN OTHERS THEN\n",
                "    END LOOP;\n"
                "    IF v_origem = 'equipe' THEN\n"
                "        INSERT INTO public.pedido_historico"
                " (tenant_id, par_id, de, para, origem, observacao)\n"
                "        SELECT s.tenant_id, s.id, s.status, s.status, 'portal',"
                " 'aceite da corretora pelo link'\n"
                "          FROM public.pedido_seguradoras s\n"
                "         WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido"
                " AND s.seguradora = ANY (v_segs);\n"
                "    END IF;\n"
                "EXCEPTION WHEN OTHERS THEN\n",
            ),
        ],
    ),
    (
        "cadastro_mudar_status(uuid,status_pedido_seguradora,text,text,text)",
        [
            (
                "            'documentacao_incompleta', 'pronto_para_envio', 'recusado',"
                " 'cancelado')\n",
                "            'documentacao_incompleta', 'pronto_para_envio', 'recusado',"
                " 'cancelado')\n"
                "            -- enviado por fora: nunca passa pela fila, conclui direto\n"
                "            OR (p_para = 'concluido' AND EXISTS (\n"
                "                SELECT 1 FROM public.pedido_seguradoras f\n"
                "                 WHERE f.tenant_id = v_tenant AND f.id = p_par\n"
                "                   AND f.enviado_por_fora_em IS NOT NULL))\n",
            )
        ],
    ),
    (
        "publico_completar_perguntas_faltando(bytea)",
        [
            (
                "                ELSE array_remove(ARRAY[\n",
                "                ELSE array_remove(ARRAY[\n"
                "                    CASE WHEN c.origem = 'equipe' AND c.retem_inss IS NULL"
                " AND EXISTS (\n"
                "                             SELECT 1 FROM public.pedido_socios p2\n"
                "                              WHERE p2.tenant_id = c.tenant_id"
                " AND p2.pedido_id = c.id)\n"
                "                         THEN 'retem_inss' END,\n"
                "                    CASE WHEN c.origem = 'equipe'"
                " AND c.outra_corretora IS NULL AND EXISTS (\n"
                "                             SELECT 1 FROM public.pedido_socios p2\n"
                "                              WHERE p2.tenant_id = c.tenant_id"
                " AND p2.pedido_id = c.id)\n"
                "                         THEN 'outra_corretora' END,\n",
            )
        ],
    ),
    (
        "publico_completar_perguntas(bytea,jsonb)",
        [
            (
                "        OR ('relacao_youse' = ANY (v_faltam)"
                " AND d.key LIKE 'relacao\\_youse\\_%');\n",
                "        OR ('relacao_youse' = ANY (v_faltam)"
                " AND d.key LIKE 'relacao\\_youse\\_%')\n"
                "        OR ('retem_inss' = ANY (v_faltam)"
                " AND d.key LIKE 'retem\\_inss\\_%')\n"
                "        OR ('outra_corretora' = ANY (v_faltam)"
                " AND d.key = 'outras_corretoras_cnpj');\n",
            )
        ],
    ),
    (
        # o que a equipe já respondeu não é trocado pelo link
        "publico_completar_dados(bytea,jsonb)",
        [
            (
                "               || CASE WHEN c.producao_zurich IS NOT NULL"
                " THEN ARRAY['producao_zurich']\n",
                "               || CASE WHEN c.retem_inss IS NOT NULL THEN ARRAY['retem_inss',\n"
                "                    'retem_inss_seguradora', 'retem_inss_cnpj']"
                " ELSE '{}'::text[] END\n"
                "               || CASE WHEN c.outra_corretora IS NOT NULL"
                " THEN ARRAY['outra_corretora',\n"
                "                    'outras_corretoras_cnpj'] ELSE '{}'::text[] END\n"
                "               || CASE WHEN c.producao_zurich IS NOT NULL"
                " THEN ARRAY['producao_zurich']\n",
            )
        ],
    ),
    (
        "publico_listar_documentos(bytea)",
        [
            (
                "ON d.tenant_id = c.tenant_id AND d.pedido_id = c.id\n",
                "ON d.tenant_id = c.tenant_id AND d.pedido_id = c.id\n"
                "           AND NOT (c.origem = 'equipe' AND d.da_equipe)\n",
            )
        ],
    ),
    (
        "publico_remover_documento(bytea,uuid)",
        [
            (
                "AND d.id = p_documento\n",
                "AND d.id = p_documento\n"
                "       AND NOT (d.da_equipe AND EXISTS (SELECT 1 FROM public.pedidos_cadastro c\n"
                "            WHERE c.tenant_id = v_tenant AND c.id = v_pedido"
                " AND c.origem = 'equipe'))\n",
            )
        ],
    ),
    (
        "cadastro_anexar_documento(uuid,text,text,text,bigint,bytea,uuid)",
        [
            (
                "sha256,situacao,socio_id)\n"
                "    VALUES (t,p_pedido,p_tipo,p_chave,p_mime,p_tamanho,p_sha256,'ok',v_socio)",
                "sha256,situacao,socio_id,da_equipe)\n"
                "    VALUES (t,p_pedido,p_tipo,p_chave,p_mime,p_tamanho,p_sha256,'ok',v_socio,"
                "true)",
            )
        ],
    ),
    (
        "robos_pedidos(text)",
        [
            (
                "     (SELECT s.seguradora=ANY(a.seguradoras_ciencia)",
                "     CASE WHEN c.origem='equipe' THEN cadastro_trava_equipe(\n"
                "       s.tenant_id,s.pedido_id,s.seguradora,s.enviado_por_fora_em) END AS trava,\n"
                "     (SELECT s.seguradora=ANY(a.seguradoras_ciencia)",
            ),
            (
                "      ORDER BY a.aceito_em DESC,a.id DESC LIMIT 1) AS aceite,\n",
                "      ORDER BY (c.origem='equipe'"
                " AND s.seguradora=ANY(a.seguradoras_ciencia)) DESC,\n"
                "        a.aceito_em DESC,a.id DESC LIMIT 1) AS aceite,\n",
            ),
            (
                "   WHERE s.tenant_id=app_current_tenant()",
                "   WHERE s.enviado_por_fora_em IS NULL AND s.tenant_id=app_current_tenant()",
            ),
            (
                "OR NOT coalesce(aceite,false) OR sem_relacao THEN 'falta_dado'",
                "OR NOT coalesce(aceite,false) OR sem_relacao\n"
                "               OR trava IS NOT NULL THEN 'falta_dado'",
            ),
            (
                "          CASE WHEN coalesce(p.aceite,false) THEN 'sem_relacionamento'"
                " ELSE 'sem_aceite' END END,\n",
                "          CASE WHEN p.trava IS NOT NULL THEN p.trava\n"
                "               WHEN coalesce(p.aceite,false) THEN 'sem_relacionamento'"
                " ELSE 'sem_aceite' END END,\n",
            ),
            (
                "     CASE WHEN p.sem_relacao THEN 'relacionamento' END,\n",
                "     CASE WHEN p.trava='divergencia_bloqueia' THEN 'divergencia' END,\n"
                "     CASE WHEN p.sem_relacao THEN 'relacionamento' END,\n",
            ),
        ],
    ),
    (
        # leitura de PDF grava só leitura/bloqueios (não entram no robo_snapshot da MetLife)
        "metlife_congelar_edicao()",
        [
            (
                " IF TG_TABLE_NAME='pedidos_cadastro' AND TG_OP='UPDATE'\n"
                " AND to_jsonb(NEW)-fora=to_jsonb(OLD)-fora THEN RETURN NEW; END IF;\n",
                " IF TG_TABLE_NAME='pedidos_cadastro' AND TG_OP='UPDATE'\n"
                " AND to_jsonb(NEW)-fora=to_jsonb(OLD)-fora THEN RETURN NEW; END IF;\n"
                " IF TG_TABLE_NAME='pedido_documentos' AND TG_OP='UPDATE'\n"
                " AND to_jsonb(NEW)-'leitura'-'bloqueios'=to_jsonb(OLD)-'leitura'-'bloqueios'\n"
                " THEN RETURN NEW; END IF;\n",
            )
        ],
    ),
]

# (tabela, restrição, antes, depois) sobre a definição vigente
RESTRICOES = (
    (
        "pedidos_cadastro",
        "pedidos_cadastro_origem_check",
        "'importado'::text",
        "'importado'::text, 'equipe'::text",
    ),
    (
        "auditoria_cadastro",
        "auditoria_cadastro_acao_check",
        "'pedido_gerar_link'::text",
        "'pedido_gerar_link'::text, 'criar_pedido_equipe'::text, 'conferir_divergencia'::text,"
        " 'remover_documento'::text",
    ),
    (
        "robo_avisos",
        "robo_avisos_robo_check",
        "'bradesco_cadastro'::text",
        "'bradesco_cadastro'::text, 'cadastro'::text",
    ),
)

ACOES_NOVAS = "acao IN ('criar_pedido_equipe', 'conferir_divergencia', 'remover_documento')"

FUNCOES = (
    "cadastro_trava_equipe(uuid,uuid,text,date)",
    "cadastro_aguardam_aceite(uuid,uuid)",
    "cadastro_ia_liberada_equipe(uuid,uuid)",
    "cadastro_mascarar_palavras(text)",
    "cadastro_criar_pedido_equipe(jsonb)",
    "cadastro_registrar_leitura(uuid,bytea,text,text[])",
    "cadastro_remover_documento(uuid,uuid)",
    "cadastro_conferir_divergencia(uuid,text,bytea)",
    "publico_completar_equipe(bytea)",
    "publico_completar_apontar(bytea,text)",
    "pedido_seguradoras_trava_equipe()",
    "extracoes_documento_trava_equipe()",
    "auditoria_historico_equipe()",
)
DO_APP = (
    "cadastro_trava_equipe(uuid,uuid,text,date)",
    "cadastro_criar_pedido_equipe(jsonb)",
    "cadastro_registrar_leitura(uuid,bytea,text,text[])",
    "cadastro_remover_documento(uuid,uuid)",
    "cadastro_conferir_divergencia(uuid,text,bytea)",
)
DO_PUBLICO = ("publico_completar_equipe(bytea)", "publico_completar_apontar(bytea,text)")

# o inventário do crm_publico passa a listar as duas funções do link (a lista da 0063 + elas)
_0063 = util.load_python_file(str(Path(__file__).parent), "0063_perguntas_formulario.py")
_ITEM = "'public.publico_completar_perguntas(bytea, jsonb)'::regprocedure::text"
assert _0063.INVENTARIO.count(_ITEM) == 1, "inventário da 0063 mudou: ajuste a 0074"
INVENTARIO = _0063.INVENTARIO.replace(
    _ITEM, _ITEM + "".join(f", 'public.{f}'::regprocedure::text" for f in DO_PUBLICO)
)

TABELAS = """
ALTER TABLE pedido_seguradoras ADD COLUMN enviado_por_fora_em date,
    ADD CONSTRAINT pedido_seguradoras_por_fora CHECK (enviado_por_fora_em IS NULL
        OR btrim(coalesce(protocolo_seguradora, '')) <> '');
COMMENT ON COLUMN pedido_seguradoras.enviado_por_fora_em IS
    'spec 044: envio feito fora do CRM; o par nunca entra na fila do robô';
-- leitura: NULL = ninguém tentou ler; bloqueios: só os códigos, nunca o valor lido
ALTER TABLE pedido_documentos ADD COLUMN da_equipe boolean NOT NULL DEFAULT false,
    ADD COLUMN leitura text
    CONSTRAINT pedido_documentos_leitura CHECK (leitura IN ('lido', 'sem_texto', 'ilegivel')),
    ADD COLUMN bloqueios text[]
    CONSTRAINT pedido_documentos_bloqueios CHECK (bloqueios <@ ARRAY['cnpj', 'situacao']);

CREATE TABLE pedido_divergencias_conferidas (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    pedido_id uuid NOT NULL,
    campo text NOT NULL CHECK (campo IN
        ('razao_social', 'cnpj', 'susep', 'cep', 'cidade', 'uf', 'situacao')),
    -- hash dos valores que a pessoa viu: valor novo reabre a divergência
    valores_sha256 bytea NOT NULL CHECK (octet_length(valores_sha256) = 32),
    conferida_por uuid NOT NULL,
    conferida_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, pedido_id, campo),
    FOREIGN KEY (tenant_id, pedido_id) REFERENCES pedidos_cadastro (tenant_id, id),
    FOREIGN KEY (tenant_id, conferida_por) REFERENCES usuarios (tenant_id, id)
);
ALTER TABLE pedido_divergencias_conferidas ENABLE ROW LEVEL SECURITY;
ALTER TABLE pedido_divergencias_conferidas FORCE ROW LEVEL SECURITY;
REVOKE ALL ON pedido_divergencias_conferidas FROM PUBLIC, crm_app, crm_publico;
GRANT SELECT ON pedido_divergencias_conferidas TO crm_app;
CREATE POLICY pedido_divergencias_operador ON pedido_divergencias_conferidas
    TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY pedido_divergencias_ver ON pedido_divergencias_conferidas FOR SELECT TO crm_app
    USING (tenant_id = (SELECT app_current_tenant())
           AND (SELECT app_current_papel()) IN ('gestor', 'administrativo'));

CREATE POLICY pedidos_cadastro_equipe ON pedidos_cadastro AS RESTRICTIVE FOR SELECT TO crm_app
    USING (origem <> 'equipe' OR (SELECT app_current_papel()) <> 'comercial');
-- a subconsulta passa pela política acima; gestor e administrativo nem a avaliam
CREATE POLICY pedido_seguradoras_equipe ON pedido_seguradoras
    AS RESTRICTIVE FOR SELECT TO crm_app
    USING ((SELECT app_current_papel()) <> 'comercial' OR EXISTS (
        SELECT 1 FROM pedidos_cadastro p
         WHERE p.tenant_id = pedido_seguradoras.tenant_id
           AND p.id = pedido_seguradoras.pedido_id));
CREATE POLICY pedido_historico_equipe ON pedido_historico AS RESTRICTIVE FOR SELECT TO crm_app
    USING ((SELECT app_current_papel()) <> 'comercial'
        OR EXISTS (SELECT 1 FROM pedido_seguradoras s
                    WHERE s.tenant_id = pedido_historico.tenant_id
                      AND s.id = pedido_historico.par_id)
        OR EXISTS (SELECT 1 FROM pedidos_cadastro p
                    WHERE p.tenant_id = pedido_historico.tenant_id
                      AND p.id = pedido_historico.pedido_id));
"""

# Usada também pelo crm_app (detalhe do pedido): sem SECURITY DEFINER, a RLS continua valendo.
AUXILIARES = f"""
CREATE FUNCTION cadastro_trava_equipe(p_tenant uuid, p_pedido uuid, p_seguradora text,
                                      p_por_fora date)
RETURNS text LANGUAGE sql STABLE {_SP} AS $f$
    SELECT CASE
        WHEN c.origem <> 'equipe' THEN NULL
        WHEN p_por_fora IS NOT NULL THEN 'enviado_por_fora'
        WHEN NOT EXISTS (SELECT 1 FROM public.pedido_aceites a
                          WHERE a.tenant_id = c.tenant_id AND a.pedido_id = c.id
                            AND p_seguradora = ANY (a.seguradoras_ciencia)) THEN 'sem_aceite'
        WHEN EXISTS (SELECT 1 FROM public.pedido_documentos d
                      WHERE d.tenant_id = c.tenant_id AND d.pedido_id = c.id
                        AND d.situacao = 'ok' AND cardinality(d.bloqueios) > 0)
          OR EXISTS (SELECT 1 FROM public.corretores k
                      WHERE k.tenant_id = c.tenant_id AND k.id = c.corretor_id
                        AND (k.documento IS DISTINCT FROM c.cnpj
                             OR upper(btrim(k.situacao_receita)) NOT IN ('ATIVA', 'ATIVO')))
            THEN 'divergencia_bloqueia'
    END
      FROM public.pedidos_cadastro c WHERE c.tenant_id = p_tenant AND c.id = p_pedido
$f$;

CREATE FUNCTION cadastro_aguardam_aceite(p_tenant uuid, p_pedido uuid)
RETURNS text[] LANGUAGE sql STABLE {_SP} AS $f$
    SELECT ARRAY(SELECT s.seguradora FROM public.pedido_seguradoras s
                  WHERE s.tenant_id = p_tenant AND s.pedido_id = p_pedido
                    AND s.status NOT IN ('concluido', 'recusado', 'cancelado')
                    AND public.cadastro_trava_equipe(s.tenant_id, s.pedido_id, s.seguradora,
                                                     s.enviado_por_fora_em) = 'sem_aceite'
                  ORDER BY s.seguradora)
$f$;

CREATE FUNCTION cadastro_ia_liberada_equipe(p_tenant uuid, p_pedido uuid)
RETURNS boolean LANGUAGE sql STABLE {_SP} AS $f$
    SELECT EXISTS (SELECT 1 FROM public.pedido_aceites a
                     JOIN public.pedido_seguradoras s
                       ON s.tenant_id = a.tenant_id AND s.pedido_id = a.pedido_id
                      AND s.seguradora = ANY (a.seguradoras_ciencia)
                    WHERE a.tenant_id = p_tenant AND a.pedido_id = p_pedido
                      AND 'ia_anthropic' = ANY (a.itens))
$f$;

-- só a primeira letra de cada palavra: quem é da corretora reconhece, quem achou o link não lê
CREATE FUNCTION cadastro_mascarar_palavras(p_valor text)
RETURNS text LANGUAGE sql IMMUTABLE SET search_path TO 'pg_catalog' AS $f$
    SELECT regexp_replace(p_valor, '(\\S)\\S*', '\\1•••', 'g')
$f$;

CREATE FUNCTION pedido_seguradoras_trava_equipe() RETURNS trigger LANGUAGE plpgsql {_SP} AS $f$
DECLARE
    v_trava text;
BEGIN
    -- envio_indeterminado volta a pronto só por reconciliação; o snapshot segue travando o robô
    IF NEW.status = 'pronto_para_envio' AND (TG_OP = 'INSERT'
       OR OLD.status NOT IN ('pronto_para_envio', 'envio_indeterminado')) THEN
        v_trava := public.cadastro_trava_equipe(NEW.tenant_id, NEW.pedido_id, NEW.seguradora,
                                                NEW.enviado_por_fora_em);
        IF v_trava IS NOT NULL THEN
            RAISE EXCEPTION '%', v_trava USING ERRCODE = 'P0001';
        END IF;
    END IF;
    RETURN NEW;
END $f$;
CREATE TRIGGER pedido_seguradoras_trava_equipe BEFORE INSERT OR UPDATE OF status
    ON pedido_seguradoras FOR EACH ROW EXECUTE FUNCTION pedido_seguradoras_trava_equipe();

CREATE FUNCTION extracoes_documento_trava_equipe() RETURNS trigger LANGUAGE plpgsql {_SP} AS $f$
BEGIN
    IF EXISTS (SELECT 1 FROM public.pedidos_cadastro c
                WHERE c.tenant_id = NEW.tenant_id AND c.id = NEW.pedido_id
                  AND c.origem = 'equipe')
       AND NOT public.cadastro_ia_liberada_equipe(NEW.tenant_id, NEW.pedido_id) THEN
        RAISE EXCEPTION 'sem_aceite' USING ERRCODE = 'P0001';
    END IF;
    RETURN NEW;
END $f$;
CREATE TRIGGER extracoes_documento_trava_equipe BEFORE INSERT ON extracoes_documento
    FOR EACH ROW EXECUTE FUNCTION extracoes_documento_trava_equipe();

-- edição da equipe depois do aceite aparece no histórico dos pares (só os nomes dos campos)
CREATE FUNCTION auditoria_historico_equipe() RETURNS trigger LANGUAGE plpgsql {_SP} AS $f$
BEGIN
    INSERT INTO public.pedido_historico
        (tenant_id, par_id, de, para, usuario_id, origem, observacao)
    SELECT s.tenant_id, s.id, s.status, s.status, NEW.usuario_id, 'interno',
           'editado depois do aceite: '
           || coalesce(array_to_string(NEW.campos, ', '), 'dados bancários')
      FROM public.pedido_seguradoras s
      JOIN public.pedidos_cadastro c ON c.tenant_id = s.tenant_id AND c.id = s.pedido_id
     WHERE s.tenant_id = NEW.tenant_id AND s.pedido_id = NEW.pedido_id AND c.origem = 'equipe'
       AND EXISTS (SELECT 1 FROM public.pedido_aceites a
                    WHERE a.tenant_id = s.tenant_id AND a.pedido_id = s.pedido_id
                      AND s.seguradora = ANY (a.seguradoras_ciencia));
    RETURN NULL;
END $f$;
CREATE TRIGGER auditoria_historico_equipe AFTER INSERT ON auditoria_cadastro
    FOR EACH ROW WHEN (NEW.acao IN ('editar_pedido', 'editar_complemento', 'editar_bancarios')
        AND NOT 'anexar_documento' = ANY (coalesce(NEW.campos, '{{}}')))
    EXECUTE FUNCTION auditoria_historico_equipe();
"""

DA_EQUIPE = f"""
CREATE FUNCTION cadastro_criar_pedido_equipe(p_dados jsonb)
RETURNS TABLE (id uuid, protocolo text) LANGUAGE plpgsql SECURITY DEFINER {_SP} AS $f$
#variable_conflict use_column
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_papel public.papel_usuario := public.app_current_papel();
    v_campo text := 'corretor_id';
    k public.corretores;
    v_segs text[];
    v_por_fora text[] := '{{}}';
    v_confirmadas text[];
    v_e jsonb;
    v_seg text;
    v_texto text;
    v_data date;
    v_pedido uuid;
    v_protocolo text;
    v_par uuid;
BEGIN
    IF v_tenant IS NULL OR v_usuario IS NULL OR v_papel IS NULL
       OR v_papel NOT IN ('gestor', 'administrativo') THEN
        RAISE EXCEPTION 'sem permissão para criar pedido' USING ERRCODE = '42501';
    END IF;
    SELECT * INTO k FROM public.corretores c
     WHERE c.tenant_id = v_tenant AND c.id = (p_dados ->> 'corretor_id')::uuid;
    IF NOT FOUND OR k.tipo <> 'pj' OR k.documento IS NULL OR k.anonimizado_em IS NOT NULL THEN
        RAISE EXCEPTION 'corretor não encontrado' USING ERRCODE = 'P0002';
    END IF;
    -- mesma trava do portal: um pedido por CNPJ de cada vez
    PERFORM pg_advisory_xact_lock(
        hashtextextended(format('cadastro:%s:%s', v_tenant, k.documento), 0));
    IF EXISTS (SELECT 1 FROM public.pedido_seguradoras s
                WHERE s.tenant_id = v_tenant AND s.cnpj = k.documento
                  AND s.status NOT IN ('concluido', 'recusado', 'cancelado')) THEN
        RAISE EXCEPTION 'pedido_aberto' USING ERRCODE = 'P0001';
    END IF;

    v_campo := 'seguradoras';
    v_segs := ARRAY(SELECT jsonb_array_elements_text(coalesce(p_dados -> 'seguradoras', '[]')));
    v_campo := 'enviadas';
    FOR v_e IN SELECT jsonb_array_elements(coalesce(p_dados -> 'enviadas', '[]')) LOOP
        v_data := (v_e ->> 'data')::date;
        IF coalesce(btrim(v_e ->> 'protocolo'), '') = '' OR length(v_e ->> 'protocolo') > 100
           OR v_data IS NULL
           OR v_data NOT BETWEEN date '2000-01-01'
                             AND (now() AT TIME ZONE 'America/Sao_Paulo')::date THEN
            RAISE EXCEPTION 'valor';
        END IF;
        v_por_fora := v_por_fora || (v_e ->> 'seguradora');
    END LOOP;
    v_campo := 'seguradoras';
    IF cardinality(v_segs || v_por_fora) = 0
       OR (SELECT count(*) FROM public.seguradora_config g
            WHERE g.tenant_id = v_tenant AND g.seguradora = ANY (v_segs || v_por_fora))
          <> cardinality(v_segs || v_por_fora) THEN  -- repetida ou sem configuração
        RAISE EXCEPTION 'valor';
    END IF;
    v_campo := 'confirmar';
    v_confirmadas := ARRAY(
        SELECT jsonb_array_elements_text(coalesce(p_dados -> 'confirmar', '[]')));
    IF EXISTS (SELECT 1 FROM public.vinculos_seguradora v
                WHERE v.tenant_id = v_tenant AND v.corretor_id = k.id
                  AND v.seguradora = ANY (v_segs) AND NOT v.seguradora = ANY (v_confirmadas)
                  AND coalesce(nullif(v.status_verificado, 'nao_verificado'), v.status_planilha)
                      IN ('cadastrado', 'filial', 'em_processo')) THEN
        RAISE EXCEPTION 'valor';
    END IF;

    v_campo := 'corretor_id';
    LOOP
        v_protocolo := upper(left(replace(gen_random_uuid()::text, '-', ''), 10));
        EXIT WHEN NOT EXISTS (SELECT 1 FROM public.pedidos_cadastro c
                               WHERE c.tenant_id = v_tenant AND c.protocolo = v_protocolo);
    END LOOP;
    -- a ficha é mais permissiva que o pedido: o que não couber fica em aberto
    INSERT INTO public.pedidos_cadastro (tenant_id, protocolo, cnpj, razao_social, nome_fantasia,
        susep, cep, logradouro, numero, complemento, bairro, cidade, uf, email, telefone,
        whatsapp, multicalculo, origem, corretor_id, responsavel_id, requisitos_versao)
    VALUES (v_tenant, v_protocolo, k.documento, btrim(k.nome), k.nome_fantasia,
        nullif(btrim(k.susep), ''),
        CASE WHEN translate(k.cep, '.- ', '') ~ '^\\d{{8}}$' THEN translate(k.cep, '.- ', '') END,
        nullif(btrim(k.logradouro), ''), nullif(btrim(k.numero), ''),
        nullif(btrim(k.complemento), ''), nullif(btrim(k.bairro), ''),
        nullif(btrim(k.cidade), ''), k.uf,
        CASE WHEN k.email ~ '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$' THEN k.email END,
        nullif(btrim(k.telefone), ''), nullif(btrim(k.whatsapp), ''),
        ARRAY(SELECT btrim(m) FROM unnest(string_to_array(k.multicalculo, ',')) m
               WHERE btrim(m) <> ''),
        'equipe', k.id, k.responsavel_id,
        (SELECT jsonb_object_agg(g.seguradora, g.versao) FROM public.seguradora_config g
          WHERE g.tenant_id = v_tenant AND g.seguradora = ANY (v_segs || v_por_fora)))
    RETURNING pedidos_cadastro.id INTO v_pedido;
    FOREACH v_seg IN ARRAY v_segs LOOP
        INSERT INTO public.pedido_seguradoras (tenant_id, pedido_id, seguradora, cnpj)
        VALUES (v_tenant, v_pedido, v_seg, k.documento) RETURNING pedido_seguradoras.id INTO v_par;
        INSERT INTO public.pedido_historico
            (tenant_id, par_id, para, usuario_id, origem, observacao)
        VALUES (v_tenant, v_par, 'pendente', v_usuario, 'interno', 'pedido criado pela equipe');
    END LOOP;
    FOR v_e IN SELECT jsonb_array_elements(coalesce(p_dados -> 'enviadas', '[]')) LOOP
        v_texto := btrim(v_e ->> 'protocolo');
        v_data := (v_e ->> 'data')::date;
        INSERT INTO public.pedido_seguradoras (tenant_id, pedido_id, seguradora, cnpj, status,
            protocolo_seguradora, enviado_por_fora_em)
        VALUES (v_tenant, v_pedido, v_e ->> 'seguradora', k.documento, 'em_analise',
            v_texto, v_data) RETURNING pedido_seguradoras.id INTO v_par;
        INSERT INTO public.pedido_historico
            (tenant_id, par_id, para, usuario_id, origem, observacao)
        VALUES (v_tenant, v_par, 'em_analise', v_usuario, 'interno',
            format('enviado por fora do CRM em %s, protocolo %s',
                   to_char(v_data, 'DD/MM/YYYY'), v_texto));
    END LOOP;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id)
    VALUES (v_tenant, v_usuario, 'criar_pedido_equipe', v_pedido);
    RETURN QUERY SELECT v_pedido, v_protocolo;
EXCEPTION
    WHEN insufficient_privilege OR no_data_found THEN RAISE;
    WHEN unique_violation THEN  -- par aberto por um caminho que não usa a trava (importador)
        RAISE EXCEPTION 'pedido_aberto' USING ERRCODE = 'P0001';
    WHEN OTHERS THEN
        IF SQLERRM = 'pedido_aberto' OR SQLSTATE LIKE '40%' THEN RAISE; END IF;
        -- nunca repassar a mensagem original: cast e constraint trazem o valor ou a linha
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = v_campo;
END $f$;

-- false = o documento saiu ou mudou enquanto era lido: nada é gravado
CREATE FUNCTION cadastro_registrar_leitura(p_documento uuid, p_sha256 bytea, p_leitura text,
                                           p_bloqueios text[])
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER {_SP} AS $f$
BEGIN
    IF (public.app_current_papel() IN ('gestor', 'administrativo')) IS NOT TRUE THEN
        RAISE EXCEPTION 'sem permissão para documentos' USING ERRCODE = '42501';
    END IF;
    -- falha de leitura não apaga o resultado de uma leitura que deu certo
    UPDATE public.pedido_documentos d
       SET leitura = CASE WHEN d.leitura = 'lido' THEN d.leitura ELSE p_leitura END,
           bloqueios = CASE WHEN p_leitura = 'lido' THEN coalesce(p_bloqueios, '{{}}')
                            ELSE d.bloqueios END
     WHERE d.tenant_id = public.app_current_tenant() AND d.id = p_documento
       AND d.sha256 = p_sha256 AND d.situacao = 'ok';
    RETURN FOUND;
END $f$;

CREATE FUNCTION cadastro_remover_documento(p_pedido uuid, p_documento uuid)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER {_SP} AS $f$
DECLARE
    v_usuario uuid := public.app_current_usuario();
    v_tenant uuid;
    v_doc public.pedido_documentos;
BEGIN
    -- papel, tenant, robô em execução e a trava dos pares: a liberação não corre junto
    v_tenant := public.cadastro_travar_pedido(p_pedido, v_usuario);
    SELECT d.* INTO v_doc FROM public.pedido_documentos d
      JOIN public.pedidos_cadastro c ON c.tenant_id = d.tenant_id AND c.id = d.pedido_id
     WHERE d.tenant_id = v_tenant AND d.pedido_id = p_pedido AND d.id = p_documento
       AND d.situacao = 'ok' AND c.origem = 'equipe';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'documento não encontrado' USING ERRCODE = 'P0002';
    END IF;
    -- anexado depois da liberação não valeu para ela: pode sair, senão travaria os outros pares
    IF EXISTS (SELECT 1 FROM public.pedido_seguradoras s
                WHERE s.tenant_id = v_tenant AND s.pedido_id = p_pedido
                  AND s.status IN ('pronto_para_envio', 'enviado', 'envio_indeterminado',
                                   'concluido', 'recusado')
                  AND EXISTS (SELECT 1 FROM public.pedido_historico h
                               WHERE h.tenant_id = s.tenant_id AND h.par_id = s.id
                                 AND h.para = 'pronto_para_envio'
                                 AND h.de IS DISTINCT FROM h.para
                                 AND h.criado_em >= v_doc.criado_em)) THEN
        RAISE EXCEPTION 'par_liberado' USING ERRCODE = 'P0001';
    END IF;
    DELETE FROM public.pedido_documentos d WHERE d.tenant_id = v_tenant AND d.id = p_documento;
    INSERT INTO public.pedido_historico
        (tenant_id, par_id, de, para, usuario_id, origem, observacao)
    SELECT s.tenant_id, s.id, s.status, s.status, v_usuario, 'interno',
           'documento removido: ' || v_doc.tipo
      FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.pedido_id = p_pedido;
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, campos)
    VALUES (v_tenant, v_usuario, 'remover_documento', p_pedido, ARRAY[v_doc.tipo]);
    RETURN v_doc.storage_chave;
END $f$;

CREATE FUNCTION cadastro_conferir_divergencia(p_pedido uuid, p_campo text, p_sha256 bytea)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER {_SP} AS $f$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_origem text;
BEGIN
    IF v_usuario IS NULL
       OR (public.app_current_papel() IN ('gestor', 'administrativo')) IS NOT TRUE THEN
        RAISE EXCEPTION 'sem permissão para conferir' USING ERRCODE = '42501';
    END IF;
    SELECT c.origem INTO v_origem FROM public.pedidos_cadastro c
     WHERE c.tenant_id = v_tenant AND c.id = p_pedido FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'pedido não encontrado' USING ERRCODE = 'P0002';
    END IF;
    IF v_origem = 'equipe' AND p_campo IN ('cnpj', 'situacao') THEN
        RAISE EXCEPTION 'divergencia_bloqueia' USING ERRCODE = 'P0001';
    END IF;
    INSERT INTO public.pedido_divergencias_conferidas AS d
        (tenant_id, pedido_id, campo, valores_sha256, conferida_por)
    VALUES (v_tenant, p_pedido, p_campo, p_sha256, v_usuario)
    ON CONFLICT (tenant_id, pedido_id, campo) DO UPDATE
       SET valores_sha256 = EXCLUDED.valores_sha256, conferida_por = EXCLUDED.conferida_por,
           conferida_em = now();
    INSERT INTO public.auditoria_cadastro (tenant_id, usuario_id, acao, pedido_id, campos)
    VALUES (v_tenant, v_usuario, 'conferir_divergencia', p_pedido, ARRAY[p_campo]);
END $f$;
"""

DO_LINK = f"""
-- NULL = pedido que não é da equipe (o link continua como era)
CREATE FUNCTION publico_completar_equipe(p_token_hash bytea)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER {_SP} AS $f$
DECLARE
    v_saida jsonb;
BEGIN
    SELECT CASE WHEN c.origem = 'equipe' THEN jsonb_build_object(
        'dados', jsonb_build_object(
            'cnpj', public.cadastro_mascarar(c.cnpj),
            'razao_social', public.cadastro_mascarar_palavras(c.razao_social),
            'susep', public.cadastro_mascarar(c.susep),
            'cep', public.cadastro_mascarar(c.cep),
            'logradouro', public.cadastro_mascarar_palavras(c.logradouro),
            'bairro', public.cadastro_mascarar_palavras(c.bairro),
            'cidade', public.cadastro_mascarar_palavras(c.cidade),
            'uf', c.uf,
            'contato_nome', public.cadastro_mascarar_palavras(c.contato_nome),
            'email', public.cadastro_mascarar(c.email),
            'telefone', public.cadastro_mascarar(c.telefone),
            'whatsapp', public.cadastro_mascarar(c.whatsapp)),
        'seguradoras', to_jsonb(public.cadastro_aguardam_aceite(c.tenant_id, c.id)),
        'documentos', coalesce((
            SELECT jsonb_object_agg(x.tipo, x.n) FROM (
                SELECT d.tipo, count(*) AS n FROM public.pedido_documentos d
                 WHERE d.tenant_id = c.tenant_id AND d.pedido_id = c.id AND d.da_equipe
                 GROUP BY d.tipo) x), '{{}}')) END
      INTO v_saida
      FROM public.portal_inquilino p
      JOIN public.pedidos_cadastro c ON c.tenant_id = p.tenant_id
     WHERE c.token_hash = p_token_hash
       AND c.token_revogado_em IS NULL AND c.token_expira_em > now();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
    RETURN v_saida;
END $f$;

CREATE FUNCTION publico_completar_apontar(p_token_hash bytea, p_texto text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER {_SP} AS $f$
DECLARE
    v_tenant uuid;
    v_pedido uuid;
    v_origem text;
BEGIN
    SELECT c.tenant_id, c.id, c.origem INTO v_tenant, v_pedido, v_origem
      FROM public.portal_inquilino p
      JOIN public.pedidos_cadastro c ON c.tenant_id = p.tenant_id
     WHERE c.token_hash = p_token_hash
       AND c.token_revogado_em IS NULL AND c.token_expira_em > now();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'token';
    END IF;
    IF v_origem <> 'equipe' OR coalesce(btrim(p_texto), '') = '' OR length(p_texto) > 1000 THEN
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'erro_apontado';
    END IF;
    INSERT INTO public.pedido_historico (tenant_id, par_id, de, para, origem, observacao)
    SELECT s.tenant_id, s.id, s.status, s.status, 'portal',
           'erro apontado pela corretora: ' || btrim(p_texto)
      FROM public.pedido_seguradoras s
     WHERE s.tenant_id = v_tenant AND s.pedido_id = v_pedido
       AND s.status NOT IN ('concluido', 'recusado', 'cancelado');
    IF NOT FOUND THEN  -- pedido encerrado: ninguém leria o recado
        RAISE EXCEPTION 'pedido_invalido' USING ERRCODE = 'P0001', DETAIL = 'erro_apontado';
    END IF;
END $f$;
"""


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
                raise RuntimeError(f"{funcao} mudou; revisar a migração 0074")
            corpo = corpo.replace(de, para)
        conn.exec_driver_sql(corpo.replace("%", "%%"))


def _restricoes(conn: Connection, *, descer: bool) -> None:
    for tabela, nome, antes, depois in RESTRICOES:
        corpo = str(
            conn.execute(
                text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n"),
                {"n": nome},
            ).scalar_one()
        )
        de, para = (depois, antes) if descer else (antes, depois)
        if corpo.count(de) != 1:
            raise RuntimeError(f"{nome} mudou; revisar a migração 0074")
        op.execute(
            f"ALTER TABLE {tabela} DROP CONSTRAINT {nome},"
            f" ADD CONSTRAINT {nome} {corpo.replace(de, para)}"
        )


def upgrade() -> None:
    conn = op.get_bind()
    _restricoes(conn, descer=False)
    for sql in (TABELAS, AUXILIARES, DA_EQUIPE, DO_LINK):
        op.execute(sql)
    for f in FUNCOES:
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC, crm_app, crm_publico")
    for f in DO_APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO crm_app")
    for f in DO_PUBLICO:
        op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO crm_publico")
    _aplicar(conn, descer=False)
    op.execute(INVENTARIO)


def downgrade() -> None:
    conn = op.get_bind()
    for tabela, onde, motivo in (
        ("pedidos_cadastro", "origem = 'equipe'", "há pedido criado pela equipe"),
        ("pedido_divergencias_conferidas", "true", "há divergência conferida"),
    ):
        if conn.scalar(text(f"SELECT EXISTS (SELECT 1 FROM {tabela} WHERE {onde})")):
            raise RuntimeError(f"Downgrade da 0074 recusado: {motivo} e a descida apagaria dados")
    if (
        conn.scalar(text(f"SELECT EXISTS (SELECT 1 FROM auditoria_cadastro WHERE {ACOES_NOVAS})"))
        and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1"
    ):
        raise RuntimeError(
            "Downgrade da 0074 recusado: apagaria a trilha das ações da spec 044 "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    _aplicar(conn, descer=True)
    op.execute("""
        DROP TRIGGER auditoria_historico_equipe ON auditoria_cadastro;
        DROP TRIGGER extracoes_documento_trava_equipe ON extracoes_documento;
        DROP TRIGGER pedido_seguradoras_trava_equipe ON pedido_seguradoras;
        DROP POLICY pedido_historico_equipe ON pedido_historico;
        DROP POLICY pedido_seguradoras_equipe ON pedido_seguradoras;
        DROP POLICY pedidos_cadastro_equipe ON pedidos_cadastro;
    """)
    for f in reversed(FUNCOES):
        op.execute(f"DROP FUNCTION {f}")
    op.execute("""
        DROP TABLE pedido_divergencias_conferidas;
        ALTER TABLE pedido_documentos DROP COLUMN da_equipe, DROP COLUMN leitura,
            DROP COLUMN bloqueios;
        ALTER TABLE pedido_seguradoras DROP COLUMN enviado_por_fora_em;
        DELETE FROM robo_avisos WHERE robo = 'cadastro';
    """)
    op.execute(f"DELETE FROM auditoria_cadastro WHERE {ACOES_NOVAS}")
    _restricoes(conn, descer=True)
    op.execute(_0063.INVENTARIO)
