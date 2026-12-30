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
from app.ezze.juncao import (
    Cotada,
    Cotador,
    Grupo,
    Origem,
    corretoras_ativas,
    grupo,
    ler_cotador,
    origem,
)
from app.ezze.leitura import FUSO
from app.ezze.valor import classificar_ramo, liquido_endosso
from app.logs import mascarar
from app.producao.ritmo import uteis

router = APIRouter(prefix="/ezze")
GestorDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]
POR_PAGINA = 50
AGORA = datetime.max.replace(tzinfo=UTC)  # corte que pega a versão mais recente
# Maior número de parcelas em um único endosso da versão v.
_PARCELAS = """(SELECT coalesce(max(q.n), 0) FROM (
    SELECT count(*) AS n FROM ezze_parcelas p
     WHERE (p.tenant_id, p.numero_apolice, p.coleta_id) = (v.tenant_id, v.numero, v.coleta_id)
     GROUP BY p.endosso) q)"""
# a versão atual de cada apólice; corretora anonimizada vem como se não houvesse ligação
_ATUAIS = f"""
    SELECT v.*, r.id AS ligado_id, r.nome AS ligado_nome, {_PARCELAS} AS parcelas
      FROM ({_VIGENTE}) v
      LEFT JOIN corretores r ON r.tenant_id = v.tenant_id AND r.id = v.corretor_id
       AND r.anonimizado_em IS NULL"""


class Endossos(NamedTuple):
    """O que uma apólice conta num mês, no momento do corte."""

    grupo: Grupo
    quantidade: int
    valor: int
    liquido: int
    divergentes: int


Foto = dict[tuple[date, str], Endossos]  # (mês, número da apólice)


class Atual(NamedTuple):
    """A apólice hoje, juntando os dois portais.

    Corretora: a do Portal; sem ela, a do Cotador. Fixada no Cotador, só a dele.
    """

    portal: Any | None  # linha de _ATUAIS
    cotada: Cotada | None
    fora_motivo: str | None
    grupo: Grupo
    origem: Origem
    ligado: tuple[UUID, str] | None
    codigo: str | None
    fonte: s.FonteEzze | None  # de qual portal é o código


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


def _carregar(db: Session, tenant: UUID) -> tuple[Cotador, dict[str, Atual]]:
    cotador = ler_cotador(db, tenant)
    estado = cotador.ate(AGORA)
    portal = {r.numero: r for r in db.execute(text(_ATUAIS), {"t": tenant})}
    nomes = corretoras_ativas(db, tenant, (c.corretor_id for c in estado.cotadas.values()))
    apolices = {}
    for numero in portal.keys() | estado.cotadas.keys():
        p, c = portal.get(numero), estado.cotadas.get(numero)
        ligado: tuple[UUID, str] | None = None
        fonte: s.FonteEzze | None = None
        do_portal = None if c and numero in estado.do_cotador else p  # quem diz a corretora
        if do_portal and do_portal.ligado_id:
            ligado, fonte = (do_portal.ligado_id, do_portal.ligado_nome), "portal"
        elif c and c.corretor_id in nomes:
            ligado, fonte = (c.corretor_id, nomes[c.corretor_id]), "cotador"
        elif do_portal and do_portal.corretor_codigo:
            fonte = "portal"
        elif c:
            fonte = "cotador"
        codigo = None
        if fonte == "portal" and p:
            codigo = p.corretor_codigo
        elif fonte == "cotador" and c:
            codigo = c.corretor_codigo
        apolices[numero] = Atual(
            portal=p,
            cotada=c,
            fora_motivo=estado.fora.get(numero),
            grupo=grupo(numero, p._asdict() if p else None, estado),
            origem=origem(p is not None, c is not None),
            ligado=ligado,
            codigo=codigo,
            fonte=fonte,
        )
    return cotador, apolices


