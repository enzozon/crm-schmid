"""Expurgo privado acompanha a marca de expurgo já existente no pedido CRM."""

import shutil
from pathlib import Path
from uuid import UUID

from sqlalchemy import Engine, text

from app.robos.previa import raiz_estado


def remover_pasta(raiz: Path, tenant: UUID, par: UUID) -> None:
    raiz = raiz.resolve()
    alvo = raiz / str(tenant) / str(par)
    # Componentes tipados e comparação absoluta antes de qualquer remoção recursiva.
    if alvo.is_symlink() or alvo.resolve() != alvo or not alvo.is_relative_to(raiz):
        raise ValueError("caminho_recusado")
    if alvo.exists():
        shutil.rmtree(alvo)


def expurgar(engine: Engine) -> int:
    total = 0
    with engine.begin() as conn:
        pares = conn.execute(
            text("""
            SELECT s.tenant_id,s.id FROM pedido_seguradoras s
            JOIN pedidos_cadastro c ON (c.tenant_id,c.id)=(s.tenant_id,s.pedido_id)
            WHERE s.seguradora='metlife' AND
              (c.documentos_expurgados_em IS NOT NULL OR c.socios_expurgados_em IS NOT NULL)
            AND NOT EXISTS(SELECT FROM metlife_acoes a WHERE a.tenant_id=s.tenant_id
              AND a.par_id=s.id AND a.situacao IN ('pendente','rodando'))
            FOR UPDATE OF s SKIP LOCKED
        """)
        ).all()
        for tenant, par in pares:
            remover_pasta(raiz_estado() / "metlife", tenant, par)
            conn.execute(
                text("DELETE FROM metlife_dados WHERE tenant_id=:t AND par_id=:p"),
                {"t": tenant, "p": par},
            )
            total += 1
    return total
