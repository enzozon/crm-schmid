"""Segundo cálculo da Justos (spec 053): refaz os números só do arquivo de prova gravado e compara
com a posição que o CRM vai publicar e com o resumo do portal.

Escrito a partir das specs 045, 046, 052 e 053 e da auditoria, sem importar nada do primeiro cálculo
(coletor.py, apolices.py, prova.py): copiar a regra dele repetiria o erro dele. Aqui nada muda o que
é publicado, e só saem códigos: nenhum valor vai para log ou aviso.
"""

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.robos.previa import raiz_estado

SEGURADORA = "justos"
REGRA, VERSAO = "justos_segundo_calculo", 3
HISTORICO = date(2025, 4, 1)  # a primeira cobrança de uma mensal pode estar em qualquer mês daqui
MEDIDAS = ("emitida", "cancelada", "liquida", "emissoes", "movimento", "linhas", "comissao")
DIAS_DE_CONTRATO = 355  # a inativa que durou menos foi cancelada (spec 052)
_SAO_PAULO = ZoneInfo("America/Sao_Paulo")
# A apólice segue cancelada e o extrato deixou de provar quanto foi pago ou voltou.
_PERDEU_A_PROVA = ("pagamento_sem_prova", "a_vista", "sem_reducao")
_GRAVIDADE = ("confere", "parcial", "diverge", "sem_prova")
ESTORNO_INSTAVEL = "estorno_instavel"


class _SemProva(Exception):
    """O código do motivo."""


@dataclass(frozen=True)
class _Lancamento:
    apolice: str
    anual: bool
    parcela: int
    parcelas: int
    quando: datetime
    premio: Decimal = field(repr=False)
    comissao: Decimal | None = field(repr=False)


@dataclass
class _Mes:
    sha256: str | None = None
    lancamentos: list[_Lancamento] = field(default_factory=list, repr=False)
    resumo: dict[str, Any] | None = field(default=None, repr=False)
    sem_prova: str | None = None  # por que o mês não pode ser conferido
    integro: bool = False  # as linhas são as que o portal diz ter, uma vez cada
    premio_certo: bool = False  # íntegro e sem defeito, ou com defeito só na comissão
    # Se cada apólice do mês está cancelada; None quando a vigência não dá para ler.
    canceladas: dict[str, bool | None] | None = field(default=None, repr=False)
    sem_lista: str | None = None  # por que o arquivo não tem a situação das apólices


@dataclass(frozen=True)
class _Venda:
    apolice: str
    anual: bool
    dia: date
    extrato: date  # mês do arquivo em que a emissão está
    parcelas: int
    premio: Decimal = field(repr=False)
    lancamento: _Lancamento = field(repr=False)


@dataclass
class _Vista:
    """A parcela 1 de uma anual como os arquivos a mostraram, da primeira à última coleta."""

    lancamento: _Lancamento
    cancelada: bool | None  # None quando o arquivo não diz
    primeira: datetime
    ultima: datetime


@dataclass(frozen=True)
class _NoCrm:
    """O que o CRM guardou da apólice (spec 052)."""

    emissao: date
    emitido: int = field(repr=False)
    parcelas: int | None
    mudaram: bool  # o número de parcelas mudou sem cancelamento: não se sabe qual vale
    anual: bool
    fora: bool  # saiu do extrato
    nunca_contou: bool
    vista_em: datetime
    regra_antiga: bool  # tem desconto que as regras de hoje não refazem

    @property
    def duvida(self) -> str | None:
        """Por que a emitida desta anual não pode sair "confere"."""
        if self.mudaram:
            return "parcelas_mudaram"
        return None if self.parcelas else "original_desconhecido"


@dataclass(frozen=True)
class _Publicada:
    com_apolices: bool
    fim: date
    gerada_em: datetime


@dataclass
class _Crm:
    """O que o banco sabe e o arquivo não: que apólices contaram e em que mês descontou."""

    abertura: date
    apolices: dict[str, _NoCrm]
    descontos: dict[str, dict[date, int]] = field(repr=False)  # apólice e dia
    publicadas: dict[date, _Publicada]  # do titular da posição conferida
    de_outros: set[date]  # meses publicados para outro titular
    manuais: set[date]
    ausentes: set[str] = field(default_factory=set)  # os arquivos confirmam que saiu do extrato

    def conta(self, apolice: str, emissao: date | None, mes: date) -> tuple[bool, str | None]:
        """Se o cancelamento visto em `mes` sai das Metas pelo que o CRM guardou, e o motivo quando
        nenhum arquivo confirma isso. `emissao` é a do arquivo; None se ele não a mostra."""
        a = self.apolices.get(apolice)
        pelo_crm = self._conta(apolice, a.emissao if a else emissao or mes, mes)
        pelo_arquivo = self._conta(apolice, emissao, mes) if emissao else pelo_crm
        if pelo_crm:
            return True, None if pelo_arquivo else "so_o_crm_prova"
        so_o_crm = pelo_crm is None or pelo_arquivo is not False
        return False, "so_o_crm_exclui" if so_o_crm else None

    def _conta(self, apolice: str, emissao: date, mes: date) -> bool | None:
        """A regra (spec 052, regras 6 e 7) com a emissão dada. None quando não sai das Metas só por
        uma marca do CRM."""
        a = self.apolices.get(apolice)
        da_emissao = emissao.replace(day=1)
        aberta = da_emissao >= self.abertura
        if da_emissao != mes and aberta and da_emissao in self.de_outros | self.manuais:
            return False
        if da_emissao == mes or aberta:
            if a and a.fora:
                return False if apolice in self.ausentes else None
            return True
        p = self.publicadas.get(da_emissao)
        if p is None or p.fim < emissao:
            return False
        if a is None:
            return True
        if a.nunca_contou:
            return None
        desconto = min(self.descontos.get(apolice, {}), default=None)
        inteira = (
            p.com_apolices
            or not a.anual
            or desconto is None
            or p.gerada_em.astimezone(_SAO_PAULO).date() < desconto
        )
        primeira = min(x.vista_em for x in self.apolices.values())
        contou = inteira and (p.gerada_em >= a.vista_em or a.vista_em == primeira)
        return True if contou else None


@dataclass
class _Cancelado:
    """O cancelado de um mês: o que os arquivos provam e o que só o CRM diz."""

    provado: int = field(default=0, repr=False)
    so_no_crm: int = field(default=0, repr=False)
    quantas: int = 0
    motivos: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class Resultado:
    mes: date
    medida: str
    situacao: str
    motivo: str | None
    portal: int | None = field(default=None, repr=False)
    arquivo: int | None = field(default=None, repr=False)
    banco: int | None = field(default=None, repr=False)
    sha256: str | None = None


def _em_centavos(valor: Decimal) -> int:
    return int(valor.scaleb(2).to_integral_value(ROUND_HALF_UP))


def _documento(tenant: UUID, mes: date, sha256: str) -> dict[str, Any]:
    """O arquivo gravado, se ainda for o mesmo. O caminho e o formato são os da spec 053."""
    try:
        dados = (raiz_estado() / "justos-prova" / str(tenant) / f"{sha256}.json").read_bytes()
    except OSError:
        raise _SemProva("sem_arquivo") from None
    if hashlib.sha256(dados).hexdigest() != sha256:
        raise _SemProva("arquivo_alterado")
    try:
        doc: dict[str, Any] = json.loads(dados)
        # O formato 1 não tinha a situação das apólices nem as emissões do portal.
        certo = doc["formato"] in (1, 2) and (doc["seguradora"], doc["mes"]) == (
            SEGURADORA,
            f"{mes:%Y-%m}",
        )
    except (ValueError, KeyError, TypeError):
        certo = False
    if not certo:
        raise _SemProva("arquivo_invalido")
    return doc


def _cancelada(apolice: dict[str, Any]) -> bool | None:
    """Inativa que terminou antes do fim do contrato; suspensa e fim natural não são."""
    if apolice["situacao"] != "inactive":
        return False
    if not apolice["inicio"] or not apolice["fim"]:
        return None
    inicio, fim = (
        (lido.astimezone(_SAO_PAULO) if lido.tzinfo else lido).date()
        for lido in map(datetime.fromisoformat, (apolice["inicio"], apolice["fim"]))
    )
    return (fim - inicio).days < DIAS_DE_CONTRATO


def _abrir(tenant: UUID, mes: date, sha256: str) -> _Mes:
    doc = _documento(tenant, mes, sha256)
    try:
        lancamentos = [
            _Lancamento(
                apolice=li["apolice"],
                anual=li["tipo"] == "annual",
                parcela=li["parcela"][0] if li["parcela"] else 1,
                parcelas=li["parcela"][1] if li["parcela"] else 1,
                quando=datetime.fromisoformat(li["movido_em"]).astimezone(_SAO_PAULO),
                premio=Decimal(li["premio"]),
                comissao=None if li["comissao"] is None else Decimal(li["comissao"]),
            )
            for li in doc["linhas"]
        ]
        resumo = doc["resumo"] and {
            "linhas": int(doc["resumo"]["linhas"]),
            "premio": Decimal(doc["resumo"]["premio"]),
            "comissao": Decimal(doc["resumo"]["comissao"]),
            "provisorio": bool(doc["resumo"]["provisorio"]),
            "emissoes": doc["resumo"].get("emissoes"),
        }
        defeito = doc["defeito"]
        canceladas, sem_lista = None, None
        if doc["formato"] == 1:
            sem_lista = "falta_situacao_da_apolice"
        elif not doc["lista_lida"]:
            sem_lista = "lista_nao_lida"
        else:
            canceladas = {a["apolice"]: _cancelada(a) for a in doc["apolices"]}
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
        raise _SemProva("arquivo_invalido") from None
    m = _Mes(sha256, lancamentos, resumo, canceladas=canceladas, sem_lista=sem_lista)
    if defeito:
        m.sem_prova = "mes_com_defeito"
    elif resumo is None:
        m.sem_prova = "sem_resumo"
    m.integro = (
        resumo is not None
        and len(lancamentos) == resumo["linhas"]
        and len(set(lancamentos)) == len(lancamentos)
        and abs(_soma(li.premio for li in lancamentos) * 100 - resumo["premio"] * 100)
        <= len(lancamentos)
    )
    m.premio_certo = m.integro and (not defeito or defeito.startswith("comissao_"))
    return m