def _fotos(
    db: Session,
    tenant: UUID,
    cortes: dict[date, datetime],
    apolices: dict[str, Atual],
    cotador: Cotador,
) -> Foto:
    """Por mês, o que cada apólice conta com o que o CRM sabia até o corte do mês.

    No Cotador, conta inteira no mês da emissão dele; só no Portal, por endosso, cada um no seu mês.
    O ramo é o da versão atual, também no corte: é ele que decide o grupo do fechado.
    """
    estados = {mes: cotador.ate(corte) for mes, corte in cortes.items()}
    fotos: Foto = {}
    for r in db.execute(
        text(
            f"SELECT k.mes, v.numero, v.forma_pagamento, {_PARCELAS} AS parcelas,"
            " array_agg(e.valor_total_centavos) AS todos,"
            " array_agg(e.valor_total_centavos) FILTER (WHERE d.no_mes) AS do_mes,"
            " count(*) FILTER (WHERE e.diverge) AS divergentes,"
            " count(*) FILTER (WHERE e.diverge AND d.no_mes) AS divergentes_do_mes"
            " FROM unnest(CAST(:meses AS date[]), CAST(:cortes AS timestamptz[]))"
            " AS k (mes, corte)"
            " CROSS JOIN LATERAL (SELECT DISTINCT ON (a.numero) a.numero, a.tenant_id, a.coleta_id,"
            " a.forma_pagamento"
            " FROM ezze_apolices a"
            " JOIN ezze_coletas c ON (c.tenant_id, c.id) = (a.tenant_id, a.coleta_id)"
            " WHERE a.tenant_id = :t AND c.coletada_em <= k.corte"
            " ORDER BY a.numero, c.coletada_em DESC) v"
            " JOIN ezze_endossos e ON e.tenant_id = :t AND e.numero_apolice = v.numero"
            " AND e.coleta_id = v.coleta_id"
            " CROSS JOIN LATERAL (SELECT e.emissao >= k.mes"
            " AND e.emissao < k.mes + interval '1 month' AS no_mes) d"
            " WHERE d.no_mes OR v.numero = ANY(CAST(:cotadas AS text[]))"
            " GROUP BY k.mes, v.numero, v.tenant_id, v.coleta_id, v.forma_pagamento"
        ),
        {
            "t": tenant,
            "meses": list(cortes),
            "cortes": list(cortes.values()),
            "cotadas": [n for n, a in apolices.items() if a.cotada],
        },
    ):
        atual = apolices.get(r.numero)
        if atual is None or atual.portal is None:  # coleta gravada entre as duas consultas
            continue
        cotada = estados[r.mes].cotadas.get(r.numero)
        if cotada and cotada.emissao.replace(day=1) != r.mes or not cotada and not r.do_mes:
            continue
        valores: list[int] = r.todos if cotada else r.do_mes
        classe = classificar_ramo(atual.portal.ramo)
        fotos[r.mes, r.numero] = Endossos(
            grupo=grupo(
                r.numero,
                {
                    "ramo": atual.portal.ramo,
                    "forma_pagamento": r.forma_pagamento,
                    "parcelas": r.parcelas,
                },
                estados[r.mes],
            ),
            quantidade=len(valores),
            valor=sum(valores),
            liquido=cotada.valor_centavos
            if cotada
            else sum(liquido_endosso(v, classe) for v in valores),
            divergentes=r.divergentes if cotada else r.divergentes_do_mes,
        )
    for mes, estado in estados.items():
        for numero, cotada in estado.cotadas.items():
            if cotada.emissao.replace(day=1) == mes and (mes, numero) not in fotos:
                fotos[mes, numero] = Endossos(
                    grupo(numero, None, estado), 1, 0, cotada.valor_centavos, 0
                )
    return fotos


def _grupos_do_mes(mes: date, foto: Foto) -> dict[Grupo, dict[str, Endossos]]:
    grupos: dict[Grupo, dict[str, Endossos]] = defaultdict(dict)
    for (emissao, numero), endossos in foto.items():
        if emissao == mes:
            grupos[endossos.grupo][numero] = endossos
    return grupos


def _soma(foto: Sequence[Endossos | None]) -> s.NumeroEzze:
    vistos = [e for e in foto if e]
    return s.NumeroEzze(
        endossos=sum(e.quantidade for e in vistos),
        apolices=len(vistos),
        valor_total_centavos=sum(e.valor for e in vistos),
        liquido_centavos=sum(e.liquido for e in vistos),
    )


