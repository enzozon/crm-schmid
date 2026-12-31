"""Coletor da produção da Justos em modo de conferência (spec 046, entrega 1).

    python -m app.justos.coletor --conferir [--valores]

Lê o extrato mês a mês pela aba já logada do Chrome dos robôs, calcula as Metas e confere com o
resumo do portal. Não grava nada e não faz login. A saída só tem contagens e motivos; valores em
reais apenas com --valores. Token, segurado, placa e CPF nunca chegam ao Python; da corretora, só o
CNPJ.
"""

import argparse
import sys
from collections import defaultdict
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal
from zoneinfo import ZoneInfo

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from pydantic import ValidationError

from app.cadastros import listas
from app.cadastros.listas import FalhaLista
from app.justos.schemas import DiaJustos, MesJustos

FUSO = ZoneInfo("America/Sao_Paulo")
PRIMEIRO_MES = date(2025, 4, 1)  # começo do histórico no portal
METAS_DESDE = date(2026, 1, 1)
PESSOA_FISICA = "pf"  # corretora com CPF: o número fica na página
_CENTAVO = Decimal("0.01")
# Sessão ou portal: valem para a leitura toda, não são defeito de um mês.
_DA_LEITURA = {"navegador_sem_login", "erro_portal", "excesso_de_consultas"}
ESPERA_REDE_MS = 30_000

# Os números saem como texto (a menor forma decimal exata) para a conta nunca passar por float.
_LER_MES = """async (mes) => {
    const token = localStorage.getItem('token');
    if (!token) return {erro: 'navegador_sem_login'};
    const num = v => ['number', 'string'].includes(typeof v) ? String(v) : null;
    const txt = v => typeof v === 'string' ? v : null;
    const cnpj = v => typeof v !== 'string' ? null
        : /^[0-9]{14}$/.test(v) ? v : /^[0-9]{11}$/.test(v) ? 'pf' : null;
    const linhas = [];
    let total = null, resumo = null;
    for (let pagina = 1; pagina <= 1000; pagina++) {
        let corpo;
        try {
            const resposta = await fetch(
                'https://api.justos.com.br/consulting/production'
                    + `?month=${mes}&page=${pagina}&per_page=100`,
                {headers: {Authorization: `Bearer ${token}`}, redirect: 'error',
                 signal: AbortSignal.timeout(30000)});
            if (resposta.status === 401 || resposta.status === 403) {
                return {erro: 'navegador_sem_login'};
            }
            if (resposta.status === 429) return {erro: 'excesso_de_consultas'};
            if (!resposta.ok) return {erro: 'erro_portal'};
            corpo = await resposta.json();
        } catch (e) {
            // Corpo inteiro que não é JSON é formato novo; queda no transporte tem outro erro.
            return e instanceof SyntaxError ? {erro: 'formato_novo resposta'}
                : {erro: 'erro_portal', rede: true};
        }
        const s = corpo?.summary, t = corpo?.meta?.total;
        if (!Array.isArray(corpo?.data) || !s || !Number.isInteger(t) || t < 0) {
            return {erro: 'formato_novo resposta'};
        }
        if (pagina === 1) {
            total = t;
            resumo = {mes: txt(s.month), comissao: num(s.statement_gross),
                premio: num(s.signed_premium_base_total), emissoes: num(s.bilhetes_issued),
                provisorio: typeof s.is_provisional === 'boolean' ? s.is_provisional : null};
        }
        if (t !== total || corpo.data.length !== Math.min(100, total - linhas.length)) {
            return {erro: 'paginacao_incompleta'};
        }
        for (const l of corpo.data) {
            const p = l?.installment;
            linhas.push({tipo: txt(l?.leg), apolice: txt(l?.policy_uuid),
                premio: num(l?.signed_premium_base), comissao: num(l?.commission),
                movido_em: txt(l?.moved_at), corretora: cnpj(l?.partner?.cpf_cnpj),
                parcela: p === null ? null : [num(p?.current), num(p?.total)]});
        }
        if (linhas.length === total) return {linhas, total, resumo};
    }
    return {erro: 'paginacao_incompleta'};
}"""


