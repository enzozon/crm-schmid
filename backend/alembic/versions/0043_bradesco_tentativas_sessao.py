"""Bradesco: tentativas da coleta e batimento da sessão (spec 022, #212).

- coletas_bradesco.tentativas: maior número de tentativas de uma fonte, como o coletor reporta;
  robos_eventos() passa a devolver esse número na coleta.
- robo_batimentos ganha a etapa: 'ciclo' (o de sempre) ou 'sessao' (keep-alive do Bradesco),
  PK (robo, etapa). robo_bater recebe a etapa (padrão 'ciclo'); robos_saude() segue só com o
  ciclo, então o keep-alive não mascara a coleta parada.
"""

import runpy
from pathlib import Path

from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None

DDL_0035: str = runpy.run_path(str(Path(__file__).with_name("0035_saude_robos.py")))["DDL"]


def _trecho(inicio: str, fim: str) -> str:
    return DDL_0035[DDL_0035.index(inicio) : DDL_0035.index(fim)]


EVENTOS_0035 = _trecho("CREATE FUNCTION robos_eventos()", "CREATE FUNCTION robos_erros").replace(
    "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION"
)
SAUDE_0035 = _trecho("CREATE FUNCTION robos_saude()", "CREATE FUNCTION robo_expirar").replace(
    "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION"
)
COLETA_0035 = "situacao='concluida',NULL,NULL,NULL"
assert EVENTOS_0035.count(COLETA_0035) == 1
EVENTOS = EVENTOS_0035.replace(COLETA_0035, "situacao='concluida',NULL,b.tentativas,NULL")
FILTRO_0035 = "WHERE app_current_papel()"
assert SAUDE_0035.count(FILTRO_0035) == 1
SAUDE = SAUDE_0035.replace(FILTRO_0035, "WHERE etapa='ciclo' AND app_current_papel()")

BATER_0035 = """
CREATE FUNCTION robo_bater(text,text,timestamptz) RETURNS void
LANGUAGE sql SET search_path=pg_catalog,public,pg_temp AS $$
    INSERT INTO robo_batimentos (robo,resultado,proxima_em) VALUES ($1,$2,$3)
    ON CONFLICT (robo) DO UPDATE SET ultimo_em=now(),resultado=$2,proxima_em=$3
$$;
REVOKE ALL ON FUNCTION robo_bater(text,text,timestamptz) FROM PUBLIC, crm_app;
"""
assert BATER_0035.split("REVOKE")[0].strip() in DDL_0035

DDL = f"""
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
{SAUDE}
{EVENTOS}
"""


def upgrade() -> None:
    op.execute(DDL)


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
