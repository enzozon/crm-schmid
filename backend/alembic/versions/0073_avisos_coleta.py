"""Acompanha quedas de sessão e registra o par de origem do aviso."""

from pathlib import Path

from sqlalchemy import text

from alembic import op, util

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None

_SAUDE: str = util.load_python_file(
    str(Path(__file__).parent), "0043_bradesco_tentativas_sessao.py"
).SAUDE

_EVENTOS_ANTIGO = "WHEN situacao='erro'"
_EVENTOS_NOVO = "WHEN situacao IN ('erro','parcial')"

_BATER = """
CREATE OR REPLACE FUNCTION robo_bater(text,text,timestamptz,text DEFAULT 'ciclo',text DEFAULT NULL)
RETURNS void LANGUAGE sql SET search_path = pg_catalog, public, pg_temp AS $$
 INSERT INTO robo_batimentos(robo,resultado,proxima_em,etapa,versao) VALUES ($1,$2,$3,$4,$5)
 ON CONFLICT(robo,etapa) DO UPDATE SET ultimo_em=now(),resultado=$2,proxima_em=$3,versao=$5
"""


def _trocar_eventos(*, descer: bool) -> None:
    corpo = str(
        op.get_bind().scalar(
            text("SELECT pg_get_functiondef(to_regprocedure('public.robos_eventos()'))")
        )
    )
    de, para = (_EVENTOS_NOVO, _EVENTOS_ANTIGO) if descer else (_EVENTOS_ANTIGO, _EVENTOS_NOVO)
    if corpo.count(de) != 1:
        raise RuntimeError(f"robos_eventos() mudou; revisar a migração {revision}")
    op.execute(corpo.replace(de, para))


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
    _trocar_eventos(descer=False)


def downgrade() -> None:
    _trocar_eventos(descer=True)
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