@dataclass(frozen=True)
class Linha:
    tipo: Literal["annual", "monthly"]
    apolice: str = field(repr=False)  # só na memória da coleta
    premio: Decimal
    comissao: Decimal | None  # vazia enquanto o mês é provisório
    dia: date  # moved_at no fuso de São Paulo
    movido_em: datetime
    parcela: tuple[int, int] | None  # (atual, total); None na mensal
    # CNPJ, PESSOA_FISICA ou None quando o portal não disse: só o detalhe por corretora falha.
    corretora: str | None = field(repr=False)


@dataclass(frozen=True)
class Extrato:
    mes: date
    linhas: list[Linha]
    total: int
    premio: Decimal
    comissao: Decimal
    provisorio: bool
    # Mês fechado que não deu para ler inteiro: as linhas só dizem que apólices já existiam.
    defeito: str | None = None
    # `bilhetes_issued` do resumo, só para a prova: cobranças mensais e parcelas 1 das anuais.
    emissoes: int | None = None


@dataclass(frozen=True)
class Emissao:
    """Uma apólice que conta na produção, no dia em que foi emitida."""

    corretora: str | None = field(repr=False)
    dia: date
    centavos: int = field(repr=False)  # anual: parcela 1 x parcelas que o portal mostra hoje
    apolice: str = field(repr=False)  # só na memória da coleta
    anual: bool
    parcelas: int
    devolvida_em: date | None = None  # mensal: estorno integral logo depois da primeira cobrança
    cobrada_de_novo: bool = False  # mensal devolvida que voltou a ter cobrança


@dataclass(frozen=True)
class Apuracao:
    dias: list[DiaJustos]
    meses: list[MesJustos]
    anuais_sem_parcela_1: int  # regra 7
    mensais_sem_cobranca: int  # primeiro mês só com estorno: não há prêmio para as Metas
    mensais_com_duas_cobrancas: int  # no primeiro mês; só a primeira entra nas Metas
    anuais_com_estorno: int  # a devolução reduz a comissão; nas Metas fica a conferir
    estornos_sem_cobranca: int  # anual: devolução sem a cobrança dela no extrato, a conferir
    dia_fora_do_extrato: int  # mensal ou parcela 1 datada, em São Paulo, fora do mês do extrato
    defeitos: dict[date, str]  # mês fechado e motivo: os números dele não saem desta leitura
    # Dos meses com defeito, aqueles em que o prêmio não é confiável ou pode faltar linha.
    ilegiveis: list[date]
    emissoes: list[Emissao] = field(repr=False)  # para os detalhes das specs 051 e 052
    # Mensal e o mês em que seria venda: pode ter começado em um mês que não foi lido inteiro.
    a_conferir: dict[str, date] = field(repr=False)

    emissoes_historicas: dict[str, date] = field(default_factory=dict, repr=False)

    @property
    def mensais_a_conferir(self) -> int:
        return len(self.a_conferir)


def _numero(valor: Any, campo: str) -> Decimal:
    try:
        numero = Decimal(valor) if isinstance(valor, str) else None
    except InvalidOperation:
        numero = None
    if numero is None or not numero.is_finite():
        raise FalhaLista(f"formato_novo {campo}")
    return numero


def _inteiro(valor: Any) -> int:
    if not isinstance(valor, str) or not (valor.isascii() and valor.isdigit()):
        raise FalhaLista("formato_novo parcela")
    return int(valor)


