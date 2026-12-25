"""Cancelamentos da Justos (spec 052): emitida pelo número original de parcelas e o que saiu depois.

O portal encolhe o número de parcelas quando cancela, então o original é guardado na primeira vez
que a apólice aparece sem cancelamento. No banco ela é só um HMAC com segredo do ambiente: nada
daqui vai para log ou aviso além do código do motivo.
"""

import hmac
import os
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.cadastros.listas import FalhaLista
from app.justos.coletor import FUSO, Apuracao, Emissao, Extrato, Linha, _centavos, somar

SEGREDO = "JUSTOS_APOLICE_SEGREDO"
MINIMO_SEGREDO = 32
# Contrato de um ano: o portal grava o fim natural com poucos dias de diferença.
DIAS_FIM_NATURAL = 355

# "vigente" é a suspensa ou a que chegou ao fim do contrato: não foi cancelada, mas não está ativa.
Situacao = Literal["ativa", "vigente", "cancelada"]
Lista = dict[str, Situacao]  # policy_uuid da anual, só na memória

_LER_LISTA = """async (ano) => {
    const token = localStorage.getItem('token');
    if (!token) return {erro: 'navegador_sem_login'};
    const txt = v => typeof v === 'string' ? v : null;
    const linhas = [];
    let total = null;
    for (let pagina = 1; pagina <= 1000; pagina++) {
        let corpo;
        try {
            const resposta = await fetch(
                'https://api.justos.com.br/consulting/policies'
                    + `?created_from=2020-01-01&created_to=${ano}-12-31`
                    + `&page=${pagina}&per_page=100`,
                {headers: {Authorization: `Bearer ${token}`}, redirect: 'error',
                 signal: AbortSignal.timeout(30000)});
            if (!resposta.ok) return {erro: 'erro_portal'};
            corpo = await resposta.json();
        } catch {
            return {erro: 'erro_portal'};
        }
        const t = corpo?.meta?.total;
        if (!Array.isArray(corpo?.data) || !Number.isInteger(t) || t < 0) {
            return {erro: 'formato_novo resposta'};
        }
        if (pagina === 1) total = t;
        if (t !== total || corpo.data.length !== Math.min(100, total - linhas.length)) {
            return {erro: 'paginacao_incompleta'};
        }
        for (const l of corpo.data) {
            linhas.push({apolice: txt(l?.policy_uuid), tipo: txt(l?.policy_type),
                situacao: txt(l?.status),
                inicio: txt(l?.valid_from), fim: txt(l?.valid_until)});
        }
        if (linhas.length === total) return {linhas};
    }
    return {erro: 'paginacao_incompleta'};
}"""


def segredo() -> bytes | None:
    valor = os.environ.get(SEGREDO, "").strip()
    return valor.encode() if len(valor) >= MINIMO_SEGREDO else None


def _dia(valor: str | None) -> date:
    try:
        quando = datetime.fromisoformat(valor or "")
    except ValueError:
        raise FalhaLista("formato_novo vigencia") from None
    return quando.astimezone(FUSO).date() if quando.tzinfo else quando.date()


def interpretar(bruto: dict[str, Any]) -> Lista:
    """Situação de cada anual. Cancelada é a inativa que terminou antes do fim do contrato."""
    if "erro" in bruto:
        raise FalhaLista(bruto["erro"])
    lista: Lista = {}
    vistas: set[str] = set()
    for li in bruto["linhas"]:
        if (
            not li["apolice"]
            or li["tipo"] not in ("annual", "monthly")
            or li["situacao"] not in ("active", "suspended", "inactive")
        ):
            raise FalhaLista("formato_novo apolice")
        if li["apolice"] in vistas:  # a ordem mudou entre páginas: outra apólice se perdeu
            raise FalhaLista("linha_repetida")
        vistas.add(li["apolice"])
        if li["tipo"] == "monthly":  # a mensal se resolve pelo extrato
            continue
        if li["situacao"] == "active":
            lista[li["apolice"]] = "ativa"
            continue
        cancelada = (
            li["situacao"] == "inactive"
            and (_dia(li["fim"]) - _dia(li["inicio"])).days < DIAS_FIM_NATURAL
        )
        lista[li["apolice"]] = "cancelada" if cancelada else "vigente"
    return lista


def ler_lista(pagina: Page, hoje: date) -> Lista | None:
    """None quando o portal não entrega a lista inteira: a coleta do extrato segue sem ela."""
    try:
        return interpretar(pagina.evaluate(_LER_LISTA, hoje.year))
    except FalhaLista as falha:
        print(f"justos_renda: lista de apolices {falha}")
    except (KeyError, TypeError, AttributeError, PlaywrightError):
        print("justos_renda: lista de apolices falha_na_leitura")
    return None


