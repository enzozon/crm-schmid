"""Etapas dos pedidos, pausa, link de completar e versão dos robôs."""

from pathlib import Path

from alembic import op, util

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None

_pasta = str(Path(__file__).parent)
_m52 = util.load_python_file(_pasta, "0052_robo_mapfre.py")
_m53 = util.load_python_file(_pasta, "0053_socios_dados_cadastro.py")
_ACOES = _m53.ACOES + ", 'vistoria', 'criar_corretor_vistoria'"
_PUBLICAS = (
    "robos_pedidos(text)",
    "robos_sete_dias()",
    "robo_pausar(text,text)",
    "cadastro_pedido_gerar_link(uuid,bytea)",
    "robos_erros(integer)",
    "robos_travar_selecao(text,uuid[])",
)
_PAUSA = """
    IF (SELECT robo_pausado_motivo FROM seguradora_config
        WHERE tenant_id=v_tenant AND seguradora=v_par.seguradora FOR SHARE) IS NOT NULL THEN
        RAISE EXCEPTION 'robo_pausado';
    END IF;
"""

_PEDIDOS = """
CREATE FUNCTION robos_pedidos(p_seguradora text)
RETURNS TABLE (seguradora text, par_id uuid, pedido_id uuid, protocolo text, corretora text,
 desde timestamptz, etapa text, situacao text, motivo text, faltas text[], preparo_situacao text,
 preparo_motivo text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
 WITH pares AS MATERIALIZED (
   SELECT s.*, c.protocolo, c.razao_social, c.socios_expurgados_em,
     (SELECT s.seguradora=ANY(a.seguradoras_ciencia) FROM pedido_aceites a
      WHERE (a.tenant_id,a.pedido_id)=(s.tenant_id,s.pedido_id)
      ORDER BY a.aceito_em DESC,a.id DESC LIMIT 1) AS aceite,
     CASE WHEN ativa.etapa='preparar' THEN ativa.situacao ELSE e.situacao END AS preparo_situacao,
     CASE WHEN ativa.etapa='preparar' THEN ativa.motivo ELSE e.motivo END AS preparo_motivo,
     CASE WHEN s.status <> 'pronto_para_envio' THEN NULL
          WHEN EXISTS (SELECT FROM robo_execucoes x WHERE (x.tenant_id,x.par_id)=(s.tenant_id,s.id)
                       AND x.intencao_clique_em IS NOT NULL AND x.reconciliada_em IS NULL
                       AND x.situacao <> 'enviado') THEN 'envio_sem_reconciliacao'
          WHEN ativa.situacao='pendente' THEN 'na_fila'
          WHEN ativa.situacao='rodando' THEN 'rodando'
          WHEN e.situacao='previa_pronta' AND e.expira_em > now()
            AND e.dados_sha256=robo_dados_sha256(s.tenant_id,s.id) THEN 'previa_pronta'
          ELSE 'esperando' END AS estado
   FROM pedido_seguradoras s
   JOIN pedidos_cadastro c ON (c.tenant_id,c.id)=(s.tenant_id,s.pedido_id)
   LEFT JOIN robo_execucoes ativa ON (ativa.tenant_id,ativa.par_id)=(s.tenant_id,s.id)
                                   AND ativa.situacao IN ('pendente','rodando')
   LEFT JOIN LATERAL (
     SELECT x.* FROM robo_execucoes x WHERE (x.tenant_id,x.par_id)=(s.tenant_id,s.id)
       AND x.etapa='preparar' ORDER BY x.criado_em DESC,x.id DESC LIMIT 1
   ) e ON true
   WHERE s.tenant_id=app_current_tenant() AND app_current_papel() IN ('gestor','administrativo')
     AND s.status NOT IN ('concluido','cancelado','recusado') AND seguradora_tem_robo(s.seguradora)
     AND (p_seguradora IS NULL OR s.seguradora=p_seguradora)
 ), classificados AS (
   SELECT p.*,
     CASE WHEN estado='envio_sem_reconciliacao' OR status IN ('enviado','em_analise',
                'envio_indeterminado') THEN 'esperando'
          WHEN status IN ('solicitado','pendente','documentacao_incompleta')
               OR NOT coalesce(aceite,false) THEN 'falta_dado'
          WHEN estado='previa_pronta' THEN 'previa' ELSE 'pronto' END AS etapa
   FROM pares p
 )
 SELECT p.seguradora,p.id,p.pedido_id,p.protocolo,p.razao_social,p.atualizado_em,p.etapa,
   CASE WHEN p.estado IS NULL THEN NULL
        WHEN p.estado='envio_sem_reconciliacao' OR p.etapa='falta_dado' THEN 'bloqueado'
        ELSE p.estado END,
   CASE WHEN p.estado='envio_sem_reconciliacao' THEN p.estado
        WHEN p.estado IS NOT NULL AND p.etapa='falta_dado' THEN 'sem_aceite' END,
   CASE WHEN p.etapa <> 'falta_dado' THEN '{}'::text[]
        WHEN cardinality(f.codigos)=0 THEN ARRAY['conferencia'] ELSE f.codigos END,
   p.preparo_situacao,p.preparo_motivo
 FROM classificados p
 LEFT JOIN LATERAL (
   SELECT array_remove(ARRAY[
     CASE WHEN NOT coalesce(p.aceite,false) THEN 'aceite' END,
     CASE WHEN p.socios_expurgados_em IS NULL AND NOT EXISTS (
       SELECT FROM pedido_socios s WHERE (s.tenant_id,s.pedido_id)=(p.tenant_id,p.pedido_id)
     ) THEN 'socios' END], NULL) || ARRAY(
       SELECT DISTINCT 'documento:' || req.tipo FROM (
         SELECT CASE jsonb_typeof(e) WHEN 'string' THEN e #>> '{}' ELSE e->>'tipo' END AS tipo,
                NULL::uuid AS socio_id
         FROM seguradora_config g, LATERAL jsonb_array_elements(
           CASE WHEN jsonb_typeof(g.requisitos->'documentos')='array'
                THEN g.requisitos->'documentos'
                ELSE '[]'::jsonb END) e
         WHERE (g.tenant_id,g.seguradora)=(p.tenant_id,p.seguradora)
         UNION ALL
         SELECT t.tipo,s.id FROM pedido_socios s
         CROSS JOIN (VALUES ('socio_rg'),('socio_cpf'),('socio_susep')) t(tipo)
         WHERE (s.tenant_id,s.pedido_id)=(p.tenant_id,p.pedido_id)
           AND (t.tipo <> 'socio_susep' OR s.tipo <> 'sem_susep')
       ) req WHERE req.tipo ~ '^[a-z0-9_]{1,60}$'
         AND req.tipo NOT IN ('comprovante_bancario','declaracao_isencoes','declaracao_simples')
         AND NOT EXISTS (SELECT FROM pedido_documentos d
           WHERE (d.tenant_id,d.pedido_id,d.tipo)=(p.tenant_id,p.pedido_id,req.tipo)
             AND d.socio_id IS NOT DISTINCT FROM req.socio_id AND d.situacao='ok')
       ORDER BY 1
   ) AS codigos WHERE p.etapa='falta_dado' OFFSET 0
 ) f ON true
$$;
"""