def _soma(valores: Iterable[Decimal]) -> Decimal:
    return sum(valores, Decimal(0))


def _vendas(meses: dict[date, _Mes]) -> list[_Venda]:
    """Cada apólice vende uma vez. Anual: parcela 1 vezes o número de parcelas, no dia dela. Mensal:
    a primeira cobrança do primeiro mês em que aparece; se esse mês só tem estorno, nada."""
    historico: dict[str, list[tuple[date, _Lancamento]]] = defaultdict(list)
    for mes in sorted(meses):
        for li in meses[mes].lancamentos:
            historico[li.apolice].append((mes, li))
    vendas = []
    for apolice, linhas in historico.items():
        inicio = linhas[0][0]
        candidatas = [
            (mes, li)
            for mes, li in linhas
            if li.premio > 0 and (li.parcela == 1 if li.anual else mes == inicio)
        ]
        if not candidatas:
            continue
        extrato, li = min(candidatas, key=lambda c: (c[0], c[1].quando, c[1].premio))
        vendas.append(
            _Venda(apolice, li.anual, li.quando.date(), extrato, li.parcelas, li.premio, li)
        )
    return vendas


def _anteriores(
    db: Session, tenant: UUID, mes: date, antes: datetime
) -> Iterator[tuple[_Mes, datetime, datetime]]:
    """Os arquivos do mês em coletas passadas, do mais novo ao mais velho, um por conteúdo, com a
    primeira e a última coleta que o leram."""
    for r in db.execute(
        text(
            "SELECT sha256,min(lida_em) AS primeira,max(lida_em) AS ultima FROM justos_provas"
            " WHERE tenant_id=:t AND mes=:m AND lida_em<:a GROUP BY sha256 ORDER BY ultima DESC"
        ),
        {"t": tenant, "m": mes, "a": antes},
    ).all():
        try:
            lido = _abrir(tenant, mes, r.sha256)
        except _SemProva:
            continue
        if lido.integro and not lido.sem_prova:
            yield lido, r.primeira, r.ultima


def _historico(
    db: Session, tenant: UUID, vendas: list[_Venda], meses: dict[date, _Mes], agora: datetime
) -> dict[str, list[_Vista]]:
    """Os números de parcelas que os arquivos já mostraram de cada anual, com os de hoje. A procura
    não depende do original que o CRM guardou."""
    por_mes: dict[date, set[str]] = defaultdict(set)
    for v in vendas:
        if v.anual:
            por_mes[v.extrato].add(v.apolice)
    vistas: dict[str, dict[tuple[int, Decimal, bool | None], _Vista]] = defaultdict(dict)
    for mes, apolices in por_mes.items():
        hoje = (meses[mes], agora, agora)
        for lido, primeira, ultima in (hoje, *_anteriores(db, tenant, mes, agora)):
            for li in lido.lancamentos:
                if li.apolice not in apolices or li.parcela != 1 or li.premio <= 0:
                    continue
                cancelada = (lido.canceladas or {}).get(li.apolice)
                nova = _Vista(li, cancelada, primeira, ultima)
                vista = vistas[li.apolice].setdefault((li.parcelas, li.premio, cancelada), nova)
                vista.primeira = min(vista.primeira, primeira)
                vista.ultima = max(vista.ultima, ultima)
    return {apolice: list(numeros.values()) for apolice, numeros in vistas.items()}


def _original(
    vistas: list[_Vista], parcelas: int, ate: datetime
) -> tuple[_Lancamento | None, bool]:
    """O portal encolhe as parcelas quando cancela, e a emitida é pelo número original (spec 052).
    A parcela 1 de quando os arquivos mostravam mais do que `parcelas`, e se não dá para saber qual
    número vale: há mais de um acima, ele subiu antes de cair (#545), ou a apólice já estava
    cancelada na primeira vista."""
    vistas = [v for v in vistas if v.primeira <= ate]
    maiores = [v for v in vistas if v.lancamento.parcelas > parcelas]
    if not maiores:
        return None, False
    original = max(maiores, key=lambda v: v.ultima)
    subiu = any(
        v.lancamento.parcelas < original.lancamento.parcelas
        and v.primeira < max(m.ultima for m in maiores)
        and not v.cancelada  # a cancelada que voltou a ativa recupera o número dela
        for v in vistas
    )
    if (
        subiu
        or len({m.lancamento.parcelas for m in maiores}) > 1
        or min(vistas, key=lambda v: v.primeira).cancelada
    ):
        return None, True
    return original.lancamento, False


def _provadas(
    vendas: list[_Venda], vistas: dict[str, list[_Vista]], crm: dict[str, _NoCrm], agora: datetime
) -> tuple[dict[str, _Lancamento], set[str]]:
    """O original das anuais que encolheram e as que ficam em dúvida. Se as parcelas mudaram sem
    cancelamento, o arquivo antigo não prova nada."""
    provadas: dict[str, _Lancamento] = {}
    incertas: set[str] = set()
    for v in vendas:
        if v.anual and not (v.apolice in crm and crm[v.apolice].mudaram):
            original, incerta = _original(vistas.get(v.apolice, []), v.parcelas, agora)
            if original:
                provadas[v.apolice] = original
            if incerta:
                incertas.add(v.apolice)
    return provadas, incertas


def _pago(linhas: list[_Lancamento], parcelas: int) -> int | None:
    """O que o extrato comprova que foi pago da anual (spec 052, regra 2), já com os estornos; None
    se falta a cobrança de alguma parcela, se alguma linha não se explica ou se há mais estornos que
    cobranças e dois deles são iguais: pode ser o mesmo, lido duas vezes."""
    pago = Decimal(0)
    for n in range(1, parcelas + 1):
        premios = [li.premio for li in linhas if li.parcela == n]
        cobrancas = [p for p in premios if p > 0]
        estornos = [p for p in premios if p < 0]
        if not cobrancas or len(cobrancas) > len(estornos) + 1:
            return None
        iguais = {(li.quando, li.premio) for li in linhas if li.parcela == n and li.premio < 0}
        if len(estornos) > max(len(cobrancas), len(iguais)):
            return None
        if not 0 <= _soma(premios) <= max(cobrancas):
            return None
        pago += _soma(premios)
    return _em_centavos(pago) if all(li.parcelas == parcelas for li in linhas) else None


def _devolvido(linhas: list[_Lancamento]) -> int:
    """Os estornos, menos o que foi cobrado de novo depois deles."""
    total = -_soma(li.premio for li in linhas if li.premio < 0)
    for n in {li.parcela for li in linhas}:
        cobrancas = sorted(li.premio for li in linhas if li.parcela == n and li.premio > 0)
        total -= _soma(cobrancas[:-1])
    return _em_centavos(total)


_Estado = tuple[int | None, str | None]  # centavos cancelados, ou por que não se sabe


@dataclass(frozen=True)
class _Conta:
    """A conta do cancelado de uma anual em uma coleta, para refazer com outras linhas."""

    linhas: list[_Lancamento] = field(repr=False)
    parcelas: int
    emitido: int = field(repr=False)
    inteira: bool  # à vista ou sem redução: só vale o que voltou

    def valor(self) -> int | None:
        """None quando as linhas não provam o que foi pago."""
        pago = _pago(self.linhas, self.parcelas)
        if pago is None:
            return None
        cancelado = max(0, self.emitido - pago)
        return min(cancelado, _devolvido(self.linhas)) if self.inteira else cancelado

    def ate(self, dia: date) -> "_Conta":
        """A conta só com o que o extrato data até `dia`."""
        return replace(self, linhas=[li for li in self.linhas if li.quando.date() <= dia])

    def sem(self, perdidos: list[tuple[int, Decimal, Decimal]]) -> "_Conta":
        """A conta se estes estornos valessem só o que restou deles."""
        linhas = list(self.linhas)
        for parcela, premio, resto in perdidos:
            for i, li in enumerate(linhas):
                if (li.parcela, li.premio) == (parcela, premio):
                    linhas[i : i + 1] = [replace(li, premio=resto)] if resto else []
                    break
        return replace(self, linhas=linhas)


def _perdidos(antes: _Conta, agora: _Conta) -> list[tuple[int, Decimal, Decimal]]:
    """Parcela, valor e resto dos estornos que a coleta anterior mostrava e esta não. A data não
    conta. Estorno que entra na mesma parcela substitui o que saiu, até o valor dele."""
    saida = []
    for n in {li.parcela for li in antes.linhas}:
        velhos, novos = (
            sorted(li.premio for li in c.linhas if li.parcela == n and li.premio < 0)
            for c in (antes, agora)
        )
        for premio in list(velhos):
            if premio in novos:
                velhos.remove(premio)
                novos.remove(premio)
        cobertura = -_soma(novos)
        for premio in velhos:
            resto = min(-premio, cobertura)
            cobertura -= resto
            if resto < -premio:
                saida.append((n, premio, -resto))
    return saida