@dataclass(frozen=True)
class Guardada:
    parcelas: int | None  # número original; None quando já estava cancelada na primeira vista
    emitido: int = field(repr=False)
    cancelado: int = field(repr=False)
    a_conferir: str | None
    # Quanto o desconto de mês fechado, feito pela regra anterior, difere do emitido menos o pago;
    # None quando foi guardado por ela e ainda não foi comparado.
    diferenca: int | None = field(default=0, repr=False)
    em_mes_fechado: bool = False  # tem desconto em mês fechado


def pago_comprovado(linhas: Iterable[Linha], parcelas: int) -> int | None:
    """Soma das parcelas da anual que o extrato prova como pagas, já com os estornos. Cada linha
    positiva é uma cobrança paga: a parcela em atraso não aparece no extrato. None quando falta
    alguma das `parcelas` que o portal mostra, quando alguma linha traz outro total, quando uma
    aparece cobrada duas vezes sem o estorno inteiro ou quando o estorno não tem a cobrança."""
    por_parcela: dict[int, list[Decimal]] = defaultdict(list)
    for li in linhas:
        if li.parcela:
            if li.parcela[1] != parcelas:
                return None
            por_parcela[li.parcela[0]].append(li.premio)
    if not por_parcela.keys() >= set(range(1, parcelas + 1)):
        return None
    for premios in por_parcela.values():
        cobrancas = sum(p > 0 for p in premios)
        if not cobrancas or cobrancas - sum(p < 0 for p in premios) > 1:
            return None
        if not 0 <= sum(premios) <= max(premios):
            return None
    return _centavos(sum((sum(p, Decimal(0)) for p in por_parcela.values()), Decimal(0)))


def situar(
    e: Emissao,
    situacao: Situacao | None,
    lista_lida: bool,
    antes: Guardada | None,
    pago: int | None,
) -> Guardada:
    """Emitido e cancelado de uma apólice hoje; `pago` é o `pago_comprovado` da anual. O que o
    portal não prova fica a conferir."""
    if not e.anual:
        if e.cobrada_de_novo:
            return Guardada(1, e.centavos, 0, "cobrada_de_novo")
        return Guardada(1, e.centavos, e.centavos if e.devolvida_em else 0, None)
    original = antes.parcelas if antes else None
    emitido = antes.emitido if antes and original else e.centavos
    # Sair do extrato apaga o motivo anterior: sem número guardado, segue desconhecido na volta.
    sem_original = antes is not None and (
        antes.a_conferir == "original_desconhecido"
        or (original is None and antes.a_conferir == "fora_do_extrato")
    )
    if situacao is None:
        motivo = "fora_da_lista" if antes is None or lista_lida else antes.a_conferir
        if motivo == "fora_do_extrato":  # voltou ao extrato: a ausência acabou
            motivo = None
        return Guardada(
            original,
            emitido,
            antes.cancelado if antes else 0,
            "original_desconhecido" if sem_original else motivo,
            antes.diferenca if antes else 0,
        )
    if original is None:
        if situacao == "cancelada" or sem_original:
            return Guardada(None, e.centavos, 0, "original_desconhecido")
        original = e.parcelas
    if situacao != "cancelada":
        if e.parcelas != original:
            return Guardada(original, emitido, 0, "parcelas_mudaram")
        return Guardada(original, e.centavos, 0, None)
    if original == 1:
        return Guardada(original, emitido, 0, "a_vista")
    if antes and e.parcelas < original:
        # O que já saiu em mês fechado não muda pela regra nova nem por falta de prova.
        fechado = antes.cancelado if antes.em_mes_fechado else 0
        diferenca = antes.diferenca
        if pago is None:
            return Guardada(original, emitido, fechado, "pagamento_sem_prova", diferenca)
        devido = max(0, emitido - pago)
        if diferenca is None:
            diferenca = fechado - devido if fechado else 0
        cancelado = min(emitido, max(0, devido + diferenca))
        return Guardada(original, emitido, cancelado, None, diferenca)
    motivo = "sem_reducao" if e.parcelas == original else "parcelas_mudaram"
    return Guardada(original, emitido, 0, motivo)