_DDL = """
CREATE FUNCTION robos_travar_selecao(p_seguradora text, p_ids uuid[]) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
 PERFORM s.id FROM pedido_seguradoras s WHERE s.tenant_id=app_current_tenant()
 AND app_current_papel() IN ('gestor','administrativo') AND s.seguradora=p_seguradora
 AND seguradora_tem_robo(s.seguradora) AND s.id=ANY(p_ids)
 ORDER BY s.id FOR UPDATE;
END $$;

CREATE FUNCTION robos_sete_dias()
RETURNS TABLE (robo text, preparados int, enviados int, falhas int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
 SELECT CASE s.seguradora WHEN 'bradesco' THEN 'bradesco_cadastro' ELSE s.seguradora END,
   count(*) FILTER (WHERE e.etapa='preparar' AND e.situacao='previa_pronta')::int,
   count(*) FILTER (WHERE e.etapa='finalizar' AND e.situacao='enviado')::int,
   count(*) FILTER (WHERE e.situacao NOT IN ('previa_pronta','enviado'))::int
 FROM robo_execucoes e JOIN pedido_seguradoras s ON (s.tenant_id,s.id)=(e.tenant_id,e.par_id)
 WHERE e.tenant_id=app_current_tenant() AND app_current_papel() IN ('gestor','administrativo')
   AND e.situacao NOT IN ('pendente','rodando')
   AND coalesce(e.concluido_em,e.criado_em) BETWEEN now()-interval '7 days' AND now()
 GROUP BY s.seguradora
$$;

CREATE FUNCTION robos_erros(dias integer) RETURNS TABLE (
 origem text,id text,robo text,em timestamptz,codigo text,par_id uuid,tentativas integer,
 seletores_falhos text[],resolvida boolean,pedido_id uuid,protocolo text,corretora text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
 WITH eventos AS MATERIALIZED (
   SELECT * FROM robos_eventos() WHERE em >= now()-make_interval(days=>least(dias,30))
 ), ultimos AS (
   SELECT robo,par_id,max(em) em FROM eventos WHERE sucesso GROUP BY robo,par_id
 )
 SELECT e.origem,e.id,e.robo,e.em,e.codigo,e.par_id,e.tentativas,e.seletores_falhos,
   coalesce(u.em > e.em,false),s.pedido_id,c.protocolo,c.razao_social
 FROM eventos e LEFT JOIN ultimos u ON e.robo=u.robo AND e.par_id IS NOT DISTINCT FROM u.par_id
 LEFT JOIN pedido_seguradoras s ON s.id=e.par_id AND s.tenant_id=app_current_tenant()
 LEFT JOIN pedidos_cadastro c ON (c.tenant_id,c.id)=(s.tenant_id,s.pedido_id)
 WHERE NOT e.sucesso AND e.codigo IS NOT NULL AND app_current_papel() IN ('gestor','administrativo')
$$;

CREATE FUNCTION robo_pausar(p_seguradora text,p_motivo text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
 IF app_current_papel() IS DISTINCT FROM 'gestor' THEN
   RAISE EXCEPTION 'sem permissão' USING ERRCODE='42501';
 END IF;
 IF NOT coalesce(seguradora_tem_robo(p_seguradora),false) THEN
   RAISE EXCEPTION 'robô desconhecido' USING ERRCODE='P0002';
 END IF;
 INSERT INTO seguradora_config(tenant_id,seguradora,robo_pausado_motivo)
 VALUES(app_current_tenant(),p_seguradora,btrim(p_motivo))
 ON CONFLICT (tenant_id,seguradora) DO UPDATE SET robo_pausado_motivo=excluded.robo_pausado_motivo;
 INSERT INTO auditoria_cadastro(tenant_id,usuario_id,acao,seguradora)
 VALUES(app_current_tenant(),app_current_usuario(),
        CASE WHEN p_motivo IS NULL THEN 'robo_retomar' ELSE 'robo_pausar' END,p_seguradora);
END $$;

CREATE FUNCTION cadastro_pedido_gerar_link(p_id uuid,p_hash bytea) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
 t uuid := app_current_tenant();
 expira timestamptz := now()+interval '7 days';
BEGIN
 IF app_current_usuario() IS NULL OR app_current_papel() IS NULL
    OR app_current_papel() NOT IN ('gestor','administrativo') THEN
   RAISE EXCEPTION 'sem permissão' USING ERRCODE='42501';
 END IF;
 PERFORM FROM pedidos_cadastro WHERE tenant_id=t AND id=p_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'pedido não encontrado' USING ERRCODE='P0002'; END IF;
 IF octet_length(p_hash) IS DISTINCT FROM 32 THEN
   RAISE EXCEPTION 'pedido_invalido' USING DETAIL='token';
 END IF;
 PERFORM FROM pedido_seguradoras WHERE tenant_id=t AND pedido_id=p_id
   AND status NOT IN ('cancelado','concluido','recusado') ORDER BY id LIMIT 1 FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'pedido_invalido' USING DETAIL='pedido'; END IF;
 UPDATE pedidos_cadastro SET token_hash=p_hash, token_revogado_em=NULL, token_expira_em=expira
   WHERE tenant_id=t AND id=p_id;
 INSERT INTO auditoria_cadastro(tenant_id,usuario_id,acao,pedido_id)
 VALUES(t,app_current_usuario(),'pedido_gerar_link',p_id);
 RETURN expira;
END $$;
CREATE FUNCTION robo_bater(text,text,timestamptz,text DEFAULT 'ciclo',text DEFAULT NULL)
RETURNS void LANGUAGE sql SET search_path = pg_catalog, public, pg_temp AS $$
 INSERT INTO robo_batimentos(robo,resultado,proxima_em,etapa,versao) VALUES ($1,$2,$3,$4,$5)
 ON CONFLICT(robo,etapa) DO UPDATE SET ultimo_em=now(),resultado=$2,proxima_em=$3,versao=$5
$$;
REVOKE ALL ON FUNCTION robo_bater(text,text,timestamptz,text,text) FROM PUBLIC,crm_app;
"""