def _linha(bruta: dict[str, Any]) -> Linha:
    tipo, apolice, parcela = bruta["tipo"], bruta["apolice"], bruta["parcela"]
    if tipo not in ("annual", "monthly") or not apolice or (parcela is None) != (tipo == "monthly"):
        raise FalhaLista("formato_novo tipo_apolice_ou_parcela")
    if parcela is not None:
        parcela = (_inteiro(parcela[0]), _inteiro(parcela[1]))
        if not 1 <= parcela[0] <= parcela[1]:
            raise FalhaLista("formato_novo parcela")
    try:
        movido_em = datetime.fromisoformat(bruta["movido_em"] or "")
    except ValueError:
        raise FalhaLista("formato_novo data") from None
    if movido_em.tzinfo is None:  # sem fuso não dá para saber o dia em São Paulo
        raise FalhaLista("data_sem_fuso")
    return Linha(
        tipo=tipo,
        apolice=apolice,
        premio=_numero(bruta["premio"], "premio"),
        comissao=None if bruta["comissao"] is None else _numero(bruta["comissao"], "comissao"),
        dia=movido_em.astimezone(FUSO).date(),
        movido_em=movido_em,
        parcela=parcela,
        corretora=bruta["corretora"],
    )


def _quantas(valor: Any) -> int | None:
    """Fora do formato vale como ausente: a produção não depende deste número."""
    lido = isinstance(valor, str) and valor.isascii() and valor.isdigit() and len(valor) < 10
    return int(valor) if lido else None


def extrato(mes: date, bruto: dict[str, Any]) -> Extrato:
    """Valida o que veio da página; qualquer campo fora do esperado recusa a coleta."""
    if "erro" in bruto:
        raise FalhaLista(bruto["erro"])
    resumo = bruto["resumo"]
    if (resumo["mes"] or "")[:7] != f"{mes:%Y-%m}" or resumo["provisorio"] is None:
        raise FalhaLista("formato_novo resumo")
    return Extrato(
        mes=mes,
        linhas=[_linha(linha) for linha in bruto["linhas"]],
        total=bruto["total"],
        premio=_numero(resumo["premio"], "resumo"),
        comissao=_numero(resumo["comissao"], "resumo"),
        provisorio=resumo["provisorio"],
        emissoes=_quantas(resumo.get("emissoes")),
    )


