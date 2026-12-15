"""Histórico dos robôs: as 3 últimas rodadas por robô e tenant, com prints (spec 031, #331).

- robo_rodadas: o crm_app só lê, e só gestor ou administrativo do próprio tenant (RLS).
  tenant_id nulo é rodada global (backup, canário): todos veem e nunca tem print. Os prints
  ficam em disco ($CRM_RAIZ/robo-historico/<robo>/<id>/).
- robo_registrar_rodada(...): SECURITY DEFINER, só o crm_owner (os robôs) executa. Insere, apaga
  o excedente (>3 por robô e tenant ou >30 dias) e devolve (robo, id) apagados, para o
  chamador apagar as pastas.
- robo_rodadas_resumo: 1 linha por robô e tenant (primeira rodada e última falha),
  atualizada pela mesma função; a poda das rodadas não mexe nela ("dias sem falha").

Downgrade: apaga a função e as tabelas. As pastas de prints ficam: limpar_prints() apaga as de
mais de 30 dias e o expurgo manual, as sem linha em robo_rodadas.
"""

from alembic import op

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None

DDL = """
CREATE TABLE robo_rodadas (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid REFERENCES inquilinos (id),
    robo text NOT NULL CHECK (robo IN
        ('excelsior','mapfre','suhai','bradesco_cadastro','bradesco','canario','backup')),
    iniciada_em timestamptz NOT NULL,
    terminada_em timestamptz NOT NULL,
    resultado text NOT NULL CHECK (resultado IN ('ok','parcial','erro')),
    resumo text NOT NULL CHECK (char_length(resumo) <= 300),
    motivo text CHECK (motivo ~ '^[a-z0-9_.]{1,60}$'),
    detalhe jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(detalhe) = 'object'),
    prints text[] NOT NULL DEFAULT '{}' CHECK (
        cardinality(prints) <= 5
        AND array_to_string(prints, ',') ~ '^([1-5]\\.png(,[1-5]\\.png)*)?$'
    ),
    CHECK (terminada_em >= iniciada_em),
    CHECK (tenant_id IS NOT NULL OR cardinality(prints) = 0)
);
CREATE INDEX robo_rodadas_recentes ON robo_rodadas
    (robo, tenant_id, terminada_em DESC, id DESC);
ALTER TABLE robo_rodadas ENABLE ROW LEVEL SECURITY;
ALTER TABLE robo_rodadas FORCE ROW LEVEL SECURITY;
CREATE POLICY rodadas_owner ON robo_rodadas TO crm_owner USING (true);
CREATE POLICY rodadas_leitura ON robo_rodadas FOR SELECT TO crm_app
    USING ((tenant_id IS NULL OR tenant_id = (SELECT app_current_tenant()))
           AND (SELECT app_current_papel()) IN ('gestor','administrativo'));
REVOKE ALL ON robo_rodadas FROM PUBLIC, crm_app;
GRANT SELECT ON robo_rodadas TO crm_app;

CREATE TABLE robo_rodadas_resumo (
    robo text NOT NULL,
    tenant_id uuid REFERENCES inquilinos (id),
    primeira_em timestamptz NOT NULL,
    ultima_falha_em timestamptz,
    -- faz as vezes da PK, que não aceita o tenant nulo da rodada global
    CONSTRAINT robo_rodadas_resumo_chave UNIQUE NULLS NOT DISTINCT (robo, tenant_id)
);
ALTER TABLE robo_rodadas_resumo ENABLE ROW LEVEL SECURITY;
ALTER TABLE robo_rodadas_resumo FORCE ROW LEVEL SECURITY;
CREATE POLICY resumo_owner ON robo_rodadas_resumo TO crm_owner USING (true);
CREATE POLICY resumo_leitura ON robo_rodadas_resumo FOR SELECT TO crm_app
    USING ((tenant_id IS NULL OR tenant_id = (SELECT app_current_tenant()))
           AND (SELECT app_current_papel()) IN ('gestor','administrativo'));
REVOKE ALL ON robo_rodadas_resumo FROM PUBLIC, crm_app;
GRANT SELECT ON robo_rodadas_resumo TO crm_app;

CREATE FUNCTION robo_registrar_rodada(
    p_id uuid, p_tenant uuid, p_robo text, p_iniciada timestamptz, p_resultado text,
    p_resumo text, p_motivo text, p_detalhe jsonb, p_prints text[]
) RETURNS TABLE (robo text, id uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
BEGIN
    INSERT INTO robo_rodadas (id,tenant_id,robo,iniciada_em,terminada_em,resultado,resumo,
                              motivo,detalhe,prints)
    VALUES (p_id,p_tenant,p_robo,least(p_iniciada,now()),now(),p_resultado,p_resumo,p_motivo,
            coalesce(p_detalhe,'{}'),coalesce(p_prints,'{}'));
    -- 'parcial' não conta como falha, de propósito
    INSERT INTO robo_rodadas_resumo AS t (robo,tenant_id,primeira_em,ultima_falha_em)
    VALUES (p_robo,p_tenant,least(p_iniciada,now()),
            CASE WHEN p_resultado='erro' THEN now() END)
    ON CONFLICT ON CONSTRAINT robo_rodadas_resumo_chave DO UPDATE
    SET ultima_falha_em = coalesce(excluded.ultima_falha_em, t.ultima_falha_em);
    RETURN QUERY
    DELETE FROM robo_rodadas r
    WHERE r.terminada_em < now() - interval '30 days'
       OR r.id IN (SELECT x.id FROM robo_rodadas x WHERE x.robo = p_robo
                     AND x.tenant_id IS NOT DISTINCT FROM p_tenant
                   ORDER BY x.terminada_em DESC, x.id DESC OFFSET 3)
    RETURNING r.robo, r.id;
END $$;
REVOKE ALL ON FUNCTION
    robo_registrar_rodada(uuid,uuid,text,timestamptz,text,text,text,jsonb,text[])
    FROM PUBLIC, crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION"
        " robo_registrar_rodada(uuid,uuid,text,timestamptz,text,text,text,jsonb,text[])"
    )
    op.execute("DROP TABLE robo_rodadas")
    op.execute("DROP TABLE robo_rodadas_resumo")