def _cancelado_da_anual(
    v: _Venda, linhas: list[tuple[date, _Lancamento]], ruins: set[date], vistas: list[_Vista],
    guardada: _NoCrm | None, descontos: dict[date, int], ate: datetime, venda_aberta: bool,
) -> _Estado | _Conta:  # fmt: skip
    """Emitida original menos o pago, de uma anual que está cancelada na coleta de `ate`. À vista ou
    sem redução de parcelas, só o que o extrato prova que voltou."""
    if guardada is None:
        return None, "original_desconhecido"
    # À vista que o CRM já viu cancelada: a emitida que contou é a de hoje, e o estorno desconta
    # dela só com o mês da venda aberto; do fechado, vale o que já tinha saído.
    ja_cancelada = guardada.parcelas is None and v.parcelas == 1
    if guardada.duvida and not (ja_cancelada and (venda_aberta or any(descontos.values()))):
        return None, guardada.duvida
    if guardada.regra_antiga:
        return None, "desconto_da_regra_antiga"
    original, incerta = _original(vistas, v.parcelas, ate)
    if incerta:
        return None, "parcelas_mudaram"
    inteira = original is None and (ja_cancelada or guardada.parcelas == v.parcelas)
    primeira = min(vistas, key=lambda x: x.primeira, default=None)
    if inteira and primeira and (ja_cancelada or not primeira.cancelada):
        original = v.lancamento
    if original is None or original.parcelas < (guardada.parcelas or 0):
        return None, "a_vista" if guardada.parcelas == 1 else "so_o_crm_prova"
    if any(r >= v.dia.replace(day=1) for r in ruins) or any(mes in ruins for mes, _ in linhas):
        return None, "mes_ilegivel"  # o estorno pode ter se perdido na leitura
    emitido = _em_centavos(original.premio * original.parcelas)
    conta = _Conta([li for _, li in linhas], v.parcelas, emitido, inteira)
    if inteira and (conta.valor() is None or not _devolvido(conta.linhas)):
        return None, "a_vista" if v.parcelas == 1 else "sem_reducao"
    if conta.valor() is None:
        return None, "pagamento_sem_prova"
    if emitido != guardada.emitido:  # a emitida do mês dela é que diz se isto é divergência
        return None, "so_o_crm_prova"
    ate_ali = [x for dia, x in descontos.items() if dia <= ate.astimezone(_SAO_PAULO).date()]
    if inteira and descontos and not ate_ali:
        return None, "historico_incompleto"  # o CRM só passou a descontar estas depois (#557)
    if ja_cancelada and not venda_aberta and (conta.valor() or 0) > sum(ate_ali):
        return None, "original_desconhecido"  # estorno novo de venda de mês fechado
    return conta


def _sem_prova_porque(conta: _Conta) -> str:
    if not conta.inteira:
        return "pagamento_sem_prova"
    return "a_vista" if conta.parcelas == 1 else "sem_reducao"


def _estados(
    meses: dict[date, _Mes], desde: date, vistas: dict[str, list[_Vista]], crm: _Crm, ate: datetime
) -> tuple[dict[str, _Estado], dict[str, _Conta]]:
    """O cancelado de cada anual pelos arquivos de uma coleta, e a conta das que ele prova."""
    ruins = {mes for mes, m in meses.items() if not m.premio_certo}
    canceladas: dict[str, bool | None] = {}
    linhas: dict[str, list[tuple[date, _Lancamento]]] = defaultdict(list)
    for mes, m in meses.items():
        canceladas |= m.canceladas or {}
        for li in m.lancamentos:
            linhas[li.apolice].append((mes, li))
    estados: dict[str, _Estado] = {}
    contas: dict[str, _Conta] = {}
    for v in _vendas(meses):
        if not v.anual or v.dia < desde:
            continue
        if v.apolice not in canceladas:
            estados[v.apolice] = None, "fora_da_lista"
        elif canceladas[v.apolice] is None:
            estados[v.apolice] = None, "sem_vigencia"
        elif not canceladas[v.apolice]:
            estados[v.apolice] = 0, None
        else:
            lido = _cancelado_da_anual(
                v, linhas[v.apolice], ruins, vistas.get(v.apolice, []),
                crm.apolices.get(v.apolice), crm.descontos.get(v.apolice, {}), ate,
                v.dia >= crm.abertura,
            )  # fmt: skip
            if isinstance(lido, _Conta):
                contas[v.apolice] = lido
                lido = lido.valor(), None
            estados[v.apolice] = lido
    return estados, contas


def _sumiu_no_meio(
    db: Session, tenant: UUID, apolice: str, coleta: dict[date, _Mes], de: datetime, ate: datetime
) -> bool:
    """Se, entre as duas coletas, alguma não mostrou um estorno que a de `de` (`coleta`) mostrava,
    ou não deixou prova."""
    sem_prova = db.execute(
        text(
            "SELECT EXISTS(SELECT 1 FROM justos_renda_importacoes i WHERE i.tenant_id=:t"
            " AND i.gerado_em>:de AND i.gerado_em<:ate AND NOT EXISTS(SELECT 1 FROM justos_provas p"
            " WHERE p.tenant_id=:t AND p.lida_em=i.gerado_em))"
        ),
        {"t": tenant, "de": de, "ate": ate},
    ).scalar_one()

    def estornos(m: _Mes) -> list[tuple[int, Decimal]]:
        da_apolice = (li for li in m.lancamentos if li.apolice == apolice)
        return [(li.parcela, li.premio) for li in da_apolice if li.premio < 0]

    for mes, m in coleta.items():
        havia = estornos(m)
        for lido, _, ultima in _anteriores(db, tenant, mes, ate) if havia else ():
            if ultima <= de:
                break
            tem = estornos(lido)
            if any(tem.count(x) < havia.count(x) for x in havia):
                return True
    return bool(sem_prova)


def _coletas(
    db: Session, tenant: UUID, meses: dict[date, _Mes], agora: datetime
) -> Iterator[tuple[date, datetime, bool, dict[date, _Mes]]]:
    """A primeira coleta com a lista de apólices, a última de cada mês e a de agora: o cancelado de
    um mês é a diferença entre as pontas dele. Só valem as que conferiram os cancelamentos. O sinal
    diz se houve outra coleta depois dela no mesmo dia, mesmo sem prova."""
    indice: dict[datetime, list[Any]] = defaultdict(list)
    for r in db.execute(
        text(
            "SELECT p.lida_em,p.mes,p.sha256 FROM justos_provas p"
            " JOIN justos_renda_importacoes i ON i.tenant_id=p.tenant_id AND i.id=p.importacao_id"
            " WHERE p.tenant_id=:t AND p.lida_em<:a AND i.com_apolices"
            " ORDER BY p.lida_em,p.tamanho"
        ),
        {"t": tenant, "a": agora},
    ):
        indice[r.lida_em].append(r)

    def com_lista(quando: datetime) -> bool:
        for r in indice[quando]:  # a lista é uma só na coleta: basta o menor arquivo que abrir
            try:
                return _abrir(tenant, r.mes, r.sha256).canceladas is not None
            except _SemProva:
                continue
        return False

    def mes_de(quando: datetime) -> date:
        return quando.astimezone(_SAO_PAULO).date().replace(day=1)

    ordem = list(indice)
    primeira = next((q for q in ordem if com_lista(q)), None)
    pontas = [] if primeira is None else [primeira]
    if primeira:
        do_mes: dict[date, list[datetime]] = defaultdict(list)
        for quando in ordem:
            if quando > primeira and mes_de(quando) != mes_de(agora):
                do_mes[mes_de(quando)].append(quando)
        for quandos in do_mes.values():
            pontas += [q for q in reversed(quandos) if com_lista(q)][:1]
    todas = db.execute(  # a coleta sem prova só aparece pela posição que gravou
        text(
            "SELECT lida_em FROM justos_provas WHERE tenant_id=:t AND lida_em<=:a UNION"
            " SELECT gerado_em FROM justos_renda_importacoes WHERE tenant_id=:t AND gerado_em<=:a"
        ),
        {"t": tenant, "a": agora},
    ).scalars()
    ultima_do_dia: dict[date, datetime] = {}
    for quando in sorted(todas):
        ultima_do_dia[quando.astimezone(_SAO_PAULO).date()] = quando
    abertos: dict[tuple[date, str], _Mes] = {}
    for quando in pontas:
        da_coleta = {mes: _Mes(sem_prova="sem_arquivo") for mes in meses if mes <= mes_de(quando)}
        novos: dict[tuple[date, str], _Mes] = {}
        for r in indice[quando]:
            try:
                m = abertos.get((r.mes, r.sha256)) or _abrir(tenant, r.mes, r.sha256)
            except _SemProva:
                continue
            da_coleta[r.mes] = novos[r.mes, r.sha256] = m
        abertos = novos
        outra = ultima_do_dia[quando.astimezone(_SAO_PAULO).date()] > quando
        yield mes_de(quando), quando, outra, da_coleta
    yield mes_de(agora), agora, False, meses


@dataclass
class _Sobra:
    """O que a ponta não explica do desconto do dia dela, e outra coleta do dia pode explicar."""

    dia: date
    valor: int = field(repr=False)
    # A ponta já mostrava mudança: sem confirmação na ponta seguinte, é erro do CRM.
    estrita: bool
    do_dia: int = field(repr=False)  # tudo o que o CRM descontou no dia
    # O maior desconto de mês sem ponta que entrou na conta: sem confirmação, o erro é dele.
    mes_antigo: date | None = None
    do_antigo: int = field(default=0, repr=False)

    @property
    def mes(self) -> date:
        return self.dia.replace(day=1)


