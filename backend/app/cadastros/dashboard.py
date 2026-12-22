"""Agregados do cadastro sob RLS (spec 017k)."""

import os
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.cadastros import schemas as s
from app.ia.extracao import TETO_PADRAO
from app.producao.consultas import linhas

FUSO = ZoneInfo("America/Sao_Paulo")

UTM = """
SELECT tipo,
       coalesce(utm_source, 'direto') AS utm_source,
       sum(total)::bigint AS total
FROM eventos_portal
WHERE tenant_id = app_current_tenant()
  AND dia BETWEEN :de AND :ate
GROUP BY tipo, coalesce(utm_source, 'direto')
ORDER BY tipo, total DESC, utm_source
"""

DIAS = """
SELECT dia,
       coalesce(sum(total) FILTER (WHERE tipo = 'abriu_landing'), 0)::bigint AS abriu_landing,
       coalesce(sum(total) FILTER (WHERE tipo = 'comecou_cadastro'), 0)::bigint AS comecou_cadastro,
       coalesce(sum(total) FILTER (WHERE tipo = 'enviou_cadastro'), 0)::bigint AS enviou_cadastro
FROM eventos_portal
WHERE tenant_id = app_current_tenant()
  AND dia BETWEEN :de AND :ate
GROUP BY dia
ORDER BY dia
"""

PEDIDOS = """
SELECT count(*)::bigint AS total,
       count(*) FILTER (WHERE duplicado_de IS NULL)::bigint AS novos,
       count(*) FILTER (WHERE duplicado_de IS NOT NULL)::bigint AS duplicados
FROM pedidos_cadastro
WHERE tenant_id = app_current_tenant()
  AND (criado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :de AND :ate
  AND (CAST(:origem AS text) IS NULL OR origem = :origem)
  AND (CAST(:seguradora AS text) IS NULL OR EXISTS (
        SELECT 1 FROM pedido_seguradoras ps
        WHERE ps.pedido_id = pedidos_cadastro.id AND ps.seguradora = :seguradora))
"""

STATUS = """
SELECT s.seguradora,
       s.status,
       count(*)::bigint AS total
FROM pedido_seguradoras s
JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
WHERE s.tenant_id = app_current_tenant()
  AND (p.criado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :de AND :ate
  AND (CAST(:seguradora AS text) IS NULL OR s.seguradora = :seguradora)
  AND (CAST(:origem AS text) IS NULL OR p.origem = :origem)
GROUP BY s.seguradora, s.status
ORDER BY s.seguradora, s.status
"""

ENVIO = """
WITH primeiro_envio AS (
    SELECT h.tenant_id, h.par_id, min(h.criado_em) AS enviado_em
    FROM pedido_historico h
    WHERE h.tenant_id = app_current_tenant()
      AND h.para = 'enviado'
      AND h.origem <> 'importacao'  -- carga histórica da F6 não é envio medido
      AND h.de IS DISTINCT FROM 'enviado'  -- avisos (de = para = enviado) não são envio
    GROUP BY h.tenant_id, h.par_id
),
duracoes AS (
    SELECT s.seguradora,
           extract(epoch FROM (e.enviado_em - s.criado_em)) / 3600.0 AS horas
    FROM pedido_seguradoras s
    JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
    JOIN primeiro_envio e ON (e.tenant_id, e.par_id) = (s.tenant_id, s.id)
    WHERE s.tenant_id = app_current_tenant()
      AND e.enviado_em >= s.criado_em
      AND (e.enviado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :de AND :ate
      AND (CAST(:seguradora AS text) IS NULL OR s.seguradora = :seguradora)
      AND (CAST(:origem AS text) IS NULL OR p.origem = :origem)
)
SELECT seguradora,
       count(*)::bigint AS amostra,
       round(avg(horas)::numeric, 2) AS media_horas,
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY horas))::numeric, 2) AS mediana_horas,
       round((percentile_cont(0.9) WITHIN GROUP (ORDER BY horas))::numeric, 2) AS p90_horas
FROM duracoes
GROUP BY ROLLUP (seguradora)
ORDER BY seguradora NULLS FIRST
"""

