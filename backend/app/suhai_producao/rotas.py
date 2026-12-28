"""Leitura da produção da Suhai (spec 061, parte 8): só o gestor, só totais."""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Annotated, Any, NamedTuple, get_args
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Row, text
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, UsuarioAtual, exige_papel
from app.logs import mascarar
from app.producao.ritmo import uteis
from app.suhai_producao import schemas as s
from app.suhai_producao.gravar import FUSO

router = APIRouter(prefix="/suhai")
GestorDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]
Chave = tuple[date, str, str]  # mês, documento, código da Suhai
Numero = tuple[int, int]  # quantidade, centavos
Par = tuple[Numero, Numero]  # atual, fechado


class Corretora(NamedTuple):
    id: UUID
    nome: str


def _hoje() -> date:
    return datetime.now(FUSO).date()


def _prazo(mes: date) -> date:
    """O 5º dia útil do mês seguinte, ainda dentro do prazo (regra 20)."""
    inicio = (mes + timedelta(31)).replace(day=1)
    return uteis(inicio, inicio + timedelta(27))[4]


def _versoes(db: Session, tenant: UUID, cortes: dict[date, datetime]) -> dict[Chave, Numero]:
    """A última versão de cada linha até o corte do mês dela: a foto do mês naquela coleta."""
    return {
        (r.mes, r.documento, r.corretor_codigo): (r.quantidade, r.valor_centavos)
        for r in db.execute(
            text(
                "SELECT DISTINCT ON (s.mes, s.documento, s.corretor_codigo) s.mes, s.documento,"
                " s.corretor_codigo, s.quantidade, s.valor_centavos"
                " FROM unnest(CAST(:meses AS date[]), CAST(:cortes AS timestamptz[]))"
                " AS k (mes, corte)"
                " JOIN suhai_totais s ON s.tenant_id = :t AND s.mes = k.mes"
                " JOIN suhai_coletas c ON (c.tenant_id, c.id) = (s.tenant_id, s.coleta_id)"
                " AND c.coletada_em <= k.corte"
                " ORDER BY s.mes, s.documento, s.corretor_codigo, c.coletada_em DESC"
            ),
            {"t": tenant, "meses": list(cortes), "cortes": list(cortes.values())},
        )
    }


def _ligacoes(db: Session, tenant: UUID) -> dict[str, Corretora]:
    """A corretora de cada código pela ligação mais recente, em qualquer mês (regra 21).

    Toda coleta boa refaz a ligação dos meses que cobre, mas só grava a que mudou: por isso a
    ordem começa pela última coleta que cobriu o mês da linha, não pela que gravou a versão.
    """
    return {
        r.corretor_codigo: Corretora(r.id, mascarar(r.nome))  # razão social de MEI traz o CPF
        for r in db.execute(
            text(
                "WITH cobertos AS (SELECT m.mes, max(c.coletada_em) AS ultima"
                " FROM (SELECT DISTINCT mes FROM suhai_totais WHERE tenant_id = :t) m"
                " JOIN suhai_coletas c ON c.tenant_id = :t AND c.tipo = 'coleta'"
                " AND c.situacao = 'ok' AND m.mes BETWEEN c.periodo_ini AND c.periodo_fim"
                " GROUP BY m.mes),"
                " ligacoes AS (SELECT DISTINCT ON (s.corretor_codigo) s.corretor_codigo,"
                " s.corretor_id FROM suhai_totais s JOIN cobertos k ON k.mes = s.mes"
                " JOIN suhai_coletas c ON (c.tenant_id, c.id) = (s.tenant_id, s.coleta_id)"
                " WHERE s.tenant_id = :t"
                " ORDER BY s.corretor_codigo, k.ultima DESC, c.coletada_em DESC)"
                " SELECT l.corretor_codigo, r.id, r.nome FROM ligacoes l"
                " JOIN corretores r ON r.id = l.corretor_id"
                " WHERE r.tenant_id = :t AND r.anonimizado_em IS NULL"
            ),
            {"t": tenant},
        )
    }


def _numeros(pares: Iterable[Par], tem_fechado: bool) -> dict[str, Any]:
    pares = list(pares)
    atual, fechado = (
        (sum(p[lado][0] for p in pares), sum(p[lado][1] for p in pares)) for lado in (0, 1)
    )

    def numero(quantidade: int, valor: int) -> s.NumeroSuhai:
        return s.NumeroSuhai(quantidade=quantidade, valor_centavos=valor)

    return {
        "atual": numero(*atual),
        "fechado": numero(*fechado) if tem_fechado else None,
        "ajuste": numero(atual[0] - fechado[0], atual[1] - fechado[1]) if tem_fechado else None,
    }


