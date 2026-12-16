"""editar foco, multicálculo e produção do último ano no pedido (#357)

Revision ID: 0061b
Revises: 0061
Create Date: 2026-12-16

cadastro_editar_pedido passa a aceitar foco, multicalculo (listas de até 20 textos de até 100
caracteres; lista vazia apaga) e producao_ano (>= 0 ou null). Mesma assinatura, papel, tenant,
SECURITY DEFINER e GRANT da 0033; a auditoria segue só com nomes de campos.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0061b"
down_revision: str | None = "0061"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ASSINATURA = "cadastro_editar_pedido(uuid, jsonb)"


def _corpo_0033() -> str:
    caminho = Path(__file__).with_name("0033_editar_pedido.py")
    spec = importlib.util.spec_from_file_location("migracao_0033", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    funcoes: str = modulo.FUNCOES
    inicio = funcoes.index("CREATE FUNCTION public.cadastro_editar_pedido")
    fim = funcoes.index("-- Substitui os bancários inteiros")
    return funcoes[inicio:fim]


def _nova() -> str:
    corpo = _corpo_0033().replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    trocas = [
        (
            "                             'contato_nome', 'susep', 'inscricao_municipal'];",
            "                             'contato_nome', 'susep', 'inscricao_municipal'];\n"
            "    v_listas text[] := ARRAY['foco', 'multicalculo'];",
        ),
        (
            "'simples', 'aliquota_iss'];\n    v_atual",
            "'simples', 'aliquota_iss',\n"
            "                                            'foco', 'multicalculo', 'producao_ano'];\n"
            "    v_atual",
        ),
        (
            "WHEN 'simples' THEN 'boolean' WHEN 'aliquota_iss' THEN 'number'",
            "WHEN 'simples' THEN 'boolean' WHEN 'aliquota_iss' THEN 'number'\n"
            "                    WHEN 'producao_ano' THEN 'number'\n"
            "                    WHEN 'foco' THEN 'array' WHEN 'multicalculo' THEN 'array'",
        ),
        (
            "IF v_campo NOT IN ('simples', 'aliquota_iss') THEN",
            "IF v_campo NOT IN ('simples', 'aliquota_iss', 'producao_ano', 'foco',\n"
            "                               'multicalculo') THEN",
        ),
        (
            "            ELSIF v_campo = 'simples' THEN",
            "            ELSIF v_campo = ANY (v_listas) THEN\n"
            "                IF jsonb_typeof(p_dados -> v_campo) = 'null' THEN\n"
            "                    v_lista := '{}';\n"
            "                ELSE\n"
            "                    IF jsonb_array_length(p_dados -> v_campo) > 20\n"
            "                       OR EXISTS (SELECT 1\n"
            "                                    FROM jsonb_array_elements(p_dados -> v_campo) e\n"
            "                                   WHERE jsonb_typeof(e) <> 'string'\n"
            "                                      OR length(e #>> '{}') > 100) THEN\n"
            "                        RAISE EXCEPTION 'valor';\n"
            "                    END IF;\n"
            "                    SELECT coalesce(array_agg(btrim(e #>> '{}') ORDER BY ord), '{}')\n"
            "                      INTO v_lista\n"
            "                      FROM jsonb_array_elements(p_dados -> v_campo)\n"
            "                           WITH ORDINALITY AS x(e, ord);\n"
            "                END IF;\n"
            "                v_patch := v_patch\n"
            "                    || jsonb_build_object(v_campo, to_jsonb(v_lista));\n"
            "            ELSIF v_campo = 'producao_ano' THEN\n"
            "                IF jsonb_typeof(p_dados -> v_campo) <> 'null'\n"
            "                   AND (p_dados ->> v_campo)::numeric < 0 THEN\n"
            "                    RAISE EXCEPTION 'valor';\n"
            "                END IF;\n"
            "                v_patch := v_patch\n"
            "                    || jsonb_build_object(v_campo, p_dados -> v_campo);\n"
            "            ELSIF v_campo = 'simples' THEN",
        ),
        ("    v_iss numeric;\n", "    v_iss numeric;\n    v_lista text[];\n"),
        (
            "simples = v_novo.simples, aliquota_iss = v_novo.aliquota_iss\n",
            "simples = v_novo.simples, aliquota_iss = v_novo.aliquota_iss,\n"
            "                   foco = v_novo.foco, multicalculo = v_novo.multicalculo,\n"
            "                   producao_ano = v_novo.producao_ano\n",
        ),
    ]
    for antigo, novo in trocas:
        assert corpo.count(antigo) == 1, antigo
        corpo = corpo.replace(antigo, novo)
    return corpo


def upgrade() -> None:
    op.execute(_nova())


def downgrade() -> None:
    op.execute(_corpo_0033().replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