def _cancelamentos(
    db: Session, tenant: UUID, vendas: list[_Venda], meses: dict[date, _Mes],
    vistas: dict[str, list[_Vista]], crm: _Crm, desde: date, agora: datetime,
) -> dict[date, _Cancelado]:  # fmt: skip
    """O que sai das Metas em cada mês pelas regras da spec 052. O CRM só completa o que os arquivos
    não provam, e aí o mês não passa de "parcial"."""
    saida: dict[date, _Cancelado] = defaultdict(_Cancelado)
    emissoes = {v.apolice: v.dia for v in vendas}
    faltam = {(a, dia) for a, por_dia in crm.descontos.items() for dia in por_dia}

    def por_mes(apolice: str, dias: Iterable[date]) -> dict[date, int]:
        soma: dict[date, int] = defaultdict(int)
        for dia in dias:
            soma[dia.replace(day=1)] += crm.descontos[apolice][dia]
        return {mes: x for mes, x in soma.items() if x}

    def janela(apolice: str, de: date, ate: date) -> dict[date, int]:
        """O que o CRM descontou depois do dia `de` até o dia `ate`, por mês."""
        dias = [dia for dia in crm.descontos.get(apolice, {}) if de < dia <= ate]
        faltam.difference_update((apolice, dia) for dia in dias)
        return por_mes(apolice, dias)

    def provar(apolice: str, mes: date, centavos: int) -> None:
        conta, so_o_crm = crm.conta(apolice, emissoes.get(apolice), mes)
        if not centavos or not (conta or so_o_crm):
            return
        saida[mes].provado += centavos
        saida[mes].quantas += 1
        if not conta:  # o arquivo mostra o valor, e só o CRM sabe por que ele não sai das Metas
            saida[mes].so_no_crm -= centavos
        if so_o_crm:
            saida[mes].motivos.add(so_o_crm)

    def duvidar(apolice: str, do_crm: dict[date, int], motivo: str) -> None:
        for mes, centavos in do_crm.items():
            conta, so_o_crm = crm.conta(apolice, emissoes.get(apolice), mes)
            if so_o_crm:
                saida[mes].motivos.add(so_o_crm)
            if conta:
                saida[mes].so_no_crm += centavos
                saida[mes].motivos.add(motivo)

    provados: dict[str, dict[date, int]] = defaultdict(dict)  # o que `provar` somou das anuais

    def provar_anual(apolice: str, mes: date, centavos: int) -> None:
        if centavos and crm.conta(apolice, emissoes.get(apolice), mes)[0]:
            provados[apolice][mes] = provados[apolice].get(mes, 0) + centavos
        provar(apolice, mes, centavos)

    def culpar(apolice: str, sobra: _Sobra, visto: int) -> None:
        """A sobra não se confirmou, e os arquivos só provam `visto` dela: o erro fica no mês sem
        ponta que entrou na conta ou, sem ele, no mês da sobra."""
        if sobra.mes_antigo is None:
            provar_anual(apolice, sobra.mes, visto)
            return
        volta = {sobra.mes: sobra.valor, sobra.mes_antigo: -sobra.do_antigo}
        duvidar(apolice, volta, "historico_incompleto")
        provar_anual(apolice, sobra.mes_antigo, sobra.do_antigo + visto - sobra.valor)

    def devolver(apolice: str, meses: Iterable[date], motivo: str) -> None:
        """O desconto perdeu a prova com o mês dele aberto: volta no próprio mês."""
        for mes in meses:
            saida[mes].provado -= provados[apolice].pop(mes)
            saida[mes].motivos.add(motivo)

    contas_do_mes: dict[str, dict[date, _Conta]] = defaultdict(dict)  # a última de cada mês

    def situar_perda(
        apolice: str, perda: int, anterior: _Conta, perdidos: list[tuple[int, Decimal, Decimal]]
    ) -> dict[date, int]:
        """Em que mês tinha saído a parte que perdeu a prova. Do mês mais novo ao mais velho, cada
        estorno vale o menor valor que teve dali até a coleta `anterior`, e até esta. Se o desconto
        do mês não caiu com o estorno que sumiu e voltou, vale o que a `anterior` mostrava."""
        inteira, menor = hoje = anterior, anterior.sem(perdidos)
        saldo = sum(provados[apolice].values())
        excessos: list[tuple[date, int, int]] = []
        # O mês que soma zero também entra: o estorno pode ter vindo com uma parcela paga.
        for m in sorted(provados[apolice].keys() | contas_do_mes[apolice].keys(), reverse=True):
            if conta := contas_do_mes[apolice].get(m):
                inteira, menor = (conta.sem(_perdidos(conta, x)) for x in (inteira, menor))
                vale = [conta.sem(_perdidos(conta, x)) for x in hoje]
                if (vale[0].valor() or 0) > saldo:
                    vale = [inteira, menor]
                antes_dela, com_ela = (max(0, saldo - (x.valor() or 0)) for x in vale)
                excessos.append((m, antes_dela, com_ela))
            saldo -= provados[apolice].get(m, 0)
        partes: dict[date, int] = {}
        retido = 0  # a parte de perda anterior que o mês fechado guarda
        for m, antes_dela, com_ela in reversed(excessos):
            if provados[apolice].get(m):
                retido = max(retido, antes_dela)
            parte = min(com_ela - max(retido, antes_dela), perda) - sum(partes.values())
            if parte > 0:
                partes[m] = parte
        return partes

    # Anual: entra no mês em que a coleta a vê cancelada.
    antes: dict[str, _Estado] = {}
    contas_antes: dict[str, _Conta] = {}
    coleta_antes: tuple[datetime, dict[date, _Mes]] | None = None
    retidos: dict[str, int] = defaultdict(int)  # sem prova, mas de mês fechado: segue descontado
    dia_antes, completa = date.min, None  # None: ainda não há coleta anterior
    sobras: dict[str, _Sobra] = {}
    for mes, quando, outra, da_coleta in _coletas(db, tenant, meses, agora):
        estados, contas = _estados(da_coleta, desde, vistas, crm, quando)
        dia = quando.astimezone(_SAO_PAULO).date()
        com_defeito = any(m.sem_prova for m in da_coleta.values())
        for apolice in antes.keys() - estados.keys():  # saiu do extrato
            descontou = any(
                dia_antes < d <= dia or d.replace(day=1) == mes
                for d in crm.descontos.get(apolice, {})
            )
            zerada = antes[apolice] == (0, None) and not descontou and apolice not in sobras
            estados[apolice] = (0, None) if zerada else (None, "fora_do_extrato")
        for apolice, (valor, motivo) in estados.items():
            base: int | None = None
            if apolice in antes:
                base = antes[apolice][0]
            elif completa:
                base = 0
            # A que faltou na coleta anterior pode ter desconto de antes dela, até de outro mês.
            de = dia_antes
            if apolice not in antes:
                de = date.min if completa else min(dia_antes, mes - timedelta(days=1))
            do_crm = janela(apolice, de, dia)
            por_dia = crm.descontos.get(apolice, {})
            # O CRM zera o dia do desconto que devolve no próprio mês; o arquivo diz se ele podia.
            somado = por_mes(apolice, por_dia)
            zerados = {
                m
                for m, x in provados[apolice].items()
                if x and not somado.get(m) and any(d.replace(day=1) == m for d in por_dia)
            }
            descontado = sum(x for d, x in por_dia.items() if d <= de)
            conta, anterior = contas.get(apolice), contas_antes.get(apolice)
            tem_sobra = outra and valor is not None and dia in por_dia
            sobra = sobras.pop(apolice, None)
            mes_da_sobra = sobra.mes if sobra else None
            if sobra and sobra.mes in zerados:
                sobra = None
            elif sobra and valor is None and sobra.estrita:
                if sobra.mes_antigo:
                    culpar(apolice, sobra, sobra.do_dia)
                else:
                    sobras[apolice] = sobra  # espera a ponta que voltar a provar o valor
                sobra = None
            elif sobra and valor is not None:
                if base is None:
                    descontado -= sobra.valor
                inicio = descontado if base is None else base
                delta, novo = valor - inicio, sum(do_crm.values())
                no_dia = conta.ate(sobra.dia).valor() if conta else None
                confirmada = delta == sobra.valor or (
                    no_dia is not None and no_dia - inicio == sobra.valor
                )
                visto: int | None = None  # quanto da mudança desta ponta é do mês da sobra
                if zerados or (anterior and conta and _perdidos(anterior, conta)):
                    pass  # a prova perdida, abaixo, refaz a conta dos meses
                elif not confirmada and sobra.estrita:
                    # O que o CRM descontou depois explica o resto, salvo se só fecha a conta: aí é
                    # o CRM se corrigindo.
                    visto = delta - novo + (por_dia[dia] if tem_sobra else 0)
                    if visto == sobra.valor:
                        visto = sobra.do_dia if sobra.mes_antigo else 0
                    culpar(apolice, sobra, visto)
                elif confirmada and novo + sobra.valor != delta and not tem_sobra:
                    visto = sobra.valor  # o erro é do que veio depois dela
                    duvidar(apolice, {sobra.mes: visto}, "historico_incompleto")
                if visto is not None:
                    if visto:
                        duvidar(apolice, {mes: 0}, "historico_incompleto")
                    if base is None:
                        descontado += visto
                    else:
                        base += visto
                    sobra = None
            if sobra:
                do_crm[sobra.mes] = do_crm.get(sobra.mes, 0) + sobra.valor
            if tem_sobra and valor is not None:
                delta = valor - (descontado if base is None else base)
                if x := sum(do_crm.values()) - delta:
                    sobras[apolice] = _Sobra(dia, x, bool(delta) or x != por_dia[dia], por_dia[dia])
                    do_crm[mes] = do_crm.get(mes, 0) - x
            do_crm = {aberto: x for aberto, x in do_crm.items() if x}
            perdas = _perdidos(anterior, conta) if anterior and conta else []
            if (
                coleta_antes
                and base
                and (perdas or motivo in _PERDEU_A_PROVA)
                and sum(do_crm.values()) == (valor or 0) - base
                # Só o arquivo de uma coleta do meio a mostra ativa.
                and any(
                    v.cancelada is False and coleta_antes[0] < v.ultima < quando
                    for v in vistas.get(apolice, [])
                )
            ):
                # Reativada e cancelada de novo: o mês de antes não recebe mais nada de volta.
                duvidar(apolice, {mes: 0} | do_crm, motivo or "historico_incompleto")
                provados[apolice].clear()
                contas_do_mes[apolice].clear()
                continue
            if valor is None:
                perdidos = set(zerados)
                # Com defeito em algum mês o CRM não devolve; a parte de mês fechado nunca volta.
                em_aberto = {m: x for m, x in provados[apolice].items() if m >= crm.abertura}
                if motivo in _PERDEU_A_PROVA and not com_defeito and sum(em_aberto.values()) > 0:
                    perdidos |= em_aberto.keys()
                if motivo in _PERDEU_A_PROVA:  # a parte que o mês fechado guarda
                    for m, x in provados[apolice].items():
                        if x > 0 and m < crm.abertura and m not in perdidos:
                            saida[m].motivos.add("historico_incompleto")
                voltou = sum(provados[apolice][m] for m in perdidos) or sum(
                    provados[apolice].values()
                )
                devolver(apolice, perdidos, motivo or "sem_prova")
            elif base is not None and zerados:
                # Perdeu e recuperou a prova, ou foi reativada, entre duas coletas lidas aqui.
                inteiro = valor - base + sum(provados[apolice][m] for m in zerados)
                if sum(do_crm.values()) == inteiro:
                    devolver(apolice, zerados, "historico_incompleto")
                    duvidar(apolice, {mes: 0} | do_crm, "historico_incompleto")
                    continue
            if valor is None:
                if motivo in _PERDEU_A_PROVA and 0 < voltou == -sum(do_crm.values()):
                    do_crm = {}  # o que perdeu a prova não volta no mês da coleta: o CRM errou
                # Só o mês em que a dúvida aparece fica marcado, e os que o CRM descontou nela.
                nova = apolice not in antes or base is not None
                duvidar(apolice, ({mes: 0} if nova else {}) | do_crm, motivo or "sem_prova")
                continue
            if base is None:
                delta, seguro = valor - descontado, False
                fechado = sum(x for d, x in por_dia.items() if d < crm.abertura)
                if conta and not do_crm and 0 < -delta <= fechado:
                    # Só parte da prova voltou, e o desconto de mês fechado fica.
                    duvidar(apolice, {mes: 0}, "historico_incompleto")
                    continue
            else:
                mantido = base
                if perdas and anterior and conta:
                    menor = anterior.sem(perdas).valor()
                    mantido = min(base, valor if menor is None else menor)
                    partes = situar_perda(apolice, base - mantido, anterior, perdas)
                    for m, x in partes.items():
                        provado = provados[apolice].get(m, 0) - x
                        devolveu = somado.get(m, 0) <= provado
                        if not devolveu and (m < crm.abertura or com_defeito):
                            retidos[apolice] += x
                            # Pode ter sumido antes de o mês fechar, e aí o CRM devia ter devolvido.
                            saida[m].motivos.add("historico_incompleto")
                            continue
                        provados[apolice][m] = provado
                        saida[m].provado -= x
                        if m == mes_da_sobra:
                            do_crm[m] = do_crm.get(m, 0) + x
                        if m < crm.abertura:  # nenhum arquivo diz se o mês ainda estava aberto
                            saida[m].motivos.add("historico_incompleto")
                            saida[mes].motivos.add("historico_incompleto")
                    # A parte cujo mês os arquivos não provam: só o CRM sabe se ela voltou.
                    solta = base - mantido - sum(partes.values())
                    no_crm = sum(x for d, x in por_dia.items() if d <= dia)
                    retidos[apolice] += min(solta, max(0, no_crm - valor))
                    do_crm = {m: x for m, x in do_crm.items() if x}
                if anterior and coleta_antes:
                    # Perdeu parte da prova e a recuperou entre as duas coletas.
                    menos = {
                        m: x - somado.get(m, 0)
                        for m, x in provados[apolice].items()
                        if 0 < somado.get(m, 0) < x
                    }
                    esperado = valor - mantido + sum(menos.values())
                    usado = min(max(0, esperado), retidos[apolice])
                    if (
                        menos
                        and sum(do_crm.values()) in (esperado, esperado - usado)
                        and _sumiu_no_meio(
                            db, tenant, apolice, coleta_antes[1], coleta_antes[0], quando
                        )
                    ):
                        for m, x in menos.items():
                            provados[apolice][m] -= x
                            saida[m].provado -= x
                            saida[m].motivos.add("historico_incompleto")
                        if sum(do_crm.values()) != esperado:
                            retidos[apolice] -= usado
                        duvidar(apolice, {mes: 0} | do_crm, "historico_incompleto")
                        continue
                delta, seguro = valor - mantido, not do_crm.keys() - {mes}
                if retidos[apolice]:
                    if perdas and conta:
                        saida[mes].motivos.add(_sem_prova_porque(conta))
                    # O que já saiu em mês fechado não sai de novo quando a prova volta, salvo se
                    # o CRM descontou outro estorno antes de essa parte se perder.
                    if delta > 0 and sum(do_crm.values()) == delta and perdas:
                        duvidar(apolice, {mes: 0} | do_crm, "historico_incompleto")
                        continue
                    entrou = delta
                    if anterior and conta:
                        sem_os_novos = conta.sem(_perdidos(conta, anterior)).valor()
                        entrou = delta if sem_os_novos is None else valor - sem_os_novos
                    usado = min(max(0, entrou), retidos[apolice])
                    delta -= usado
                    retidos[apolice] -= usado
            if not seguro and sum(do_crm.values()) == delta:
                # Descontada depois da última coleta com prova do mês: nem ele nem este têm prova.
                desta = {} if base is None else {mes: 0}
                duvidar(apolice, desta | do_crm, "historico_incompleto")
                pendente, antigos = sobras.get(apolice), do_crm.keys() - {mes}
                if pendente and antigos and pendente.valor != pendente.do_dia:
                    pendente.mes_antigo = max(antigos, key=lambda m: (abs(do_crm[m]), m))
                    pendente.do_antigo = do_crm[pendente.mes_antigo]
            else:
                provar_anual(apolice, mes, delta)
            if valor == 0:  # reativada: o que já voltou não volta de novo
                provados[apolice].clear()
                contas_do_mes[apolice].clear()
        for apolice, da_apolice in contas.items():
            contas_do_mes[apolice][mes] = da_apolice
        contas_antes, coleta_antes = contas, (quando, da_coleta)
        antes, dia_antes = estados, dia
        completa = all(m.premio_certo for m in da_coleta.values())

    # Mensal: só a primeira cobrança devolvida, no dia do estorno, que o extrato mostra.
    linhas: dict[str, list[_Lancamento]] = defaultdict(list)
    for lidas in meses.values():
        for li in lidas.lancamentos:
            linhas[li.apolice].append(li)
    ruins = [mes for mes, m in meses.items() if not m.premio_certo]
    hoje = agora.astimezone(_SAO_PAULO).date()
    for v in vendas:
        if v.anual or v.dia < desde:
            continue
        do_crm = janela(v.apolice, date.min, date.max)
        depois = [
            li
            for li in linhas[v.apolice]
            if li is not v.lancamento and li.quando >= v.lancamento.quando
        ]
        primeiras = {li.premio for li in depois if li.quando == min(d.quando for d in depois)}
        if -v.premio not in primeiras:
            if ruins:
                duvidar(v.apolice, do_crm, "mes_ilegivel")
            elif list(do_crm.values()) == [_em_centavos(v.premio)] and min(do_crm) < crm.abertura:
                # O estorno sumiu depois de o mês fechar: o desconto fica, e um arquivo o mostrava.
                if any(
                    (li.apolice, li.premio) == (v.apolice, -v.premio)
                    for possivel in meses
                    if v.extrato <= possivel <= min(do_crm)
                    for lido, _, _ in _anteriores(db, tenant, possivel, agora)
                    for li in lido.lancamentos
                ):
                    duvidar(v.apolice, do_crm, "so_o_crm_prova")
            continue
        dia = min(min(li.quando for li in depois).date(), hoje)
        mes = dia.replace(day=1)
        centavos = _em_centavos(v.premio)
        if len(primeiras) > 1 or any(li.premio > 0 for li in depois):
            duvidar(v.apolice, {mes: 0} | do_crm, "cobrada_de_novo")
        elif ruins:
            duvidar(v.apolice, {mes: 0} | do_crm, "mes_ilegivel")
        elif (
            mes < crm.abertura and do_crm and min(do_crm) > mes and sum(do_crm.values()) == centavos
        ):  # se o mês do estorno já tinha fechado, vale o dia em que a coleta o viu
            duvidar(v.apolice, do_crm, "estorno_de_mes_fechado")
        else:
            provar(v.apolice, mes, centavos)

    dias_que_faltam: dict[str, list[date]] = defaultdict(list)
    for apolice, dia in faltam:
        dias_que_faltam[apolice].append(dia)
    for apolice, dias in dias_que_faltam.items():
        duvidar(apolice, por_mes(apolice, dias), "so_o_crm_prova")
    if ruins:  # a devolução pode estar no que faltou ler
        for mes in meses:
            if mes >= min(ruins):
                saida[mes].motivos.add("historico_incompleto")
    return saida


