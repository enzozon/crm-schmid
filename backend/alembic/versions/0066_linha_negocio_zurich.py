"""#368: "principal linha de negócio na Zurich" e "PEP" no pedido de cadastro.

- pedidos_cadastro.linha_negocio_zurich: uma das 15 opções do portal da Zurich; nulo = sem resposta.
- pedidos_cadastro.pep: "você ou algum sócio é pessoa politicamente exposta?"; nulo = sem resposta.
- pedidos_cadastro.regime_tributario: Simples Nacional | Lucro Presumido | Lucro Real; nulo = sem
  resposta. Um gatilho mantém `simples` coerente com o regime e o regime com mudanças de `simples`.
- Mesmo caminho de producao_zurich (0063): gravação, snapshot só da Zurich, link "completar" e
  lista de perguntas em aberto. O robô da Zurich passa a usar a resposta como produto.

As funções são alteradas por troca exata de trechos sobre a definição vigente: se a base mudou, a
migração falha em vez de desfazer o trabalho de outra.
"""

import os

from sqlalchemy import Connection, text

from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None

LINHAS = (
    "Afinidades",
    "Associações",
    "D&O",
    "E&O",
    "Engineering Lines",
    "Linhas Financeiras",
    "Responsabilidade Civil",
    "Vida",
    "Transporte (Marine)",
    "Frota",
    "Automóvel",
    "Outros",
    "Previdência",
    "Patrimonial",
    "Garantia (Surety)",
)

_VALIDAR = (
    """        v_campo := 'linha_negocio_zurich';
        IF coalesce(jsonb_typeof(p_dados -> v_campo), 'null') <> 'null' THEN
            IF jsonb_typeof(p_dados -> v_campo) <> 'string'
               OR NOT (p_dados ->> v_campo) = ANY (ARRAY["""
    + ", ".join(f"'{linha}'" for linha in LINHAS)
    + """]) THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_patch := v_patch || jsonb_build_object(v_campo, p_dados ->> v_campo);
        END IF;
"""
)
REGIMES = ("Simples Nacional", "Lucro Presumido", "Lucro Real")
_VALIDAR_REGIME = (
    """        v_campo := 'regime_tributario';
        IF coalesce(jsonb_typeof(p_dados -> v_campo), 'null') <> 'null' THEN
            IF jsonb_typeof(p_dados -> v_campo) <> 'string'
               OR NOT (p_dados ->> v_campo) = ANY (ARRAY["""
    + ", ".join(f"'{r}'" for r in REGIMES)
    + """]) THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_patch := v_patch || jsonb_build_object(v_campo, p_dados ->> v_campo);
        END IF;
"""
)
_VALIDAR_PEP = """        v_campo := 'pep';
        IF coalesce(jsonb_typeof(p_dados -> v_campo), 'null') <> 'null' THEN
            IF jsonb_typeof(p_dados -> v_campo) <> 'boolean' THEN
                RAISE EXCEPTION 'valor';
            END IF;
            v_patch := v_patch || jsonb_build_object(v_campo, (p_dados ->> v_campo)::boolean);
        END IF;
"""
_ANCORA_RANKING = (
    "        v_campo := 'ranking_seguradoras';\n"
    "        IF coalesce(jsonb_typeof(p_dados -> v_campo), 'null') <> 'null' THEN\n"
)

# (função, [(antes, depois)])
TROCAS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "cadastro_gravar_complemento(uuid,uuid,jsonb,text)",
        [
            (
                "'producao_zurich', 'ranking_seguradoras',",
                "'producao_zurich', 'linha_negocio_zurich', 'pep',\n"
                "        'regime_tributario', 'ranking_seguradoras',",
            ),
            (_ANCORA_RANKING, _VALIDAR + _VALIDAR_PEP + _VALIDAR_REGIME + _ANCORA_RANKING),
            (
                "                   producao_zurich = v_novo.producao_zurich,\n",
                "                   producao_zurich = v_novo.producao_zurich,\n"
                "                   linha_negocio_zurich = v_novo.linha_negocio_zurich,\n"
                "                   pep = v_novo.pep,\n"
                "                   regime_tributario = v_novo.regime_tributario,\n",
            ),
        ],
    ),
    (
        "robo_snapshot(uuid,uuid)",
        [
            (
                "'producao_zurich', 'ranking_seguradoras', 'patrimonio_liquido'] END,",
                "'producao_zurich', 'linha_negocio_zurich', 'pep', 'regime_tributario',\n"
                "                       'ranking_seguradoras', 'patrimonio_liquido'] END,",
            )
        ],
    ),
    (
        "publico_completar_dados(bytea,jsonb)",
        [
            (
                "               || CASE WHEN c.ranking_seguradoras IS NOT NULL "
                "THEN ARRAY['ranking_seguradoras']\n",
                "               || CASE WHEN c.linha_negocio_zurich IS NOT NULL\n"
                "                    THEN ARRAY['linha_negocio_zurich'] ELSE '{}'::text[] END\n"
                "               || CASE WHEN c.pep IS NOT NULL\n"
                "                    THEN ARRAY['pep'] ELSE '{}'::text[] END\n"
                "               || CASE WHEN c.regime_tributario IS NOT NULL\n"
                "                    THEN ARRAY['regime_tributario'] ELSE '{}'::text[] END\n"
                "               || CASE WHEN c.ranking_seguradoras IS NOT NULL "
                "THEN ARRAY['ranking_seguradoras']\n",
            )
        ],
    ),
    (
        "publico_completar_perguntas_faltando(bytea)",
        [
            (
                "                    CASE WHEN c.ranking_seguradoras IS NULL "
                "THEN 'ranking_seguradoras' END,",
                "                    CASE WHEN c.linha_negocio_zurich IS NULL "
                "THEN 'linha_negocio_zurich' END,\n"
                "                    CASE WHEN c.pep IS NULL THEN 'pep' END,\n"
                "                    CASE WHEN c.regime_tributario IS NULL "
                "THEN 'regime_tributario' END,\n"
                "                    CASE WHEN c.ranking_seguradoras IS NULL "
                "THEN 'ranking_seguradoras' END,",
            )
        ],
    ),
]

