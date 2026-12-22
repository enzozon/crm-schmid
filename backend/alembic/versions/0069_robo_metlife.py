"""MetLife no runtime CRM: preparo, complementos e ações locais; portal bloqueado."""

import re
from pathlib import Path

from sqlalchemy import text

from alembic import op, util

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None
m62 = util.load_python_file(str(Path(__file__).parent), "0062_robo_zurich.py")

SNAPSHOT_EXTRA = """      || CASE WHEN s.seguradora='metlife' THEN jsonb_build_object(
          'metlife', coalesce((SELECT d.dados FROM public.metlife_dados d
             WHERE d.tenant_id=s.tenant_id AND d.par_id=s.id), '{}'::jsonb))
          ELSE '{}'::jsonb END
"""

DDL = r"""
CREATE TABLE metlife_dados (
 tenant_id uuid NOT NULL, par_id uuid NOT NULL, versao integer NOT NULL DEFAULT 1,
 dados jsonb NOT NULL CHECK(jsonb_typeof(dados)='object' AND octet_length(dados::text)<=131072),
 atualizado_em timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(tenant_id,par_id),
 FOREIGN KEY(tenant_id,par_id) REFERENCES pedido_seguradoras(tenant_id,id) ON DELETE CASCADE
);
CREATE TABLE metlife_acoes (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), tenant_id uuid NOT NULL, par_id uuid NOT NULL,
 usuario_id uuid NOT NULL, acao text NOT NULL CHECK(acao IN ('validar_documentos',
 'confirmar_assinaturas','revogar_assinatura','rascunho_provisionamento',
 'gerar','enviar_documentos','acompanhar')),
 fonte text NOT NULL CHECK(fonte ~ '^[0-9a-f]{64}$'),
 parametros jsonb NOT NULL CHECK(jsonb_typeof(parametros)='object'
 AND octet_length(parametros::text)<=131072),
 situacao text NOT NULL DEFAULT 'pendente' CHECK(situacao IN
 ('pendente','rodando','concluida','erro','cancelada','bloqueada')),
 dono uuid, trava_ate timestamptz, motivo text, resultado jsonb,
 criado_em timestamptz NOT NULL DEFAULT now(), concluido_em timestamptz,
 FOREIGN KEY(tenant_id,par_id) REFERENCES pedido_seguradoras(tenant_id,id) ON DELETE CASCADE,
 FOREIGN KEY(tenant_id,usuario_id) REFERENCES usuarios(tenant_id,id)
);
CREATE UNIQUE INDEX metlife_acao_ativa ON metlife_acoes(tenant_id,par_id)
 WHERE situacao IN ('pendente','rodando');
CREATE TABLE metlife_auditoria (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, tenant_id uuid NOT NULL,
 par_id uuid NOT NULL, usuario_id uuid NOT NULL, acao text NOT NULL,
 em timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(tenant_id,par_id) REFERENCES pedido_seguradoras(tenant_id,id) ON DELETE CASCADE,
 FOREIGN KEY(tenant_id,usuario_id) REFERENCES usuarios(tenant_id,id)
);
ALTER TABLE metlife_dados ENABLE ROW LEVEL SECURITY;
ALTER TABLE metlife_dados FORCE ROW LEVEL SECURITY;
ALTER TABLE metlife_acoes ENABLE ROW LEVEL SECURITY;
ALTER TABLE metlife_acoes FORCE ROW LEVEL SECURITY;
ALTER TABLE metlife_auditoria ENABLE ROW LEVEL SECURITY;
ALTER TABLE metlife_auditoria FORCE ROW LEVEL SECURITY;
CREATE POLICY metlife_dados_owner ON metlife_dados TO crm_owner USING(true) WITH CHECK(true);
CREATE POLICY metlife_acoes_owner ON metlife_acoes TO crm_owner USING(true) WITH CHECK(true);
CREATE POLICY metlife_auditoria_owner ON metlife_auditoria TO crm_owner
 USING(true) WITH CHECK(true);
CREATE POLICY metlife_acoes_ver ON metlife_acoes FOR SELECT TO crm_app USING(
 tenant_id=(SELECT app_current_tenant()) AND
 (SELECT app_current_papel()) IN ('gestor','administrativo'));
REVOKE ALL ON metlife_dados,metlife_acoes,metlife_auditoria FROM PUBLIC,crm_app;
GRANT SELECT(id,tenant_id,par_id,acao,fonte,situacao,motivo,resultado,criado_em,concluido_em)
 ON metlife_acoes TO crm_app;
REVOKE ALL ON SEQUENCE metlife_auditoria_id_seq FROM PUBLIC,crm_app;

CREATE FUNCTION metlife_par(p_par uuid, p_gestor boolean DEFAULT false)
RETURNS pedido_seguradoras LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE s public.pedido_seguradoras;
BEGIN
 IF public.app_current_tenant() IS NULL OR public.app_current_usuario() IS NULL OR
    (public.app_current_papel() IN ('gestor','administrativo')) IS NOT TRUE OR
    (p_gestor AND public.app_current_papel()<>'gestor') THEN
  RAISE EXCEPTION 'sem permissao' USING ERRCODE='42501';
 END IF;
 SELECT * INTO s FROM public.pedido_seguradoras
 WHERE tenant_id=public.app_current_tenant() AND id=p_par AND seguradora='metlife' FOR UPDATE;
 IF NOT FOUND OR EXISTS(SELECT FROM pedidos_cadastro c
 WHERE c.tenant_id=s.tenant_id AND c.id=s.pedido_id AND
 (c.documentos_expurgados_em IS NOT NULL OR c.socios_expurgados_em IS NOT NULL)) THEN
  RAISE EXCEPTION 'par nao encontrado' USING ERRCODE='P0002'; END IF;
 RETURN s;
END $$;
-- Devolve os valores do complemento ao backend (gestor e administrativo); quem os esconde da
-- resposta HTTP é a rota de conferência, que só expõe nomes de campos e pendências.
CREATE FUNCTION metlife_dados_conferencia(p_par uuid) RETURNS jsonb LANGUAGE sql STABLE
SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
 SELECT dados FROM public.metlife_dados
 WHERE tenant_id=public.app_current_tenant() AND par_id=p_par
 AND public.app_current_papel() IN ('gestor','administrativo')
$$;
CREATE FUNCTION metlife_auditar(p_par uuid,p_acao text) RETURNS void
LANGUAGE sql SET search_path=pg_catalog,public,pg_temp AS $$
 INSERT INTO metlife_auditoria(tenant_id,par_id,usuario_id,acao)
 VALUES(app_current_tenant(),p_par,app_current_usuario(),p_acao)
$$;
CREATE FUNCTION metlife_ler_dados(p_par uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE s public.pedido_seguradoras; r jsonb;
BEGIN
 s:=public.metlife_par(p_par,true);
 PERFORM public.metlife_auditar(p_par,'ler_complemento');
 SELECT jsonb_build_object('versao',versao,'dados',dados) INTO r FROM metlife_dados
 WHERE tenant_id=s.tenant_id AND par_id=s.id;
 RETURN coalesce(r,jsonb_build_object('versao',0,'dados','{}'::jsonb));
END $$;
CREATE FUNCTION metlife_salvar_dados(p_par uuid,p_versao integer,p_dados jsonb) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE s public.pedido_seguradoras; v integer;
BEGIN
 s:=public.metlife_par(p_par,true);
 IF s.status NOT IN ('em_analise','documentacao_incompleta','pronto_para_envio') THEN
  RAISE EXCEPTION 'status_crm_invalido' USING ERRCODE='P0001'; END IF;
 IF EXISTS(SELECT FROM robo_execucoes WHERE tenant_id=s.tenant_id AND par_id=s.id
           AND situacao IN ('pendente','rodando')) OR
    EXISTS(SELECT FROM metlife_acoes WHERE tenant_id=s.tenant_id AND par_id=s.id
           AND situacao IN ('pendente','rodando')) THEN
  RAISE EXCEPTION 'ja_na_fila' USING ERRCODE='P0001'; END IF;
 SELECT versao INTO v FROM metlife_dados WHERE tenant_id=s.tenant_id AND par_id=s.id;
 IF coalesce(v,0)<>p_versao THEN
  RAISE EXCEPTION 'versao_divergente' USING ERRCODE='P0001'; END IF;
 INSERT INTO metlife_dados(tenant_id,par_id,dados) VALUES(s.tenant_id,s.id,p_dados)
 ON CONFLICT(tenant_id,par_id) DO UPDATE SET dados=excluded.dados,
 versao=metlife_dados.versao+1,atualizado_em=now() RETURNING versao INTO v;
 PERFORM metlife_auditar(p_par,'editar_complemento'); RETURN v;
END $$;
CREATE FUNCTION metlife_pedir_acao(p_par uuid,p_acao text,p_fonte text,p_parametros jsonb)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE s public.pedido_seguradoras; v uuid;
BEGIN
 s:=metlife_par(p_par,p_acao<>'validar_documentos' OR
    coalesce((p_parametros->>'titularidade_bancaria_conferida')::boolean,false));
 IF p_acao IN ('gerar','enviar_documentos','acompanhar') THEN
  RAISE EXCEPTION 'homologacao_metlife_pendente' USING ERRCODE='P0001'; END IF;
 IF s.status NOT IN ('em_analise','documentacao_incompleta','pronto_para_envio') THEN
  RAISE EXCEPTION 'status_crm_invalido' USING ERRCODE='P0001'; END IF;
 IF p_fonte IS DISTINCT FROM encode(robo_dados_sha256(s.tenant_id,s.id),'hex') THEN
  RAISE EXCEPTION 'hash_divergente' USING ERRCODE='P0001'; END IF;
 IF NOT EXISTS(SELECT FROM robo_batimentos WHERE robo='metlife' AND etapa='ciclo'
               AND ultimo_em>now()-interval '5 minutes') THEN
  RAISE EXCEPTION 'robo_parado' USING ERRCODE='P0001'; END IF;
 IF EXISTS(SELECT FROM robo_execucoes WHERE tenant_id=s.tenant_id AND par_id=s.id
            AND situacao IN ('pendente','rodando')) OR EXISTS(
 SELECT FROM metlife_acoes WHERE tenant_id=s.tenant_id AND par_id=s.id
 AND situacao IN ('pendente','rodando')) THEN
  RAISE EXCEPTION 'ja_na_fila' USING ERRCODE='P0001'; END IF;
 INSERT INTO metlife_acoes(tenant_id,par_id,usuario_id,acao,fonte,parametros)
 VALUES(s.tenant_id,s.id,app_current_usuario(),p_acao,p_fonte,p_parametros) RETURNING id INTO v;
 PERFORM metlife_auditar(p_par,'solicitar_'||p_acao); RETURN v;
END $$;
CREATE FUNCTION metlife_cancelar_acao(p_id uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE s public.pedido_seguradoras; p uuid;
BEGIN
 SELECT par_id INTO p FROM metlife_acoes WHERE tenant_id=app_current_tenant() AND id=p_id;
 s:=metlife_par(p,true);
 UPDATE metlife_acoes SET situacao='cancelada',concluido_em=now()
 WHERE tenant_id=s.tenant_id AND id=p_id AND situacao='pendente';
 IF NOT FOUND THEN RAISE EXCEPTION 'acao_ja_iniciada' USING ERRCODE='P0001'; END IF;
 PERFORM metlife_auditar(p,'cancelar_acao');
END $$;
CREATE FUNCTION metlife_portal_bloqueado() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,public,pg_temp AS $$
BEGIN
 IF TG_TABLE_NAME='metlife_acoes' THEN
  IF NEW.acao IN ('gerar','enviar_documentos','acompanhar') THEN
   RAISE EXCEPTION 'homologacao_metlife_pendente' USING ERRCODE='P0001'; END IF;
 ELSIF TG_TABLE_NAME='seguradora_config' THEN
  IF NEW.seguradora='metlife' AND (NEW.envio_real_ativo OR NEW.disparo_automatico) THEN
   RAISE EXCEPTION 'homologacao_metlife_pendente' USING ERRCODE='P0001'; END IF;
 ELSE
  IF EXISTS(SELECT FROM pedido_seguradoras WHERE tenant_id=NEW.tenant_id AND id=NEW.par_id
             AND seguradora='metlife') THEN
   -- Só a entrada na fila: o worker precisa encerrar a execução de um par já expurgado.
   IF TG_OP='INSERT' AND EXISTS(SELECT FROM pedidos_cadastro c JOIN pedido_seguradoras s
     ON (s.tenant_id,s.pedido_id)=(c.tenant_id,c.id) WHERE s.tenant_id=NEW.tenant_id
     AND s.id=NEW.par_id AND
     (c.documentos_expurgados_em IS NOT NULL OR c.socios_expurgados_em IS NOT NULL)) THEN
    RAISE EXCEPTION 'status_invalido' USING ERRCODE='P0001'; END IF;
   -- UPDATE terminal passa: a lease vencida precisa virar envio_indeterminado/abortada.
   IF NEW.etapa='finalizar' AND (TG_OP='INSERT' OR NEW.situacao IN ('pendente','rodando')) THEN
    RAISE EXCEPTION 'homologacao_metlife_pendente' USING ERRCODE='P0001'; END IF;
   IF TG_OP='INSERT' THEN
    IF EXISTS(SELECT FROM metlife_acoes WHERE tenant_id=NEW.tenant_id AND par_id=NEW.par_id
                AND situacao IN ('pendente','rodando')) THEN
     RAISE EXCEPTION 'ja_na_fila' USING ERRCODE='P0001'; END IF;
    IF NOT EXISTS(SELECT FROM robo_batimentos WHERE robo='metlife' AND etapa='ciclo'
                 AND ultimo_em>now()-interval '5 minutes') THEN
     RAISE EXCEPTION 'robo_parado' USING ERRCODE='P0001'; END IF;
   END IF;
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER metlife_portal_bloqueado BEFORE INSERT OR UPDATE ON metlife_acoes
 FOR EACH ROW EXECUTE FUNCTION metlife_portal_bloqueado();
CREATE TRIGGER metlife_finalizar_bloqueado BEFORE INSERT OR UPDATE ON robo_execucoes
 FOR EACH ROW EXECUTE FUNCTION metlife_portal_bloqueado();
CREATE TRIGGER metlife_ativacao_bloqueada BEFORE INSERT OR UPDATE ON seguradora_config
 FOR EACH ROW EXECUTE FUNCTION metlife_portal_bloqueado();
"""
ADICIONAIS = r"""
CREATE FUNCTION metlife_fonte(p_par uuid) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE s public.pedido_seguradoras;
BEGIN
 s:=metlife_par(p_par);
 RETURN encode(robo_dados_sha256(s.tenant_id,s.id),'hex');
END $$;
CREATE FUNCTION metlife_estado(p_par uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE s public.pedido_seguradoras; r jsonb;
BEGIN
 s:=metlife_par(p_par);
 SELECT jsonb_build_object('preparo',
 jsonb_build_object('id',id,'situacao',situacao,'motivo',motivo),
 'pendencias',coalesce(diagnostico->'pendencias','[]'::jsonb)) INTO r
 FROM robo_execucoes WHERE tenant_id=s.tenant_id AND par_id=s.id AND etapa='preparar'
 ORDER BY criado_em DESC,id DESC LIMIT 1;
 RETURN coalesce(r,jsonb_build_object('preparo',NULL,'pendencias','[]'::jsonb))
 ||jsonb_build_object('fonte',encode(robo_dados_sha256(s.tenant_id,s.id),'hex'));
END $$;
CREATE FUNCTION metlife_registrar_download(p_acao uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE p uuid; s public.pedido_seguradoras;
BEGIN
 SELECT par_id INTO p FROM metlife_acoes WHERE tenant_id=app_current_tenant() AND id=p_acao;
 s:=metlife_par(p,true); PERFORM metlife_auditar(p,'baixar_artefato');
END $$;
-- SECURITY DEFINER: quem edita (comercial, portal) não enxerga metlife_acoes pela RLS.
CREATE FUNCTION metlife_congelar_edicao() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE t uuid; pedido uuid;
 -- Fora do robo_snapshot da MetLife (0063/0066), mais as marcas do expurgo.
 fora text[]:=ARRAY['token_hash','token_expira_em','token_revogado_em','responsavel_id',
  'corretor_id','relacao_youse','relacao_youse_tipo','relacao_youse_nome','relacao_youse_area',
  'producao_zurich','linha_negocio_zurich','pep','regime_tributario','ranking_seguradoras',
  'patrimonio_liquido','socios_expurgados_em','documentos_expurgados_em'];
BEGIN
 IF TG_TABLE_NAME='pedidos_cadastro' AND TG_OP='UPDATE'
 AND to_jsonb(NEW)-fora=to_jsonb(OLD)-fora THEN RETURN NEW; END IF;
 -- Prazo legal vence a ação local: só o DELETE do expurgo, em sessão do próprio dono (operador).
 -- App e portal também apagam como dono via SECURITY DEFINER, mas a session_user deles é outra.
 IF TG_OP='DELETE' AND TG_TABLE_NAME IN ('pedido_documentos','pedido_socios')
 AND session_user=current_user THEN RETURN OLD; END IF;
 t:=coalesce(to_jsonb(NEW)->>'tenant_id',to_jsonb(OLD)->>'tenant_id')::uuid;
 pedido:=CASE WHEN TG_TABLE_NAME='pedidos_cadastro'
 THEN coalesce(to_jsonb(NEW)->>'id',to_jsonb(OLD)->>'id')::uuid
 ELSE coalesce(to_jsonb(NEW)->>'pedido_id',to_jsonb(OLD)->>'pedido_id')::uuid END;
 PERFORM 1 FROM pedido_seguradoras WHERE tenant_id=t AND pedido_id=pedido
 AND seguradora='metlife' ORDER BY id FOR UPDATE;
 -- Ação órfã (worker parado) não pode travar a edição nem o expurgo diário de todos os tenants.
 UPDATE metlife_acoes a SET situacao='erro',
  motivo=CASE a.situacao WHEN 'rodando' THEN 'lease_vencida' ELSE 'acao_expirada' END,
  concluido_em=now(),dono=NULL,trava_ate=NULL
 FROM pedido_seguradoras s
 WHERE (s.tenant_id,s.id)=(a.tenant_id,a.par_id) AND s.tenant_id=t AND s.pedido_id=pedido
 AND ((a.situacao='pendente' AND a.criado_em<now()-interval '24 hours')
  OR (a.situacao='rodando' AND a.trava_ate<now()));
 IF EXISTS(SELECT FROM metlife_acoes a JOIN pedido_seguradoras s
 ON (s.tenant_id,s.id)=(a.tenant_id,a.par_id)
 WHERE s.tenant_id=t AND s.pedido_id=pedido AND a.situacao IN ('pendente','rodando')) THEN
  -- As funções publico_* viram pedido_invalido qualquer erro fora da classe 40 (503 'repetir').
  RAISE EXCEPTION 'robo_em_execucao' USING
   ERRCODE=CASE WHEN session_user='crm_publico' THEN '40001' ELSE 'P0001' END; END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF;
 RETURN NEW;
END $$;
"""
CONGELADAS = (
    "pedidos_cadastro",
    "pedido_documentos",
    "pedido_socios",
    "pedido_dados_bancarios",
    "pedido_aceites",
)