ETAPAS = """
WITH transicoes AS (
    SELECT h.par_id,
           h.para AS etapa,
           h.criado_em AS entrou_em,
           lead(h.criado_em) OVER (PARTITION BY h.par_id ORDER BY h.id) AS saiu_em
    FROM pedido_historico h
    JOIN pedido_seguradoras s ON (s.tenant_id, s.id) = (h.tenant_id, h.par_id)
    JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
    WHERE h.tenant_id = app_current_tenant()
      AND (h.de IS DISTINCT FROM h.para)
      AND (s.criado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :de AND :ate
      AND (CAST(:seguradora AS text) IS NULL OR s.seguradora = :seguradora)
      AND (CAST(:origem AS text) IS NULL OR p.origem = :origem)
)
SELECT etapa,
       count(*)::bigint AS amostra,
       round(avg(extract(epoch FROM (saiu_em - entrou_em)) / 3600.0)::numeric, 2) AS media_horas,
       round((percentile_cont(0.5) WITHIN GROUP (
           ORDER BY extract(epoch FROM (saiu_em - entrou_em)) / 3600.0
       ))::numeric, 2) AS mediana_horas
FROM transicoes
WHERE saiu_em IS NOT NULL
  AND etapa NOT IN ('concluido', 'recusado', 'cancelado')
GROUP BY etapa
ORDER BY etapa
"""

PARADOS = """
SELECT s.status,
       s.seguradora,
       count(*)::bigint AS total,
       min(m.ultima_mudanca) AS mais_antigo_em
FROM pedido_seguradoras s
JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
CROSS JOIN LATERAL (
    SELECT coalesce(
        (
            SELECT max(h.criado_em)
            FROM pedido_historico h
            WHERE (h.tenant_id, h.par_id) = (s.tenant_id, s.id)
              AND h.de IS DISTINCT FROM h.para
              AND (p.origem <> 'importado' OR h.origem <> 'importacao')
        ),
        CASE WHEN p.origem = 'importado' THEN p.criado_em ELSE s.criado_em END
    ) AS ultima_mudanca
) m
WHERE s.tenant_id = app_current_tenant()
  AND s.status NOT IN ('concluido', 'recusado', 'cancelado')
  AND m.ultima_mudanca <= now() - interval '30 days'
  AND (CAST(:seguradora AS text) IS NULL OR s.seguradora = :seguradora)
  AND (CAST(:origem AS text) IS NULL OR p.origem = :origem)
GROUP BY s.status, s.seguradora
ORDER BY total DESC, s.status, s.seguradora
"""

DOCUMENTOS = """
SELECT s.seguradora,
       count(DISTINCT s.id) FILTER (
           WHERE s.status = 'documentacao_incompleta'
       )::bigint AS pares_doc_incompleta,
       count(DISTINCT d.id) FILTER (
           WHERE d.situacao = 'recusado'
       )::bigint AS docs_recusados,
       count(DISTINCT d.id) FILTER (
           WHERE d.situacao = 'quarentena'
       )::bigint AS docs_quarentena
FROM pedido_seguradoras s
JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
LEFT JOIN pedido_documentos d
  ON (d.tenant_id, d.pedido_id) = (s.tenant_id, s.pedido_id)
WHERE s.tenant_id = app_current_tenant()
  AND s.status NOT IN ('concluido', 'recusado', 'cancelado')
  AND (CAST(:seguradora AS text) IS NULL OR s.seguradora = :seguradora)
  AND (CAST(:origem AS text) IS NULL OR p.origem = :origem)
GROUP BY s.seguradora
ORDER BY s.seguradora
"""

RECUSAS = """
SELECT coalesce(s.motivo_recusa, 'nao_informado') AS motivo,
       s.seguradora,
       count(*)::bigint AS total
FROM pedido_seguradoras s
JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (s.tenant_id, s.pedido_id)
JOIN LATERAL (
    SELECT max(h.criado_em) AS criado_em
    FROM pedido_historico h
    WHERE (h.tenant_id, h.par_id) = (s.tenant_id, s.id)
      AND h.para = 'recusado'
      AND h.de IS DISTINCT FROM h.para  -- avisos mantêm o status
) recusa ON true
WHERE s.tenant_id = app_current_tenant()
  AND s.status = 'recusado'
  AND (recusa.criado_em AT TIME ZONE 'America/Sao_Paulo')::date BETWEEN :de AND :ate
  AND (CAST(:seguradora AS text) IS NULL OR s.seguradora = :seguradora)
  AND (CAST(:origem AS text) IS NULL OR p.origem = :origem)
GROUP BY coalesce(s.motivo_recusa, 'nao_informado'), s.seguradora
ORDER BY total DESC, motivo, s.seguradora
"""