# Com o mês da emissão publicado para outro titular, a posição de agora não vai para ele.
_MES_DE_OUTRO = """EXISTS(SELECT 1 FROM justos_renda_competencias c
    JOIN justos_renda_importacoes i ON i.tenant_id=c.tenant_id AND i.id=c.importacao_id
    WHERE c.tenant_id=a.tenant_id AND i.usuario_id<>:u
      AND c.competencia=date_trunc('month',a.emissao)::date)"""


def _codigo(chave: bytes, tenant: UUID, apolice: str) -> str:
    return hmac.digest(chave, f"{tenant}:{apolice}".encode(), "sha256").hex()


def aplicar(
    db: Session, tenant: UUID, titular: UUID, extratos: list[Extrato], apuracao: Apuracao,
    lista: Lista | None, agora: datetime, abertura: date, fechados: Collection[date] = (),
) -> tuple[Apuracao, str | None, bool]:  # fmt: skip
    """Apuração com a emitida original e os descontos das Metas, o motivo de não ter conferido e
    se as emissões saíram do que está guardado. Falha aqui nunca derruba a coleta.
    `fechados`: meses que não saem desta leitura, porque há defeito em algum mês antigo (spec 046,
    regra 15). Ficam fora da soma, mas as linhas deles ainda dizem o que foi pago."""
    abertos = [e for e in extratos if e.mes not in fechados]
    chave = segredo()
    falha = "segredo_ausente"
    if chave:
        try:
            with db.begin_nested():
                emissoes = _conciliar(
                    db, tenant, chave, extratos, apuracao, lista, agora, abertura, bool(fechados)
                )
                ajustes = _descontos(db, tenant, titular, abertura)
                dias, meses = somar(abertos, emissoes, ajustes)
                if lista is not None and not apuracao.ilegiveis:  # a linha pode estar no ilegível
                    _contar_sem_linha(db, tenant, extratos, lista)
            conferida = replace(apuracao, emissoes=emissoes, dias=dias, meses=meses)
            return conferida, None if lista is not None else "lista_indisponivel", True
        except FalhaLista as erro:
            falha = str(erro)
        except Exception:  # noqa: BLE001 — a mensagem pode trazer dado do portal: só o código
            falha = "falha_nas_apolices"
    # Sem os originais, o portal já encolheu a anual dos meses abertos: só vale o desconto guardado
    # de emissão de mês fechado, senão a mesma apólice sairia duas vezes.
    ajustes = _descontos(db, tenant, titular, abertura, so_fechadas=True)
    for e in apuracao.emissoes:  # a mensal devolvida em mês aberto se prova pelo próprio extrato
        if e.dia >= abertura and e.devolvida_em and not e.cobrada_de_novo:
            ajustes[e.devolvida_em] = ajustes.get(e.devolvida_em, 0) - e.centavos
    dias, meses = somar(abertos, apuracao.emissoes, ajustes)
    return replace(apuracao, dias=dias, meses=meses), falha, False


def _contar_sem_linha(db: Session, tenant: UUID, extratos: list[Extrato], lista: Lista) -> None:
    """Anual ativa na lista e sem nenhuma linha no extrato: só pendência, não soma nada."""
    no_extrato = {li.apolice for e in extratos for li in e.linhas}
    n = sum(s == "ativa" and apolice not in no_extrato for apolice, s in lista.items())
    db.execute(
        text("UPDATE justos_coleta_config SET anuais_sem_linha=:n WHERE tenant_id=:t"),
        {"t": tenant, "n": n},
    )