_Linhas = Counter[tuple[int, Decimal]]  # parcela e prêmio
_Visto = tuple[date, _Linhas, bool]  # dia da coleta, linhas e se algum mês veio ilegível


def _estornado(linhas: _Linhas) -> dict[int, Decimal]:
    """O valor estornado de cada parcela."""
    soma: dict[int, Decimal] = defaultdict(Decimal)
    for (parcela, premio), n in linhas.items():
        soma[parcela] -= min(premio, Decimal(0)) * n
    return soma


def _parcelas_que_cairam(antes: _Linhas, agora: _Linhas) -> set[int]:
    valor = _estornado(agora)
    return {n for n, x in _estornado(antes).items() if valor[n] < x}


def _voltou(coletas: list[_Linhas]) -> bool:
    """Se o valor estornado de uma parcela caiu e subiu, mesmo sem repetir o número, ou se uma caiu
    na mesma coleta em que outra subiu."""
    cairam: set[int] = set()
    for antes, agora in pairwise(coletas):
        caem, sobem = _parcelas_que_cairam(antes, agora), _parcelas_que_cairam(agora, antes)
        if sobem and (caem or cairam & sobem):
            return True
        cairam |= caem
    return False


def _meses_instaveis(
    vistos: list[_Visto], descontos: Collection[date], abertura: date
) -> set[date]:
    """Os meses abertos em que o desconto desta apólice não é garantido (spec 052, regra 2): ela tem
    desconto em mês fechado ou coleta ilegível, e mais de um estorno, algum deles sumiu e voltou, ou
    caiu tendo coleta ilegível, e as linhas mudaram com o mês aberto. `vistos` são as coletas que a
    mostram cancelada, da mais velha à mais nova. Avisa a mais de propósito: não separa as voltas
    que o cálculo acerta."""
    boas = [(dia, linhas) for dia, linhas, ilegivel in vistos if not ilegivel]
    mudancas = [
        (dia, antes, linhas)
        for (_, antes), (dia, linhas) in pairwise([(date.min, Counter()), *boas])
        if linhas != antes and dia >= abertura
    ]
    todos: _Linhas = Counter()
    for _, linhas, _ in vistos:
        todos |= Counter({x: n for x, n in linhas.items() if x[1] < 0})
    perdida = any(ilegivel for *_, ilegivel in vistos)
    # O que falta no mês ilegível não sumiu, mas o cálculo lê esse arquivo para achar o dia de uma
    # queda de verdade: se houve uma, nem precisa voltar.
    incerta = _voltou([linhas for _, linhas in boas]) or (
        perdida and any(_parcelas_que_cairam(antes, linhas) for _, antes, linhas in mudancas)
    )
    em_risco = perdida or any(d < abertura for d in descontos)
    if not (incerta and mudancas and todos.total() > 1 and em_risco):
        return set()
    return {
        d.replace(day=1) for d in {dia for dia, *_ in mudancas}.union(descontos) if d >= abertura
    }


