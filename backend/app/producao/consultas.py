"""Consultas operacionais. A sessão do chamador aplica RLS a todas as fontes."""

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.corretores.schemas import mascarar_documento
from app.producao import schemas as s

PRODUTOS: tuple[s.ProdutoProducao, ...] = ("auto", "residencial", "demais_re")
Row = dict[str, Any]


def linhas(db: Session, sql: str, **params: Any) -> list[Row]:
    return [dict(row) for row in db.execute(text(sql), params).mappings()]


def corretor(db: Session, id: UUID) -> Row:
    # spec 007: produção por carteira, mesmo com corretores lidos por todo interno (spec 011)
    encontrados = linhas(
        db,
        "SELECT id, nome, documento FROM corretores WHERE id = :id"
        " AND (app_current_papel() IN ('gestor', 'administrativo')"
        " OR responsavel_id = app_current_usuario())",
        id=id,
    )
    if not encontrados:
        raise HTTPException(404, "Corretor não encontrado")
    return encontrados[0]


def referencias(db: Session) -> s.ReferenciasProducao:
    ativos = linhas(
        db,
        "SELECT referencia, fonte, importado_em FROM importacoes_producao_ativas"
        " ORDER BY referencia DESC",
    )
    mapa = [s.ReferenciaItem.model_validate(r) for r in ativos if r["fonte"] == "mapa_pdf"]
    bi = [s.ReferenciaItem.model_validate(r) for r in ativos if r["fonte"] == "bi_xlsx"]
    premio = [
        s.CompetenciaItem(competencia=r["referencia"], importado_em=r["importado_em"])
        for r in ativos
        if r["fonte"] == "premio_aceito_xls"
    ]
    return s.ReferenciasProducao(
        mapa=mapa, bi=bi, premio=premio, atual=next(iter(mapa or bi), None)
    )


def contexto(
    db: Session,
    referencia: date | None,
    competencia: date | None,
) -> tuple[date | None, date | None, bool, bool]:
    refs = referencias(db)
    ref = referencia or (refs.atual.referencia if refs.atual else None)
    comp = competencia or (refs.premio[0].competencia if refs.premio else None)
    return (
        ref,
        comp,
        any(r.referencia == ref for r in refs.mapa + refs.bi),
        any(r.competencia == comp for r in refs.premio),
    )


def importacoes_da_chave(db: Session, chave: str, corretor: UUID) -> list[Row]:
    """Importações ativas do Bradesco que o vínculo da chave alcança, com as linhas sem corretor e
    as de outro. Chave repetida na importação fica de fora: é escolhida por ocorrência."""
    return linhas(
        db,
        """
        SELECT c.importacao_id, count(*) FILTER (WHERE c.corretor_id IS NULL) AS livres,
               count(*) FILTER (WHERE c.corretor_id <> :corretor) AS outros
          FROM producao_corretor c
          JOIN importacoes_producao i ON (i.tenant_id, i.id) = (c.tenant_id, c.importacao_id)
         WHERE c.tenant_id = app_current_tenant() AND c.chave_origem = :chave
           AND i.situacao = 'ativo' AND i.seguradora = 'bradesco'
         GROUP BY c.importacao_id
        HAVING count(*) = count(DISTINCT (c.produto, c.periodo))
        """,
        chave=chave,
        corretor=corretor,
    )


def pel(db: Session, ref: date | None, periodo: s.PeriodoProducao) -> list[Row]:
    return linhas(
        db,
        """
        SELECT v.*, coalesce(c.nome, v.nome_origem) AS nome, c.documento
          FROM producao_vigente v LEFT JOIN corretores c
            ON (c.tenant_id, c.id) = (v.tenant_id, v.corretor_id)
         WHERE v.referencia = :ref AND v.periodo = :periodo
         ORDER BY v.linha_origem, v.fonte, v.produto
        """,
        ref=ref,
        periodo=periodo,
    )


