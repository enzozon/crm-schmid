"""Procedência, notas e referências a documentos da carga histórica (017l)."""

import os

from sqlalchemy import text

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

ACOES = (
    "'ler_bancarios', 'ler_documento', 'mudar_status', 'salvar_config', "
    "'promover_carteira', 'ler_extracao', 'revisar_extracao'"
)
STATUS = "public.cadastro_mudar_status(uuid, public.status_pedido_seguradora, text)"
TRANSICAO = (
    "        WHEN 'solicitado' THEN p_para IN ('documentacao_incompleta', "
    "'em_analise', 'cancelado', 'concluido')\n"
)
EXPURGO = "public.cadastro_expurgar_documentos(integer)"
# Regra D9: o pedido importado nasce em solicitado e, sem avanço, também é abandono.
ABANDONO_ANTIGO = "s.status NOT IN ('pendente', 'documentacao_incompleta')"
ABANDONO_NOVO = "s.status NOT IN ('solicitado', 'pendente', 'documentacao_incompleta')"
TABELAS = ("cadastro_importacoes", "cadastro_importacao_itens", "pedido_documentos_legados")

DDL = """
CREATE TABLE cadastro_importacoes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    fonte text NOT NULL CHECK (fonte = 'forms'),
    arquivo_forms_sha256 bytea NOT NULL CHECK (octet_length(arquivo_forms_sha256) = 32),
    executado_por uuid,
    resumo jsonb NOT NULL DEFAULT '{}',
    executado_em timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, executado_por) REFERENCES usuarios (tenant_id, id)
);
CREATE TABLE cadastro_importacao_itens (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    importacao_id uuid NOT NULL,
    chave_externa_hash bytea NOT NULL CHECK (octet_length(chave_externa_hash) = 32),
    fonte_origem text NOT NULL CHECK (fonte_origem = 'forms'),
    linha_origem integer NOT NULL CHECK (linha_origem >= 1),
    pedido_id uuid,
    par_id uuid,
    situacao text NOT NULL
        CHECK (situacao IN ('criado', 'duplicado', 'ignorado_existente', 'rejeitado')),
    motivo text,
    criado_em timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, importacao_id) REFERENCES cadastro_importacoes (tenant_id, id),
    FOREIGN KEY (tenant_id, pedido_id) REFERENCES pedidos_cadastro (tenant_id, id),
    FOREIGN KEY (tenant_id, par_id) REFERENCES pedido_seguradoras (tenant_id, id)
);
CREATE UNIQUE INDEX cadastro_importacao_itens_chave
    ON cadastro_importacao_itens (tenant_id, chave_externa_hash)
    WHERE situacao IN ('criado', 'duplicado');
CREATE UNIQUE INDEX cadastro_importacao_itens_ja_ativo
    ON cadastro_importacao_itens (tenant_id, chave_externa_hash)
    WHERE motivo = 'par_ativo_existente';
CREATE INDEX cadastro_importacao_itens_lote
    ON cadastro_importacao_itens (tenant_id, importacao_id);
CREATE TABLE pedido_documentos_legados (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    pedido_id uuid NOT NULL,
    tipo text NOT NULL,
    url text NOT NULL,
    situacao text NOT NULL DEFAULT 'a_conferir' CHECK (situacao = 'a_conferir'),
    criado_em timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, pedido_id, tipo, url),
    FOREIGN KEY (tenant_id, pedido_id) REFERENCES pedidos_cadastro (tenant_id, id)
);
ALTER TABLE pedido_historico
    ALTER COLUMN par_id DROP NOT NULL,
    ALTER COLUMN para DROP NOT NULL,
    ADD COLUMN pedido_id uuid,
    ADD FOREIGN KEY (tenant_id, pedido_id) REFERENCES pedidos_cadastro (tenant_id, id),
    ADD CONSTRAINT pedido_historico_evento_check CHECK (
        (par_id IS NOT NULL AND para IS NOT NULL AND pedido_id IS NULL)
        OR (pedido_id IS NOT NULL AND par_id IS NULL AND de IS NULL AND para IS NULL
            AND origem = 'importacao' AND observacao IS NOT NULL)
    );
ALTER TABLE pedido_aceites ADD CONSTRAINT pedido_aceites_legado_sem_ciencia
    CHECK (termo_versao <> 'forms-legado' OR cardinality(seguradoras_ciencia) = 0);
"""


def _auditoria(acoes: str) -> None:
    op.execute(
        "ALTER TABLE auditoria_cadastro DROP CONSTRAINT auditoria_cadastro_acao_check,"
        f" ADD CONSTRAINT auditoria_cadastro_acao_check CHECK (acao IN ({acoes}))"
    )