def _conciliar(
    db: Session, tenant: UUID, chave: bytes, extratos: list[Extrato], apuracao: Apuracao,
    lista: Lista | None, agora: datetime, abertura: date, manter_fechadas: bool,
) -> list[Emissao]:  # fmt: skip
    """Com `manter_fechadas`, o registro de emissão de mês fechado fica como está, e a apólice nova
    desse mês espera; só o cancelamento comprovado ainda vira movimento, sobre o valor guardado. A
    `diferenca_regra` ainda vazia é a exceção: fica gravada na primeira comparação com prova, mesmo
    sem movimento, senão o estorno que vier depois passaria por anterior a ela e não descontaria.
    """
    dia_guardado: dict[str, date] = {}
    guardadas = {}
    for r in db.execute(
        text("""
            SELECT a.codigo,a.emissao,a.parcelas_originais,a.emitido_centavos,a.a_conferir,
                   a.diferenca_regra,coalesce(m.cancelado,0)::bigint AS cancelado,
                   coalesce(m.fechado,0)::bigint AS fechado
              FROM justos_apolices a LEFT JOIN LATERAL (
                  SELECT sum(centavos) AS cancelado,sum(centavos) FILTER (WHERE dia<:ab) AS fechado
                    FROM justos_apolices_movimentos
                   WHERE tenant_id=a.tenant_id AND codigo=a.codigo) m ON true
             WHERE a.tenant_id=:t"""),
        {"t": tenant, "ab": abertura},
    ):
        dia_guardado[r.codigo] = r.emissao
        guardadas[r.codigo] = Guardada(
            r.parcelas_originais,
            r.emitido_centavos,
            r.cancelado,
            r.a_conferir,
            r.diferenca_regra,
            r.fechado != 0,
        )
    # Na primeira conferência ainda não há o que manter.
    corte = abertura if manter_fechadas and guardadas else date.min
    atuais = {_codigo(chave, tenant, e.apolice): e for e in apuracao.emissoes}
    if guardadas and atuais and not guardadas.keys() & atuais.keys():
        raise FalhaLista("segredo_mudou")
    hoje = agora.astimezone(FUSO).date()
    por_apolice: dict[str, list[Linha]] = defaultdict(list)
    sem_prova: set[str] = set()  # tem linha em mês ilegível, que pode estar com valor errado
    for x in extratos:
        for li in x.linhas:
            por_apolice[li.apolice].append(li)
            if x.mes in apuracao.ilegiveis:
                sem_prova.add(li.apolice)
    saida, linhas, movimentos, diferencas = [], [], [], []
    for codigo, e in atuais.items():
        antes = guardadas.get(codigo)
        fixa = min(e.dia, dia_guardado.get(codigo, e.dia)) < corte
        if fixa and antes is None:
            saida.append(e)
            continue
        if fixa and antes and not e.anual:
            e = replace(e, centavos=antes.emitido)
        situacao = (lista or {}).get(e.apolice)
        pago = pago_comprovado(por_apolice[e.apolice], e.parcelas)
        if (
            antes
            and antes.diferenca is None
            and antes.em_mes_fechado
            and antes.cancelado
            and any(li.premio < 0 for li in por_apolice[e.apolice])
        ):
            # Não dá para saber se o estorno veio antes do fechamento: o desconto fica, a conferir.
            pago = None
        # O estorno pode ter sumido de qualquer mês ilegível desde a emissão, sem deixar linha.
        if e.apolice in sem_prova or any(m >= e.dia.replace(day=1) for m in apuracao.ilegiveis):
            pago = None
        nova = situar(e, situacao, lista is not None, antes, pago)
        saida.append(replace(e, centavos=nova.emitido))
        if not fixa:
            linhas.append(
                {
                    "t": tenant,
                    "c": codigo,
                    "n": e.anual,
                    "d": e.dia,
                    "p": nova.parcelas,
                    "e": nova.emitido,
                    "v": agora,
                    "f": agora if lista is not None else None,
                    "a": nova.a_conferir,
                    "dr": nova.diferenca,
                    "co": e.corretora,
                    "ab": abertura,
                }
            )
        delta = nova.cancelado - (antes.cancelado if antes else 0)
        if delta and not (fixa and nova.a_conferir):
            # Vale o dia do estorno, que o extrato informa; se o mês dele já fechou, o dia de hoje.
            estorno = e.devolvida_em if delta > 0 else None
            dia = estorno if estorno and (antes is None or estorno >= abertura) else hoje
            movimentos.append({"t": tenant, "c": codigo, "d": dia, "v": delta})
        if (
            fixa
            and antes
            and antes.diferenca is None
            and nova.diferenca is not None
            and not nova.a_conferir
        ):
            diferencas.append({"t": tenant, "c": codigo, "dr": nova.diferenca})
    if linhas:
        db.execute(
            text("""
            INSERT INTO justos_apolices AS a (tenant_id,codigo,anual,emissao,parcelas_originais,
                emitido_centavos,vista_em,conferida_em,a_conferir,corretora,diferenca_regra)
            VALUES(:t,:c,:n,:d,:p,:e,:v,:f,:a,:co,:dr)
            ON CONFLICT (tenant_id,codigo) DO UPDATE SET emissao=EXCLUDED.emissao,
                parcelas_originais=EXCLUDED.parcelas_originais,
                emitido_centavos=EXCLUDED.emitido_centavos,a_conferir=EXCLUDED.a_conferir,
                diferenca_regra=EXCLUDED.diferenca_regra,
                conferida_em=coalesce(EXCLUDED.conferida_em,a.conferida_em),
                corretora=CASE WHEN a.emissao<:ab  -- mês fechado não troca de corretora
                    THEN coalesce(a.corretora,EXCLUDED.corretora)
                    ELSE coalesce(EXCLUDED.corretora,a.corretora) END"""),
            linhas,
        )
    if movimentos:
        db.execute(
            text("""
            INSERT INTO justos_apolices_movimentos AS m (tenant_id,codigo,dia,centavos)
            VALUES(:t,:c,:d,:v)
            ON CONFLICT (tenant_id,codigo,dia) DO UPDATE SET centavos=m.centavos+EXCLUDED.centavos
            """),
            movimentos,
        )
    if diferencas:
        db.execute(
            text(
                "UPDATE justos_apolices SET diferenca_regra=:dr"
                " WHERE tenant_id=:t AND codigo=:c AND diferenca_regra IS NULL"
            ),
            diferencas,
        )
    db.execute(
        text(
            # Se contou no mês da emissão (`nunca_contou`), quem diz é a publicação (justos_fechar).
            "UPDATE justos_apolices SET a_conferir='fora_do_extrato'"
            " WHERE tenant_id=:t AND codigo<>ALL(:c) AND emissao>=:d"
        ),
        {"t": tenant, "c": list(atuais), "d": corte},
    )
    return saida