APP = (
    "metlife_ler_dados(uuid)",
    "metlife_dados_conferencia(uuid)",
    "metlife_salvar_dados(uuid,integer,jsonb)",
    "metlife_pedir_acao(uuid,text,text,jsonb)",
    "metlife_cancelar_acao(uuid)",
    "metlife_fonte(uuid)",
    "metlife_estado(uuid)",
    "metlife_registrar_download(uuid)",
)
INTERNAS = (
    "metlife_par(uuid,boolean)",
    "metlife_auditar(uuid,text)",
    "metlife_portal_bloqueado()",
    "metlife_congelar_edicao()",
)


def _snapshot(descer: bool = False) -> None:
    conn = op.get_bind()
    definicao = conn.execute(
        text("SELECT pg_get_functiondef('robo_snapshot(uuid,uuid)'::regprocedure)")
    ).scalar_one()
    alvo = SNAPSHOT_EXTRA if descer else "      FROM public.pedido_seguradoras s\n"
    novo = "" if descer else SNAPSHOT_EXTRA + alvo
    if definicao.count(alvo) != 1:
        raise RuntimeError("contrato robo_snapshot mudou; revisar MetLife")
    op.execute(definicao.replace(alvo, novo, 1))


def _tem_robo(descer: bool = False) -> None:
    # Só acrescenta/retira 'metlife': a lista vigente pode ter robôs de outras migrações.
    d = op.get_bind().scalar(
        text("SELECT pg_get_functiondef('seguradora_tem_robo(text)'::regprocedure)")
    )
    com, sem = "p_seguradora IN ('metlife', ", "p_seguradora IN ("
    alvo, novo = (com, sem) if descer else (sem, com)
    if d.count(alvo) != 1 or ("'metlife'" in d) != descer:
        raise RuntimeError("contrato seguradora_tem_robo mudou; revisar MetLife")
    op.execute(d.replace(alvo, novo, 1))