def _devolvidos(descontos: dict[date, int], a_mao: set[date], abertura: date) -> set[date]:
    """Os meses abertos em que volta às Metas (reativação) um desconto que pode não ser o que uma
    pessoa lançou. `a_mao` são os meses instáveis lançados à mão: só importa o que veio depois da
    última vez que o desconto zerou."""
    meses, saldo, zerou = set(), 0, date.min
    for dia, centavos in sorted(descontos.items()):
        if centavos < 0 and dia >= abertura and any(zerou.replace(day=1) <= m for m in a_mao):
            meses.add(dia.replace(day=1))
        saldo += centavos
        zerou = zerou if saldo else dia
    return meses


def _reativacoes(ativa: dict[date, bool]) -> Iterator[tuple[date, date]]:
    """Desde quando a apólice estava cancelada e o dia em que a coleta voltou a vê-la ativa. `ativa`
    é a situação no fim de cada dia, do mais velho ao mais novo."""
    desde: date | None = None
    for dia, esta_ativa in ativa.items():
        if not esta_ativa:
            desde = desde or dia
        elif desde:
            yield desde, dia
            desde = None


def _reativados(ativa: dict[date, bool], a_mao: set[date], abertura: date) -> set[date]:
    """Os meses abertos em que ela é reativada depois de um mês instável lançado à mão (`a_mao`) no
    mesmo cancelamento. Vem das provas: com o desconto já zerado no CRM não há movimento."""
    return {
        dia.replace(day=1)
        for desde, dia in _reativacoes(ativa)
        if dia >= abertura and any(desde.replace(day=1) <= m <= dia for m in a_mao)
    }


def _instaveis(db: Session, tenant: UUID, crm: _Crm, agora: datetime) -> set[date]:
    """Os meses abertos com `_meses_instaveis` em alguma apólice, ou em que uma delas é reativada
    depois de ter mês instável lançado à mão. Se falta ou não abre o arquivo de alguma coleta, somam
    os que a coleta anterior apontou: sem a prova, não dá para saber se já podem fechar. O mês
    lançado à mão já foi conferido por uma pessoa e fica fora."""
    com_desconto = set(crm.descontos)
    faltou_arquivo = False
    coletas: dict[datetime, dict[date, str]] = defaultdict(dict)
    if com_desconto:
        for r in db.execute(
            text(
                "SELECT lida_em,mes,sha256 FROM justos_provas"
                " WHERE tenant_id=:t AND lida_em<=:a ORDER BY lida_em"
            ),
            {"t": tenant, "a": agora},
        ):
            coletas[r.lida_em][r.mes] = r.sha256
    # As linhas, as canceladas da lista e se o mês veio ilegível.
    lidos: dict[
        tuple[date, str], tuple[list[_Lancamento], dict[str, bool | None], bool] | None
    ] = {}

    def ler(
        mes: date, sha256: str
    ) -> tuple[list[_Lancamento], dict[str, bool | None], bool] | None:
        if (mes, sha256) not in lidos:
            try:
                m = _abrir(tenant, mes, sha256)
            except _SemProva:
                lidos[mes, sha256] = None
            else:
                da_lista = {a: x for a, x in (m.canceladas or {}).items() if a in com_desconto}
                lidos[mes, sha256] = (
                    [li for li in m.lancamentos if li.apolice in com_desconto],
                    da_lista,
                    bool(m.sem_prova) and not m.integro,
                )
        return lidos[mes, sha256]

    def ver(
        quandos: list[datetime], apolices: set[str]
    ) -> tuple[dict[str, list[_Visto]], dict[str, dict[date, bool]]]:
        """O que cada coleta mostra da apólice não ativa, e se ela estava ativa em cada dia."""
        nonlocal faltou_arquivo
        vistos: dict[str, list[_Visto]] = defaultdict(list)
        ativas: dict[str, dict[date, bool]] = defaultdict(dict)
        for quando in quandos:
            dia = quando.astimezone(_SAO_PAULO).date()
            meses = (dia.year - HISTORICO.year) * 12 + dia.month - HISTORICO.month + 1
            arquivos = [ler(mes, sha256) for mes, sha256 in coletas[quando].items()]
            if len(arquivos) < meses or None in arquivos:
                faltou_arquivo = True
                continue  # sem um dos arquivos, o estorno só pareceria ter sumido
            linhas: dict[str, _Linhas] = defaultdict(Counter)
            canceladas: dict[str, bool | None] = {}
            ilegivel = date.min  # o mais novo
            for mes, lido in zip(coletas[quando], arquivos, strict=True):
                if lido is None:
                    continue
                lancamentos, da_lista, defeito = lido
                ilegivel = max(ilegivel, mes) if defeito else ilegivel
                canceladas |= da_lista
                for li in lancamentos:
                    linhas[li.apolice][li.parcela, li.premio] += 1
            for apolice in apolices & linhas.keys():  # sem nenhuma linha, foi o portal que falhou
                cancelada = canceladas.get(apolice)
                # Da emissão em diante, o estorno pode ter se perdido na leitura.
                perdeu = ilegivel >= crm.apolices[apolice].emissao.replace(day=1)
                if cancelada is not False:  # ativa, o estorno dela não desconta
                    vistos[apolice].append((dia, linhas[apolice], perdeu))
                if cancelada or cancelada is False and not perdeu:
                    ativas[apolice][dia] = not cancelada
        return vistos, ativas

    # Primeiro só o mês aberto e a coleta antes dele: a história inteira só de quem mudou ali.
    ordem = list(coletas)
    antigas = [q for q in ordem if q.astimezone(_SAO_PAULO).date() < crm.abertura]
    recentes, ativas = ver(ordem[max(0, len(antigas) - 1) :], com_desconto)
    mudaram = {a for a, v in recentes.items() if any(x != v[0][1] for _, x, _ in v)}
    # A que não aparece cancelada na coleta de antes pode ter mudado sem que se veja aqui.
    mudaram |= {a for a, v in recentes.items() if v[0][0] >= crm.abertura}
    if crm.manuais:
        # A reativada: o desconto volta com o mês aberto, ou já tinha zerado e só a prova mostra.
        mudaram |= {
            a
            for a, dias in crm.descontos.items()
            if any(x < 0 and d >= crm.abertura for d, x in dias.items())
        }
        # Ativa desde a coleta de antes não conta: foi reativada em mês já fechado.
        mudaram |= {
            a
            for a, dias in ativas.items()
            if any(
                esta_ativa and not estava and dia >= crm.abertura
                for (_, estava), (dia, esta_ativa) in pairwise([(date.min, False), *dias.items()])
            )
        }
    meses: set[date] = set()
    historia, ativas = ver(ordem, mudaram) if mudaram else ({}, {})
    for a, vistos in historia.items():
        dias = crm.descontos[a]
        meses |= _meses_instaveis(vistos, dias, crm.abertura)
        # Sem todas as provas, não dá para saber se o mês à mão era instável: conta como se fosse.
        a_mao = {m for m in crm.manuais if faltou_arquivo or m in _meses_instaveis(vistos, dias, m)}
        meses |= _devolvidos(dias, a_mao, crm.abertura)
        meses |= _reativados(ativas[a], a_mao, crm.abertura)
    if faltou_arquivo:  # a coleta só troca as pendências depois da conferência
        guardados = db.scalar(
            text("SELECT pendencias->:c FROM justos_coleta_config WHERE tenant_id=:t"),
            {"t": tenant, "c": ESTORNO_INSTAVEL},
        )
        meses |= {m for m in map(date.fromisoformat, guardados or []) if m >= crm.abertura}
    return meses - crm.manuais


