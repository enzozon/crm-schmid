"""Leitura da produção da Ezze (spec 060, parte 6): só o gestor."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, NamedTuple
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, UsuarioAtual, exige_papel
from app.ezze import schemas as s
from app.ezze.gravar import _VIGENTE
from app.ezze.leitura import FUSO
from app.ezze.valor import ClassificacaoRamo, classificar_ramo, liquido_endosso
from app.logs import mascarar
from app.producao.ritmo import uteis

router = APIRouter(prefix="/ezze")
GestorDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]
POR_PAGINA = 50
AGORA = datetime.max.replace(tzinfo=UTC)  # corte que pega a versão mais recente
# a versão atual de cada apólice; corretora anonimizada vem como se não houvesse ligação
_ATUAIS = f"""
    SELECT v.*, r.id AS ligado_id, r.nome AS ligado_nome FROM ({_VIGENTE}) v
      LEFT JOIN corretores r ON r.tenant_id = v.tenant_id AND r.id = v.corretor_id
       AND r.anonimizado_em IS NULL"""


class Endossos(NamedTuple):
    """Os endossos de um mês numa versão da apólice."""

    quantidade: int
    valor: int
    liquido: int
    divergentes: int


Foto = dict[tuple[date, str], Endossos]  # (mês, número da apólice)


def _hoje() -> date:
    return datetime.now(FUSO).date()


def _dia(quando: datetime) -> date:
    return quando.astimezone(FUSO).date()


def _seguinte(mes: date) -> date:
    return (mes + timedelta(31)).replace(day=1)


def _prazo(mes: date) -> date:
    """O 5º dia útil do mês seguinte, ainda dentro do prazo (regra 17)."""
    inicio = _seguinte(mes)
    return uteis(inicio, inicio + timedelta(27))[4]


def _fotos(
    db: Session, tenant: UUID, cortes: dict[date, datetime], apolices: dict[str, Any]
) -> Foto:
    """Por mês, os endossos dele na última versão de cada apólice até o corte do mês.

    O ramo é o da versão atual, também no corte: é ele que decide o grupo do fechado.
    """
    fotos: Foto = {}
    for r in db.execute(
        text(
            "SELECT k.mes, v.numero,"
            " array_agg(e.valor_total_centavos) AS valores,"
            " count(*) FILTER (WHERE e.diverge) AS divergentes"
            " FROM unnest(CAST(:meses AS date[]), CAST(:cortes AS timestamptz[]))"
            " AS k (mes, corte)"
            " CROSS JOIN LATERAL (SELECT DISTINCT ON (a.numero) a.numero, a.coleta_id"
            " FROM ezze_apolices a"
            " JOIN ezze_coletas c ON (c.tenant_id, c.id) = (a.tenant_id, a.coleta_id)"
            " WHERE a.tenant_id = :t AND c.coletada_em <= k.corte"
            " ORDER BY a.numero, c.coletada_em DESC) v"
            " JOIN ezze_endossos e ON e.tenant_id = :t AND e.numero_apolice = v.numero"
            " AND e.coleta_id = v.coleta_id AND e.emissao >= k.mes"
            " AND e.emissao < k.mes + interval '1 month'"
            " GROUP BY k.mes, v.numero"
        ),
        {"t": tenant, "meses": list(cortes), "cortes": list(cortes.values())},
    ):
        if r.numero not in apolices:  # coleta gravada entre as duas consultas
            continue
        classificacao = classificar_ramo(apolices[r.numero].ramo)
        valores: list[int] = r.valores
        fotos[r.mes, r.numero] = Endossos(
            quantidade=len(valores),
            valor=sum(valores),
            liquido=sum(liquido_endosso(v, classificacao) for v in valores),
            divergentes=r.divergentes,
        )
    return fotos


def _soma(foto: Sequence[Endossos | None]) -> s.NumeroEzze:
    vistos = [e for e in foto if e]
    return s.NumeroEzze(
        endossos=sum(e.quantidade for e in vistos),
        apolices=len(vistos),
        valor_total_centavos=sum(e.valor for e in vistos),
        liquido_centavos=sum(e.liquido for e in vistos),
    )


def _numeros(
    mes: date, numeros: Sequence[str], atuais: Foto, fechados: Foto | None
) -> dict[str, Any]:
    atual = _soma([atuais.get((mes, n)) for n in numeros])
    if fechados is None:
        return {"atual": atual, "fechado": None, "ajuste": None}
    fechado = _soma([fechados.get((mes, n)) for n in numeros])
    ajuste = s.NumeroEzze(
        endossos=atual.endossos - fechado.endossos,
        apolices=atual.apolices - fechado.apolices,
        valor_total_centavos=atual.valor_total_centavos - fechado.valor_total_centavos,
        liquido_centavos=atual.liquido_centavos - fechado.liquido_centavos,
    )
    return {"atual": atual, "fechado": fechado, "ajuste": ajuste}


def _codigo(codigo: str | None) -> dict[str, Any]:
    pf = codigo is not None and codigo.startswith("pf-")
    return {"codigo": None if pf else codigo, "codigo_pf": pf}


def _montar_mes(
    mes: date,
    atuais: Foto,
    fechados: Foto,
    apolices: dict[str, Any],
    aberto: bool,
    dados_em: datetime | None,
    fechado_em: datetime | None,
) -> s.MesEzze:
    foto = None if fechado_em is None else fechados
    # a corretora e a classificação são as da versão atual, também para o fechado
    do_mes = sorted({n for m, n in (*atuais, *(foto or {})) if m == mes})
    producao: list[str] = []
    transporte: list[str] = []
    a_parte: list[str] = []
    for numero in do_mes:
        classe = classificar_ramo(apolices[numero].ramo)
        if classe == "transporte":
            transporte.append(numero)
        elif classe == "a_parte":
            a_parte.append(numero)
        else:
            producao.append(numero)
    corretoras: dict[tuple[str, UUID], list[str]] = defaultdict(list)
    sem_corretora: dict[str, list[str]] = defaultdict(list)
    lider = []
    for numero in producao:
        a = apolices[numero]
        if a.ligado_id:
            # razão social de MEI traz o CPF
            corretoras[mascarar(a.ligado_nome), a.ligado_id].append(numero)
        elif a.corretor_codigo:
            sem_corretora[a.corretor_codigo].append(numero)
        else:
            lider.append(numero)
    no_mes = [n for n in producao if (mes, n) in atuais]
    return s.MesEzze(
        mes=mes,
        aberto=aberto,
        dados_em=dados_em,
        fechado_em=fechado_em,
        fechado_depois_do_prazo=fechado_em is not None and _dia(fechado_em) > _prazo(mes),
        corretoras=[
            s.LinhaCorretoraEzze(
                corretor_id=ident, nome=nome, **_numeros(mes, numeros, atuais, foto)
            )
            for (nome, ident), numeros in sorted(corretoras.items())
        ],
        sem_corretora=[
            s.LinhaSemCorretoraEzze(**_codigo(codigo), **_numeros(mes, numeros, atuais, foto))
            for codigo, numeros in sorted(sem_corretora.items())
        ],
        lider_a_conferir=s.LinhaEzze(**_numeros(mes, lider, atuais, foto)) if lider else None,
        transporte=s.LinhaEzze(**_numeros(mes, transporte, atuais, foto)) if transporte else None,
        a_parte=s.LinhaEzze(**_numeros(mes, a_parte, atuais, foto)) if a_parte else None,
        endossos_divergentes=sum(atuais[mes, n].divergentes for n in no_mes),
        apolices_a_conferir=sum(bool(apolices[n].a_conferir) for n in no_mes),
        apolices_fora_da_lista=sum(not apolices[n].na_lista for n in no_mes),
        **_numeros(mes, producao, atuais, foto),
    )


@router.get("")
def consultar(
    db: DbDep, usuario: GestorDep, ano: Annotated[int, Query(ge=2000, le=2100)]
) -> s.ProducaoEzze:
    """Por mês de emissão do endosso: o que vale hoje, o número fechado e o ajuste."""
    tenant = usuario.tenant_id
    coletas = db.execute(
        text(
            "SELECT coletada_em, periodo_ini, periodo_fim, situacao, falha FROM ezze_coletas"
            " WHERE tenant_id = :t ORDER BY coletada_em, id"
        ),
        {"t": tenant},
    ).all()
    lidas = [c for c in coletas if c.situacao != "falha"]
    meses = [date(ano, m, 1) for m in range(1, 13)]
    cobrem = {m: [c for c in lidas if c.periodo_ini <= m <= c.periodo_fim] for m in meses}
    hoje = _hoje()
    fechamentos: dict[date, datetime] = {}
    for mes, quando in cobrem.items():
        prazo = _prazo(mes)
        if hoje > prazo:
            # coleta do meio do mês viu só parte dele, e a incompleta não viu tudo: não fecham
            completas = [
                c.coletada_em
                for c in quando
                if c.situacao == "ok"
                and _dia(c.coletada_em) >= _seguinte(mes)
                and c.periodo_fim >= _seguinte(mes) - timedelta(1)
            ]
            no_prazo = [q for q in completas if _dia(q) <= prazo]
            if completas:
                fechamentos[mes] = no_prazo[-1] if no_prazo else completas[0]
    apolices = {r.numero: r for r in db.execute(text(_ATUAIS), {"t": tenant})}
    atuais = _fotos(db, tenant, dict.fromkeys(meses, AGORA), apolices)
    fechados = _fotos(db, tenant, fechamentos, apolices)
    com_endosso = {mes for mes, _ in atuais}
    return s.ProducaoEzze(
        ano=ano,
        dados_em=lidas[-1].coletada_em if lidas else None,
        ultima_coleta=s.UltimaColetaEzze.model_validate(coletas[-1], from_attributes=True)
        if coletas
        else None,
        meses=[
            _montar_mes(
                mes,
                atuais,
                fechados,
                apolices,
                hoje <= _prazo(mes),
                cobrem[mes][-1].coletada_em if cobrem[mes] else None,
                fechamentos.get(mes),
            )
            for mes in meses
            if cobrem[mes] or mes in com_endosso
        ],
    )


@router.get("/apolices")
def listar_apolices(
    db: DbDep,
    usuario: GestorDep,
    mes: Annotated[str, Query(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")],
    pagina: Annotated[int, Query(ge=1, le=100_000)] = 1,
    corretor_id: UUID | None = None,
    grupo: s.GrupoEzze | None = None,
) -> s.ApolicesEzze:
    """Apólices com endosso no mês, na versão atual, com todos os endossos e parcelas."""
    if corretor_id and grupo:
        raise HTTPException(422, detail="Use corretor_id ou grupo, não os dois")
    inicio = date.fromisoformat(f"{mes}-01")
    ramos_filtrados: list[str] | None = None
    if corretor_id is not None or grupo is not None:
        desejadas: set[ClassificacaoRamo] = (
            {grupo} if grupo in ("transporte", "a_parte") else {"com_iof", "sem_iof"}
        )
        ramos_no_banco = db.scalars(
            text(f"SELECT DISTINCT v.ramo FROM ({_VIGENTE}) v"),
            {"t": usuario.tenant_id},
        ).all()
        ramos_filtrados = [r for r in ramos_no_banco if classificar_ramo(r) in desejadas]
    filtro_base = {
        None: "true" if corretor_id is None else "v.ligado_id = :corretor",
        "sem_corretora": "v.ligado_id IS NULL AND v.corretor_codigo IS NOT NULL",
        "lider_a_conferir": "v.corretor_codigo IS NULL",
        "transporte": "true",
        "a_parte": "true",
    }[grupo]
    filtro = (
        filtro_base
        if ramos_filtrados is None
        else f"{filtro_base} AND v.ramo = ANY(CAST(:ramos AS text[]))"
    )
    de = (
        f" FROM ({_ATUAIS}) v WHERE {filtro} AND EXISTS (SELECT 1 FROM ezze_endossos e"
        " WHERE (e.tenant_id, e.numero_apolice, e.coleta_id)"
        " = (v.tenant_id, v.numero, v.coleta_id) AND e.emissao >= :ini AND e.emissao < :fim)"
    )
    p: dict[str, Any] = {
        "t": usuario.tenant_id,
        "ini": inicio,
        "fim": _seguinte(inicio),
        "corretor": corretor_id,
        "ramos": ramos_filtrados or [],
    }
    total = db.execute(text(f"SELECT count(*){de}"), p).scalar_one()
    linhas = db.execute(
        text(f"SELECT v.*{de} ORDER BY v.numero LIMIT :n OFFSET :pular"),
        p | {"n": POR_PAGINA, "pular": (pagina - 1) * POR_PAGINA},
    ).all()
    # endossos e parcelas das versões da página, numa consulta cada
    chaves = {
        "t": usuario.tenant_id,
        "numeros": [r.numero for r in linhas],
        "coletas": [r.coleta_id for r in linhas],
    }
    da_pagina = (
        " f JOIN unnest(CAST(:numeros AS text[]), CAST(:coletas AS uuid[])) AS k (numero, coleta)"
        " ON f.numero_apolice = k.numero AND f.coleta_id = k.coleta WHERE f.tenant_id = :t"
    )
    parcelas: dict[tuple[str, str], list[s.ParcelaEzze]] = defaultdict(list)
    for r in db.execute(
        text(f"SELECT f.* FROM ezze_parcelas{da_pagina} ORDER BY f.parcela"), chaves
    ):
        parcelas[r.numero_apolice, r.endosso].append(
            s.ParcelaEzze.model_validate(r, from_attributes=True)
        )
    endossos: dict[str, list[s.EndossoEzze]] = defaultdict(list)
    for r in db.execute(
        text(f"SELECT f.* FROM ezze_endossos{da_pagina} ORDER BY f.emissao, f.endosso"), chaves
    ):
        endossos[r.numero_apolice].append(
            s.EndossoEzze.model_validate(
                r._asdict()
                | {
                    "no_mes": inicio <= r.emissao < p["fim"],
                    "parcelas": parcelas[r.numero_apolice, r.endosso],
                }
            )
        )
    return s.ApolicesEzze(
        total=total,
        pagina=pagina,
        por_pagina=POR_PAGINA,
        apolices=[
            s.ApoliceEzze.model_validate(
                r._asdict()
                | _codigo(r.corretor_codigo)
                | {
                    "classificacao_ramo": classificar_ramo(r.ramo),
                    "corretor_id": r.ligado_id,
                    "corretora": mascarar(r.ligado_nome) if r.ligado_id else None,
                    "endossos": endossos[r.numero],
                }
            )
            for r in linhas
        ],
    )
