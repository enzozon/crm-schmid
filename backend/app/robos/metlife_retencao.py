"""Expurgo do complemento e da pasta privada MetLife; roda no expurgo do CRM e no worker."""

import shutil
from pathlib import Path
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from app.robos.previa import raiz_estado


def remover_pasta(raiz: Path, tenant: UUID, par: UUID, *, dry_run: bool = False) -> bool:
    raiz = raiz.resolve()
    alvo = raiz / str(tenant) / str(par)
    # Componentes tipados e comparação absoluta antes de qualquer remoção recursiva.
    if alvo.is_symlink() or alvo.resolve() != alvo or not alvo.is_relative_to(raiz):
        raise ValueError("caminho_recusado")
    if not alvo.exists():
        return False
    if not dry_run:
        shutil.rmtree(alvo)
    return True


def expurgar(engine: Engine, meses_abandono: int, meses_retencao: int) -> int:
    """Pares com complemento ou pasta privada apagados: prazo do próprio par ou pedido expurgado."""
    with engine.begin() as conn:
        total, _ = expurgar_na_transacao(conn, meses_abandono, meses_retencao)
        return total


def expurgar_na_transacao(
    conn: Connection,
    meses_abandono: int,
    meses_retencao: int,
    *,
    dry_run: bool = False,
    tolerar_falhas: bool = False,
) -> tuple[int, int]:
    total = falhas = 0
    # Ação órfã (worker desligado) não pode segurar o prazo; a mesma regra vale no gatilho.
    conn.execute(
        text("""
        WITH orfas AS (SELECT id FROM metlife_acoes
          WHERE (situacao='pendente' AND criado_em<now()-interval '24 hours')
             OR (situacao='rodando' AND trava_ate<now()) FOR UPDATE SKIP LOCKED)
        UPDATE metlife_acoes SET motivo=CASE situacao
          WHEN 'rodando' THEN 'lease_vencida' ELSE 'acao_expirada' END,
          situacao='erro',concluido_em=now(),dono=NULL,trava_ate=NULL
        WHERE id IN (SELECT id FROM orfas)
    """)
    )
    pares = conn.execute(
        text("""
        SELECT s.tenant_id,s.id FROM pedido_seguradoras s
        JOIN pedidos_cadastro c ON (c.tenant_id,c.id)=(s.tenant_id,s.pedido_id)
        WHERE s.seguradora='metlife' AND
          (c.documentos_expurgados_em IS NOT NULL OR c.socios_expurgados_em IS NOT NULL
           OR (s.status IN ('concluido','recusado','cancelado')
               AND s.atualizado_em<now()-make_interval(months=>:r))
           OR (s.status IN ('solicitado','pendente','documentacao_incompleta')
               AND greatest(s.atualizado_em,
                 (SELECT d.atualizado_em FROM metlife_dados d
                   WHERE d.tenant_id=s.tenant_id AND d.par_id=s.id),
                 (SELECT max(a.criado_em) FROM metlife_acoes a
                   WHERE a.tenant_id=s.tenant_id AND a.par_id=s.id)
               )<now()-make_interval(months=>:a)))
        AND NOT EXISTS(SELECT FROM metlife_acoes a WHERE a.tenant_id=s.tenant_id
          AND a.par_id=s.id AND a.situacao IN ('pendente','rodando'))
        FOR UPDATE OF s SKIP LOCKED
    """),
        {"a": meses_abandono, "r": meses_retencao},
    ).all()
    for tenant, par in pares:
        try:
            pasta = remover_pasta(raiz_estado() / "metlife", tenant, par, dry_run=dry_run)
        except (OSError, ValueError):
            if not tolerar_falhas:
                raise
            falhas += 1
            continue
        linhas = conn.execute(
            text("DELETE FROM metlife_dados WHERE tenant_id=:t AND par_id=:p"),
            {"t": tenant, "p": par},
        ).rowcount
        total += pasta or linhas > 0
    return total, falhas