def pel_bi(db: Session, ref: date, periodo: s.PeriodoProducao) -> list[Row]:
    """Linhas só do BI ativo na referência (sem o Mapa da mesma data), com a identidade da
    producao_vigente (issue #93: a âncora da última % oficial é sempre um BI)."""
    return linhas(
        db,
        """
        WITH o AS (
            SELECT c.*, count(*) OVER (
                       PARTITION BY c.periodo, c.produto, c.corretor_id,
                                    CASE WHEN c.corretor_id IS NULL THEN c.chave_origem END
                   ) AS ocorrencias
              FROM producao_corretor c
              JOIN importacoes_producao_ativas i
                ON (i.tenant_id, i.id) = (c.tenant_id, c.importacao_id)
             WHERE i.fonte = 'bi_xlsx' AND i.referencia = :ref
        ), ambiguas AS (
            SELECT chave_origem FROM o WHERE corretor_id IS NULL GROUP BY chave_origem
            HAVING count(DISTINCT linha_origem_corretor) > 1 OR max(ocorrencias) > 1
        )
        SELECT o.*, coalesce(c.nome, o.nome_origem) AS nome, c.documento,
               CASE WHEN o.corretor_id IS NOT NULL THEN o.corretor_id::text
                    WHEN a.chave_origem IS NOT NULL THEN
                         concat('ocorrencia:bi_xlsx:', o.chave_origem, ':',
                                coalesce(o.linha_origem_corretor, o.linha_origem))
                    ELSE 'nome:' || o.chave_origem END AS identidade
          FROM o LEFT JOIN ambiguas a USING (chave_origem)
          LEFT JOIN corretores c ON (c.tenant_id, c.id) = (o.tenant_id, o.corretor_id)
         WHERE o.periodo = :periodo
         ORDER BY o.linha_origem, o.produto
        """,
        ref=ref,
        periodo=periodo,
    )


def pa(db: Session) -> list[Row]:
    return linhas(
        db,
        """
        SELECT p.*, c.nome, c.documento
          FROM premio_aceito_corretor p
          JOIN importacoes_producao_ativas i
            ON (i.tenant_id, i.id) = (p.tenant_id, p.importacao_id)
          LEFT JOIN corretores c ON (c.tenant_id, c.id) = (p.tenant_id, p.corretor_id)
         ORDER BY p.competencia, p.linha
        """,
    )


GRUPO_METRICAS = (
    "realizado",
    "objetivo",
    "itens",
    "pct_real_obj",
    "pct_cresc_real",
    "pct_cresc_itens",
)


def grupo(
    db: Session,
    ref: date | None,
    periodo: s.PeriodoProducao,
    produto: s.ProdutoProducao | None,
    somente_bi: bool = False,
) -> Row | None:
    """Total publicado do grupo; por métrica, Mapa antes de BI (spec 007)."""
    if ref is None:
        return None
    rows = linhas(
        db,
        """
        SELECT g.*, i.fonte::text AS fonte
          FROM producao_grupo g
          JOIN importacoes_producao i ON (i.tenant_id, i.id) = (g.tenant_id, g.importacao_id)
         WHERE i.situacao = 'ativo' AND i.referencia = :ref AND g.periodo = :periodo
           AND g.produto = :prod AND i.fonte IN ('mapa_pdf', 'bi_xlsx')
           AND (NOT :somente_bi OR i.fonte = 'bi_xlsx')
         ORDER BY (i.fonte = 'mapa_pdf') DESC
        """,
        ref=ref,
        periodo=periodo,
        prod=produto or "total",
        somente_bi=somente_bi,
    )
    if not rows:
        return None
    meta: Row = {}
    for campo in GRUPO_METRICAS:
        oficial = next((g for g in rows if g[campo] is not None), None)
        meta[campo] = oficial[campo] if oficial else None
        meta[f"fonte_{campo}"] = oficial["fonte"] if oficial else None
    return meta


def identidade(row: Row) -> tuple[Any, ...]:
    if row["corretor_id"] is not None:
        return (row["corretor_id"],)
    if "identidade" in row:
        return (None, row["identidade"])
    return (None, row["documento_corretor"] or "")


def soma(rows: list[Row], campo: str) -> float | None:
    valores = [r[campo] for r in rows if r[campo] is not None]
    return float(sum(valores)) if valores else None


def fonte(rows: list[Row], campo: str) -> Any:
    fontes = {r.get(f"fonte_{campo}") for r in rows if r[campo] is not None}
    return next(iter(fontes)) if len(fontes) == 1 else None


def principais(rows: list[Row], produto: s.ProdutoProducao | None) -> list[Row]:
    selecionadas = [r for r in rows if r["produto"] == (produto or "total")]
    return selecionadas or ([] if produto else rows)


def agrupar(rows: list[Row]) -> dict[tuple[Any, ...], list[Row]]:
    grupos: dict[tuple[Any, ...], list[Row]] = {}
    for row in rows:
        grupos.setdefault(identidade(row), []).append(row)
    return grupos