def _montar_mes(
    mes: date,
    linhas: dict[tuple[str, str], Par],
    ligacoes: dict[str, Corretora],
    aberto: bool,
    dados_em: datetime,
    fechado_em: datetime | None,
) -> s.MesSuhai:
    tem_fechado = fechado_em is not None
    por_corretora: dict[tuple[Corretora, str], list[Par]] = defaultdict(list)
    sem_corretora = []
    for (documento, codigo), par in sorted(linhas.items()):
        if corretora := ligacoes.get(codigo):
            por_corretora[corretora, documento].append(par)
        else:
            sem_corretora.append(
                s.LinhaSemCorretoraSuhai.model_validate(
                    {"codigo": codigo, "documento": documento} | _numeros([par], tem_fechado)
                )
            )
    return s.MesSuhai(
        mes=mes,
        aberto=aberto,
        dados_em=dados_em,
        fechado_em=fechado_em,
        fechado_depois_do_prazo=fechado_em is not None and _dia(fechado_em) > _prazo(mes),
        totais=[
            s.LinhaSuhai.model_validate(
                {"documento": d}
                | _numeros((p for c, p in linhas.items() if c[0] == d), tem_fechado)
            )
            for d in get_args(s.DocumentoSuhai)
        ],
        corretoras=[
            s.LinhaCorretoraSuhai.model_validate(
                {"corretor_id": c.id, "nome": c.nome, "documento": d} | _numeros(pares, tem_fechado)
            )
            for (c, d), pares in sorted(
                por_corretora.items(), key=lambda i: (i[0][0].nome, i[0][0].id, i[0][1])
            )
        ],
        sem_corretora=sem_corretora,
    )


def _dia(quando: datetime) -> date:
    return quando.astimezone(FUSO).date()


def _coletas_por_mes(boas: Iterable[Row[Any]], ano: int) -> dict[date, list[datetime]]:
    """As coletas boas que cobrem cada mês do ano, da mais antiga para a mais nova."""
    boas = list(boas)
    meses = {
        mes: [c.coletada_em for c in boas if c.periodo_ini <= mes <= c.periodo_fim]
        for mes in (date(ano, m, 1) for m in range(1, 13))
    }
    return {mes: quando for mes, quando in meses.items() if quando}


@router.get("")
def consultar(
    db: DbDep, usuario: GestorDep, ano: Annotated[int, Query(ge=2000, le=2100)]
) -> s.ProducaoSuhai:
    """Produção no painel da Suhai: o que vale hoje, o número fechado e o ajuste de cada mês."""
    tenant = usuario.tenant_id
    coletas = db.execute(
        text(
            "SELECT coletada_em, periodo_ini, periodo_fim, situacao, falha FROM suhai_coletas"
            " WHERE tenant_id = :t AND tipo = 'coleta' ORDER BY coletada_em, id"
        ),
        {"t": tenant},
    ).all()
    boas = [c for c in coletas if c.situacao == "ok"]
    por_mes = _coletas_por_mes(boas, ano)
    hoje = _hoje()
    fechamentos: dict[date, datetime] = {}
    for mes, quando in por_mes.items():
        prazo = _prazo(mes)
        if hoje > prazo:
            # coleta do meio do mês viu só parte dele: não fecha (regra 21)
            completas = [q for q in quando if _dia(q).replace(day=1) > mes]
            no_prazo = [q for q in completas if _dia(q) <= prazo]
            if completas:
                fechamentos[mes] = no_prazo[-1] if no_prazo else completas[0]
    atuais = _versoes(db, tenant, {mes: quando[-1] for mes, quando in por_mes.items()})
    fechados = _versoes(db, tenant, fechamentos)
    linhas: dict[date, dict[tuple[str, str], Par]] = defaultdict(dict)
    for chave, atual in atuais.items():
        linhas[chave[0]][chave[1:]] = (atual, fechados.get(chave, (0, 0)))
    ligacoes = _ligacoes(db, tenant)
    return s.ProducaoSuhai(
        ano=ano,
        dados_em=boas[-1].coletada_em if boas else None,
        ultima_coleta=s.UltimaColetaSuhai.model_validate(coletas[-1], from_attributes=True)
        if coletas
        else None,
        meses=[
            _montar_mes(m, linhas[m], ligacoes, hoje <= _prazo(m), quando[-1], fechamentos.get(m))
            for m, quando in por_mes.items()
        ],
    )
