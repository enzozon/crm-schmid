"""Conferência de emissões da Justos contra a lista já lida na coleta (spec 066)."""

import logging
from collections import defaultdict
from datetime import date, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.cadastros.listas import FalhaLista
from app.justos import apolices
from app.justos.coletor import FUSO, METAS_DESDE, PRIMEIRO_MES, Apuracao, Extrato, meses_ate
from app.justos.prova import Situacoes
from app.justos.schemas import MesJustos
from app.producao import segunda_fonte
from app.producao.segunda_fonte import ItemSegundaFonte, Situacao

log = logging.getLogger(__name__)
FONTE = "lista_apolices"


def _vigencias(situacoes: Situacoes | None) -> dict[str, date] | None:
    if situacoes is None:
        return None
    try:
        return {apolice: apolices._dia(inicio) for apolice, (_, inicio, _) in situacoes.items()}
    except FalhaLista:
        return None


def _mes(dia: date | None) -> date | None:
    return dia.replace(day=1) if dia else None


def _situar(
    emissao: date | None,
    inicio: date | None,
    corte: date,
    lidos: set[date],
    incerta: bool,
) -> tuple[Situacao, str | None]:
    if inicio and inicio > corte:
        return "sem_prova", "corte_diferente"
    if inicio and inicio < PRIMEIRO_MES:
        return "explicada", "fora_do_historico"
    if incerta or any(dia and dia.replace(day=1) not in lidos for dia in (emissao, inicio)):
        return "sem_prova", "primeira_fonte_ausente"
    if emissao is None or inicio is None:
        return "sem_explicacao", "fora_do_extrato" if emissao is None else "fora_da_lista"
    if _mes(emissao) != _mes(inicio):
        return "sem_prova", "datas_diferentes"
    return "confere", None


def _itens(
    tenant: UUID,
    chave: bytes | None,
    corte: date,
    extratos: list[Extrato],
    apuracao: Apuracao,
    situacoes: Situacoes | None,
    meses: list[MesJustos],
) -> dict[date, list[ItemSegundaFonte]]:
    vigencias = _vigencias(situacoes)
    emissoes = apuracao.emissoes_historicas | {e.apolice: e.dia for e in apuracao.emissoes}
    incertas = apuracao.a_conferir
    lidos = {
        e.mes for e in extratos
        if e.defeito is None and e.mes not in apuracao.ilegiveis
        and (e.mes not in apuracao.defeitos or apuracao.defeitos[e.mes].startswith("comissao_"))
    }  # fmt: skip
    # A cobrança pode estar em qualquer mês, não só no do início da vigência.
    incompleto = any(e.mes not in lidos for e in extratos)
    ultimo = corte.replace(day=1)
    por_mes: dict[date, list[ItemSegundaFonte]] = defaultdict(list)
    if chave is not None and vigencias is not None:
        for apolice in emissoes.keys() | vigencias.keys() | incertas.keys():
            emissao, inicio = emissoes.get(apolice), vigencias.get(apolice)
            mes_crm, mes_lista = _mes(emissao), _mes(inicio)
            incerta = apolice in incertas or (emissao is None and incompleto)
            situacao, motivo = _situar(emissao, inicio, corte, lidos, incerta)
            alvos = {
                mes
                for mes in (mes_crm, mes_lista, incertas.get(apolice))
                if mes and METAS_DESDE <= mes <= ultimo
            }
            # Vigência futura fica no mês do corte; a anterior às Metas fica fora do recorte.
            if not alvos and inicio and inicio > corte:
                alvos.add(ultimo)
            codigo = apolices._codigo(chave, tenant, apolice)
            for mes in alvos:
                por_mes[mes].append(
                    ItemSegundaFonte(
                        item_tipo="apolice",
                        item=codigo,
                        medida="emissoes",
                        dia=emissao if mes == mes_crm else inicio if mes == mes_lista else None,
                        valor_crm=int(mes == mes_crm),
                        valor_fonte=int(
                            mes == mes_lista and inicio is not None and inicio <= corte
                        ),
                        situacao=situacao,
                        motivo=motivo,
                    )
                )

    crms = {m.month: m.documents for m in meses}
    for mes in meses_ate(corte):
        if mes < METAS_DESDE:
            continue
        itens = por_mes[mes]
        crm, fonte = crms.get(mes), None
        estado: Situacao = "sem_prova"
        motivo_mes: str | None
        if vigencias is None:
            motivo_mes = "lista_nao_lida"
        elif chave is None:
            motivo_mes = "segunda_fonte_ausente"
        else:
            fonte = sum(i.valor_fonte or 0 for i in itens)
            if mes not in lidos or crm is None:
                motivo_mes = "primeira_fonte_ausente"
            else:
                estado, motivo_mes = "confere", None
                for status in ("sem_explicacao", "sem_prova", "explicada"):
                    achado = next((i for i in itens if i.situacao == status), None)
                    if achado:
                        estado, motivo_mes = achado.situacao, achado.motivo
                        break
                # Mês fechado guarda o número antigo: total sem item que o explique não confere.
                if estado in ("confere", "explicada") and crm != sum(
                    i.valor_crm or 0 for i in itens
                ):
                    estado, motivo_mes = "sem_prova", "corte_diferente"
        itens.append(
            ItemSegundaFonte(
                item_tipo="mes",
                item=mes.isoformat(),
                medida="emissoes",
                valor_crm=crm,
                valor_fonte=fonte,
                situacao=estado,
                motivo=motivo_mes,
            )
        )
    return por_mes


def comparar(
    db: Session,
    tenant: UUID,
    base: UUID,
    agora: datetime,
    extratos: list[Extrato],
    apuracao: Apuracao,
    situacoes: Situacoes | None,
    meses: list[MesJustos],
) -> None:
    """Grava com a posição da coleta, inclusive quando a posição reaproveita o mesmo ID."""
    corte = agora.astimezone(FUSO).date()
    try:
        with db.begin_nested():
            for mes, itens in _itens(
                tenant, apolices.segredo(), corte, extratos, apuracao, situacoes, meses
            ).items():
                segunda_fonte.gravar(
                    db,
                    tenant=tenant,
                    seguradora="justos",
                    fonte=FONTE,
                    mes=mes,
                    corte=corte,
                    base=str(base),
                    lida_em=agora,
                    itens=itens,
                )
    except Exception:  # regra 12; mensagens de exceção podem conter identificadores
        log.warning("Falha ao gravar a segunda fonte da Justos")
