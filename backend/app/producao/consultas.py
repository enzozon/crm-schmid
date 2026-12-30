"""Consultas operacionais. A sessão do chamador aplica RLS a todas as fontes."""

from collections.abc import Callable
from datetime import date
from functools import partial
from typing import Any, NamedTuple
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.corretores.schemas import mascarar_documento
from app.producao import schemas as s
from app.producao.importadores.normalizacao import nome_normalizado, normalizar

SEM_VINCULO = "Corretora não vinculada"
PRODUTOS: tuple[s.ProdutoProducao, ...] = ("auto", "residencial", "demais_re")
Row = dict[str, Any]


def linhas(db: Session, sql: str, **params: Any) -> list[Row]:
    return [dict(row) for row in db.execute(text(sql), params).mappings()]


class Nomes(NamedTuple):
    """Nomes que a sessão pode ver (spec 042): cadastro, BI/Mapa e prêmio aceito."""

    bradesco: dict[UUID, str]  # BI mais recente; sem BI, prêmio aceito
    todos: list[tuple[UUID | None, str | None, str]]  # corretor, chave de origem, nome

    def no_bradesco(self, id: UUID | None, nome: str) -> str | None:
        """Só quando difere do nome do cadastro."""
        outro = self.bradesco.get(id) if id else None
        if outro is None or nome_normalizado(outro.strip()) == nome_normalizado(nome.strip()):
            return None
        return outro

    def achar(self, busca: str | None) -> tuple[set[UUID], set[str]] | None:
        """Corretores e chaves sem vínculo da busca, sem acento nem caixa; None = sem busca."""
        termo = normalizar(busca)
        if not termo:
            return None
        achados = [n for n in self.todos if termo in normalizar(n[2])]
        ids = {id for id, _, _ in achados if id is not None}
        # a chave do corretor achado também vale na referência em que a linha ficou sem vínculo
        chaves = {c for _, c, _ in achados if c} | {c for id, c, _ in self.todos if id in ids and c}
        return ids, chaves

    def filtro(self, busca: str | None) -> Callable[[Row], bool] | None:
        """Um filtro só para todas as referências: o Comparativo não cria "nova" nem "parou"."""
        achados = self.achar(busca)
        if achados is None:
            return None
        ids, chaves = achados
        solta = normalizar(busca) in normalizar(SEM_VINCULO)

        def passa(r: Row) -> bool:
            if r["corretor_id"] is not None:
                return r["corretor_id"] in ids
            return r["chave_origem"] in chaves if "chave_origem" in r else solta

        return passa


def nomes(db: Session, *refs: date | None) -> Nomes:
    # shortcut: nomes de BI/Mapa saem da última importação de cada mês e fonte, mais as referências
    # da tela; ler todas as diárias se um nome que só existiu no meio do mês fizer falta
    origem = linhas(
        db,
        """
        WITH usadas AS (
            (SELECT DISTINCT ON (fonte, date_trunc('month', referencia)) id, fonte, referencia
               FROM importacoes_producao_ativas WHERE fonte IN ('mapa_pdf', 'bi_xlsx')
              ORDER BY fonte, date_trunc('month', referencia), referencia DESC)
            UNION
            SELECT id, fonte, referencia FROM importacoes_producao_ativas
             WHERE fonte IN ('mapa_pdf', 'bi_xlsx') AND referencia = ANY(CAST(:refs AS date[]))
        )
        SELECT c.corretor_id, c.chave_origem, c.nome_origem,
               max(u.referencia) FILTER (WHERE u.fonte = 'bi_xlsx') AS bi
          FROM producao_corretor c JOIN usadas u ON u.id = c.importacao_id
         GROUP BY c.corretor_id, c.chave_origem, c.nome_origem
         ORDER BY bi NULLS FIRST, c.nome_origem
        """,
        refs=[r for r in refs if r],
    )
    premio = linhas(db, "SELECT corretor_id, nome FROM producao_nomes_premio()")
    cadastro = linhas(
        db,
        "SELECT id, nome, nome_fantasia, razao_social_receita, nome_fantasia_receita"
        " FROM corretores",
    )
    return Nomes(
        bradesco={r["corretor_id"]: r["nome"] for r in premio}
        | {r["corretor_id"]: r["nome_origem"] for r in origem if r["corretor_id"] and r["bi"]},
        todos=[(r["corretor_id"], r["chave_origem"], r["nome_origem"]) for r in origem]
        + [(r["corretor_id"], None, r["nome"]) for r in premio]
        + [(r["id"], None, n) for r in cadastro for c, n in r.items() if c != "id" and n],
    )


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


