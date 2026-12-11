"""Bradesco: tentativas da coleta e batimento da sessão (spec 022, #212).

- coletas_bradesco.tentativas: maior número de tentativas de uma fonte, como o coletor reporta;
  robos_eventos() passa a devolver esse número na coleta.
- robo_batimentos ganha a etapa: 'ciclo' (o de sempre) ou 'sessao' (keep-alive do Bradesco),
  PK (robo, etapa). robo_bater recebe a etapa (padrão 'ciclo'); robos_saude() segue só com o
  ciclo, então o keep-alive não mascara a coleta parada.

Downgrade: apaga as linhas de robo_batimentos com etapa <> 'ciclo' (batimentos do keep-alive,
descartáveis: o próximo ciclo do timer regrava) e volta robo_bater, robos_saude e robos_eventos
ao SQL da 0035. SQL literal aqui: migração congelada não depende de outro arquivo.
"""

from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None

EVENTOS = """
CREATE OR REPLACE FUNCTION robos_eventos() RETURNS TABLE (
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
           situacao='concluida',NULL,b.tentativas,NULL
    FROM coletas_bradesco b JOIN identidade ON tenant_id=t
    WHERE situacao NOT IN ('pendente','rodando')
    UNION ALL
    SELECT 'pedido', p.id::text,'canario',concluido_em,'pedido_expirado',false,NULL,NULL,NULL
    FROM robo_pedidos p JOIN identidade ON tenant_id=t WHERE situacao='expirado'
$$;
"""
EVENTOS_0035 = """
CREATE OR REPLACE FUNCTION robos_eventos() RETURNS TABLE (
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
"""
SAUDE = """
CREATE OR REPLACE FUNCTION robos_saude() RETURNS SETOF robo_batimentos
LANGUAGE sql SECURITY DEFINER STABLE SET search_path=pg_catalog,public,pg_temp AS $$
    SELECT * FROM robo_batimentos WHERE etapa='ciclo'
      AND app_current_papel() IN ('gestor','administrativo')
$$;
"""
SAUDE_0035 = """
CREATE OR REPLACE FUNCTION robos_saude() RETURNS SETOF robo_batimentos
LANGUAGE sql SECURITY DEFINER STABLE SET search_path=pg_catalog,public,pg_temp AS $$
    SELECT * FROM robo_batimentos WHERE app_current_papel() IN ('gestor','administrativo')
$$;
"""
BATER_0035 = """
CREATE FUNCTION robo_bater(text,text,timestamptz) RETURNS void
LANGUAGE sql SET search_path=pg_catalog,public,pg_temp AS $$
    INSERT INTO robo_batimentos (robo,resultado,proxima_em) VALUES ($1,$2,$3)
    ON CONFLICT (robo) DO UPDATE SET ultimo_em=now(),resultado=$2,proxima_em=$3
$$;
REVOKE ALL ON FUNCTION robo_bater(text,text,timestamptz) FROM PUBLIC, crm_app;
"""
DDL = """
ALTER TABLE coletas_bradesco ADD COLUMN tentativas integer CHECK (tentativas BETWEEN 0 AND 100);
ALTER TABLE robo_batimentos
    ADD COLUMN etapa text NOT NULL DEFAULT 'ciclo',
    ADD CONSTRAINT robo_batimentos_etapa
        CHECK (etapa = 'ciclo' OR (robo = 'bradesco' AND etapa = 'sessao')),
    DROP CONSTRAINT robo_batimentos_pkey,
    ADD PRIMARY KEY (robo, etapa);
DROP FUNCTION robo_bater(text,text,timestamptz);
CREATE FUNCTION robo_bater(text,text,timestamptz,text DEFAULT 'ciclo') RETURNS void
LANGUAGE sql SET search_path=pg_catalog,public,pg_temp AS $$
    INSERT INTO robo_batimentos (robo,resultado,proxima_em,etapa) VALUES ($1,$2,$3,$4)
    ON CONFLICT (robo,etapa) DO UPDATE SET ultimo_em=now(),resultado=$2,proxima_em=$3
$$;
REVOKE ALL ON FUNCTION robo_bater(text,text,timestamptz,text) FROM PUBLIC, crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute(SAUDE)
    op.execute(EVENTOS)


def downgrade() -> None:
    op.execute(EVENTOS_0035)
    op.execute(SAUDE_0035)
    op.execute("DROP FUNCTION robo_bater(text,text,timestamptz,text)")
    op.execute("DELETE FROM robo_batimentos WHERE etapa <> 'ciclo'")
    op.execute(
        "ALTER TABLE robo_batimentos DROP CONSTRAINT robo_batimentos_pkey,"
        " DROP COLUMN etapa, ADD PRIMARY KEY (robo)"
    )
    op.execute(BATER_0035)
    op.execute("ALTER TABLE coletas_bradesco DROP COLUMN tentativas")