TIPOS_EXTRA = """          UNION ALL
          SELECT m.tipo,1 FROM unnest(ARRAY['metlife_formulario_assinado',
           'metlife_comprovante_endereco','metlife_ultima_alteracao','metlife_declaracao_sindical',
           'metlife_declaracao_sindicato','metlife_comprovante_sindical']) m(tipo)
          WHERE public.app_current_papel() IN ('gestor','administrativo')
           AND p_tenant=public.app_current_tenant() AND EXISTS(SELECT FROM pedido_seguradoras
           WHERE tenant_id=p_tenant AND pedido_id=p_pedido AND seguradora='metlife')
"""


def _tipos(descer: bool = False) -> None:
    conn = op.get_bind()
    d = conn.scalar(
        text("SELECT pg_get_functiondef('cadastro_documento_tipos(uuid,uuid)'::regprocedure)")
    )
    alvo = TIPOS_EXTRA if descer else "      ) t\n"
    if d.count(alvo) != 1:
        raise RuntimeError("contrato de tipos documentais mudou; revisar MetLife")
    op.execute(d.replace(alvo, "" if descer else TIPOS_EXTRA + alvo, 1))


# As funções de edição engolem erro de gatilho como pedido_invalido; o 409 tem de sair antes.
ANCORA_TRAVA = "    RETURN v_tenant;"
TRAVA_METLIFE = """    IF EXISTS (SELECT 1 FROM public.metlife_acoes a
                 JOIN public.pedido_seguradoras s
                   ON s.tenant_id = a.tenant_id AND s.id = a.par_id
                WHERE s.tenant_id = v_tenant AND s.pedido_id = p_pedido
                  AND ((a.situacao = 'pendente' AND a.criado_em >= now() - interval '24 hours')
                    OR (a.situacao = 'rodando' AND a.trava_ate >= now()))) THEN
        RAISE EXCEPTION 'robo_em_execucao' USING ERRCODE = 'P0001';
    END IF;
"""