def filtrar_pa(rows: list[Row], produto: s.ProdutoProducao | None) -> list[Row]:
    return [r for r in rows if not produto or r["produto"] == produto]


def tabela(
    db: Session,
    ref: date | None,
    comp: date | None,
    periodo: s.PeriodoProducao,
    produto: s.ProdutoProducao | None,
    busca: str | None,
    ordem: str,
) -> s.ListaCorretorasProducao:
    ref, comp, tem_pel, tem_pa = contexto(db, ref, comp)
    periodo_rows = agrupar(pel(db, ref, periodo))
    premios = agrupar(filtrar_pa(pa(db), produto))
    itens: list[s.LinhaCorretora] = []
    for chave in dict.fromkeys([*periodo_rows, *premios]):
        rs = periodo_rows.get(chave, [])
        ps = premios.get(chave, [])
        atuais = [r for r in ps if r["competencia"] == comp]
        if not (rs or atuais):
            continue
        met = principais(rs, produto)
        if produto and not (met or atuais):
            continue
        r = (rs or atuais)[0]
        nome = r["nome"] or "Corretora não vinculada"
        if busca and busca.strip().casefold() not in nome.casefold():
            continue
        total = soma(met, "realizado")
        valores: dict[str, float] = {}
        for premio in ps:
            data = premio["competencia"]
            if comp is not None and data > comp:
                continue
            mes = data.isoformat()
            valores[mes] = valores.get(mes, 0) + float(premio["premio"])
        fontes = {
            campo: f
            for campo in (
                "realizado",
                "objetivo",
                "itens",
                "pct_real_obj",
                "pct_cresc_itens",
                "pct_cresc_real",
            )
            if (f := fonte(met, campo)) is not None
        }
        if len(met) == 1 and met[0]["pct_obj_grupo_bi"] is not None:
            fontes["pct_obj_grupo_bi"] = "bi_xlsx"
        itens.append(
            s.LinhaCorretora.model_validate(
                {
                    "corretor_id": r["corretor_id"],
                    "nome": nome,
                    "chave_origem": r.get("chave_origem", "pa:" + str(r.get("linha", ""))),
                    "documento_mascarado": mascarar_documento(r["documento"])
                    if r["documento"]
                    else None,
                    "vinculado": r["corretor_id"] is not None,
                    "tem_pel": bool(met),
                    **{
                        p: soma([m for m in rs if m["produto"] == p], "realizado") for p in PRODUTOS
                    },
                    "total": total,
                    "itens": soma(met, "itens"),
                    "pct_real_obj": met[0]["pct_real_obj"] if len(met) == 1 else None,
                    "pct_obj_grupo_bi": met[0]["pct_obj_grupo_bi"] if len(met) == 1 else None,
                    "fonte_pel": fontes.get("realizado"),
                    "fontes": fontes,
                    "premio_aceito": soma(atuais, "premio"),
                    "sparkline": [valores[k] for k in sorted(valores)[-12:]],
                    "status": (
                        "nao_vinculada"
                        if r["corretor_id"] is None
                        else "fora_pel"
                        if total is None
                        else "negativa"
                        if total < 0
                        else "normal"
                    ),
                }
            )
        )
    usa_pct_grupo_bi = not any(i.pct_real_obj is not None for i in itens) and any(
        i.pct_obj_grupo_bi is not None for i in itens
    )
    campo, _, sentido = ordem.partition(":")
    if campo == "pct_obj":
        campo = "pct_obj_grupo_bi" if usa_pct_grupo_bi else "pct_real_obj"
    if campo not in {
        "nome",
        "auto",
        "residencial",
        "demais_re",
        "total",
        "itens",
        "pct_real_obj",
        "pct_obj_grupo_bi",
        "premio_aceito",
        "status",
    } or sentido not in {"asc", "desc"}:
        raise HTTPException(422, "Ordenação inválida")
    itens.sort(key=lambda i: (i.nome.casefold(), str(i.corretor_id), i.chave_origem))
    presentes = [i for i in itens if getattr(i, campo) is not None]
    presentes.sort(
        key=lambda i: i.nome.casefold() if campo == "nome" else getattr(i, campo),
        reverse=sentido == "desc",
    )
    itens = presentes + [i for i in itens if getattr(i, campo) is None]
    return s.ListaCorretorasProducao(
        itens=itens,
        total=len(itens),
        referencia=ref,
        competencia_pa=comp,
        periodo=periodo,
        tem_pel=tem_pel,
        tem_pa=tem_pa,
        usa_pct_grupo_bi=usa_pct_grupo_bi,
    )
