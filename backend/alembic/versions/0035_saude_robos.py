"""Saúde dos robôs, fila do canário e auditoria dos disparos."""

import runpy
from pathlib import Path

from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None

anterior = runpy.run_path(str(Path(__file__).with_name("0033_editar_pedido.py")))
check_auditoria = anterior["M0031"].M0030._check

DDL = """
CREATE TABLE robo_batimentos (
    robo text PRIMARY KEY CHECK (robo IN ('excelsior','canario','bradesco','backup')),
    ultimo_em timestamptz NOT NULL DEFAULT now(),
    resultado text CHECK (resultado ~ '^[a-z_]{1,40}$'),
    proxima_em timestamptz, versao text
);
CREATE TABLE robo_pedidos (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos,
    robo text NOT NULL CHECK (robo='canario'),
    pedido_por uuid NOT NULL,
    FOREIGN KEY (tenant_id,pedido_por) REFERENCES usuarios (tenant_id,id),
    situacao text NOT NULL DEFAULT 'pendente'
        CHECK (situacao IN ('pendente','rodando','concluido','erro','expirado')),
    criado_em timestamptz NOT NULL DEFAULT now(),
    iniciado_em timestamptz, concluido_em timestamptz,
    resultado text CHECK (resultado ~ '^[a-z_]{1,40}$')
);
CREATE UNIQUE INDEX robo_pedidos_ativo ON robo_pedidos (tenant_id,robo)
    WHERE situacao IN ('pendente','rodando');
ALTER TABLE robo_pedidos ENABLE ROW LEVEL SECURITY;
ALTER TABLE robo_pedidos FORCE ROW LEVEL SECURITY;
CREATE POLICY pedidos_owner ON robo_pedidos TO crm_owner USING (true);
CREATE POLICY pedidos_leitura ON robo_pedidos FOR SELECT TO crm_app USING (
    tenant_id=(SELECT app_current_tenant()) AND
    (SELECT app_current_papel()) IN ('gestor','administrativo')
);
REVOKE ALL ON robo_batimentos, robo_pedidos FROM PUBLIC, crm_app;
GRANT SELECT ON robo_pedidos TO crm_app;

CREATE FUNCTION robo_bater(text,text,timestamptz) RETURNS void
LANGUAGE sql SET search_path=pg_catalog,public,pg_temp AS $$
    INSERT INTO robo_batimentos (robo,resultado,proxima_em) VALUES ($1,$2,$3)
    ON CONFLICT (robo) DO UPDATE SET ultimo_em=now(),resultado=$2,proxima_em=$3
$$;
CREATE FUNCTION robos_saude() RETURNS SETOF robo_batimentos
LANGUAGE sql SECURITY DEFINER STABLE SET search_path=pg_catalog,public,pg_temp AS $$
    SELECT * FROM robo_batimentos WHERE app_current_papel() IN ('gestor','administrativo')
$$;
CREATE FUNCTION robo_expirar() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
    UPDATE robo_pedidos SET situacao='expirado', resultado='pedido_expirado',
        concluido_em=criado_em+interval '15 minutes'
    WHERE tenant_id=app_current_tenant() AND app_current_papel() IN ('gestor','administrativo')
      AND situacao='pendente' AND criado_em < now()-interval '15 minutes'
$$;
CREATE FUNCTION robo_pedir(text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE pedido uuid;
BEGIN
    IF app_current_papel() IS DISTINCT FROM 'gestor' THEN
        RAISE EXCEPTION 'Sem permissão' USING ERRCODE='RB403';
    END IF;
    IF $1 IS DISTINCT FROM 'canario' THEN
        RAISE EXCEPTION 'Robô não acionável' USING ERRCODE='RB404';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM seguradora_config WHERE tenant_id=app_current_tenant()
                    AND seguradora='excelsior') THEN
        RAISE EXCEPTION 'Seguradora sem configuração' USING ERRCODE='RB423';
    END IF;
    PERFORM robo_expirar();
    INSERT INTO robo_pedidos (tenant_id,pedido_por,robo)
    VALUES (app_current_tenant(),app_current_usuario(),$1)
    ON CONFLICT DO NOTHING RETURNING id INTO pedido;
    IF pedido IS NULL THEN RAISE EXCEPTION 'Pedido em andamento' USING ERRCODE='RB409'; END IF;
    RETURN pedido;
END $$;
CREATE FUNCTION robo_auditar_pedido() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
BEGIN
    INSERT INTO auditoria_cadastro (tenant_id,usuario_id,acao,seguradora)
    VALUES (NEW.tenant_id, NEW.pedido_por, 'robo_pedir', TG_ARGV[0]);
    RETURN NEW;
END $$;
CREATE TRIGGER robo_auditar AFTER INSERT ON robo_pedidos
FOR EACH ROW EXECUTE FUNCTION robo_auditar_pedido('canario');
CREATE TRIGGER robo_auditar AFTER INSERT ON coletas_bradesco
FOR EACH ROW WHEN (NEW.pedido_por IS NOT NULL) EXECUTE FUNCTION robo_auditar_pedido('bradesco');

CREATE FUNCTION robos_eventos() RETURNS TABLE (
    origem text, id text, robo text, em timestamptz, codigo text, sucesso boolean,
    par_id uuid, tentativas integer, seletores_falhos text[]
) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
    WITH identidade AS (SELECT app_current_tenant() t
                         WHERE app_current_papel() IN ('gestor','administrativo'))
    SELECT 'execucao', e.id::text, 'excelsior', coalesce(e.concluido_em,e.criado_em),
           e.motivo, e.situacao IN ('previa_pronta','enviado'), e.par_id, e.tentativas, NULL::text[]
    FROM robo_execucoes e JOIN identidade ON tenant_id=t
    WHERE e.situacao NOT IN ('pendente','rodando')
    UNION ALL
    SELECT 'canario', c.id::text,'canario', executado_em,
           CASE WHEN NOT etapa1_ok AND NOT fixtures_ok THEN 'canario_seletor'
                WHEN NOT etapa1_ok THEN 'canario_etapa1'
                WHEN NOT fixtures_ok THEN 'canario_fixtures' END,
           situacao='ok',NULL,NULL,seletores_falhos
    FROM robo_canario_execucoes c JOIN identidade ON tenant_id=t
    UNION ALL
    SELECT 'coleta', b.id::text,'bradesco',coalesce(concluido_em,criado_em),
           CASE WHEN situacao='precisa_login' THEN 'login'
                WHEN situacao='erro' THEN CASE WHEN resumo->>'codigo' IN
                  ('importar','iniciar','wrapper','chrome','rede','download','seletor','timeout',
                   'sem_saida','formato_invalido','coletor') THEN resumo->>'codigo'
                  ELSE 'coletor' END END,
           situacao='concluida',NULL,NULL,NULL
    FROM coletas_bradesco b JOIN identidade ON tenant_id=t
    WHERE situacao NOT IN ('pendente','rodando')
    UNION ALL
    SELECT 'pedido', p.id::text,'canario',concluido_em,'pedido_expirado',false,NULL,NULL,NULL
    FROM robo_pedidos p JOIN identidade ON tenant_id=t WHERE situacao='expirado'
$$;
CREATE FUNCTION robos_erros(dias integer) RETURNS TABLE (
    origem text,id text,robo text,em timestamptz,codigo text,par_id uuid,
    tentativas integer,seletores_falhos text[]
) LANGUAGE sql STABLE SET search_path=pg_catalog,public,pg_temp AS $$
    SELECT origem,id,robo,em,codigo,par_id,tentativas,seletores_falhos FROM robos_eventos()
    WHERE codigo IS NOT NULL AND em >= now()-make_interval(days=>least(dias,30))
$$;
CREATE FUNCTION robos_taxas(dias integer) RETURNS TABLE (
    robo text,codigo text,sucesso boolean,quantidade bigint
) LANGUAGE sql STABLE SET search_path=pg_catalog,public,pg_temp AS $$
    SELECT robo,codigo,sucesso,count(*) FROM robos_eventos()
    WHERE origem <> 'pedido' AND em >= now()-make_interval(days=>least(dias,30))
    GROUP BY robo,codigo,sucesso
$$;
"""
INTERNAS = ("robo_bater(text,text,timestamptz)", "robo_auditar_pedido()")
PUBLICAS = (
    "robos_saude()",
    "robo_expirar()",
    "robo_pedir(text)",
    "robos_eventos()",
    "robos_erros(integer)",
    "robos_taxas(integer)",
)


def upgrade() -> None:
    op.execute(check_auditoria(anterior["ACOES"] + ", 'robo_pedir'"))
    op.execute(DDL)
    for nome in INTERNAS + PUBLICAS:
        op.execute(f"REVOKE ALL ON FUNCTION {nome} FROM PUBLIC, crm_app")
    for nome in PUBLICAS:
        op.execute(f"GRANT EXECUTE ON FUNCTION {nome} TO crm_app")


def downgrade() -> None:
    op.execute("DROP TRIGGER robo_auditar ON coletas_bradesco")
    op.execute("DROP TRIGGER robo_auditar ON robo_pedidos")
    for nome in reversed(INTERNAS + PUBLICAS):
        op.execute(f"DROP FUNCTION {nome}")
    op.execute("DROP TABLE robo_pedidos, robo_batimentos")
    op.execute("DELETE FROM auditoria_cadastro WHERE acao='robo_pedir'")
    op.execute(check_auditoria(anterior["ACOES"]))
