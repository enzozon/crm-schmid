"""Lembrete do último corte antes do fim do mês (#430, item 3): a regra única da tela inicial e
do Telegram."""

from calendar import monthrange
from datetime import date
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.producao.ritmo import uteis

# O mesmo que `competencias_pendentes` da tela da Justos, só no mês corrente: está na posição
# vigente, a competência não foi publicada por ela e o mês não fechou. O filtro por tenant é
# explícito porque o timer roda como crm_owner, que a RLS não limita.
PENDENTES = text("""
    SELECT i.tenant_id, i.usuario_id FROM justos_renda_importacoes i
     WHERE i.ativa AND i.tenant_id = coalesce(CAST(:t AS uuid), i.tenant_id)
       AND :m >= justos_abertura(i.tenant_id)
       AND EXISTS (SELECT 1 FROM jsonb_array_elements(i.payload->'months') AS x(mes)
                    WHERE CAST(x.mes->>'month' AS date) = :m)
       AND NOT EXISTS (SELECT 1 FROM justos_renda_competencias c
                        WHERE c.tenant_id = i.tenant_id AND c.competencia = :m
                          AND c.importacao_id = i.id)
     ORDER BY 1, 2
""")


def na_janela(hoje: date) -> bool:
    """Um dos 3 últimos dias úteis do mês."""
    fim = hoje.replace(day=monthrange(hoje.year, hoje.month)[1])
    return hoje in uteis(hoje.replace(day=1), fim)[-3:]


def pendentes(db: Session, hoje: date, tenant: UUID | None = None) -> list[tuple[UUID, UUID]]:
    """(tenant, titular) com o mês corrente sem publicar; vazio fora da janela."""
    if not na_janela(hoje):
        return []
    linhas = db.execute(PENDENTES, {"m": hoje.replace(day=1), "t": tenant})
    return [(r.tenant_id, r.usuario_id) for r in linhas]