def _ler_crm(db: Session, tenant: UUID, titular: UUID) -> _Crm:
    t = {"t": tenant, "u": titular}
    descontos: dict[str, dict[date, int]] = defaultdict(dict)
    for r in db.execute(
        text("SELECT codigo,dia,centavos FROM justos_apolices_movimentos WHERE tenant_id=:t"), t
    ):
        descontos[r.codigo][r.dia] = r.centavos
    publicadas: dict[date, _Publicada] = {}
    de_outros: set[date] = set()
    for r in db.execute(
        text(
            "SELECT c.competencia,i.usuario_id=:u AS dele,i.com_apolices,i.fim,i.gerado_em"
            " FROM justos_renda_competencias c JOIN justos_renda_importacoes i"
            " ON i.tenant_id=c.tenant_id AND i.id=c.importacao_id WHERE c.tenant_id=:t"
        ),
        t,
    ):
        if r.dele:
            publicadas[r.competencia] = _Publicada(r.com_apolices, r.fim, r.gerado_em)
        else:
            de_outros.add(r.competencia)
    return _Crm(
        abertura=db.execute(text("SELECT justos_abertura(:t)"), t).scalar_one(),
        apolices={
            r.codigo: _NoCrm(
                r.emissao,
                r.emitido_centavos,
                r.parcelas_originais,
                r.a_conferir == "parcelas_mudaram",
                r.anual,
                r.a_conferir == "fora_do_extrato",
                r.nunca_contou,
                r.vista_em,
                r.diferenca_regra != 0,
            )
            for r in db.execute(
                text(
                    "SELECT codigo,emissao,emitido_centavos,parcelas_originais,a_conferir,anual,"
                    " nunca_contou,vista_em,diferenca_regra FROM justos_apolices WHERE tenant_id=:t"
                ),
                t,
            )
        },
        descontos=descontos,
        publicadas=publicadas,
        de_outros=de_outros,
        manuais=set(
            db.execute(
                text(
                    "SELECT date_trunc('month',data)::date FROM metas_vendas"
                    " WHERE tenant_id=:t AND seguradora_codigo='justos' UNION"
                    " SELECT date_trunc('month',data)::date FROM metas_acumulados"
                    " WHERE tenant_id=:t AND seguradora_codigo='justos'"
                ),
                t,
            ).scalars()
        ),
    )


def _somar_vendas(
    mes: date, vendas: list[_Venda], provadas: dict[str, _Lancamento], crm: dict[str, _NoCrm],
    suspeitas: set[str], lidas: set[str] | None, pelo_crm: bool,
) -> dict[str, int]:  # fmt: skip
    """Emitida e emissões do mês pela prova. `pelo_crm` completa com o que só o CRM sabe: o número
    original de parcelas, se a mensal suspeita nasceu mesmo neste mês e, quando faltou ler algum
    mês, as apólices cuja emissão pode estar no extrato dele. `lidas` são as que a prova já põe em
    algum mês, e que por isso não se completam; None quando não faltou ler nada."""
    centavos = emissoes = 0
    for v in vendas:
        guardada = crm.get(v.apolice)
        if (
            pelo_crm
            and v.apolice in suspeitas
            and (guardada is None or guardada.emissao.replace(day=1) != mes)
        ):
            continue
        provada = provadas.get(v.apolice)
        premio, parcelas = (provada or v).premio, (provada or v).parcelas
        original = guardada.parcelas if pelo_crm and guardada and v.anual else None
        if guardada and original and (original > parcelas or original < parcelas and not provada):
            # O prêmio pode ter mudado junto com as parcelas: vale a emitida guardada.
            centavos += guardada.emitido
        else:
            centavos += _em_centavos(premio * parcelas)
        emissoes += 1
    if pelo_crm and lidas is not None:
        contadas = lidas | {v.apolice for v in vendas}
        for codigo, da_falta in crm.items():
            if codigo not in contadas and da_falta.emissao.replace(day=1) == mes:
                centavos += da_falta.emitido
                emissoes += 1
    return {"emitida": centavos, "emissoes": emissoes}


def _perto(folga: int, *valores: int) -> bool:
    return max(valores) - min(valores) <= folga


def _comissao(m: _Mes, portal: int, banco: int | None) -> tuple[str, str | None, int | None]:
    n = len(m.lancamentos)
    lidas = [li.comissao for li in m.lancamentos if li.comissao is not None]
    arquivo = _em_centavos(_soma(lidas)) if len(lidas) == n else None
    if banco is None:
        return "sem_prova", "sem_valor_no_banco", arquivo
    if not _perto(n, portal, banco, *([] if arquivo is None else [arquivo])):
        return "diverge", "soma_das_comissoes", arquivo
    if m.resumo and m.resumo["provisorio"]:
        return "parcial", "comissao_provisoria", arquivo
    return ("parcial", "comissao_vazia", None) if arquivo is None else ("confere", None, arquivo)


def _da_cancelada(
    m: _Mes, cancelado: _Cancelado, banco: int, sem_lista: str | None, conferida: bool
) -> tuple[str, str | None, int | None]:
    if sem_lista:
        return "sem_prova", sem_lista, None
    if not conferida:
        return "parcial", "cancelamentos_sem_conferir", None
    if not m.integro:
        return "diverge", "arquivo_diverge_do_portal", cancelado.provado
    if not _perto(cancelado.quantas, cancelado.provado + cancelado.so_no_crm, banco):
        return "diverge", "calculo", cancelado.provado
    motivo = max(cancelado.motivos, default=None)
    return ("parcial" if motivo else "confere"), motivo, cancelado.provado


def _medir_mes(
    mes: date, m: _Mes, banco: dict[str, Any], pela_prova: dict[str, int],
    pelo_crm: dict[str, int], n_vendas: int, em_duvida: bool, original: str | None, conferida: bool,
    cancelado: _Cancelado, sem_lista: str | None, instavel: bool,
) -> list[Resultado]:  # fmt: skip
    do_banco = {
        "emitida": banco["premium_cents"],
        "cancelada": -banco["adjustment_cents"],
        "liquida": banco["premium_cents"] + banco["adjustment_cents"],
        "emissoes": banco["documents"],
        "movimento": banco["movement_cents"],
        "linhas": banco["movement_rows"],
        "comissao": banco["commission_panel_cents"],
    }
    if m.sem_prova or m.resumo is None:
        motivo = m.sem_prova or "sem_resumo"
        return [
            Resultado(mes, medida, "sem_prova", motivo, banco=do_banco[medida], sha256=m.sha256)
            for medida in MEDIDAS
        ]
    n = len(m.lancamentos)
    portal: dict[str, int | None] = {
        "linhas": m.resumo["linhas"],
        "movimento": _em_centavos(m.resumo["premio"]),
        "comissao": _em_centavos(m.resumo["comissao"]),
        "emissoes": m.resumo["emissoes"],
    }
    # O portal conta toda cobrança mensal e a parcela 1 das anuais, não só a primeira cobrança.
    bilhetes = sum(li.premio > 0 and li.parcela == 1 for li in m.lancamentos)
    arquivo: dict[str, int | None] = {
        "linhas": n,
        "movimento": _em_centavos(_soma(li.premio for li in m.lancamentos)),
        **pela_prova,
    }
    situacao: dict[str, tuple[str, str | None]] = {}
    # 1 centavo por linha no dinheiro e zero nas quantidades (regra 1).
    for medida, folga in (("linhas", 0), ("movimento", n)):
        bate = _perto(folga, portal[medida] or 0, arquivo[medida] or 0, do_banco[medida])
        situacao[medida] = ("confere", None) if bate else ("diverge", "soma_das_linhas")
    da_comissao, porque, arquivo["comissao"] = _comissao(
        m, _em_centavos(m.resumo["comissao"]), do_banco["comissao"]
    )
    situacao["comissao"] = da_comissao, porque
    for medida, folga in (("emitida", n_vendas), ("emissoes", 0)):
        alvo = do_banco[medida]
        if not m.integro:  # o portal não informa a emitida: vale a soma das linhas dele
            situacao[medida] = "diverge", "arquivo_diverge_do_portal"
        elif medida == "emissoes" and portal["emissoes"] not in (None, bilhetes):
            situacao[medida] = "diverge", "emissoes_do_portal"
        elif not _perto(folga, pela_prova[medida], alvo):
            so_o_crm = _perto(folga, pelo_crm[medida], alvo)
            situacao[medida] = ("parcial", "so_o_crm_prova") if so_o_crm else ("diverge", "calculo")
        elif not conferida:
            situacao[medida] = "parcial", "cancelamentos_sem_conferir"
        elif em_duvida:
            situacao[medida] = "parcial", "historico_incompleto"
        elif medida == "emitida" and original:
            situacao[medida] = "parcial", original
        else:
            situacao[medida] = "confere", None
    da_cancelada, porque, valor = _da_cancelada(
        m, cancelado, do_banco["cancelada"], sem_lista, conferida
    )
    if instavel and da_cancelada != "sem_prova":
        da_cancelada = "diverge" if da_cancelada == "diverge" else "parcial"
        porque = ESTORNO_INSTAVEL
    situacao["cancelada"], arquivo["cancelada"] = (da_cancelada, porque), valor
    # A líquida vale o que valer a pior das duas: erros que se compensam não a deixam certa.
    situacao["liquida"] = max(
        situacao["emitida"], situacao["cancelada"], key=lambda s: _GRAVIDADE.index(s[0])
    )
    arquivo["liquida"] = None if valor is None else pela_prova["emitida"] - valor
    return [
        Resultado(
            mes, medida, *situacao[medida],
            portal.get(medida), arquivo.get(medida), do_banco[medida], m.sha256,
        )
        for medida in MEDIDAS
    ]  # fmt: skip


