"""Concilia os pares importados (017l) com a situação já conhecida na base de corretores."""

import json
import sys
from collections import Counter
from uuid import UUID

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.cadastros.importador_planilha import EntradaInvalida
from app.db import ROLE_CHECK_SQL, sqlalchemy_url

# situação do vínculo (coalesce(status_verificado, status_planilha)) -> status do par
MAPA = {"cadastrado": "concluido", "em_processo": "em_analise"}

CANDIDATOS = text("""
    SELECT s.id, s.pedido_id, s.seguradora,
           coalesce(v.status_verificado, v.status_planilha)::text AS situacao
      FROM pedido_seguradoras s
      JOIN pedidos_cadastro p ON p.tenant_id = s.tenant_id AND p.id = s.pedido_id
      LEFT JOIN corretores c ON c.tenant_id = s.tenant_id AND c.documento = p.cnpj
      LEFT JOIN vinculos_seguradora v
             ON v.tenant_id = s.tenant_id AND v.corretor_id = c.id AND v.seguradora = s.seguradora
     WHERE s.tenant_id = :t AND s.status = 'solicitado' AND p.origem = 'importado'
     ORDER BY s.id
       FOR UPDATE OF s
""")


def conciliar(conn: Connection, tenant: str, dry_run: bool) -> dict[str, object] | None:
    papel, superusuario, bypass, dono = conn.execute(text(ROLE_CHECK_SQL)).one()
    if papel != "crm_owner" or superusuario or bypass or not dono:
        raise EntradaInvalida("papel_invalido")
    try:
        tenant_id = UUID(tenant)
    except ValueError:
        tenant_id = conn.scalar(text("SELECT id FROM inquilinos WHERE nome = :n"), {"n": tenant})
    else:
        tenant_id = conn.scalar(text("SELECT id FROM inquilinos WHERE id = :t"), {"t": tenant_id})
    if tenant_id is None:
        return None
    conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant_id)})
    mudou: Counter[str] = Counter()
    sem_mudanca: Counter[str] = Counter()
    for par in conn.execute(CANDIDATOS, {"t": tenant_id}).all():
        situacao = par.situacao or "sem_vinculo"
        para = MAPA.get(situacao)
        if para is None:
            sem_mudanca[situacao] += 1
            continue
        mudou[para] += 1
        if dry_run:
            continue
        params = {
            "t": tenant_id,
            "par": par.id,
            "pedido": par.pedido_id,
            "seg": par.seguradora,
            "para": para,
            "obs": f"conciliar_base:{situacao}",
        }
        conn.execute(
            text("""
            UPDATE pedido_seguradoras
               SET status = CAST(:para AS status_pedido_seguradora),
                   atualizado_em = clock_timestamp()
             WHERE tenant_id = :t AND id = :par AND status = 'solicitado'
        """),
            params,
        )
        conn.execute(
            text("""
            INSERT INTO pedido_historico (tenant_id, par_id, de, para, origem, observacao)
            VALUES (:t, :par, 'solicitado', CAST(:para AS status_pedido_seguradora),
                    'importacao', :obs)
        """),
            params,
        )
        conn.execute(
            text("""
            INSERT INTO auditoria_cadastro (tenant_id, acao, pedido_id, par_id, seguradora)
            VALUES (:t, 'conciliar_base', :pedido, :par, :seg)
        """),
            params,
        )
    return {
        "dry_run": dry_run,
        "concluidos": mudou["concluido"],
        "em_analise": mudou["em_analise"],
        "sem_mudanca": dict(sorted(sem_mudanca.items())),
    }


def conciliar_base(url: str | None, tenant: str, dry_run: bool) -> int:
    if not url:
        print("configuracao_invalida", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with engine.begin() as conn:
            resumo = conciliar(conn, tenant, dry_run)
            if resumo is None:
                print("tenant_inexistente", file=sys.stderr)
                return 3
    except EntradaInvalida as erro:
        print(str(erro), file=sys.stderr)
        return 2
    except SQLAlchemyError:
        print("falha_banco", file=sys.stderr)
        return 4
    finally:
        engine.dispose()
    print(json.dumps(resumo))
    return 0