def _definicao(assinatura: str) -> str:
    return str(
        op.get_bind().scalar(
            text("SELECT pg_get_functiondef(to_regprocedure(:f))"), {"f": assinatura}
        )
    )


def _funcao_status() -> str:
    return _definicao(STATUS)


def _trocar_abandono(antigo: str, novo: str) -> None:
    funcao = _definicao(EXPURGO)
    if funcao.count(antigo) != 1:
        raise RuntimeError("Revisar a regra de abandono em cadastro_expurgar_documentos")
    op.execute(funcao.replace(antigo, novo))


def upgrade() -> None:
    op.execute("ALTER TYPE status_pedido_seguradora ADD VALUE 'solicitado'")
    funcao = _funcao_status()
    ancora = "        WHEN 'pendente'"
    if ancora not in funcao:
        raise RuntimeError("Revisar a transição de solicitado em cadastro_mudar_status")
    op.execute(funcao.replace(ancora, TRANSICAO + ancora, 1))
    _trocar_abandono(ABANDONO_ANTIGO, ABANDONO_NOVO)
    op.execute(DDL)
    _auditoria(ACOES + ", 'importar_historico'")
    for tabela in TABELAS:
        op.execute(f"ALTER TABLE {tabela} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabela} FORCE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON {tabela} FROM crm_app")
        op.execute(f"GRANT SELECT ON {tabela} TO crm_app")
        op.execute(f"""
            CREATE POLICY {tabela}_operador ON {tabela} TO crm_owner
            USING (true) WITH CHECK (true)
        """)
        op.execute(f"""
            CREATE POLICY {tabela}_ver ON {tabela} FOR SELECT TO crm_app
            USING (tenant_id = (SELECT app_current_tenant())
                   AND (SELECT app_current_papel()) IN ('gestor', 'administrativo'))
        """)
    op.execute("REVOKE ALL ON SEQUENCE cadastro_importacao_itens_id_seq FROM crm_app")


def downgrade() -> None:
    if os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1" and op.get_bind().scalar(
        text("SELECT EXISTS (SELECT 1 FROM cadastro_importacoes)")
    ):
        raise RuntimeError("Downgrade descartaria a procedência das importações")
    _trocar_abandono(ABANDONO_NOVO, ABANDONO_ANTIGO)
    for tabela in reversed(TABELAS):
        op.execute(f"DROP TABLE {tabela}")
    op.execute("""
        DELETE FROM auditoria_cadastro WHERE acao = 'importar_historico';
        DELETE FROM pedido_aceites WHERE termo_versao = 'forms-legado';
        ALTER TABLE pedido_aceites DROP CONSTRAINT pedido_aceites_legado_sem_ciencia;
        DELETE FROM pedido_historico WHERE par_id IS NULL;
        ALTER TABLE pedido_historico
            DROP CONSTRAINT pedido_historico_evento_check,
            DROP COLUMN pedido_id,
            ALTER COLUMN par_id SET NOT NULL,
            ALTER COLUMN para SET NOT NULL;
    """)
    _auditoria(ACOES)
    funcao = _funcao_status().replace(TRANSICAO, "")
    op.execute(f"DROP FUNCTION {STATUS}")
    op.execute("""
        DROP INDEX pedido_seguradoras_ativo;
        ALTER TYPE status_pedido_seguradora RENAME TO status_pedido_seguradora_antigo;
        CREATE TYPE status_pedido_seguradora AS ENUM (
            'pendente', 'documentacao_incompleta', 'em_analise', 'pronto_para_envio',
            'enviado', 'envio_indeterminado', 'concluido', 'recusado', 'cancelado'
        );
        ALTER TABLE pedido_seguradoras ALTER COLUMN status DROP DEFAULT;
        ALTER TABLE pedido_seguradoras ALTER COLUMN status TYPE status_pedido_seguradora
            USING replace(status::text, 'solicitado', 'pendente')::status_pedido_seguradora;
        ALTER TABLE pedido_seguradoras ALTER COLUMN status SET DEFAULT 'pendente';
        ALTER TABLE pedido_historico
            ALTER COLUMN de TYPE status_pedido_seguradora
                USING replace(de::text, 'solicitado', 'pendente')::status_pedido_seguradora,
            ALTER COLUMN para TYPE status_pedido_seguradora
                USING replace(para::text, 'solicitado', 'pendente')::status_pedido_seguradora;
        DROP TYPE status_pedido_seguradora_antigo;
        CREATE UNIQUE INDEX pedido_seguradoras_ativo
            ON pedido_seguradoras (tenant_id, cnpj, seguradora)
            WHERE status NOT IN ('concluido', 'recusado', 'cancelado');
    """)
    op.execute(funcao)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {STATUS} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {STATUS} TO crm_app")
