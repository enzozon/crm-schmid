"""Comparação mensal das fontes de produção do Bradesco (spec 067)."""

from calendar import monthrange
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.producao import consultas as q
from app.producao import schemas as s
from app.producao.bradesco_consulta import FUSO

Fonte = Literal["consulta", "mapa", "premio_aceito"]

LEITURAS = """
SELECT id, mes, lida_em, lida_de, lida_ate, parcial, resumo
  FROM bradesco_consulta_leituras
 WHERE substituida_em IS NULL
"""

CORRETORAS_CONSULTA = """
WITH vinculos AS (
    SELECT ltrim(btrim(codigo_na_seguradora), '0') AS codigo,
           (array_agg(corretor_id))[1] AS corretor_id
      FROM vinculos_seguradora
     WHERE seguradora = 'bradesco' AND btrim(codigo_na_seguradora) ~ '^[0-9]+$'
     GROUP BY 1 HAVING count(*) = 1
), corretoras AS (
    SELECT corretor_codigo, max(corretor_nome) AS nome,
           bool_or(fora IS NOT DISTINCT FROM 'corretora') AS fora,
           coalesce(sum(liquido) FILTER (WHERE fora IS NULL), 0.00) AS total
      FROM bradesco_consulta_linhas
     WHERE leitura_id = :leitura
     GROUP BY corretor_codigo
)
SELECT v.corretor_id, c.nome, producao_chave(c.nome) AS chave, c.fora, c.total
  FROM corretoras c LEFT JOIN vinculos v ON v.codigo = c.corretor_codigo
 ORDER BY c.corretor_codigo
"""


@dataclass
class Corretora:
    fonte: Fonte
    corretor_id: UUID | None
    nome: str
    chave: str | None
    total: Decimal | None
    fora: bool = False


def hoje() -> date:
    return datetime.now(FUSO).date()


def _situacao(leitura: q.Row | None) -> s.SituacaoConsultaBradesco:
    if leitura is None:
        return "sem_leitura"
    return "parcial" if leitura["parcial"] else "inteiro"


def _consulta(leitura: q.Row | None) -> s.ConsultaFonteBradesco:
    # Resumo do gravador, após a classificação única do mês inteiro.
    campos = leitura or {}
    resumo = campos.get("resumo", {})
    return s.ConsultaFonteBradesco(
        situacao=_situacao(leitura),
        lida_em=campos.get("lida_em"),
        lida_de=campos.get("lida_de"),
        lida_ate=campos.get("lida_ate"),
        total=resumo.get("producao"),
        soma_crua=resumo.get("soma_crua"),
        frota=resumo.get("frota"),
        endosso=resumo.get("endosso"),
        corretoras_fora=resumo.get("corretoras"),
        frotas_sem_item_0=resumo.get("frotas_sem_item_0"),
    )


def _soma(valores: list[Decimal | None]) -> Decimal | None:
    presentes = [v for v in valores if v is not None]
    return sum(presentes, Decimal("0.00")) if presentes else None


def _mapa(
    db: Session, refs: s.ReferenciasProducao, mes: date
) -> tuple[s.MapaFonteBradesco, list[Corretora]]:
    corte = q.corte_mais_recente(
        [r for r in refs.mapa if r.referencia.replace(day=1) == mes],
        [r for r in refs.bi if r.referencia.replace(day=1) == mes],
    )
    if corte is None:
        return s.MapaFonteBradesco(origem=None, corte=None, total=None), []

    linhas = q.pel(db, corte.referencia, "mes", seguradora="bradesco")
    corretoras = []
    principais = []
    for grupo in q.agrupar(linhas).values():
        valores = q.principais(grupo, None)
        principais.extend(valores)
        r = valores[0]
        corretoras.append(
            Corretora(
                "mapa",
                r["corretor_id"],
                r["nome_origem"],
                r["chave_origem"],
                _soma([v["realizado"] for v in valores]),
            )
        )

    oficial = q.grupo(db, corte.referencia, "mes", None, seguradora="bradesco")
    valores_grupo = [oficial] if oficial else principais
    origem = q.fonte(valores_grupo, "realizado") or corte.fonte
    return s.MapaFonteBradesco(
        origem="bi_xlsx" if origem == "bi_xlsx" else "mapa_pdf",
        corte=corte.referencia,
        total=_soma([r["realizado"] for r in valores_grupo]),
    ), corretoras


