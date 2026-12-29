"""Prévia, publicação e leitura de totais mensais da MAPFRE."""

import hashlib
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Annotated, Any, NamedTuple
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.deps import DbDep
from app.logs import mascarar
from app.mapfre_producao import schemas as s
from app.mapfre_producao.arquivo import (
    ArquivoMapfre,
    GestorDep,
    contrato_envio,
    receber_previa,
    receber_publicacao,
)
from app.producao.importadores.modelos import ErroImportacao
from app.producao.importadores.normalizacao import normalizar
from app.producao.mapfre_relatorio import RelatorioMapfre, ler, sugerir_mes

router = APIRouter(prefix="/mapfre")
FUSO = ZoneInfo("America/Sao_Paulo")
CONFLITO = "O arquivo ou o relatório vigente mudou. Faça uma nova prévia."
VIGENTES = "tenant_id = :t AND substituido_em IS NULL"


class Corretora(NamedTuple):
    id: UUID
    nome: str


def _sem_zeros(codigo: str) -> str:
    return (codigo.lstrip("0") or "0") if codigo.isascii() and codigo.isdecimal() else codigo


def _ligacoes(db: Session, tenant: UUID, codigos: set[str]) -> dict[str, Corretora]:
    if not codigos:
        return {}

    vinculos: dict[str, set[Corretora]] = defaultdict(set)
    aliases: dict[str, set[Corretora]] = defaultdict(set)
    sem_zeros: dict[str, set[Corretora]] = defaultdict(set)
    for r in db.execute(
        text("""
            WITH candidatos AS (
                SELECT corretor_id, codigo_na_seguradora AS codigo, true AS vinculo
                FROM vinculos_seguradora WHERE tenant_id = :t AND seguradora = 'mapfre'
                UNION ALL
                SELECT corretor_id, codigo, false AS vinculo FROM aliases_seguradora
                WHERE tenant_id = :t AND seguradora = 'mapfre'
                    AND status_revisao IN ('auto', 'aprovado')
            )
            SELECT a.codigo, a.vinculo, c.id, c.nome FROM candidatos a
            JOIN corretores c ON c.tenant_id = :t AND c.id = a.corretor_id
            WHERE c.anonimizado_em IS NULL AND a.codigo NOT LIKE 'nome-%'
        """),
        {"t": tenant},
    ):
        corretora = Corretora(r.id, mascarar(r.nome))
        (vinculos if r.vinculo else aliases)[r.codigo].add(corretora)
        sem_zeros[_sem_zeros(r.codigo)].add(corretora)

    ligacoes = {}
    for codigo in codigos:
        candidatos = (
            vinculos.get(codigo) or aliases.get(codigo) or sem_zeros.get(_sem_zeros(codigo))
        )
        if candidatos and len(candidatos) == 1:
            ligacoes[codigo] = next(iter(candidatos))
    return ligacoes


def _hoje() -> date:
    return datetime.now(FUSO).date()