def corte_mais_recente(
    mapa: list[s.ReferenciaItem], bi: list[s.ReferenciaItem]
) -> s.ReferenciaItem | None:
    # No mesmo dia vale o Mapa, que vem primeiro.
    return max([*mapa, *bi], key=lambda r: r.referencia, default=None)


def referencias(db: Session, seguradora: str | None = None) -> s.ReferenciasProducao:
    ativos = linhas(
        db,
        "SELECT referencia, fonte, importado_em FROM importacoes_producao_ativas"
        " WHERE (CAST(:seguradora AS text) IS NULL OR seguradora = :seguradora)"
        " ORDER BY referencia DESC",
        seguradora=seguradora,
    )
    mapa = [s.ReferenciaItem.model_validate(r) for r in ativos if r["fonte"] == "mapa_pdf"]
    bi = [s.ReferenciaItem.model_validate(r) for r in ativos if r["fonte"] == "bi_xlsx"]
    premio = [
        s.CompetenciaItem(competencia=r["referencia"], importado_em=r["importado_em"])
        for r in ativos
        if r["fonte"] == "premio_aceito_xls"
    ]
    atual = corte_mais_recente(mapa, bi)
    return s.ReferenciasProducao(mapa=mapa, bi=bi, premio=premio, atual=atual)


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


_METRICAS = (
    "realizado",
    "objetivo",
    "pct_real_obj",
    "itens",
    "pct_cresc_itens",
    "pct_cresc_real",
)
_CHAVES = ("tenant_id", "referencia", "periodo", "produto", "identidade")
# corpo da view producao_vigente (0004 + seguradora da 0007) com a referência no primeiro CTE:
# a view calcula todas as
# importações antes de filtrar. Se a view mudar, mude aqui (tests/producao/test_consultas_repetidas)
_PEL = f"""
WITH ocorrencias AS (
    SELECT c.*, i.referencia, i.fonte, i.seguradora,
           count(*) OVER (
               PARTITION BY c.importacao_id, c.periodo, c.produto,
                            c.corretor_id, CASE WHEN c.corretor_id IS NULL THEN c.chave_origem END
           ) AS ocorrencias
      FROM producao_corretor c
      JOIN importacoes_producao_ativas i
        ON (i.tenant_id, i.id) = (c.tenant_id, c.importacao_id)
     WHERE i.fonte IN ('mapa_pdf', 'bi_xlsx') AND i.referencia = :ref
       AND (CAST(:seguradora AS text) IS NULL OR i.seguradora = :seguradora)
), ambiguas AS (
    SELECT importacao_id, chave_origem
      FROM ocorrencias
     WHERE corretor_id IS NULL
     GROUP BY importacao_id, chave_origem
    HAVING count(DISTINCT linha_origem_corretor) > 1 OR max(ocorrencias) > 1
), identificadas AS (
    SELECT o.*,
           CASE WHEN o.corretor_id IS NOT NULL THEN o.corretor_id::text
                WHEN a.chave_origem IS NOT NULL THEN
                     concat('ocorrencia:', o.fonte, ':', o.chave_origem, ':',
                            coalesce(o.linha_origem_corretor, o.linha_origem))
                ELSE 'nome:' || o.chave_origem END AS identidade
      FROM ocorrencias o LEFT JOIN ambiguas a USING (importacao_id, chave_origem)
), v AS (
    SELECT {", ".join(f"coalesce(m.{c}, b.{c}) AS {c}" for c in _CHAVES)},
           coalesce(m.corretor_id, b.corretor_id) AS corretor_id,
           coalesce(m.chave_origem, b.chave_origem) AS chave_origem,
           coalesce(m.nome_origem, b.nome_origem) AS nome_origem,
           coalesce(m.linha_origem, b.linha_origem) AS linha_origem,
           coalesce(m.linha_origem_corretor, b.linha_origem_corretor) AS linha_origem_corretor,
           coalesce(m.fonte, b.fonte)::text AS fonte,
           b.pct_obj_grupo_bi,
           {
    ", ".join(
        f"coalesce(m.{c}, b.{c}) AS {c}, CASE WHEN m.{c} IS NOT NULL THEN 'mapa_pdf'"
        f" WHEN b.{c} IS NOT NULL THEN 'bi_xlsx' END AS fonte_{c}"
        for c in _METRICAS
    )
},
           coalesce(m.seguradora, b.seguradora) AS seguradora
      FROM (SELECT * FROM identificadas WHERE fonte = 'mapa_pdf') m
      FULL JOIN (SELECT * FROM identificadas WHERE fonte = 'bi_xlsx') b
        ON {" AND ".join(f"m.{c} = b.{c}" for c in _CHAVES)}
       AND m.seguradora = b.seguradora
       AND m.ocorrencias = 1 AND b.ocorrencias = 1
       AND m.identidade NOT LIKE 'ocorrencia:%'
)
SELECT v.*, coalesce(c.nome, v.nome_origem) AS nome, c.documento
  FROM v LEFT JOIN corretores c ON (c.tenant_id, c.id) = (v.tenant_id, v.corretor_id)
 WHERE v.periodo = :periodo
 ORDER BY v.linha_origem, v.fonte, v.produto
"""


