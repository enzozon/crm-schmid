"""Concilia os pares abertos com a situação já conhecida na base de corretores (017l, spec 033)."""

import json
import sys
from collections import Counter, defaultdict
from typing import Any, NamedTuple
from uuid import UUID

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.cadastros.importador_planilha import EntradaInvalida
from app.db import ROLE_CHECK_SQL, sqlalchemy_url


class Destino(NamedTuple):
    status: str
    de: tuple[str, ...] = ("solicitado", "pendente", "em_analise", "pronto_para_envio")
    motivo: str | None = None
    texto: str | None = None
    so_anterior: bool = False  # regra 8: pedido do CNPJ mais novo que a informação segura o par


# situação do vínculo (coalesce(status_verificado, status_planilha)) -> destino do par (spec 033,
# regra 5); situação fora do mapa deixa o par aberto
MAPA = {
    "cadastrado": Destino("concluido"),
    "filial": Destino("concluido"),
    "em_processo": Destino("em_analise", de=("solicitado",)),
    "outra_assessoria": Destino("recusado", motivo="outra_assessoria"),
    "nao_tem_interesse": Destino("cancelado", so_anterior=True),
    "nao_aprovado": Destino(
        "recusado", motivo="outro", texto="não aprovada pela seguradora", so_anterior=True
    ),
}

_ABERTOS = "s.status IN ('solicitado', 'pendente', 'em_analise', 'pronto_para_envio')"

# A mesma trava de cadastro_mudar_status, antes da trava da linha; em ordem, para não cruzar.
TRAVAR_CNPJS = text(f"""
    SELECT x.cnpj, pg_advisory_xact_lock(
               hashtextextended(format('cadastro:%s:%s', x.tenant_id, x.cnpj), 0))
      FROM (SELECT DISTINCT s.tenant_id, s.cnpj FROM pedido_seguradoras s
             WHERE s.tenant_id = :t AND {_ABERTOS} ORDER BY s.cnpj) x
""")
# Pedidos antes dos pares, como cadastro_travar_pedido (0033).
TRAVAR_PEDIDOS = text("""
    SELECT p.id FROM pedidos_cadastro p
     WHERE p.tenant_id = :t AND p.cnpj = ANY(:cnpjs)
     ORDER BY p.id FOR UPDATE
""")
TRAVAR_PARES = text(f"""
    SELECT s.id FROM pedido_seguradoras s
     WHERE s.tenant_id = :t AND s.cnpj = ANY(:cnpjs) AND {_ABERTOS}
     ORDER BY s.id FOR UPDATE
""")
# Comando à parte: só depois das travas a leitura enxerga o robô disparado enquanto se esperava.
CANDIDATOS = text("""
    SELECT s.id, s.pedido_id, s.seguradora, s.status::text AS status,
           coalesce(v.status_verificado, v.status_planilha)::text AS situacao,
           CASE WHEN c.anonimizado_em IS NULL THEN c.id END AS corretor_id,
           -- último interesse: o recadastro com par aberto cria pedido sem par (0017, regra 4):
           -- vale qualquer pedido do CNPJ. O par conta se entrou depois ("completar"), menos o da
           -- importação, que nasce nela: o pedido guarda a data do Forms
           greatest(
               (SELECT max(o.criado_em) FROM pedidos_cadastro o
                 WHERE o.tenant_id = s.tenant_id AND o.cnpj = s.cnpj),
               CASE WHEN NOT EXISTS (SELECT 1 FROM pedido_historico h
                                      WHERE h.tenant_id = s.tenant_id AND h.par_id = s.id
                                        AND h.de IS NULL AND h.origem = 'importacao')
                    THEN s.criado_em END) AS interesse_em,
           -- sem verificação vale a carga da planilha: a última que gravou este corretor
           coalesce(v.verificado_em,
                    (SELECT max(pc.gravado_em) FROM procedencia_campos pc
                      WHERE pc.tenant_id = s.tenant_id AND pc.corretor_id = c.id
                        AND pc.fonte = 'planilha')) AS informado_em,
           -- mesmo critério de robo_confirmar_envio: inclui clique de envio sem reconciliação
           EXISTS (SELECT 1 FROM robo_execucoes e
                    WHERE e.tenant_id = s.tenant_id AND e.par_id = s.id
                      AND (e.situacao IN ('pendente', 'rodando')
                           OR (e.intencao_clique_em IS NOT NULL AND e.reconciliada_em IS NULL
                               AND e.situacao <> 'enviado'))) AS robo
      FROM pedido_seguradoras s
      JOIN pedidos_cadastro p ON p.tenant_id = s.tenant_id AND p.id = s.pedido_id
      LEFT JOIN corretores c ON c.tenant_id = s.tenant_id AND c.documento = p.cnpj
      LEFT JOIN vinculos_seguradora v
             ON v.tenant_id = s.tenant_id AND v.corretor_id = c.id AND v.seguradora = s.seguradora
     WHERE s.tenant_id = :t AND s.id = ANY(:pares)
     ORDER BY s.id
""")