def _calcular(
    db: Session, tenant: UUID, titular: UUID, publicar: list[dict[str, Any]], agora: datetime,
    conferida: bool, a_conferir: Collection[str],
) -> tuple[list[Resultado], set[str] | None, set[date]]:  # fmt: skip
    """Os resultados, as apólices do extrato (None se algum mês ficou sem ler) e os meses com
    estorno instável."""
    indice: dict[date, str] = {
        r.mes: r.sha256
        for r in db.execute(
            text("SELECT mes,sha256 FROM justos_provas WHERE tenant_id=:t AND lida_em=:a"),
            {"t": tenant, "a": agora},
        )
    }
    do_banco = {date.fromisoformat(m["month"]): m for m in publicar}
    meses: dict[date, _Mes] = {}
    ruins: set[date] = set()  # as linhas de hoje não valem
    buracos: set[date] = set()  # e nenhuma coleta passada tem as boas
    mes = HISTORICO
    while mes <= max(do_banco):
        try:
            if mes not in indice:
                raise _SemProva("sem_arquivo")
            m = _abrir(tenant, mes, indice[mes])
        except _SemProva as motivo:
            m = _Mes(indice.get(mes), sem_prova=str(motivo))
        if not m.integro:
            ruins.add(mes)
            boa = next(_anteriores(db, tenant, mes, agora), None) if m.sem_prova else None
            if boa:  # só para saber que apólices já existiam: o mês segue sem prova
                m.lancamentos = boa[0].lancamentos
            else:
                buracos.add(mes)
        meses[mes] = m
        mes = date(mes.year + mes.month // 12, mes.month % 12 + 1, 1)

    vendas = _vendas(meses)
    sem_lista = next((m.sem_lista for m in meses.values() if m.sem_lista), None)
    crm: dict[str, _NoCrm] = {}
    provadas: dict[str, _Lancamento] = {}
    incertas: set[str] = set()
    cancelados: dict[date, _Cancelado] = {}
    instaveis: set[date] = set()
    if conferida:  # senão o CRM publica o que o portal mostra hoje, sem o número original
        do_crm = _ler_crm(db, tenant, titular)
        instaveis = _instaveis(db, tenant, do_crm, agora)
        crm = {codigo: a for codigo, a in do_crm.apolices.items() if not a.fora}
        do_periodo = [v for v in vendas if v.dia.replace(day=1) in do_banco]
        vistas = _historico(db, tenant, do_periodo, meses, agora)
        provadas, incertas = _provadas(do_periodo, vistas, crm, agora)
        if not sem_lista:
            if not ruins:
                no_portal = {li.apolice for m in meses.values() for li in m.lancamentos}
                do_crm.ausentes = do_crm.apolices.keys() - no_portal
            cancelados = _cancelamentos(
                db, tenant, vendas, meses, vistas, do_crm, min(do_banco), agora
            )

    def depois_de(falhos: set[date]) -> set[str]:
        """Mensais que podem ter começado em um mês que faltou ler."""
        return {v.apolice for v in vendas if not v.anual and any(f < v.extrato for f in falhos)}

    suspeitas, duvidas = depois_de(ruins), depois_de(buracos)
    # A mensal suspeita pode ter nascido no mês que faltou: a venda dela aqui não prova o mês.
    lidas = {v.apolice for v in vendas} - suspeitas if ruins else None
    resultados = []
    for mes, banco in sorted(do_banco.items()):
        do_mes = [v for v in vendas if v.dia.replace(day=1) == mes]
        pela_prova, pelo_crm = (
            _somar_vendas(mes, do_mes, provadas, crm, suspeitas, lidas, com_crm)
            for com_crm in (False, True)
        )
        originais = {
            crm[v.apolice].duvida if v.apolice in crm else "original_desconhecido"
            for v in do_mes
            if v.anual
        }
        if any(v.apolice in incertas for v in do_mes):
            originais.add("parcelas_mudaram")
        resultados += _medir_mes(
            mes, meses[mes], banco, pela_prova, pelo_crm, len(do_mes),
            str(mes) in a_conferir or any(v.apolice in duvidas for v in do_mes),
            max(filter(None, originais), default=None), conferida,
            cancelados.get(mes, _Cancelado()), sem_lista, mes in instaveis,
        )  # fmt: skip
    no_extrato = {li.apolice for m in meses.values() for li in m.lancamentos}
    return resultados, None if ruins else no_extrato, instaveis


def _gravar(
    db: Session, tenant: UUID, importacao: UUID, agora: datetime, resultados: list[Resultado]
) -> None:
    """A conferência cobre sempre todos os meses da posição: a nova troca a anterior inteira."""
    db.execute(
        text("DELETE FROM conferencias WHERE tenant_id=:t AND seguradora=:s"),
        {"t": tenant, "s": SEGURADORA},
    )
    db.execute(
        text("""
        INSERT INTO conferencias (tenant_id,seguradora,mes,medida,situacao,motivo,portal,arquivo,
            banco,regra,versao,sha256,importacao_id,conferida_em)
        VALUES(:t,:s,:mes,:medida,:situacao,:motivo,:portal,:arquivo,:banco,:r,:v,:sha256,:i,:a)
        """),
        [
            vars(x)
            | {"t": tenant, "s": SEGURADORA, "r": REGRA, "v": VERSAO, "i": importacao, "a": agora}
            for x in resultados
        ],
    )


def _gravar_faltas(db: Session, tenant: UUID, agora: datetime, faltas: set[str]) -> None:
    chaves = {"t": tenant, "s": SEGURADORA, "c": sorted(faltas)}
    db.execute(
        text(
            "DELETE FROM conferencia_faltas"
            " WHERE tenant_id=:t AND seguradora=:s AND codigo<>ALL(CAST(:c AS text[]))"
        ),
        chaves,
    )
    db.execute(
        text(
            "INSERT INTO conferencia_faltas (tenant_id,seguradora,codigo,desde,vista_em)"
            " SELECT :t,:s,c,:a,:a FROM unnest(CAST(:c AS text[])) c"
            " ON CONFLICT (tenant_id,seguradora,codigo) DO UPDATE SET vista_em=EXCLUDED.vista_em"
        ),
        chaves | {"a": agora},
    )


def conferir(
    db: Session, tenant: UUID, importacao: UUID, agora: datetime, conferida: bool,
    ativas: Callable[[], set[str] | None], a_conferir: Collection[str],
) -> list[str]:  # fmt: skip
    """Confere a posição `importacao` com os arquivos da coleta de `agora` e guarda o resultado, na
    transação e com a trava da coleta. `conferida` é falso quando a coleta não conferiu os
    cancelamentos; `ativas` dá os códigos das anuais ativas na lista do portal, se ela foi lida;
    `a_conferir` são os meses com mensal fora das Metas à espera de prova (spec 046, regra 15).
    Nunca derruba a coleta: em falha os meses ficam sem prova, e volta só o código. O outro código
    que volta é o de estorno instável, com os meses que não podem fechar."""
    try:
        with db.begin_nested():
            titular, payload = db.execute(
                text(
                    "SELECT usuario_id,payload FROM justos_renda_importacoes"
                    " WHERE tenant_id=:t AND id=:i"
                ),
                {"t": tenant, "i": importacao},
            ).one()
            publicar = payload["months"]
        try:
            with db.begin_nested():
                resultados, no_extrato, instaveis = _calcular(
                    db, tenant, titular, publicar, agora, conferida, a_conferir
                )
                _gravar(db, tenant, importacao, agora, resultados)
                # Com mês sem ler, a falta pode ser nossa e não do portal: fica a lista de antes.
                da_lista = ativas()
                if da_lista is not None and no_extrato is not None:
                    _gravar_faltas(db, tenant, agora, da_lista - no_extrato)
            meses = " ".join(f"{mes:%Y-%m}" for mes in sorted(instaveis))
            return [f"{ESTORNO_INSTAVEL} {meses}"] if meses else []
        except Exception:  # noqa: BLE001 — a mensagem pode trazer valor: só o código
            sem_prova = [
                Resultado(date.fromisoformat(m["month"]), medida, "sem_prova", "conferencia_falhou")
                for m in publicar
                for medida in MEDIDAS
            ]
            with db.begin_nested():
                _gravar(db, tenant, importacao, agora, sem_prova)
    except Exception:  # noqa: BLE001 — idem; sem gravar, fica a conferência da posição anterior
        pass
    return ["conferencia_falhou"]