def _travar_edicao(descer: bool = False) -> None:
    corpo = str(
        op.get_bind().scalar(
            text(
                "SELECT pg_get_functiondef("
                "'public.cadastro_travar_pedido(uuid,uuid)'::regprocedure)"
            )
        )
    )
    de, para = ANCORA_TRAVA, TRAVA_METLIFE + ANCORA_TRAVA
    if descer:
        de, para = para, de
    if corpo.count(de) != 1:
        raise RuntimeError("cadastro_travar_pedido mudou; revisar a migração 0069")
    op.execute(corpo.replace(de, para))


def upgrade() -> None:
    op.execute(DDL)
    op.execute(ADICIONAIS)
    for tabela in CONGELADAS:
        op.execute(
            f"CREATE TRIGGER metlife_congelar BEFORE INSERT OR UPDATE OR DELETE "
            f"ON {tabela} FOR EACH ROW EXECUTE FUNCTION metlife_congelar_edicao()"
        )
    for assinatura in (*APP, *INTERNAS):
        op.execute(f"REVOKE ALL ON FUNCTION {assinatura} FROM PUBLIC")
    for assinatura in APP:
        op.execute(f"GRANT EXECUTE ON FUNCTION {assinatura} TO crm_app")
    _tem_robo()
    _travar_edicao()
    # Usa a mesma ampliação conservadora das constraints da integração Zurich.
    inicio = m62.SQL.index("DO $constraints$")
    op.execute(m62.SQL[inicio:].replace("zurich", "metlife"))
    _snapshot()
    _tipos()