def upgrade() -> None:
    op.execute(
        "ALTER TABLE seguradora_config ADD COLUMN robo_pausado_motivo text "
        "CHECK (length(robo_pausado_motivo) <= 200 AND length(btrim(robo_pausado_motivo)) >= 3)"
    )
    op.execute(_m53.check_auditoria(_ACOES + ", 'robo_pausar','robo_retomar','pedido_gerar_link'"))
    op.execute(
        "DROP FUNCTION robos_fila(text),robos_preparados_semana(date),robos_erros(integer),"
        "robo_bater(text,text,timestamptz,text)"
    )
    marcador = "    IF v_par.status <> 'pronto_para_envio'"
    assert _m52.DISPARAR.count(marcador) == 1
    op.execute(_m52.DISPARAR.replace(marcador, _PAUSA + marcador))
    op.execute(_PEDIDOS)
    op.execute(_DDL)
    for assinatura in _PUBLICAS:
        op.execute(f"REVOKE ALL ON FUNCTION {assinatura} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {assinatura} TO crm_app")


def downgrade() -> None:
    for assinatura in _PUBLICAS:
        op.execute(f"DROP FUNCTION {assinatura}")
    op.execute("DROP FUNCTION robo_bater(text,text,timestamptz,text,text)")
    op.execute(_m52.DISPARAR)
    op.execute("ALTER TABLE seguradora_config DROP COLUMN robo_pausado_motivo")
    # Preserva a trilha ao voltar com ações v4 já auditadas.
    op.execute(_m53.check_auditoria(_ACOES) + " NOT VALID")
    op.execute("""
        DO $$ BEGIN
          IF NOT EXISTS (SELECT FROM auditoria_cadastro
                         WHERE acao IN ('robo_pausar','robo_retomar','pedido_gerar_link')) THEN
            ALTER TABLE auditoria_cadastro VALIDATE CONSTRAINT auditoria_cadastro_acao_check;
          END IF;
        END $$
    """)
    op.execute(_ANTERIORES)


