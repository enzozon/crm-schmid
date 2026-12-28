"""Coleta diária de cotações da Justos por corretora e mês (#564)."""

import time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.cadastros import listas
from app.cadastros.listas import FalhaLista
from app.justos.coletor import FUSO, METAS_DESDE, meses_ate
from app.justos.cotacoes import (
    _ENCERRAM,
    PAUSA_MS,
    Leitura,
    consultar_total_mes,
    descobrir,
    fim_do_mes,
    gravar_cotacoes,
    ler_cotacoes,
    lidas_sem_falha,
)

_PARAR_DESCOBERTA = _ENCERRAM | {
    "captcha_no_portal",
    "navegador_indisponivel",
    "aba_nao_abriu",
    "tela_inesperada_ou_incompleta",
}


def _registrar_falha(falhas: list[str], codigo: str) -> None:
    if codigo not in falhas:
        falhas.append(codigo)


def _planejar(
    db: Session, tenant: UUID, hoje: date
) -> tuple[
    list[tuple[date, date, date]],
    dict[date, list[str]],
    dict[tuple[date, str], datetime],
]:
    mes_atual = hoje.replace(day=1)
    candidatos = [m for m in reversed(meses_ate(hoje)) if m >= METAS_DESDE]
    if not candidatos:
        return [], {}, {}
    linhas_meses = db.execute(
        text("""
        SELECT m.competencia, m.incompleto, m.lida_em,
               coalesce(bool_or(
                   c.falha IS NOT NULL OR c.lida_em IS NULL
                   OR c.lida_em AT TIME ZONE 'America/Sao_Paulo'
                       < m.competencia + interval '1 month'
               ), true) AS tem_pendente
          FROM justos_cotacoes_meses m
          LEFT JOIN justos_cotacoes c ON c.tenant_id = m.tenant_id AND c.competencia = m.competencia
         WHERE m.tenant_id = :t AND m.competencia = ANY(:m)
         GROUP BY m.competencia, m.incompleto, m.lida_em"""),
        {"t": tenant, "m": candidatos},
    )
    estados = {r.competencia: (r.incompleto, r.lida_em, r.tem_pendente) for r in linhas_meses}
    alvos: list[tuple[date, date, date]] = []
    pendentes: list[date] = []
    for mes in candidatos:
        estado = estados.get(mes)
        if mes == mes_atual:
            ultima = estado[1].astimezone(FUSO).date() if estado else mes
            inicio = max(mes, min(ultima, hoje))
            # só até ontem: cotação nova no meio da paginação derrubaria a descoberta
            alvos.append((mes, inicio, hoje - timedelta(days=1)))
            continue
        pronto = estado is not None and not estado[0] and not estado[2]
        if not pronto:
            pendentes.append(mes)
    if pendentes:
        # um por dia útil, em rodízio: mês que sempre falha não segura os mais antigos
        dia_util = hoje.toordinal() // 7 * 5 + hoje.weekday()
        mes = pendentes[dia_util % len(pendentes)]
        alvos.append((mes, mes, fim_do_mes(mes)))
    if not alvos:
        return [], {}, {}
    meses_alvo = [m for m, _, _ in alvos]
    guardados: dict[date, list[str]] = defaultdict(list)
    for mes, slug in db.execute(
        text("""SELECT competencia, slug FROM justos_cotacoes
            WHERE tenant_id = :t AND competencia = ANY(:m) ORDER BY slug"""),
        {"t": tenant, "m": meses_alvo},
    ):
        guardados[mes].append(slug)
    lidas = lidas_sem_falha(db, tenant, meses_alvo)
    return alvos, guardados, lidas


def _mes_fechado_pronto_para_conferencia(
    mes: date,
    slugs: list[str],
    leituras_mes: list[Leitura],
    lidas: dict[tuple[date, str], datetime],
) -> bool:
    if not slugs or any(li.falha is not None for li in leituras_mes):
        return False
    lidos_agora = {li.slug for li in leituras_mes}
    fim = fim_do_mes(mes)
    for slug in slugs:
        if slug in lidos_agora:
            continue
        anterior = lidas.get((mes, slug))
        if anterior is None or anterior.astimezone(FUSO).date() <= fim:
            return False
    return True


