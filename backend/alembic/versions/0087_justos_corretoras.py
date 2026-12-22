"""Justos: produção por corretora e mês (spec 051, #455)

Revision ID: 0087
Revises: 0085
Create Date: 2026-12-22

- justos_corretoras_meses: um registro por mês com detalhe gravado, e por que a comissão por
  corretora ficou vazia. justos_corretoras: prêmio, quantidade e comissão de cada CNPJ no mês;
  documento nulo é a soma das corretoras pessoa física.
  fechado: se o mês já estava fechado quando foi gravado; só esse é imutável sem total oficial.
- O crm_app só lê. Quem grava é a coleta, que roda como crm_owner. A comercial só alcança as
  linhas da própria carteira; a comissão é filtrada na API, como na 0082.
- justos_coleta_config.corretoras_falha: por que a última coleta não gravou o detalhe, com os
  meses. justos_coleta_configurar passa a limpá-la ao trocar o titular.
- A descida recusa se houver detalhe gravado: o de mês fechado pode não ser refeito, porque o
  portal pode ter mudado (CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 confirma). Devolve a função anterior.
"""

import importlib.util
import os
from pathlib import Path

from sqlalchemy import text

from alembic import op

revision = "0087"
down_revision = "0085"  # a 0086 está na PR #459: trocar quando ela entrar
branch_labels = None
depends_on = None

TENANT = "tenant_id = (SELECT app_current_tenant())"
PAPEL = "(SELECT app_current_papel())"


def _configurar_anterior() -> str:
    """justos_coleta_configurar como a 0085 a deixou, lida do arquivo dela."""
    caminho = Path(__file__).with_name("0085_justos_automatica.py")
    spec = importlib.util.spec_from_file_location("migracao_0085", caminho)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    ddl: str = modulo.DDL
    inicio = ddl.index("CREATE OR REPLACE FUNCTION public.justos_coleta_configurar(")
    return ddl[inicio : ddl.index("END $$;", inicio) + len("END $$;")]


LIMPA = "falha = NULL, pendencias = NULL"

DDL = f"""
CREATE TABLE justos_corretoras_meses (
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    competencia date NOT NULL CHECK (extract(day FROM competencia) = 1),
    atualizado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
    comissao_vazia text CHECK (comissao_vazia IN ('provisoria', 'diverge')),
    fechado boolean NOT NULL DEFAULT false,
    PRIMARY KEY (tenant_id, competencia)
);
CREATE TABLE justos_corretoras (
    tenant_id uuid NOT NULL,
    competencia date NOT NULL,
    documento text CHECK (documento ~ '^[0-9]{{14}}$'),
    premio_centavos bigint NOT NULL CHECK (premio_centavos >= 0),
    quantidade integer NOT NULL CHECK (quantidade >= 0),
    comissao_centavos bigint,
    UNIQUE NULLS NOT DISTINCT (tenant_id, competencia, documento),
    FOREIGN KEY (tenant_id, competencia)
        REFERENCES justos_corretoras_meses (tenant_id, competencia) ON DELETE CASCADE
);
ALTER TABLE justos_coleta_config ADD COLUMN corretoras_falha text
    CHECK (corretoras_falha ~ '^[a-z0-9_]{{1,60}}( [a-z0-9_-]{{1,40}})*$');

ALTER TABLE justos_corretoras_meses ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_corretoras_meses FORCE ROW LEVEL SECURITY;
ALTER TABLE justos_corretoras ENABLE ROW LEVEL SECURITY;
ALTER TABLE justos_corretoras FORCE ROW LEVEL SECURITY;
CREATE POLICY operador ON justos_corretoras_meses TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY operador ON justos_corretoras TO crm_owner USING (true) WITH CHECK (true);
CREATE POLICY leitura ON justos_corretoras_meses FOR SELECT TO crm_app
    USING ({TENANT} AND {PAPEL} IN ('gestor', 'administrativo', 'comercial'));
CREATE POLICY leitura ON justos_corretoras FOR SELECT TO crm_app
    USING ({TENANT} AND ({PAPEL} IN ('gestor', 'administrativo')
        OR ({PAPEL} = 'comercial' AND EXISTS (SELECT 1 FROM corretores c
            WHERE c.tenant_id = justos_corretoras.tenant_id
              AND c.documento = justos_corretoras.documento
              AND c.anonimizado_em IS NULL
              AND c.responsavel_id = (SELECT app_current_usuario())))));
REVOKE ALL ON justos_corretoras_meses, justos_corretoras
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
GRANT SELECT ON justos_corretoras_meses, justos_corretoras TO crm_app;
"""


def upgrade() -> None:
    anterior = _configurar_anterior()
    assert anterior.count(LIMPA) == 1
    op.execute(DDL + anterior.replace(LIMPA, f"{LIMPA}, corretoras_falha = NULL"))


def downgrade() -> None:
    com_dados = op.get_bind().scalar(text("SELECT EXISTS (SELECT 1 FROM justos_corretoras_meses)"))
    if com_dados and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1":
        raise RuntimeError(
            "Downgrade da 0087 recusado: há produção da Justos por corretora gravada "
            "(CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para confirmar)"
        )
    op.execute(
        _configurar_anterior()
        + """
    DROP TABLE justos_corretoras, justos_corretoras_meses;
    ALTER TABLE justos_coleta_config DROP COLUMN corretoras_falha;
    """
    )