def _descontos(
    db: Session, tenant: UUID, titular: UUID, abertura: date, so_fechadas: bool = False
) -> dict[date, int]:
    """O que sai das Metas em cada dia: cancelamento no mesmo mês da emissão, ou de apólice que já
    contou para o titular. Emissão de mês aberto conta se a posição sendo gravada a leva para o
    mês: apólice no extrato e mês sem lançamento manual nem de outro titular. Emissão de mês fechado
    (antes de `abertura`) conta se já estava em mês publicado. `so_fechadas` ignora as abertas.

    Posição sem `com_apolices` tem a emissão crua do portal: a anual contou inteira só se foi lida
    antes do primeiro cancelamento, porque depois dele o portal a encolheu; a mensal nunca encolhe.
    A primeira conferência do tenant não sabe quando cada apólice apareceu: vale a data dela."""
    return {
        r.dia: -r.centavos
        for r in db.execute(
            text(f"""
            SELECT m.dia,sum(m.centavos)::bigint AS centavos
              FROM justos_apolices_movimentos m
              JOIN justos_apolices a ON a.tenant_id=m.tenant_id AND a.codigo=m.codigo
             WHERE m.tenant_id=:t
               AND (NOT :f OR a.emissao<:ab)
               AND (date_trunc('month',a.emissao)=date_trunc('month',m.dia)
                        AND a.a_conferir IS DISTINCT FROM 'fora_do_extrato'
                    OR date_trunc('month',a.emissao)<>date_trunc('month',m.dia)
                        AND a.emissao>=:ab
                        AND a.a_conferir IS DISTINCT FROM 'fora_do_extrato'
                        AND NOT {_MES_DE_OUTRO}
                        AND NOT EXISTS(SELECT 1 FROM metas_vendas v
                             WHERE v.tenant_id=a.tenant_id AND v.seguradora_codigo='justos'
                               AND date_trunc('month',v.data)=date_trunc('month',a.emissao))
                        AND NOT EXISTS(SELECT 1 FROM metas_acumulados v
                             WHERE v.tenant_id=a.tenant_id AND v.seguradora_codigo='justos'
                               AND date_trunc('month',v.data)=date_trunc('month',a.emissao))
                    OR date_trunc('month',a.emissao)<>date_trunc('month',m.dia)
                        AND a.emissao<:ab AND NOT a.nunca_contou AND EXISTS(
                        SELECT 1 FROM justos_renda_competencias c
                          JOIN justos_renda_importacoes i
                            ON i.tenant_id=c.tenant_id AND i.id=c.importacao_id
                         WHERE c.tenant_id=a.tenant_id AND i.usuario_id=:u
                           AND (i.com_apolices OR NOT a.anual
                                OR (i.gerado_em AT TIME ZONE 'America/Sao_Paulo')::date<(
                                    SELECT min(p.dia) FROM justos_apolices_movimentos p
                                     WHERE p.tenant_id=a.tenant_id AND p.codigo=a.codigo))
                           AND c.competencia=date_trunc('month',a.emissao)::date
                           AND i.fim>=a.emissao
                           AND (i.gerado_em>=a.vista_em OR a.vista_em=(
                                SELECT min(p.vista_em) FROM justos_apolices p
                                 WHERE p.tenant_id=a.tenant_id))))
             GROUP BY m.dia HAVING sum(m.centavos)<>0"""),
            {"t": tenant, "u": titular, "ab": abertura, "f": so_fechadas},
        )
    }
