"""Conferência de dados: segundo cálculo e o que o portal não trouxe (spec 053, #506)

Revision ID: 0103
Revises: 0102
Create Date: 2026-12-24

- conferencias: a última situação de cada seguradora, mês e medida, com o valor em cada coluna.
  Dinheiro em centavos e quantidades em unidades. Tela e Metas não têm coluna: a conferência roda
  antes de publicar, e quem mostra a tela lê as duas na hora.
- importacao_id é a posição conferida, sem chave estrangeira: cada seguradora tem a sua tabela.
- conferencia_faltas: "o portal não trouxe", só o código (HMAC). Sai da lista quando o portal traz.
- O crm_app só lê, no próprio tenant: gestor e administrativo, e a comissão só o editor de Metas.
  Nas linhas da Justos vale a regra da 0090: só o editor de Metas ou o titular da posição vigente.
  Grava a coleta, que roda como crm_owner.
- A descida apaga as duas: a próxima coleta refaz a partir dos arquivos de prova.
"""

from alembic import op

revision = "0103"
down_revision = "0102"
branch_labels = None
depends_on = None

LEITURA = """tenant_id = (SELECT app_current_tenant())
        AND CASE WHEN seguradora = 'justos' THEN
            (SELECT app_current_editor_metas()) OR EXISTS (
                SELECT 1 FROM justos_renda_importacoes i
                 WHERE i.tenant_id = (SELECT app_current_tenant()) AND i.ativa
                   AND i.usuario_id = (SELECT app_current_usuario()))
        ELSE (SELECT app_current_papel()) IN ('gestor', 'administrativo') END"""

DDL = f"""
CREATE TABLE conferencias (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    seguradora text NOT NULL CHECK (seguradora ~ '^[a-z0-9_]{{1,40}}$'),
    mes date NOT NULL CHECK (extract(day FROM mes) = 1),
    medida text NOT NULL CHECK (medida IN ('emitida', 'cancelada', 'liquida', 'emissoes',
        'movimento', 'linhas', 'comissao')),
    situacao text NOT NULL CHECK (situacao IN ('confere', 'diverge', 'parcial', 'sem_prova')),
    motivo text CHECK (motivo ~ '^[a-z0-9_]{{1,60}}$'),
    portal bigint,
    arquivo bigint,
    banco bigint,
    regra text NOT NULL CHECK (regra ~ '^[a-z0-9_]{{1,60}}$'),
    versao integer NOT NULL CHECK (versao >= 1),
    sha256 text CHECK (sha256 ~ '^[0-9a-f]{{64}}$'),
    importacao_id uuid NOT NULL,
    conferida_em timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, seguradora, mes, medida),
    CHECK ((situacao = 'confere') = (motivo IS NULL)),
    CHECK (situacao <> 'confere'
        OR arquivo IS NOT NULL AND banco IS NOT NULL AND sha256 IS NOT NULL)
);
CREATE TABLE conferencia_faltas (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    seguradora text NOT NULL CHECK (seguradora ~ '^[a-z0-9_]{{1,40}}$'),
    codigo text NOT NULL CHECK (codigo ~ '^[0-9a-f]{{64}}$'),
    desde timestamptz NOT NULL,
    vista_em timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, seguradora, codigo)
);
ALTER TABLE conferencias ENABLE ROW LEVEL SECURITY;
ALTER TABLE conferencias FORCE ROW LEVEL SECURITY;
ALTER TABLE conferencia_faltas ENABLE ROW LEVEL SECURITY;
ALTER TABLE conferencia_faltas FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON conferencias TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY operador ON conferencia_faltas TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON conferencias FOR SELECT TO crm_app
    USING ({LEITURA}
        AND (medida <> 'comissao' OR (SELECT app_current_editor_metas())));
CREATE POLICY leitura ON conferencia_faltas FOR SELECT TO crm_app USING ({LEITURA});
REVOKE ALL ON conferencias, conferencia_faltas FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON conferencias, conferencia_faltas TO crm_app;
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    op.execute("DROP TABLE conferencia_faltas, conferencias")