def _meses(inicio: date, fim: date) -> list[date]:
    return [
        date(i // 12, i % 12 + 1, 1)
        for i in range(inicio.year * 12 + inicio.month - 1, fim.year * 12 + fim.month)
    ]


def _ultimo_encerrado() -> date:
    return (_hoje().replace(day=1) - timedelta(days=1)).replace(day=1)


def _primeiro_faltante(db: Session, tenant: UUID) -> date:
    meses: set[date] = set(
        db.execute(
            text(f"SELECT mes FROM mapfre_relatorios WHERE {VIGENTES}"), {"t": tenant}
        ).scalars()
    )
    encerrado = _ultimo_encerrado()
    if not meses:
        return encerrado
    return next(
        (m for m in _meses(min(meses), encerrado) if m not in meses), _hoje().replace(day=1)
    )


def _ler(arquivo: ArquivoMapfre, mes: date) -> RelatorioMapfre:
    try:
        relatorio = ler(arquivo.dados, arquivo.nome, mes)
    except ErroImportacao as erro:
        raise HTTPException(422, str(erro)) from None
    # Impede overflow no banco também quando cada lançamento cabe em bigint.
    if any(
        not -(2**63) <= v < 2**63
        for v in (relatorio.total_centavos, *(x.centavos for x in relatorio.totais_por_codigo))
    ):
        raise HTTPException(422, "O total da coluna $ Premio Emitido Líquido excede o limite.")
    return relatorio


def _avisos(db: Session, tenant: UUID, relatorio: RelatorioMapfre) -> list[str]:
    avisos = list(relatorio.avisos)
    codigos = {t.codigo for t in relatorio.totais_por_codigo}
    if len({_sem_zeros(c) for c in codigos}) < len(codigos):
        avisos.append("Há códigos que só diferem nos zeros à esquerda. As linhas ficam separadas.")
    anteriores = {
        r.corretor_codigo: r.corretor_nome
        for r in db.execute(
            text("""
                SELECT DISTINCT ON (l.corretor_codigo) l.corretor_codigo, l.corretor_nome
                FROM mapfre_totais l JOIN mapfre_relatorios r
                    ON (r.tenant_id, r.id) = (l.tenant_id, l.relatorio_id)
                WHERE l.tenant_id = :t AND l.corretor_codigo = ANY(:codigos)
                ORDER BY l.corretor_codigo, r.publicado_em DESC, r.id DESC
            """),
            {"t": tenant, "codigos": list(codigos)},
        )
    }
    mudaram = sum(
        t.codigo in anteriores and normalizar(anteriores[t.codigo]) != normalizar(mascarar(t.nome))
        for t in relatorio.totais_por_codigo
    )
    if mudaram:
        avisos.append(f"Nome do corretor diferente da última publicação em {mudaram} código(s).")
    return avisos


ERROS_ENVIO: dict[int | str, dict[str, Any]] = {
    403: {"description": "Sem permissão"},
    413: {"description": "Arquivo acima de 20 MB"},
    422: {"description": "Relatório ou formulário inválido"},
}


@router.post("/previa", openapi_extra=contrato_envio(publicar=False), responses=ERROS_ENVIO)
def previa(
    db: DbDep, usuario: GestorDep, arquivo: Annotated[ArquivoMapfre, Depends(receber_previa)]
) -> s.PreviaMapfre:
    tenant = usuario.tenant_id
    mes = arquivo.mes or sugerir_mes(arquivo.nome) or _primeiro_faltante(db, tenant)
    relatorio = _ler(arquivo, mes)
    atual = db.execute(
        text(f"SELECT id, total_centavos FROM mapfre_relatorios WHERE {VIGENTES} AND mes = :mes"),
        {"t": tenant, "mes": mes},
    ).one_or_none()
    ligacoes = _ligacoes(db, tenant, {x.codigo for x in relatorio.totais_por_codigo})
    return s.PreviaMapfre(
        mes=mes,
        total_centavos=relatorio.total_centavos,
        lancamentos=relatorio.lancamentos,
        linhas=[
            s.LinhaPreviaMapfre(
                codigo=x.codigo,
                nome=mascarar(x.nome),
                lancamentos=x.lancamentos,
                valor_centavos=x.centavos,
                corretor_id=ligacoes[x.codigo].id if x.codigo in ligacoes else None,
            )
            for x in relatorio.totais_por_codigo
        ],
        conferencias=relatorio.conferencias,
        avisos=_avisos(db, tenant, relatorio),
        sha256=relatorio.sha256,
        substitui=atual.id if atual else None,
        total_atual_centavos=atual.total_centavos if atual else None,
        diferenca_centavos=relatorio.total_centavos - atual.total_centavos if atual else None,
    )


@router.post(
    "/relatorios",
    openapi_extra=contrato_envio(publicar=True),
    responses=ERROS_ENVIO | {409: {"description": "Prévia desatualizada"}},
)
def publicar(
    db: DbDep, usuario: GestorDep, arquivo: Annotated[ArquivoMapfre, Depends(receber_publicacao)]
) -> s.PublicacaoMapfre:
    if hashlib.sha256(arquivo.dados).hexdigest() != arquivo.sha256:
        raise HTTPException(409, CONFLITO)
    assert arquivo.mes is not None  # validado no multipart de publicação
    mes = arquivo.mes
    relatorio = _ler(arquivo, mes)
    tenant = usuario.tenant_id
    params = {"t": tenant, "mes": mes}
    # O lock também cobre o mês sem linha vigente. Após esperar, a requisição relê o id.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:chave, 0))"),
        {"chave": f"mapfre_relatorios:{tenant}:{mes}"},
    )
    atual = db.execute(
        text(f"SELECT id, lancamentos FROM mapfre_relatorios WHERE {VIGENTES} AND mes = :mes"),
        params,
    ).one_or_none()
    if (atual.id if atual else None) != arquivo.substitui:
        raise HTTPException(409, CONFLITO)

    if atual:
        anteriores = {
            r.corretor_codigo: r.valor_centavos
            for r in db.execute(
                text(
                    "SELECT corretor_codigo, valor_centavos FROM mapfre_totais"
                    " WHERE tenant_id = :t AND relatorio_id = :r"
                ),
                {"t": tenant, "r": atual.id},
            )
        }
        if anteriores == {x.codigo: x.centavos for x in relatorio.totais_por_codigo}:
            return s.PublicacaoMapfre(
                mes=mes,
                relatorio_id=atual.id,
                status="ja_publicado",
                total_centavos=relatorio.total_centavos,
                lancamentos=atual.lancamentos,
            )
        db.execute(
            text(
                "UPDATE mapfre_relatorios SET substituido_em = clock_timestamp()"
                " WHERE tenant_id = :t AND id = :r"
            ),
            {"t": tenant, "r": atual.id},
        )

    relatorio_id = db.execute(
        text("""
            INSERT INTO mapfre_relatorios
                (tenant_id, mes, sha256, lancamentos, total_centavos, publicado_por)
            VALUES (:t, :mes, :sha256, :lancamentos, :total, :usuario)
            RETURNING id
        """),
        params
        | {
            "sha256": relatorio.sha256,
            "lancamentos": relatorio.lancamentos,
            "total": relatorio.total_centavos,
            "usuario": usuario.id,
        },
    ).scalar_one()
    db.execute(
        text("""
            INSERT INTO mapfre_totais
                (tenant_id, relatorio_id, corretor_codigo, corretor_nome,
                 lancamentos, valor_centavos)
            VALUES (:t, :r, :codigo, :nome, :lancamentos, :valor)
        """),
        [
            {
                "t": tenant,
                "r": relatorio_id,
                "codigo": x.codigo,
                "nome": mascarar(x.nome),
                "lancamentos": x.lancamentos,
                "valor": x.centavos,
            }
            for x in relatorio.totais_por_codigo
        ],
    )
    return s.PublicacaoMapfre(
        mes=mes,
        relatorio_id=relatorio_id,
        status="publicado",
        total_centavos=relatorio.total_centavos,
        lancamentos=relatorio.lancamentos,
    )