def retirar_metlife(expressao: str) -> str:
    # A 0062 amplia o CHECK com um termo OR. Remover exatamente esse termo restaura
    # a expressão anterior, sem deixar um veto que impeça o próximo upgrade.
    anterior, quantidade = re.subn(r"\s+OR\s+\(robo\s*=\s*'metlife'::text\)", "", expressao)
    if quantidade != 1 or "metlife" in anterior:
        raise RuntimeError("constraint MetLife mudou; revisar downgrade")
    return anterior


def downgrade() -> None:
    conn = op.get_bind()
    dados = conn.execute(
        text("""SELECT EXISTS(SELECT FROM metlife_dados)
      OR EXISTS(SELECT FROM metlife_acoes) OR EXISTS(SELECT FROM metlife_auditoria)
      OR EXISTS(SELECT FROM robo_execucoes e JOIN pedido_seguradoras s
        ON (s.tenant_id,s.id)=(e.tenant_id,e.par_id) WHERE s.seguradora='metlife')
      OR EXISTS(SELECT FROM robo_batimentos WHERE robo='metlife')
      OR EXISTS(SELECT FROM robo_avisos WHERE robo='metlife')
      OR EXISTS(SELECT FROM robo_rodadas WHERE robo='metlife')
      OR EXISTS(SELECT FROM robo_rodadas_resumo WHERE robo='metlife')""")
    ).scalar_one()
    if dados:
        raise RuntimeError("ha dados MetLife; preserve-os antes de descer a migracao")
    _snapshot(descer=True)
    _tipos(descer=True)
    for tabela in CONGELADAS:
        op.execute(f"DROP TRIGGER metlife_congelar ON {tabela}")
    for tabela, nome in (
        ("metlife_acoes", "metlife_portal_bloqueado"),
        ("robo_execucoes", "metlife_finalizar_bloqueado"),
        ("seguradora_config", "metlife_ativacao_bloqueada"),
    ):
        op.execute(f"DROP TRIGGER {nome} ON {tabela}")
    for assinatura in (*APP, *INTERNAS):
        op.execute(f"DROP FUNCTION {assinatura}")
    op.execute("DROP TABLE metlife_acoes,metlife_dados,metlife_auditoria")
    _tem_robo(descer=True)
    _travar_edicao(descer=True)
    # Excluir apenas o nome novo, preservando as regras dos outros robôs.
    for tabela in ("robo_batimentos", "robo_avisos", "robo_rodadas"):
        nome = tabela + "_robo_check"
        d = conn.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid=to_regclass(:t) AND conname=:n"
            ),
            {"t": tabela, "n": nome},
        ).scalar_one()
        expressao = retirar_metlife(d[7:-1])
        op.execute(
            f"ALTER TABLE {tabela} DROP CONSTRAINT {nome}, "
            f"ADD CONSTRAINT {nome} CHECK ({expressao})"
        )