def _numeros(
    numeros: Sequence[str], atuais: dict[str, Endossos], fechados: dict[str, Endossos] | None
) -> dict[str, Any]:
    atual = _soma([atuais.get(n) for n in numeros])
    if fechados is None:
        return {"atual": atual, "fechado": None, "ajuste": None}
    fechado = _soma([fechados.get(n) for n in numeros])
    ajuste = s.NumeroEzze(
        endossos=atual.endossos - fechado.endossos,
        apolices=atual.apolices - fechado.apolices,
        valor_total_centavos=atual.valor_total_centavos - fechado.valor_total_centavos,
        liquido_centavos=atual.liquido_centavos - fechado.liquido_centavos,
    )
    return {"atual": atual, "fechado": fechado, "ajuste": ajuste}


def _codigo(codigo: str | None, fonte: s.FonteEzze | None) -> dict[str, Any]:
    pf = codigo is not None and codigo.startswith("pf-")
    if codigo and fonte == "cotador":
        codigo = mascarar(codigo)  # formato livre: não se sabe se traz documento
    return {"codigo": None if pf else codigo, "codigo_pf": pf, "fonte": fonte}


def _montar_mes(
    mes: date,
    atuais: Foto,
    fechados: Foto,
    apolices: dict[str, Atual],
    aberto: bool,
    dados_em: datetime | None,
    fechado_em: datetime | None,
) -> s.MesEzze:
    atual = _grupos_do_mes(mes, atuais)
    fechado = _grupos_do_mes(mes, fechados)

    def numeros_do_grupo(onde: Grupo) -> list[str]:
        return sorted(atual[onde].keys() | fechado[onde].keys())

    def numeros_da_linha(numeros: Sequence[str], onde: Grupo = "producao") -> dict[str, Any]:
        return _numeros(numeros, atual[onde], fechado[onde] if fechado_em is not None else None)

    producao = numeros_do_grupo("producao")
    corretoras: dict[tuple[str, UUID], list[str]] = defaultdict(list)
    sem_corretora: dict[tuple[str, s.FonteEzze], list[str]] = defaultdict(list)
    lider = []
    for numero in producao:
        a = apolices[numero]
        if a.ligado:
            ident, nome = a.ligado
            # razão social de MEI traz o CPF
            corretoras[mascarar(nome), ident].append(numero)
        elif a.codigo and a.fonte:
            sem_corretora[a.codigo, a.fonte].append(numero)
        else:
            lider.append(numero)

    def linha(numeros: list[str], onde: Grupo = "producao") -> s.LinhaEzze | None:
        return s.LinhaEzze(**numeros_da_linha(numeros, onde)) if numeros else None

    no_mes = atual["producao"]
    do_portal = [p for n in no_mes if (p := apolices[n].portal)]
    return s.MesEzze(
        mes=mes,
        aberto=aberto,
        dados_em=dados_em,
        fechado_em=fechado_em,
        fechado_depois_do_prazo=fechado_em is not None and _dia(fechado_em) > _prazo(mes),
        corretoras=[
            s.LinhaCorretoraEzze(corretor_id=ident, nome=nome, **numeros_da_linha(numeros))
            for (nome, ident), numeros in sorted(corretoras.items())
        ],
        sem_corretora=[
            s.LinhaSemCorretoraEzze(**_codigo(codigo, fonte), **numeros_da_linha(numeros))
            for (codigo, fonte), numeros in sorted(sem_corretora.items())
        ],
        lider_a_conferir=linha(lider),
        transporte=linha(numeros_do_grupo("transporte"), "transporte"),
        a_parte=linha(numeros_do_grupo("a_parte"), "a_parte"),
        boleto_a_conferir=linha(numeros_do_grupo("boleto_a_conferir"), "boleto_a_conferir"),
        endossos_divergentes=sum(e.divergentes for e in no_mes.values()),
        apolices_a_conferir=sum(bool(p.a_conferir) for p in do_portal),
        apolices_fora_da_lista=sum(not p.na_lista for p in do_portal),
        apolices_fora=len(atual["fora"]),
        canceladas_cotador=len(atual["cancelada"]),
        situacao_cotador_a_conferir=len(atual["situacao_a_conferir"]),
        **numeros_da_linha(producao),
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
    cotador, apolices = _carregar(db, tenant)
    foto_atual = _fotos(db, tenant, dict.fromkeys(meses, AGORA), apolices, cotador)
    fechados = _fotos(db, tenant, fechamentos, apolices, cotador)
    com_endosso = {mes for mes, _ in foto_atual}
    return s.ProducaoEzze(
        ano=ano,
        dados_em=lidas[-1].coletada_em if lidas else None,
        ultima_coleta=s.UltimaColetaEzze.model_validate(coletas[-1], from_attributes=True)
        if coletas
        else None,
        cotador_em=cotador.lido_em,
        meses=[
            _montar_mes(
                mes,
                foto_atual,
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


def _apolice(numero: str, a: Atual, endossos: list[s.EndossoEzze]) -> s.ApoliceEzze:
    do_portal = a.portal._asdict() if a.portal else {}
    cotada = a.cotada._asdict() if a.cotada else {}
    a_conferir = [*do_portal.get("a_conferir", [])]
    if a.grupo == "boleto_a_conferir":
        a_conferir.append("boleto_longo")
    return s.ApoliceEzze.model_validate(
        dict.fromkeys(s.ApoliceEzze.model_fields)  # o que só o Portal tem fica nulo
        | {"emissao": cotada.get("emissao")}
        | do_portal
        | _codigo(a.codigo, a.fonte)
        | {
            "numero": numero,
            "origem": a.origem,
            "grupo": a.grupo,
            "fora_motivo": mascarar(a.fora_motivo) if a.fora_motivo else None,
            "cotador": cotada or None,
            "classificacao_ramo": classificar_ramo(a.portal.ramo) if a.portal else None,
            "corretor_id": a.ligado[0] if a.ligado else None,
            "corretora": mascarar(a.ligado[1]) if a.ligado else None,
            "a_conferir": a_conferir,
            "endossos": endossos,
        }
    )


@router.get("/apolices")
def listar_apolices(
    db: DbDep,
    usuario: GestorDep,
    mes: Annotated[str, Query(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")],
    pagina: Annotated[int, Query(ge=1, le=100_000)] = 1,
    corretor_id: UUID | None = None,
    filtro: Annotated[s.GrupoEzze | None, Query(alias="grupo")] = None,
) -> s.ApolicesEzze:
    """Apólices que contam no mês, na versão atual, com todos os endossos e parcelas do Portal.

    Sem filtro vêm também as que não somam: `grupo` diz por quê.
    """
    if corretor_id and filtro:
        raise HTTPException(422, detail="Use corretor_id ou grupo, não os dois")
    inicio = date.fromisoformat(f"{mes}-01")
    cotador, apolices = _carregar(db, usuario.tenant_id)

    def passa(a: Atual) -> bool:
        if corretor_id:
            return a.grupo == "producao" and a.ligado is not None and a.ligado[0] == corretor_id
        if filtro in ("sem_corretora", "lider_a_conferir"):
            sem_codigo = filtro == "lider_a_conferir"
            return a.grupo == "producao" and not a.ligado and (a.codigo is None) == sem_codigo
        return filtro is None or a.grupo == filtro

    foto = _fotos(db, usuario.tenant_id, {inicio: AGORA}, apolices, cotador)
    numeros = sorted(n for _, n in foto if passa(apolices[n]))
    pular = (pagina - 1) * POR_PAGINA
    linhas = [(n, apolices[n]) for n in numeros[pular : pular + POR_PAGINA]]
    # endossos e parcelas das versões da página, numa consulta cada
    chaves = {
        "t": usuario.tenant_id,
        "numeros": [n for n, a in linhas if a.portal],
        "coletas": [a.portal.coleta_id for _, a in linhas if a.portal],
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
                    "no_mes": inicio <= r.emissao < _seguinte(inicio),
                    "parcelas": parcelas[r.numero_apolice, r.endosso],
                }
            )
        )
    return s.ApolicesEzze(
        total=len(numeros),
        pagina=pagina,
        por_pagina=POR_PAGINA,
        apolices=[_apolice(n, a, endossos[n]) for n, a in linhas],
    )