def pel(
    db: Session, ref: date | None, periodo: s.PeriodoProducao, seguradora: str | None = None
) -> list[Row]:
    return linhas(db, _PEL, ref=ref, periodo=periodo, seguradora=seguradora)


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
    seguradora: str | None = None,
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
           AND (CAST(:seguradora AS text) IS NULL OR i.seguradora = :seguradora)
           AND (NOT :somente_bi OR i.fonte = 'bi_xlsx')
         ORDER BY (i.fonte = 'mapa_pdf') DESC
        """,
        ref=ref,
        periodo=periodo,
        prod=produto or "total",
        somente_bi=somente_bi,
        seguradora=seguradora,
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
    *,
    so_quem_produziu: bool = True,
    vistos: Nomes | None = None,
    lido: tuple[date | None, date | None, bool, bool] | None = None,
    ler_pel: Callable[[date | None, s.PeriodoProducao], list[Row]] | None = None,
    premios_lidos: list[Row] | None = None,
) -> s.ListaCorretorasProducao:
    """Por padrão só quem produziu no ano da referência (spec 042, regra 3)."""
    ref, comp, tem_pel, tem_pa = lido or contexto(db, ref, comp)
    ler_pel = ler_pel or partial(pel, db)
    vistos = vistos or nomes(db, ref)
    filtro = vistos.filtro(busca)
    pels = {p: agrupar(ler_pel(ref, p)) for p in ("mes", "ano")}
    periodo_rows, anuais = pels[periodo], pels["ano"]
    premios = agrupar(pa(db) if premios_lidos is None else premios_lidos)
    base = ref or comp
    itens: list[s.LinhaCorretora] = []
    for chave in dict.fromkeys([*periodo_rows, *anuais, *premios]):
        rs = periodo_rows.get(chave, [])
        do_ano = [
            r
            for r in premios.get(chave, [])
            if base and comp and r["competencia"].year == base.year and r["competencia"] <= comp
        ]
        # o critério é o total do ano, mesmo com filtro de produto
        if so_quem_produziu and not (
            soma(principais(anuais.get(chave, []), None), "realizado") or soma(do_ano, "premio")
        ):
            continue
        met = principais(rs, produto)
        ps = filtrar_pa(premios.get(chave, []), produto)
        atuais = [r for r in ps if r["competencia"] == comp]
        r = (rs or anuais.get(chave) or atuais or premios[chave])[0]
        if filtro and not filtro(r):
            continue
        nome = r["nome"] or SEM_VINCULO
        no_pel = any(chave in grupos for grupos in pels.values())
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
                    "nome_bradesco": vistos.no_bradesco(r["corretor_id"], nome),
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
                    "premio_aceito_ano": soma(filtrar_pa(do_ano, produto), "premio"),
                    "sparkline": [valores[k] for k in sorted(valores)[-12:]],
                    "status": (
                        "nao_vinculada"
                        if r["corretor_id"] is None
                        else "fora_pel"
                        if not no_pel
                        else "sem_mes"
                        if total is None and periodo == "mes"
                        else "negativa"
                        if (total or 0) < 0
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
        "premio_aceito_ano",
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