def _casar(corretoras: list[Corretora]) -> list[list[Corretora]]:
    vinculadas: dict[UUID, list[Corretora]] = defaultdict(list)
    por_chave: dict[str, list[Corretora]] = defaultdict(list)
    soltas: list[list[Corretora]] = []
    for c in corretoras:
        if c.corretor_id is not None:
            vinculadas[c.corretor_id].append(c)
        elif not c.chave:
            soltas.append([c])
        if c.chave:
            por_chave[c.chave].append(c)

    candidatos: list[tuple[UUID, list[Corretora]]] = []
    for grupo in por_chave.values():
        livres = [c for c in grupo if c.corretor_id is None]
        ids = {c.corretor_id for c in grupo if c.corretor_id is not None}
        if len({c.fonte for c in grupo}) != len(grupo) or len(ids) > 1:
            soltas.extend([c] for c in livres)
        elif ids:
            candidatos.append((next(iter(ids)), livres))
        elif livres:
            soltas.append(livres)

    # Variações do nome de uma vinculada podem apontar para duas linhas da mesma fonte.
    ocupacao = Counter((id_, c.fonte) for id_, grupo in vinculadas.items() for c in grupo)
    ocupacao.update((id_, c.fonte) for id_, grupo in candidatos for c in grupo)
    for id_, grupo in candidatos:
        if all(ocupacao[id_, c.fonte] == 1 for c in grupo):
            vinculadas[id_].extend(grupo)
        else:
            soltas.extend([c] for c in grupo)
    return [*vinculadas.values(), *soltas]


def _motivo(
    consulta: s.ConsultaFonteBradesco, fim: date, corte: date | None
) -> s.MotivoSemDiferencaBradesco | None:
    if consulta.situacao == "sem_leitura":
        return "sem_consulta"
    if corte is None:
        return "sem_fonte"
    if consulta.situacao == "parcial" or not (consulta.lida_ate == fim == corte):
        return "periodo_diferente"
    return None


def _comparar(
    grupo: list[Corretora], mapa_comparavel: bool, premio_comparavel: bool
) -> s.CorretoraFontesBradesco:
    valores: dict[Fonte, list[Decimal | None]] = defaultdict(list)
    for c in grupo:
        valores[c.fonte].append(c.total)
    consulta, mapa, premio = (_soma(valores[k]) for k in ("consulta", "mapa", "premio_aceito"))
    fora = any(c.fora for c in grupo)
    return s.CorretoraFontesBradesco(
        nome=grupo[0].nome,
        fora=fora,
        consulta=consulta,
        mapa=mapa,
        premio_aceito=premio,
        dif_mapa=mapa - consulta
        if mapa_comparavel and not fora and mapa is not None and consulta is not None
        else None,
        dif_premio_aceito=premio - consulta
        if premio_comparavel and not fora and premio is not None and consulta is not None
        else None,
    )


def _ordenar(corretoras: list[s.CorretoraFontesBradesco], sem_leitura: bool) -> None:
    # |Mapa − Consulta|, fonte ausente conta zero; sem leitura, o valor do Mapa. Fora no fim.
    def chave(r: s.CorretoraFontesBradesco) -> tuple[bool, Decimal, str]:
        mapa = r.mapa or Decimal(0)
        peso = mapa if sem_leitura else abs(mapa - (r.consulta or Decimal(0)))
        return r.fora, -peso, r.nome.casefold()

    corretoras.sort(key=chave)


def fontes(db: Session, mes: date) -> s.FontesBradesco:
    leituras = {r["mes"]: r for r in q.linhas(db, LEITURAS)}
    refs = q.referencias(db, seguradora="bradesco")
    competencias = {r.competencia for r in refs.premio}
    meses = (
        leituras.keys() | competencias | {r.referencia.replace(day=1) for r in refs.mapa + refs.bi}
    )
    leitura = leituras.get(mes)
    consulta = _consulta(leitura)
    mapa, do_mapa = _mapa(db, refs, mes)
    da_consulta = (
        [
            Corretora("consulta", r["corretor_id"], r["nome"], r["chave"], r["total"], r["fora"])
            for r in q.linhas(db, CORRETORAS_CONSULTA, leitura=leitura["id"])
        ]
        if leitura
        else []
    )
    do_premio = (
        [
            Corretora(
                "premio_aceito",
                r["corretor_id"],
                r["nome"] or q.SEM_VINCULO,
                r["chave"],
                r["total"],
            )
            for r in q.linhas(db, "SELECT * FROM bradesco_fontes_premio(:mes)", mes=mes)
        ]
        if mes in competencias
        else []
    )
    fim = mes.replace(day=monthrange(mes.year, mes.month)[1])
    motivo_mapa = _motivo(consulta, fim, mapa.corte)
    motivo_premio = _motivo(consulta, fim, fim if mes in competencias else None)
    corretoras = [
        _comparar(g, motivo_mapa is None, motivo_premio is None)
        for g in _casar(da_consulta + do_mapa + do_premio)
    ]
    _ordenar(corretoras, consulta.situacao == "sem_leitura")
    return s.FontesBradesco(
        mes=mes,
        meses=[
            s.MesFontesBradesco(mes=m, consulta=_situacao(leituras.get(m)))
            for m in sorted(meses, reverse=True)
        ],
        consulta=consulta,
        mapa=mapa,
        premio_aceito=s.PremioAceitoFonteBradesco(
            competencia=mes if mes in competencias else None,
            total=_soma([r.total for r in do_premio]),
        ),
        sem_diferenca_mapa=motivo_mapa,
        sem_diferenca_premio_aceito=motivo_premio,
        corretoras=corretoras,
    )