SEM_PRODUCAO = """
SELECT c.tenant_id, c.id
  FROM corretores c
 WHERE c.tenant_id = app_current_tenant()
   AND c.anonimizado_em IS NULL
   AND c.fim_parceria_em IS NULL
   AND EXISTS (
       SELECT 1 FROM pedidos_cadastro p
       JOIN pedido_seguradoras s ON (s.tenant_id, s.pedido_id) = (p.tenant_id, p.id)
       WHERE (p.tenant_id, p.corretor_id) = (c.tenant_id, c.id) AND s.status = 'concluido'
         -- só há produção importada do Bradesco; outra seguradora apareceria sempre como parada
         AND s.seguradora = 'bradesco'
         AND (CAST(:seguradora AS text) IS NULL OR s.seguradora = :seguradora)
         AND (CAST(:origem AS text) IS NULL OR p.origem = :origem)
   )
   AND NOT EXISTS (
       SELECT 1 FROM premio_aceito_corretor v
       JOIN importacoes_producao_ativas i
         ON (i.tenant_id, i.id) = (v.tenant_id, v.importacao_id)
       WHERE (v.tenant_id, v.corretor_id) = (c.tenant_id, c.id) AND v.apolices > 0
         AND v.competencia <= :hoje
         AND v.competencia + interval '1 month' > CAST(:hoje AS date) - 30
   )
"""


def hoje() -> date:
    return datetime.now(FUSO).date()


def _taxa(numerador: int, denominador: int) -> float | None:
    return numerador / denominador if denominador else None


def _funil(db: Session, filtros: s.FiltrosDashboard) -> s.FunilPortal:
    periodo = {"de": filtros.de, "ate": filtros.ate}
    por_utm = linhas(db, UTM, **periodo)
    totais = dict.fromkeys(s.TotaisFunil.model_fields, 0)
    for linha in por_utm:
        totais[linha["tipo"]] += linha["total"]
    abriu = totais["abriu_landing"]
    iniciou = totais["comecou_cadastro"]
    enviou = totais["enviou_cadastro"]
    return s.FunilPortal.model_validate(
        {
            "totais": totais,
            "taxas": {
                "inicio_sobre_landing": _taxa(iniciou, abriu),
                "envio_sobre_inicio": _taxa(enviou, iniciou),
                "envio_sobre_landing": _taxa(enviou, abriu),
            },
            "por_utm": por_utm,
            "por_dia": linhas(db, DIAS, **periodo),
        }
    )


def consultar(db: Session, filtros: s.FiltrosDashboard, papel: str) -> s.DashboardCadastro:
    params: dict[str, Any] = filtros.model_dump()
    if filtros.origem == "todos":
        params["origem"] = None
    geral, *por_seguradora = linhas(db, ENVIO, **params)
    parados = linhas(db, PARADOS, **params)
    custo_ia = None
    if papel == "gestor":
        custo_ia = db.execute(
            text("SELECT cadastro_dashboard_ia(:de, :ate, :teto)"),
            {
                "de": filtros.de,
                "ate": filtros.ate,
                "teto": Decimal(os.environ.get("IA_TETO_MENSAL_USD") or TETO_PADRAO),
            },
        ).scalar_one()
    return s.DashboardCadastro.model_validate(
        {
            "filtros": filtros,
            "funil_portal": _funil(db, filtros),
            "pedidos": linhas(db, PEDIDOS, **params)[0],
            "por_status_seguradora": linhas(db, STATUS, **params),
            "tempo_ate_envio": {"geral": geral, "por_seguradora": por_seguradora},
            "tempo_por_etapa": linhas(db, ETAPAS, **params),
            "parados": {"total": sum(linha["total"] for linha in parados), "itens": parados},
            "corretoras_sem_producao": linhas(
                db, f"SELECT count(*) AS total FROM ({SEM_PRODUCAO}) c", hoje=hoje(), **params
            )[0],
            "motivos_recusa": linhas(db, RECUSAS, **params),
            "pendencias_documento": linhas(db, DOCUMENTOS, **params)
            if papel != "comercial"
            else None,
            "custo_ia": custo_ia,
        }
    )