_ANTERIORES = """
CREATE FUNCTION robos_fila(p_seguradora text)
RETURNS TABLE (seguradora text, par_id uuid, pedido_id uuid, protocolo text,
               corretora text, desde timestamptz, situacao text, motivo text,
               preparo_situacao text, preparo_motivo text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  WITH pares AS MATERIALIZED (
    SELECT s.seguradora, s.id, s.pedido_id, c.protocolo, c.razao_social, s.atualizado_em,
        CASE
          WHEN ativa.situacao = 'pendente' THEN 'na_fila'
          WHEN ativa.situacao = 'rodando' THEN 'rodando'
          -- mesmo critério de robo_confirmar_envio e do conciliar-base
          WHEN EXISTS (
            SELECT 1 FROM robo_execucoes e
            WHERE e.tenant_id=s.tenant_id AND e.par_id=s.id
              AND e.intencao_clique_em IS NOT NULL AND e.reconciliada_em IS NULL
              AND e.situacao <> 'enviado'
          ) THEN 'envio_sem_reconciliacao'
          WHEN NOT coalesce((atual.dados -> 'aceite' ->> 'ciencia')::boolean, false)
            THEN 'sem_aceite'
          -- sha256 do snapshot: a mesma conta de robo_dados_sha256, sem ler tudo de novo
          WHEN preparo.situacao='previa_pronta' AND preparo.expira_em > now()
            AND preparo.dados_sha256 = sha256(convert_to(atual.dados::text, 'UTF8'))
            THEN 'previa_pronta'
          ELSE 'esperando'
        END AS situacao,
        preparo.situacao AS preparo_situacao, preparo.motivo AS preparo_motivo
    FROM pedido_seguradoras s
    JOIN pedidos_cadastro c ON (c.tenant_id,c.id)=(s.tenant_id,s.pedido_id)
    LEFT JOIN robo_execucoes ativa ON (ativa.tenant_id,ativa.par_id)=(s.tenant_id,s.id)
                                  AND ativa.situacao IN ('pendente','rodando')
    -- como em cadastro_ler_previa: só a última preparação do par vale
    LEFT JOIN LATERAL (
      SELECT e.situacao, e.motivo, e.expira_em, e.dados_sha256 FROM robo_execucoes e
      WHERE e.tenant_id=s.tenant_id AND e.par_id=s.id AND e.etapa='preparar'
      ORDER BY e.criado_em DESC, e.id DESC LIMIT 1
    ) preparo ON true
    -- OFFSET 0: o planejador não repete o snapshot em cada uso de "dados"
    CROSS JOIN LATERAL (SELECT robo_snapshot(s.tenant_id,s.id) AS dados OFFSET 0) atual
    WHERE s.tenant_id=app_current_tenant()
      AND app_current_papel() IN ('gestor','administrativo')
      AND s.status='pronto_para_envio' AND seguradora_tem_robo(s.seguradora)
      AND (p_seguradora IS NULL OR s.seguradora=p_seguradora)
  )
  SELECT seguradora, id, pedido_id, protocolo, razao_social, atualizado_em,
         CASE WHEN bloqueado THEN 'bloqueado' ELSE situacao END,
         CASE WHEN bloqueado THEN situacao END,
         preparo_situacao, preparo_motivo
  FROM pares, LATERAL (
    SELECT situacao IN ('sem_aceite','envio_sem_reconciliacao') AS bloqueado) b
$$;
REVOKE ALL ON FUNCTION robos_fila(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION robos_fila(text) TO crm_app;

CREATE FUNCTION robos_preparados_semana(p_inicio date)
RETURNS TABLE (par_id uuid, dia date)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT e.par_id, (min(e.concluido_em) AT TIME ZONE 'America/Sao_Paulo')::date
  FROM robo_execucoes e
  WHERE e.tenant_id=app_current_tenant()
    AND app_current_papel() IN ('gestor','administrativo')
    AND e.etapa='preparar' AND e.situacao='previa_pronta'
    AND e.concluido_em >= (p_inicio::timestamp AT TIME ZONE 'America/Sao_Paulo')
    AND e.concluido_em < ((p_inicio+5)::timestamp AT TIME ZONE 'America/Sao_Paulo')
  GROUP BY e.par_id
$$;
REVOKE ALL ON FUNCTION robos_preparados_semana(date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION robos_preparados_semana(date) TO crm_app;

CREATE FUNCTION robo_bater(text,text,timestamptz,text DEFAULT 'ciclo') RETURNS void
LANGUAGE sql SET search_path=pg_catalog,public,pg_temp AS $$
    INSERT INTO robo_batimentos (robo,resultado,proxima_em,etapa) VALUES ($1,$2,$3,$4)
    ON CONFLICT (robo,etapa) DO UPDATE SET ultimo_em=now(),resultado=$2,proxima_em=$3
$$;
REVOKE ALL ON FUNCTION robo_bater(text,text,timestamptz,text) FROM PUBLIC, crm_app;
CREATE FUNCTION robos_erros(dias integer) RETURNS TABLE (
    origem text,id text,robo text,em timestamptz,codigo text,par_id uuid,
    tentativas integer,seletores_falhos text[]
) LANGUAGE sql STABLE SET search_path=pg_catalog,public,pg_temp AS $$
    SELECT origem,id,robo,em,codigo,par_id,tentativas,seletores_falhos FROM robos_eventos()
    WHERE codigo IS NOT NULL AND em >= now()-make_interval(days=>least(dias,30))
$$;
REVOKE ALL ON FUNCTION robos_erros(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION robos_erros(integer) TO crm_app;
"""