@router.get("", responses={403: {"description": "Sem permissão"}})
def consultar(
    db: DbDep, usuario: GestorDep, ano: Annotated[int, Query(ge=1, le=9998)]
) -> s.ProducaoMapfre:
    tenant = usuario.tenant_id
    linhas = db.execute(
        text("""
            SELECT r.mes, r.total_centavos, r.lancamentos, l.corretor_codigo, l.corretor_nome,
                l.lancamentos AS lancamentos_codigo, l.valor_centavos
            FROM mapfre_relatorios r JOIN mapfre_totais l
                ON (l.tenant_id, l.relatorio_id) = (r.tenant_id, r.id)
            WHERE r.tenant_id = :t AND r.substituido_em IS NULL
                AND r.mes >= :inicio AND r.mes < :fim
            ORDER BY r.mes, l.corretor_codigo
        """),
        {"t": tenant, "inicio": date(ano, 1, 1), "fim": date(ano + 1, 1, 1)},
    ).all()
    ligacoes = _ligacoes(db, tenant, {r.corretor_codigo for r in linhas})
    meses: dict[date, s.MesMapfre] = {}
    corretoras: dict[tuple[date, UUID], s.CorretoraMapfre] = {}
    for r in linhas:
        if r.mes not in meses:
            meses[r.mes] = s.MesMapfre(
                mes=r.mes,
                total_centavos=r.total_centavos,
                lancamentos=r.lancamentos,
                corretoras=[],
                sem_corretora=[],
            )
        mes = meses[r.mes]
        c = ligacoes.get(r.corretor_codigo)
        if c is None:
            mes.sem_corretora.append(
                s.LinhaMapfre(
                    codigo=r.corretor_codigo,
                    nome=r.corretor_nome,
                    lancamentos=r.lancamentos_codigo,
                    valor_centavos=r.valor_centavos,
                )
            )
        else:
            chave = (r.mes, c.id)
            if chave not in corretoras:
                corretoras[chave] = s.CorretoraMapfre(
                    corretor_id=c.id,
                    nome=c.nome,
                    lancamentos=0,
                    valor_centavos=0,
                )
                mes.corretoras.append(corretoras[chave])
            corretoras[chave].lancamentos += r.lancamentos_codigo
            corretoras[chave].valor_centavos += r.valor_centavos
    for mes in meses.values():
        mes.corretoras.sort(key=lambda c: (-c.valor_centavos, c.nome, c.corretor_id))
    primeiro = db.scalar(
        text(f"SELECT min(mes) FROM mapfre_relatorios WHERE {VIGENTES}"), {"t": tenant}
    )
    faltantes = []
    if primeiro is not None:
        inicio = max(primeiro, date(ano, 1, 1))
        fim = min(_ultimo_encerrado(), date(ano, 12, 1))
        faltantes = [m for m in _meses(inicio, fim) if m not in meses]

    return s.ProducaoMapfre(
        ano=ano,
        meses=list(meses.values()),
        meses_faltantes=faltantes,
        meses_publicados=len(meses),
        total_centavos=sum(m.total_centavos for m in meses.values()),
    )