DDL = f"""
ALTER TABLE pedidos_cadastro ADD COLUMN linha_negocio_zurich text
    CONSTRAINT pedidos_cadastro_linha_negocio_zurich
    CHECK (linha_negocio_zurich IN ({", ".join("'" + linha + "'" for linha in LINHAS)})),
    ADD COLUMN pep boolean,
    ADD COLUMN regime_tributario text
    CONSTRAINT pedidos_cadastro_regime_tributario
    CHECK (regime_tributario IN ({", ".join("'" + r + "'" for r in REGIMES)}));
GRANT SELECT (linha_negocio_zurich, pep, regime_tributario) ON pedidos_cadastro TO crm_app;
-- pedidos antigos com Simples sem resposta valem como Simples Nacional
UPDATE pedidos_cadastro SET regime_tributario = 'Simples Nacional' WHERE simples IS TRUE;

CREATE FUNCTION pedidos_cadastro_regime_coerente() RETURNS trigger
    LANGUAGE plpgsql SET search_path TO 'pg_catalog', 'pg_temp' AS $f$
BEGIN
    IF NEW.regime_tributario IS NOT NULL
       AND (TG_OP = 'INSERT' OR NEW.regime_tributario IS DISTINCT FROM OLD.regime_tributario) THEN
        NEW.simples := NEW.regime_tributario = 'Simples Nacional';
    ELSIF TG_OP = 'UPDATE' AND NEW.simples IS DISTINCT FROM OLD.simples THEN
        IF NEW.simples IS TRUE THEN
            NEW.regime_tributario := 'Simples Nacional';
        ELSIF NEW.regime_tributario = 'Simples Nacional' THEN
            NEW.regime_tributario := NULL;
        END IF;
    END IF;
    IF NEW.simples IS TRUE AND NEW.regime_tributario IS NULL THEN
        NEW.regime_tributario := 'Simples Nacional';
    END IF;
    -- Atualizações sem mudança fiscal preservam a alíquota legada.
    IF NEW.simples IS NOT TRUE AND (
        TG_OP = 'INSERT' OR NEW.simples IS DISTINCT FROM OLD.simples
        OR NEW.regime_tributario IS DISTINCT FROM OLD.regime_tributario
    ) THEN
        NEW.aliquota_iss := NULL;
    END IF;
    RETURN NEW;
END $f$;
CREATE TRIGGER pedidos_cadastro_regime BEFORE INSERT OR UPDATE ON pedidos_cadastro
    FOR EACH ROW EXECUTE FUNCTION pedidos_cadastro_regime_coerente();
"""


def _aplicar(conn: Connection, *, descer: bool) -> None:
    for funcao, trocas in TROCAS:
        corpo = str(
            conn.execute(
                text("SELECT pg_get_functiondef(to_regprocedure('public.' || :f))"), {"f": funcao}
            ).scalar_one()
        )
        for antes, depois in reversed(trocas) if descer else trocas:
            de, para = (depois, antes) if descer else (antes, depois)
            if corpo.count(de) != 1:
                raise RuntimeError(f"{funcao} mudou; revisar a migração 0066")
            corpo = corpo.replace(de, para)
        op.execute(corpo)


def upgrade() -> None:
    op.execute(DDL)
    _aplicar(op.get_bind(), descer=False)


def downgrade() -> None:
    conn = op.get_bind()
    if (
        conn.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM pedidos_cadastro"
                " WHERE linha_negocio_zurich IS NOT NULL OR pep IS NOT NULL"
                " OR regime_tributario IS NOT NULL)"
            )
        ).scalar_one()
        and os.environ.get("CRM_PERMITIR_DOWNGRADE_COM_DADOS") != "1"
    ):
        raise RuntimeError(
            "há respostas de linha de negócio, PEP ou regime tributário; "
            "defina CRM_PERMITIR_DOWNGRADE_COM_DADOS=1 para descer"
        )
    _aplicar(conn, descer=True)
    op.execute("DROP TRIGGER pedidos_cadastro_regime ON pedidos_cadastro")
    op.execute("DROP FUNCTION pedidos_cadastro_regime_coerente()")
    op.execute(
        "ALTER TABLE pedidos_cadastro DROP COLUMN linha_negocio_zurich, DROP COLUMN pep,"
        " DROP COLUMN regime_tributario"
    )