def _coletar_na_aba(
    pagina: Page,
    alvos: list[tuple[date, date, date]],
    guardados: dict[date, list[str]],
    lidas: dict[tuple[date, str], datetime],
    hoje: date,
    prazo: float,
) -> tuple[
    dict[date, list[tuple[str, str | None]]],
    dict[date, list[Leitura]],
    dict[date, Leitura],
    list[str],
]:
    listas._sessao(pagina)
    descobertas: dict[date, list[tuple[str, str | None]]] = {}
    falhas: list[str] = []
    for idx, (mes, inicio, fim) in enumerate(alvos):
        if time.monotonic() >= prazo:
            _registrar_falha(falhas, "sem_tempo")
            break
        if inicio > fim:  # nada novo a descobrir; as corretoras já guardadas seguem lidas
            descobertas[mes] = []
            continue
        if idx > 0:
            pagina.wait_for_timeout(PAUSA_MS)
        try:
            descobertas[mes] = descobrir(pagina, inicio, fim)
        except FalhaLista as erro:
            codigo = str(erro)
            _registrar_falha(falhas, codigo)
            if codigo in _PARAR_DESCOBERTA:
                break
    if not descobertas:
        return descobertas, {}, {}, falhas

    slugs_por_mes = {
        mes: list(dict.fromkeys([*guardados.get(mes, ()), *(s for s, _ in ligacoes)]))
        for mes, ligacoes in descobertas.items()
    }
    if not any(slugs_por_mes.values()):
        return descobertas, {}, {}, falhas
    if time.monotonic() >= prazo:
        _registrar_falha(falhas, "sem_tempo")
        return descobertas, {}, {}, falhas

    pagina.wait_for_timeout(PAUSA_MS)
    leituras = ler_cotacoes(pagina, slugs_por_mes, list(slugs_por_mes), hoje, lidas)
    encerrada_portal = any(li.falha in _ENCERRAM for ls in leituras.values() for li in ls)
    mes_atual = hoje.replace(day=1)
    totais_fechados: dict[date, Leitura] = {}
    for mes, slugs in slugs_por_mes.items():
        if mes >= mes_atual or encerrada_portal:
            continue
        if _mes_fechado_pronto_para_conferencia(mes, slugs, leituras.get(mes, []), lidas):
            if time.monotonic() >= prazo:
                _registrar_falha(falhas, "sem_tempo")
                break
            pagina.wait_for_timeout(PAUSA_MS)
            totais_fechados[mes] = consultar_total_mes(pagina, mes, hoje)
    return descobertas, leituras, totais_fechados, falhas


def rodar(engine: Engine, tenant: UUID, prazo: float) -> bool:
    """Coleta cotações da Justos usando a aba já logada, uma transação por mês."""
    if time.monotonic() >= prazo:
        print("justos_cotacoes: sem_tempo")
        return False
    agora = datetime.now(UTC)
    hoje = agora.astimezone(FUSO).date()
    mes_atual = hoje.replace(day=1)
    try:
        with Session(engine) as db:
            alvos, guardados, lidas = _planejar(db, tenant, hoje)
        if not alvos:
            return True
        descobertas, leituras, totais_fechados, falhas = listas.ler_na_aba(
            "justos",
            lambda pagina: _coletar_na_aba(pagina, alvos, guardados, lidas, hoje, prazo),
        )
        for mes, ligacoes in descobertas.items():
            leituras_mes = leituras.get(mes, [])
            if not leituras_mes:
                continue
            for li in leituras_mes:
                if li.falha:
                    _registrar_falha(falhas, li.falha)
            with Session(engine) as db, db.begin():
                incompleto = gravar_cotacoes(db, tenant, mes, leituras_mes, ligacoes, agora)
                if mes < mes_atual and not incompleto:
                    total_mes = totais_fechados.get(mes)
                    soma = db.scalar(
                        text("""SELECT coalesce(sum(total), 0) FROM justos_cotacoes
                            WHERE tenant_id = :t AND competencia = :m"""),
                        {"t": tenant, "m": mes},
                    )
                    if total_mes is None or total_mes.falha is not None or total_mes.total != soma:
                        db.execute(
                            text("""UPDATE justos_cotacoes_meses SET incompleto = true
                                WHERE tenant_id = :t AND competencia = :m"""),
                            {"t": tenant, "m": mes},
                        )
                        if total_mes is None:
                            _registrar_falha(falhas, "sem_tempo")
                        elif total_mes.falha is not None:
                            _registrar_falha(falhas, total_mes.falha)
                        else:
                            _registrar_falha(falhas, "soma_divergente")
        if falhas:
            print(f"justos_cotacoes: {falhas[0]}")
            return False
        print("justos_cotacoes: concluida")
        return True
    except FalhaLista as erro:
        print(f"justos_cotacoes: {erro}")
    except SQLAlchemyError:
        print("justos_cotacoes: falha_banco")
    except PlaywrightError:
        print("justos_cotacoes: erro_portal")
    except Exception:  # noqa: BLE001 — nunca vaza dado do portal
        print("justos_cotacoes: erro_inesperado")
    return False
