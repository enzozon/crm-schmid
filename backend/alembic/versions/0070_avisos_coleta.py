"""Acompanha quedas de sessão e registra o par de origem do aviso."""

from pathlib import Path

from alembic import op, util

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None

_BASE = util.load_python_file(str(Path(__file__).parent), "0055_robo_bradesco_cadastro.py")
_EVENTOS: str = _BASE.EVENTOS
_SAUDE: str = util.load_python_file(
    str(Path(__file__).parent), "0043_bradesco_tentativas_sessao.py"
).SAUDE

_BATER = """
CREATE OR REPLACE FUNCTION robo_bater(text,text,timestamptz,text DEFAULT 'ciclo',text DEFAULT NULL)
RETURNS void LANGUAGE sql SET search_path = pg_catalog, public, pg_temp AS $$
 INSERT INTO robo_batimentos(robo,resultado,proxima_em,etapa,versao) VALUES ($1,$2,$3,$4,$5)
 ON CONFLICT(robo,etapa) DO UPDATE SET ultimo_em=now(),resultado=$2,proxima_em=$3,versao=$5
"""


def upgrade() -> None:
    op.execute("""
        ALTER TABLE robo_avisos ADD COLUMN chave text NOT NULL DEFAULT '';
        ALTER TABLE robo_batimentos ADD COLUMN resultado_desde timestamptz;
        ALTER TABLE robo_batimentos DROP CONSTRAINT robo_batimentos_etapa;
        ALTER TABLE robo_batimentos ADD CONSTRAINT robo_batimentos_etapa
            CHECK (etapa = 'ciclo' OR (robo IN ('bradesco', 'youse') AND etapa = 'sessao'));
    """)
    op.execute(
        _BATER.replace(
            "etapa,versao) VALUES ($1,$2,$3,$4,$5)",
            "etapa,versao,resultado_desde) VALUES ($1,$2,$3,$4,$5,now())",
        )
        + """,
        resultado_desde = CASE WHEN robo_batimentos.resultado = $2
                            THEN coalesce(robo_batimentos.resultado_desde,
                                          robo_batimentos.ultimo_em)
                            ELSE now() END
        $$;
    """
    )
    op.execute(_SAUDE.replace("etapa='ciclo'", "(etapa='ciclo' OR robo='bradesco')"))
    op.execute(_EVENTOS.replace("WHEN situacao='erro'", "WHEN situacao IN ('erro','parcial')"))


def downgrade() -> None:
    op.execute(_EVENTOS)
    op.execute(_SAUDE)
    op.execute(_BATER + "$$;")
    op.execute("""
        DELETE FROM robo_batimentos WHERE robo = 'youse' AND etapa = 'sessao';
        ALTER TABLE robo_batimentos DROP CONSTRAINT robo_batimentos_etapa;
        ALTER TABLE robo_batimentos ADD CONSTRAINT robo_batimentos_etapa
            CHECK (etapa = 'ciclo' OR (robo = 'bradesco' AND etapa = 'sessao'));
        ALTER TABLE robo_batimentos DROP COLUMN resultado_desde;
        ALTER TABLE robo_avisos DROP COLUMN chave;
    """)
