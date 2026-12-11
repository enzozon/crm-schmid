"""Spec 021e (C5): acumulado Bradesco a partir da coleta bi_xlsx já publicada na Produção.

Roda como crm_owner em transação própria, depois da publicação: a Produção nunca falha por
causa do Metas. Falha inesperada vira pendência 'falha' (a última leitura aplicada continua).
"""

import sys
from uuid import UUID

from sqlalchemy import Engine, text

JANELA = """
WITH h AS (SELECT (now() AT TIME ZONE 'America/Sao_Paulo')::date AS hoje)
SELECT i.id FROM importacoes_producao i, h
 WHERE i.tenant_id = :t AND i.fonte = 'bi_xlsx' AND i.seguradora = 'bradesco'
   AND i.situacao = 'ativo'
   AND i.referencia >= least(date_trunc('month', h.hoje)::date, h.hoje - 1)
 ORDER BY i.referencia, i.confirmado_em
"""


def sincronizar(engine: Engine, tenant: UUID, importacao: UUID) -> str:
    """Nunca levanta exceção: devolve a situação ('aplicada', 'conferencia', 'ignorada',
    'pendente') ou 'falha'."""
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant)})
            return str(
                conn.execute(
                    text("SELECT metas_sincronizar_acumulado_bradesco(:i)"), {"i": importacao}
                ).scalar_one()
            )
    except Exception as erro:
        print(
            f"Metas: sincronização do acumulado Bradesco falhou ({type(erro).__name__}); "
            "a Produção segue publicada.",
            file=sys.stderr,
        )
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant)})
            conn.execute(
                text("""
                INSERT INTO metas_leituras_coleta AS l (tenant_id, importacao_producao_id, data,
                       situacao, motivo, confirmado_em_origem)
                SELECT tenant_id, id, referencia, 'pendente', 'falha', confirmado_em
                  FROM importacoes_producao
                 WHERE tenant_id = :t AND id = :i AND referencia IS NOT NULL
                   AND confirmado_em IS NOT NULL
                ON CONFLICT (tenant_id, importacao_producao_id) DO UPDATE
                   SET situacao = 'pendente', motivo = 'falha', em = now()
                 WHERE l.situacao <> 'aplicada'
                """),
                {"t": tenant, "i": importacao},
            )
    except Exception as erro:
        print(f"Metas: pendência não registrada ({type(erro).__name__}).", file=sys.stderr)
    return "falha"


def sincronizar_tenant(engine: Engine, tenant: UUID) -> dict[str, int]:
    """Reaplica as publicações ativas da janela aberta (idempotente)."""
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant)})
        ids = list(conn.execute(text(JANELA), {"t": tenant}).scalars())
    contagem: dict[str, int] = {}
    for importacao in ids:
        situacao = sincronizar(engine, tenant, importacao)
        contagem[situacao] = contagem.get(situacao, 0) + 1
    return contagem