def meses_ate(fim: date) -> list[date]:
    meses, mes = [], PRIMEIRO_MES
    while mes <= fim:
        meses.append(mes)
        mes = date(mes.year + mes.month // 12, mes.month % 12 + 1, 1)
    return meses


def _aproveitar(mes: date, bruto: dict[str, Any], defeito: str) -> Extrato:
    """O que deu para ler de um mês fechado com defeito."""
    linhas = []
    for bruta in bruto.get("linhas", []):
        with suppress(FalhaLista):
            linhas.append(_linha(bruta))
    return Extrato(mes, linhas, len(linhas), Decimal(0), Decimal(0), False, defeito)


def ler_extratos(pagina: Page, hoje: date, abertura: date | None = None) -> list[Extrato]:
    """Defeito em mês anterior a `abertura`, já fechado, fica no próprio mês; nos outros, recusa."""
    listas._sessao(pagina)
    extratos = []
    repetiu = False
    for mes in meses_ate(hoje):
        bruto = pagina.evaluate(_LER_MES, f"{mes:%Y-%m}")
        if bruto.get("rede") and not repetiu:  # a conexão caiu: repete o mês, uma vez por leitura
            repetiu = True
            pagina.wait_for_timeout(ESPERA_REDE_MS)
            bruto = pagina.evaluate(_LER_MES, f"{mes:%Y-%m}")
        try:
            extratos.append(extrato(mes, bruto))
        except FalhaLista as falha:
            if abertura is None or mes >= abertura or str(falha) in _DA_LEITURA:
                raise
            extratos.append(_aproveitar(mes, bruto, str(falha)))
    return extratos


def _centavos(valor: Decimal) -> int:
    return int((valor * 100).quantize(Decimal(1), ROUND_HALF_UP))


def _estornada(premios: list[Decimal]) -> bool:
    """Uma cobrança e a devolução dela, inteira ou em parte, uma vez só."""
    return len(premios) == 2 and min(premios) < 0 <= sum(premios)


def _instante(li: Linha) -> tuple[datetime, Decimal]:
    return li.movido_em, li.premio


def _estornos(
    movimentos: list[tuple[date, Linha]],
) -> tuple[list[tuple[date, Linha]], list[tuple[date, Linha]]]:
    """Devoluções de uma anual: as que têm cobrança própria e as que não têm. A cobrança é da mesma
    parcela (o total pode ter mudado) e do mesmo valor, ainda não devolvida, e não é posterior nem
    no mês do extrato nem no instante. Instantes iguais valem: o portal repete a data da emissão."""
    livres = [(mes, li) for mes, li in movimentos if li.premio > 0]
    com: list[tuple[date, Linha]] = []
    sem: list[tuple[date, Linha]] = []
    for mes, li in sorted(movimentos, key=lambda m: (m[0], m[1].movido_em)):
        if li.premio >= 0:
            continue
        cobranca = next(
            (
                c
                for c in livres
                if c[0] <= mes
                and c[1].movido_em <= li.movido_em
                and c[1].premio == -li.premio
                and (c[1].parcela or (0,))[0] == (li.parcela or (0,))[0]
            ),
            None,
        )
        if cobranca:
            livres.remove(cobranca)
            com.append((mes, li))
        else:
            sem.append((mes, li))
    return com, sem


def _conferir(e: Extrato) -> None:
    """Regra 6: número de linhas e somas, até 1 centavo por linha."""
    if len(e.linhas) != e.total:
        raise FalhaLista(f"total_de_linhas_diverge {e.mes:%Y-%m}")
    # A ordem pode mudar entre páginas: uma linha repetida indica que outra se perdeu.
    # A exceção é o estorno da anual, que repete a apólice e a parcela; `apurar` confere a cobrança.
    iguais: dict[tuple[Any, ...], list[Decimal]] = defaultdict(list)
    for li in e.linhas:
        chave = (li.apolice, li.parcela) if li.parcela else (li.apolice, li.movido_em, li.premio)
        iguais[chave].append(li.premio)
    if any(len(premios) > 1 and not _estornada(premios) for premios in iguais.values()):
        raise FalhaLista(f"linha_repetida {e.mes:%Y-%m}")
    folga = _CENTAVO * len(e.linhas)
    if abs(sum((li.premio for li in e.linhas), Decimal(0)) - e.premio) > folga:
        raise FalhaLista(f"premio_diverge_do_resumo {e.mes:%Y-%m}")
    comissoes = [li.comissao for li in e.linhas if li.comissao is not None]
    if e.provisorio and not comissoes:
        return  # o portal só preenche a comissão por linha quando fecha o mês
    if len(comissoes) != len(e.linhas):
        raise FalhaLista(f"comissao_vazia {e.mes:%Y-%m}")
    if abs(sum(comissoes, Decimal(0)) - e.comissao) > folga:
        raise FalhaLista(f"comissao_diverge_do_resumo {e.mes:%Y-%m}")


def apurar(
    extratos: list[Extrato],
    hoje: date,
    abertura: date | None = None,
    guardadas: dict[str, date] | None = None,
) -> Apuracao:
    """Metas de 2026 em diante pelas regras 1 a 8. Defeito em mês aberto recusa tudo, nunca há
    resultado parcial. Em mês anterior a `abertura`, já fechado, vai para `defeitos` (regra 15), e
    quem grava mantém os números que o mês já tem; o que passa do limite nem entra em `meses`.
    `guardadas` é a emissão das apólices que o CRM já conhece, e None sem o segredo: aí, quando
    falta parte do histórico, não dá para dizer se uma mensal é nova."""
    if [e.mes for e in extratos] != meses_ate(hoje):
        raise FalhaLista("mes_faltando")

    def fechado(dia: date) -> bool:
        return abertura is not None and dia < abertura

    defeitos: dict[date, str] = {}
    ilegiveis: set[date] = set()  # as linhas podem faltar ou ter valor errado
    apolices: dict[str, list[tuple[date, Linha]]] = defaultdict(list)
    for e in extratos:
        try:
            if e.defeito:
                raise FalhaLista(e.defeito)
            _conferir(e)
        except FalhaLista as falha:
            if not fechado(e.mes):
                raise
            defeitos[e.mes] = str(falha)
            if not str(falha).startswith("comissao_"):  # o prêmio e as linhas já conferiram
                ilegiveis.add(e.mes)
        for li in dict.fromkeys(e.linhas) if e.mes in ilegiveis else e.linhas:
            apolices[li.apolice].append((e.mes, li))

    emissoes: list[Emissao] = []
    emissoes_historicas: dict[str, date] = {}
    sem_parcela_1 = sem_cobranca = duas_cobrancas = com_estorno = 0
    estornos_sem_cobranca = 0
    a_conferir: dict[str, date] = {}
    for movimentos in apolices.values():
        try:
            if len({li.tipo for _, li in movimentos}) != 1:
                raise FalhaLista("apolice_anual_e_mensal")
            anual = movimentos[0][1].tipo == "annual"
            conhecida = (guardadas or {}).get(movimentos[0][1].apolice)
            # Fora dos meses ilegíveis, a mensal só aparece em mês aberto: a linha antiga pode ser
            # espúria, e quem diz se a venda é de agora é o que o CRM já guardou.
            lidos = [(mes, li) for mes, li in movimentos if mes not in ilegiveis]
            if (
                not anual
                and len(lidos) < len(movimentos)
                and any(li.premio > 0 for _, li in lidos)
                and not fechado(lidos[0][0])
            ):
                if guardadas is None:
                    raise FalhaLista(defeitos[min(ilegiveis)])
                if conhecida is None:
                    primeira = min((li for _, li in lidos if li.premio > 0), key=_instante)
                    a_conferir[primeira.apolice] = primeira.dia.replace(day=1)
                    continue
                if not fechado(conhecida):
                    movimentos = lidos
            primeiro_mes = movimentos[0][0]  # os extratos vêm em ordem de mês
            depois: list[Linha] = []
            if anual:
                primeiras = sorted(
                    ((mes, li) for mes, li in movimentos if li.parcela and li.parcela[0] == 1),
                    key=lambda m: -m[1].premio,
                )
                devolvidas, sem_par = _estornos(movimentos)
                estornos_sem_cobranca += sum(mes >= METAS_DESDE for mes, _ in sem_par)
                # Depois da única cobrança só pode haver devolução, inteira ou em parte. Quanto dela
                # vale como desconto é a spec 052 que diz.
                if any(
                    li.premio >= 0
                    or mes < primeiras[0][0]
                    or li.movido_em < primeiras[0][1].movido_em
                    for mes, li in primeiras[1:]
                ):
                    raise FalhaLista("parcela_1_repetida")
                # Só o estorno, e a cobrança pode estar em um mês que não foi lido inteiro.
                orfa = bool(primeiras) and (
                    primeiras[0][1].premio < 0 and any(m < primeiras[0][0] for m in ilegiveis)
                )
                if orfa:
                    continue
                if not primeiras:
                    sem_parcela_1 += primeiro_mes >= METAS_DESDE
                    continue
                mes_emissao, emissao = primeiras[0]
                if emissao.premio <= 0:
                    raise FalhaLista("parcela_1_sem_premio")
                parcelas = emissao.parcela[1] if emissao.parcela else 1
                com_estorno += emissao.dia >= METAS_DESDE and bool(devolvidas)
            else:
                mes_emissao = primeiro_mes
                cobrancas = [li for mes, li in movimentos if mes == primeiro_mes and li.premio > 0]
                if not cobrancas:
                    sem_cobranca += primeiro_mes >= METAS_DESDE
                    continue
                duas_cobrancas += len(cobrancas) > 1 and primeiro_mes >= METAS_DESDE
                emissao = min(cobrancas, key=_instante)
                parcelas = 1
                depois = sorted(
                    (li for _, li in movimentos if li is not emissao),
                    key=lambda li: li.movido_em,
                )
                depois = [li for li in depois if li.movido_em >= emissao.movido_em]
            if emissao.dia > hoje:
                raise FalhaLista("emissao_futura")
            if emissao.dia < METAS_DESDE:
                if mes_emissao not in ilegiveis:
                    emissoes_historicas[emissao.apolice] = emissao.dia
                continue
            # O valor não é confiável ou, na mensal, a devolução pode estar no que faltou ler.
            if mes_emissao in ilegiveis or (not anual and any(m > mes_emissao for m in ilegiveis)):
                if not fechado(emissao.dia):
                    raise FalhaLista(defeitos.get(mes_emissao) or defeitos[max(ilegiveis)])
                continue
            if any(m < mes_emissao for m in ilegiveis):  # pode ter começado no que faltou ler
                if conhecida and conhecida.replace(day=1) != emissao.dia.replace(day=1):
                    if anual:
                        raise FalhaLista("parcela_1_repetida")
                    if not fechado(conhecida):  # contou em outro mês ainda aberto
                        a_conferir[emissao.apolice] = min(conhecida, emissao.dia).replace(day=1)
                    continue
                if conhecida is None and not anual:
                    if not fechado(emissao.dia):
                        if guardadas is None:
                            raise FalhaLista(defeitos[min(ilegiveis)])
                        a_conferir[emissao.apolice] = emissao.dia.replace(day=1)
                    continue
        except FalhaLista as falha:
            # Só a cobrança mensal e a parcela 1 viram venda: o defeito é dos meses em que estão.
            # Com o tipo trocado não se sabe qual linha está errada: valem todas.
            de_venda = [
                (mes, li)
                for mes, li in movimentos
                if li.parcela is None
                or li.parcela[0] == 1
                or str(falha) == "apolice_anual_e_mensal"
            ]
            if not all(fechado(mes) and fechado(li.dia) for mes, li in de_venda):
                raise
            for mes, _ in de_venda:
                defeitos.setdefault(mes, str(falha))
            continue
        devolvida = bool(depois) and depois[0].premio == -emissao.premio
        emissoes.append(
            Emissao(
                corretora=emissao.corretora,
                dia=emissao.dia,
                centavos=_centavos(emissao.premio * parcelas),
                apolice=emissao.apolice,
                anual=anual,
                parcelas=parcelas,
                devolvida_em=min(depois[0].dia, hoje) if devolvida else None,
                cobrada_de_novo=devolvida and any(li.premio > 0 for li in depois),
            )
        )

    dias: list[DiaJustos] = []
    meses: list[MesJustos] = []
    for e in extratos:
        try:
            do_mes = somar([e], emissoes, {})
        except FalhaLista as falha:
            if not fechado(e.mes):
                raise
            defeitos.setdefault(e.mes, str(falha))
            emissoes = [em for em in emissoes if em.dia.replace(day=1) != e.mes]
        else:
            dias += do_mes[0]
            meses += do_mes[1]
    return Apuracao(
        dias=dias,
        meses=meses,
        anuais_sem_parcela_1=sem_parcela_1,
        mensais_sem_cobranca=sem_cobranca,
        mensais_com_duas_cobrancas=duas_cobrancas,
        anuais_com_estorno=com_estorno,
        estornos_sem_cobranca=estornos_sem_cobranca,
        # Da parcela 2 em diante, e no estorno, o moved_at pode repetir a data da emissão.
        dia_fora_do_extrato=sum(
            li.dia.replace(day=1) != e.mes
            for e in extratos
            for li in e.linhas
            if li.parcela is None or (li.parcela[0] == 1 and li.premio > 0)
        ),
        defeitos=dict(sorted(defeitos.items())),
        ilegiveis=sorted(ilegiveis),
        emissoes=emissoes,
        a_conferir=a_conferir,
        emissoes_historicas=emissoes_historicas,
    )


def somar(
    extratos: list[Extrato], emissoes: list[Emissao], ajustes: dict[date, int]
) -> tuple[list[DiaJustos], list[MesJustos]]:
    """Dias e meses das Metas, só dos meses em `extratos`; `ajustes` traz o desconto (negativo) de
    cada dia, em centavos."""
    por_dia: dict[date, list[int]] = defaultdict(list)
    for emissao in emissoes:
        por_dia[emissao.dia].append(emissao.centavos)
    do_ano = [e for e in extratos if e.mes >= METAS_DESDE]
    lidos = {e.mes for e in do_ano}
    try:
        dias = [
            DiaJustos(
                date=dia,
                premium_cents=sum(por_dia.get(dia, [])),
                adjustment_cents=ajustes.get(dia, 0),
                documents=len(por_dia.get(dia, [])),
            )
            for dia in sorted({*por_dia, *ajustes})
            if dia.replace(day=1) in lidos
        ]
        meses = []
        for e in do_ano:
            do_mes = [d for d in dias if d.date.replace(day=1) == e.mes]
            meses.append(
                MesJustos(
                    month=e.mes,
                    premium_cents=sum(d.premium_cents for d in do_mes),
                    adjustment_cents=sum(d.adjustment_cents for d in do_mes),
                    documents=sum(d.documents for d in do_mes),
                    movement_cents=_centavos(e.premio),
                    movement_rows=e.total,
                    commission_csv_cents=None,
                    commission_panel_cents=_centavos(e.comissao),  # regra 4: valor do portal
                    commission_provisional=e.provisorio,
                )
            )
    except ValidationError:  # a mensagem do Pydantic traz o valor
        raise FalhaLista("valor_fora_do_limite") from None
    return dias, meses


def imprimir(extratos: list[Extrato], apuracao: Apuracao, valores: bool) -> None:
    def reais(centavos: int | None) -> str:
        return f"{Decimal(centavos or 0) / 100:.2f}"

    print(f"conferidos: meses={len(extratos)} linhas={sum(e.total for e in extratos)}")
    for m in apuracao.meses:
        texto = (
            f"{m.month:%Y-%m}: linhas={m.movement_rows} emissoes={m.documents}"
            f" provisorio={'sim' if m.commission_provisional else 'nao'}"
        )
        if valores:
            texto += (
                f" metas={reais(m.premium_cents)} movimentacao={reais(m.movement_cents)}"
                f" comissao={reais(m.commission_panel_cents)}"
            )
        print(texto)
    print(
        f"pendencias: anuais_sem_parcela_1={apuracao.anuais_sem_parcela_1}"
        f" mensais_sem_cobranca={apuracao.mensais_sem_cobranca}"
        f" mensais_com_duas_cobrancas={apuracao.mensais_com_duas_cobrancas}"
        f" anuais_com_estorno={apuracao.anuais_com_estorno}"
        f" estornos_sem_cobranca={apuracao.estornos_sem_cobranca}"
        f" dia_fora_do_extrato={apuracao.dia_fora_do_extrato}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.justos.coletor")
    parser.add_argument(
        "--conferir", action="store_true", required=True, help="lê e confere, sem gravar"
    )
    parser.add_argument(
        "--valores", action="store_true", help="mostra valores em reais (só para rodar à mão)"
    )
    args = parser.parse_args(argv)
    try:
        with listas.trava_chrome():
            hoje = datetime.now(FUSO).date()  # depois da espera pela trava
            extratos = listas.ler_na_aba("justos", lambda pagina: ler_extratos(pagina, hoje))
        apuracao = apurar(extratos, hoje)
    except FalhaLista as falha:
        print(str(falha), file=sys.stderr)
        return 1
    except (
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        ArithmeticError,
        OSError,
        PlaywrightError,
    ):
        print("falha_na_coleta", file=sys.stderr)
        return 1
    imprimir(extratos, apuracao, args.valores)
    from app.justos.corretoras import detalhar  # importa este módulo

    try:
        detalhes = detalhar(extratos, apuracao)
    except FalhaLista as falha:
        print(f"por corretora: falha {falha}")
        return 0
    for d in detalhes:
        print(
            f"por corretora {d.mes:%Y-%m}: corretoras={len(d.corretoras)}"
            f" comissao={d.comissao_vazia or 'confere'}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
