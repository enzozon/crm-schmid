"""Metas financeiras, desafios, atividades e importação de vendas."""

from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

TITULAR = (
    "usuario_id = (SELECT app_current_usuario()) "
    "AND (SELECT app_current_codigo_comercial()) IS NOT NULL"
)
EDITOR = "(SELECT app_current_editor_metas())"
LEITOR = f"{EDITOR} OR (SELECT app_current_codigo_comercial()) IS NOT NULL"


def tabela(
    nome: str,
    colunas: str,
    escrita: str,
    operacoes: str,
    leitura: str = LEITOR,
    pessoa: str = "usuario_id",
) -> None:
    op.execute(f"""CREATE TABLE {nome} (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL DEFAULT app_current_tenant(),
        {pessoa} uuid NOT NULL DEFAULT app_current_usuario(),
        FOREIGN KEY (tenant_id,{pessoa}) REFERENCES usuarios(tenant_id,id),
        {colunas}
    );
    ALTER TABLE {nome} ENABLE ROW LEVEL SECURITY;
    ALTER TABLE {nome} FORCE ROW LEVEL SECURITY;
    CREATE POLICY operador ON {nome} TO crm_owner USING (true) WITH CHECK (true);
    REVOKE ALL ON {nome} FROM PUBLIC, crm_app, crm_auth, crm_publico;
    GRANT SELECT, {operacoes} ON {nome} TO crm_app;""")
    tenant = "tenant_id = (SELECT app_current_tenant())"
    op.execute(
        f"CREATE POLICY leitura ON {nome} FOR SELECT TO crm_app USING ({tenant} AND ({leitura}))"
    )
    regra = f"({tenant} AND ({escrita}))"
    for acao in operacoes.split(", "):
        clausula = {
            "INSERT": f"WITH CHECK {regra}",
            "DELETE": f"USING {regra}",
            "UPDATE": f"USING {regra} WITH CHECK {regra}",
        }[acao]
        op.execute(f"CREATE POLICY escrita_{acao} ON {nome} FOR {acao} TO crm_app {clausula}")


def upgrade() -> None:
    tabela(
        "metas_financeiras",
        """
        seguradora_codigo text NOT NULL REFERENCES seguradoras(codigo),
        competencia date NOT NULL CHECK (extract(day from competencia)=1),
        mensal bigint NOT NULL CHECK(mensal>=0), divisor int NOT NULL CHECK(divisor>0),
        week4 bigint NOT NULL CHECK(week4>=0), ativa boolean NOT NULL DEFAULT true,
        UNIQUE(tenant_id,usuario_id,seguradora_codigo,competencia)
    """,
        f"{EDITOR} OR ({TITULAR})",
        "INSERT, UPDATE",
    )
    tabela(
        "metas_desafios",
        """
        tipo text NOT NULL CHECK(tipo IN ('sale','contact','check')),
        starts_on date NOT NULL, ends_on date NOT NULL CHECK(ends_on>=starts_on),
        alvo bigint NOT NULL CHECK(alvo>0), cancelado_em timestamptz, cancelado_por uuid,
        FOREIGN KEY(tenant_id,cancelado_por) REFERENCES usuarios(tenant_id,id),
        UNIQUE(tenant_id,usuario_id,id)
    """,
        EDITOR,
        "INSERT, UPDATE",
    )
    tabela(
        "metas_desafio_historico",
        """
        desafio_id uuid NOT NULL, antes jsonb NOT NULL, depois jsonb NOT NULL,
        ator uuid NOT NULL DEFAULT app_current_usuario(), em timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY(tenant_id,ator) REFERENCES usuarios(tenant_id,id),
        FOREIGN KEY(tenant_id,usuario_id,desafio_id)
            REFERENCES metas_desafios(tenant_id,usuario_id,id)
    """,
        EDITOR,
        "INSERT",
        EDITOR,
    )
    tabela(
        "metas_atividades",
        """
        data date NOT NULL, tipo text NOT NULL CHECK(tipo IN ('contact','visit','check')),
        desafio_id uuid, broker_key text NOT NULL, observacao text,
        FOREIGN KEY(tenant_id,usuario_id,desafio_id)
            REFERENCES metas_desafios(tenant_id,usuario_id,id),
        UNIQUE(desafio_id,broker_key)
    """,
        TITULAR,
        "INSERT, DELETE",
    )
    op.execute("""CREATE UNIQUE INDEX metas_contato_dia ON metas_atividades
        (tenant_id,usuario_id,data,broker_key) WHERE desafio_id IS NULL AND tipo='contact';
        CREATE UNIQUE INDEX metas_visita_semana ON metas_atividades
        (tenant_id,usuario_id,date_trunc('week',data::timestamp),broker_key)
        WHERE desafio_id IS NULL AND tipo='visit'""")
    tabela(
        "metas_vendas",
        """
        seguradora_codigo text NOT NULL REFERENCES seguradoras(codigo),
        id_venda varchar(120) NOT NULL, data date NOT NULL, valor bigint NOT NULL CHECK(valor>0),
        produto text, produto_key text, CHECK ((produto IS NULL) = (produto_key IS NULL)),
        UNIQUE(tenant_id,seguradora_codigo,id_venda)
    """,
        TITULAR,
        "INSERT, UPDATE",
    )
    tabela(
        "metas_acumulados",
        """
        seguradora_codigo text NOT NULL REFERENCES seguradoras(codigo),
        data date NOT NULL, produtos jsonb NOT NULL,
        origem text NOT NULL DEFAULT 'manual' CHECK(origem IN ('manual','coleta_bradesco')),
        importacao_producao_id uuid, confirmado_em_origem timestamptz,
        FOREIGN KEY(tenant_id,importacao_producao_id)
            REFERENCES importacoes_producao(tenant_id,id),
        UNIQUE(tenant_id,usuario_id,seguradora_codigo,data)
    """,
        TITULAR,
        "INSERT, UPDATE",
    )
    dono = "criado_por = (SELECT app_current_usuario())"
    tabela(
        "metas_importacoes_previas",
        """
        tipo text NOT NULL CHECK(tipo IN ('vendas','acumulado')), payload jsonb NOT NULL,
        expira_em timestamptz NOT NULL DEFAULT now()+interval '1 hour'
    """,
        dono,
        "INSERT, DELETE",
        dono,
        "criado_por",
    )
    op.execute("""CREATE FUNCTION metas_limpar_previas() RETURNS bigint LANGUAGE sql AS $$
        WITH removidos AS (DELETE FROM metas_importacoes_previas WHERE expira_em<=now() RETURNING 1)
        SELECT count(*) FROM removidos $$;
        REVOKE ALL ON FUNCTION metas_limpar_previas() FROM PUBLIC, crm_app, crm_auth, crm_publico;
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION metas_limpar_previas()")
    for nome in (
        "importacoes_previas",
        "acumulados",
        "vendas",
        "atividades",
        "desafio_historico",
        "desafios",
        "financeiras",
    ):
        op.execute(f"DROP TABLE metas_{nome}")