def _decidir(par: Any) -> tuple[Destino | None, str]:
    """(destino, situação para a contagem); sem destino, o par continua aberto."""
    situacao: str = par.situacao or "sem_vinculo"
    destino = MAPA.get(situacao)
    if par.robo:
        return None, "robo_em_andamento"
    if destino is None or par.status not in destino.de:
        return None, situacao
    if destino.so_anterior and (par.informado_em is None or par.interesse_em >= par.informado_em):
        return None, f"{situacao}_pedido_mais_novo"
    return destino, situacao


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
    mudou_por: defaultdict[str, Counter[str]] = defaultdict(Counter)
    aberto_por: defaultdict[str, Counter[str]] = defaultdict(Counter)
    cnpjs = [linha.cnpj for linha in conn.execute(TRAVAR_CNPJS, {"t": tenant_id})]
    conn.execute(TRAVAR_PEDIDOS, {"t": tenant_id, "cnpjs": cnpjs})
    pares = conn.execute(TRAVAR_PARES, {"t": tenant_id, "cnpjs": cnpjs}).scalars().all()
    for par in conn.execute(CANDIDATOS, {"t": tenant_id, "pares": pares}).all():
        destino, situacao = _decidir(par)
        if destino is None:
            aberto_por[par.seguradora][situacao] += 1
            continue
        mudou[destino.status] += 1
        mudou_por[par.seguradora][situacao] += 1
        if dry_run:
            continue
        params = {
            "t": tenant_id,
            "par": par.id,
            "pedido": par.pedido_id,
            "seg": par.seguradora,
            "de": par.status,
            "para": destino.status,
            "motivo": destino.motivo,
            "texto": destino.texto,
            "obs": f"conciliar_base:{situacao}",
        }
        conn.execute(
            text("""
            UPDATE pedido_seguradoras
               SET status = CAST(:para AS status_pedido_seguradora),
                   motivo_recusa = :motivo, motivo_recusa_texto = :texto,
                   atualizado_em = clock_timestamp()
             WHERE tenant_id = :t AND id = :par
        """),
            params,
        )
        conn.execute(
            text("""
            INSERT INTO pedido_historico (tenant_id, par_id, de, para, origem, observacao)
            VALUES (:t, :par, CAST(:de AS status_pedido_seguradora),
                    CAST(:para AS status_pedido_seguradora), 'importacao', :obs)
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
        # o corretor já existe na base: só liga o pedido, sem a promoção, que abriria um item de
        # revisão por campo diferente
        if destino.status == "concluido" and par.corretor_id:
            conn.execute(
                text("""
                UPDATE pedidos_cadastro SET corretor_id = :corretor
                 WHERE tenant_id = :t AND id = :pedido
            """),
                {**params, "corretor": par.corretor_id},
            )
    return {
        "dry_run": dry_run,
        "concluidos": mudou["concluido"],
        "em_analise": mudou["em_analise"],
        "recusados": mudou["recusado"],
        "cancelados": mudou["cancelado"],
        "mudou": {seg: dict(sorted(n.items())) for seg, n in sorted(mudou_por.items())},
        "sem_mudanca": {seg: dict(sorted(n.items())) for seg, n in sorted(aberto_por.items())},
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
