"""Cancelamentos da Justos (spec 052): emitida pelo número original de parcelas e o que saiu depois.

O portal encolhe o número de parcelas quando cancela, então o original é guardado na primeira vez
que a apólice aparece sem cancelamento. No banco ela é só um HMAC com segredo do ambiente: nada
daqui vai para log ou aviso além do código do motivo.
"""

import hmac
import json
import os
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable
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
from app.justos.coletor import (
    FUSO,
    Apuracao,
    Emissao,
    Extrato,
    Linha,
    _centavos,
    meses_ate,
    somar,
)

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
        return quando.astimezone(FUSO).date() if quando.tzinfo else quando.date()
    except (ValueError, OverflowError):  # o fuso pode levar a data para fora do calendário
        raise FalhaLista("formato_novo vigencia") from None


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
    aberto: int = field(default=0, repr=False)  # do cancelado, o que saiu em mês ainda aberto

    @property
    def sem_prova(self) -> int:
        """O que fica descontado quando a prova se perde: só a parte de mês fechado. Sem saber
        quanto o desconto da regra anterior difere, nem a parte aberta se mexe."""
        if not self.em_mes_fechado:
            return 0
        return self.cancelado - (0 if self.diferenca is None else max(0, self.aberto))


def pago_comprovado(linhas: Iterable[Linha], parcelas: int) -> int | None:
    """Soma das parcelas da anual que o extrato prova como pagas, já com os estornos. Cada linha
    positiva é uma cobrança paga: a parcela em atraso não aparece no extrato. None quando falta
    alguma das `parcelas` que o portal mostra, quando alguma linha traz outro total, quando uma
    aparece cobrada duas vezes sem o estorno inteiro, quando o estorno não tem a cobrança ou quando
    o mesmo estorno se repete e pode ser um só."""
    por_parcela: dict[int, list[Decimal]] = defaultdict(list)
    estornos: dict[int, list[tuple[datetime, Decimal]]] = defaultdict(list)
    for li in linhas:
        if li.parcela:
            if li.parcela[1] != parcelas:
                return None
            por_parcela[li.parcela[0]].append(li.premio)
            if li.premio < 0:
                estornos[li.parcela[0]].append((li.movido_em, li.premio))
    if not por_parcela.keys() >= set(range(1, parcelas + 1)):
        return None
    for parcela, premios in por_parcela.items():
        cobrancas = sum(p > 0 for p in premios)
        repetido = len(set(estornos[parcela])) < len(estornos[parcela])
        if repetido and len(estornos[parcela]) > cobrancas:
            return None
        if not cobrancas or cobrancas - sum(p < 0 for p in premios) > 1:
            return None
        if not 0 <= sum(premios) <= max(premios):
            return None
    return _centavos(sum((sum(p, Decimal(0)) for p in por_parcela.values()), Decimal(0)))


def devolvido(linhas: Iterable[Linha]) -> int:
    """Quanto do pago voltou e não foi cobrado de novo. Só vale com o `pago_comprovado`."""
    por_parcela: dict[int, list[Decimal]] = defaultdict(list)
    for li in linhas:
        if li.parcela:
            por_parcela[li.parcela[0]].append(li.premio)
    return _centavos(sum((max(p) - sum(p) for p in por_parcela.values()), Decimal(0)))


def _motivo(original: int, parcelas: int) -> str:
    if original == 1:
        return "a_vista"
    if parcelas == original:
        return "sem_reducao"
    return "pagamento_sem_prova" if parcelas < original else "parcelas_mudaram"


def _devido(emitido: int, original: int, parcelas: int, pago: int, voltou: int) -> int:
    """O cancelado da anual. Sem o número menor de parcelas, só o estorno mostra quanto a apólice
    deixou de valer."""
    devido = max(0, emitido - pago)
    return min(devido, voltou) if parcelas == original else devido


def situar(
    e: Emissao,
    situacao: Situacao | None,
    lista_lida: bool,
    antes: Guardada | None,
    pago: int | None,
    voltou: int = 0,
    venda_aberta: bool = False,
) -> Guardada:
    """Emitido e cancelado de uma apólice hoje; `pago` é o `pago_comprovado` da anual e `voltou`, o
    `devolvido`. O que o portal não prova fica a conferir. `venda_aberta`: o mês da emissão ainda
    não fechou."""
    if not e.anual:
        if e.cobrada_de_novo:
            return Guardada(1, e.centavos, 0, "cobrada_de_novo")
        if antes and not e.devolvida_em and antes.sem_prova > 0:  # o estorno sumiu do extrato
            return Guardada(1, e.centavos, antes.sem_prova, "pagamento_sem_prova")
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
        if situacao == "cancelada":
            return _ja_cancelada(e, antes, pago, voltou, venda_aberta)
        if sem_original or (antes and antes.cancelado):
            return Guardada(None, e.centavos, 0, "original_desconhecido")
        original = e.parcelas
    if situacao != "cancelada":
        if e.parcelas != original:
            return Guardada(original, emitido, 0, "parcelas_mudaram")
        return Guardada(original, e.centavos, 0, None)
    # O que já saiu em mês fechado não muda pela regra nova nem por falta de prova.
    fechado = antes.sem_prova if antes else 0
    diferenca = antes.diferenca if antes else 0
    if pago is None or e.parcelas > original or (e.parcelas == original and not voltou):
        return Guardada(original, emitido, fechado, _motivo(original, e.parcelas), diferenca)
    devido = _devido(emitido, original, e.parcelas, pago, voltou)
    if diferenca is None:
        # Aqui o desconto da regra anterior vale inteiro, com a parte de mês aberto.
        diferenca = fechado - devido if fechado else 0
    cancelado = min(emitido, max(0, devido + diferenca))
    return Guardada(original, emitido, cancelado, None, diferenca)


def _ja_cancelada(
    e: Emissao, antes: Guardada | None, pago: int | None, voltou: int, venda_aberta: bool
) -> Guardada:
    """Cancelada desde a primeira vista: o número original não se sabe. A emitida que contou é a de
    hoje, e na à vista o estorno provado desconta dela enquanto o mês da venda está aberto; depois,
    o que já saiu não cresce."""
    if e.parcelas == 1 and pago is not None and voltou:
        devido = _devido(e.centavos, 1, 1, pago, voltou)
        teto = devido if venda_aberta else antes.cancelado if antes else 0
        if devido <= teto:
            return Guardada(None, e.centavos, devido, None)
        return Guardada(None, e.centavos, teto, "original_desconhecido")
    return Guardada(None, e.centavos, antes.sem_prova if antes else 0, "original_desconhecido")


def _medir(linhas: list[Linha], g: Guardada) -> int | None:
    """O cancelado que estas linhas provam; None quando não provam o que foi pago."""
    parcelas = next(
        (li.parcela[1] for li in linhas if li.parcela and li.parcela[0] == 1 and li.premio > 0), 0
    )
    pago = pago_comprovado(linhas, parcelas) if parcelas else None
    original = g.parcelas or 1
    if pago is None or parcelas > original:
        return None
    devido = _devido(g.emitido, original, parcelas, pago, devolvido(linhas))
    return min(g.emitido, max(0, devido + (g.diferenca or 0)))


_Par = tuple[list[Linha], list[Linha]]  # com e sem os estornos que sumiram
_Estorno = tuple[int, Decimal]  # parcela e valor: a data o portal pode reescrever


def _estornos(linhas: Iterable[Linha]) -> Counter[_Estorno]:
    return Counter((li.parcela[0], li.premio) for li in linhas if li.parcela and li.premio < 0)


def _sumidos(antes: list[Linha], agora: list[Linha]) -> dict[_Estorno, list[Decimal]]:
    """Os estornos que não estão mais no extrato e quanto sobrou de cada um: se outro estorno da
    mesma parcela tomou o lugar, só a parte que falta perdeu a prova."""
    sairam, entraram = _estornos(antes), _estornos(agora)
    sairam, entraram = sairam - entraram, entraram - sairam
    no_lugar: dict[int, Decimal] = defaultdict(Decimal)
    for (parcela, premio), n in entraram.items():
        no_lugar[parcela] += premio * n
    sobras: dict[_Estorno, list[Decimal]] = defaultdict(list)
    for parcela, premio in sorted(sairam.elements()):
        sobra = max(premio, no_lugar[parcela])
        no_lugar[parcela] -= sobra
        sobras[parcela, premio].append(sobra)
    return {e: x for e, x in sobras.items() if any(sobra != e[1] for sobra in x)}


def _sem(linhas: list[Linha], sumidos: dict[_Estorno, list[Decimal]]) -> list[Linha]:
    faltam = {estorno: list(sobras) for estorno, sobras in sumidos.items()}
    saida = []
    for li in linhas:
        if li.parcela and (sobras := faltam.get((li.parcela[0], li.premio))):
            if sobra := sobras.pop():
                saida.append(replace(li, premio=sobra))
        else:
            saida.append(li)
    return saida


class _Historico:
    """As linhas de cada apólice nas coletas passadas, lidas dos arquivos de prova (spec 053) só
    quando algum desconto precisa delas."""

    def __init__(self, db: Session, tenant: UUID) -> None:
        self._db, self._tenant = db, tenant
        self._indice: dict[datetime, dict[date, str]] | None = None
        self._arquivos: dict[str, dict[str, list[Linha]] | None] = {}

    @property
    def coletas(self) -> list[datetime]:
        """Da mais velha à mais nova."""
        if self._indice is None:
            self._indice = defaultdict(dict)
            for r in self._db.execute(
                text(
                    "SELECT lida_em,mes,sha256 FROM justos_provas WHERE tenant_id=:t"
                    " ORDER BY lida_em"
                ),
                {"t": self._tenant},
            ):
                self._indice[r.lida_em][r.mes] = r.sha256
        return list(self._indice)

    def linhas(self, quando: datetime, codigo: str) -> list[Linha] | None:
        """None quando falta o arquivo de algum mês dessa coleta."""
        meses = self._indice[quando] if quando in self.coletas and self._indice else {}
        if meses.keys() != set(meses_ate(quando.astimezone(FUSO).date())):
            return None
        saida = []
        for _, sha256 in sorted(meses.items()):
            if sha256 not in self._arquivos:
                self._arquivos[sha256] = self._ler(sha256)
            lido = self._arquivos[sha256]
            if lido is None:
                return None
            saida += lido.get(codigo, [])
        return saida

    def _ler(self, sha256: str) -> dict[str, list[Linha]] | None:
        from app.justos import prova  # ela importa daqui o código da apólice

        dados = prova.ler(self._tenant, sha256)
        if dados is None:
            return None
        por_apolice: dict[str, list[Linha]] = defaultdict(list)
        for li in json.loads(dados)["linhas"]:
            quando = datetime.fromisoformat(li["movido_em"])
            por_apolice[li["apolice"]].append(
                Linha(
                    tipo=li["tipo"],
                    apolice=li["apolice"],
                    premio=Decimal(li["premio"]),
                    comissao=None,
                    dia=quando.date(),
                    movido_em=quando,
                    parcela=(li["parcela"][0], li["parcela"][1]) if li["parcela"] else None,
                    corretora=None,
                )
            )
        return por_apolice


def _separar_perda(
    historico: _Historico, codigo: str, antes: Guardada, nova: Guardada, agora: list[Linha],
    dias: dict[date, int], abertura: date, conferida_em: datetime | None, motivo: str,
) -> tuple[Guardada, dict[date, int]]:  # fmt: skip
    """Separa do que mudou no desconto a parte que perdeu a prova: ela volta em cada dia de mês
    aberto em que saiu (o segundo valor), e a de mês fechado fica, a conferir. O resto é fato novo,
    do dia da coleta. A perda se vê comparando com a última coleta que explica o desconto guardado;
    sem o arquivo dela não dá para separar, e tudo é do dia da coleta."""

    def medir(linhas: list[Linha] | None) -> int | None:
        return None if linhas is None else _medir(linhas, nova)

    # Desconto de mês fechado que já ficou sem prova: o guardado é maior que o que se prova.
    preso = antes.em_mes_fechado and antes.a_conferir is not None
    referencia: list[Linha] | None = None
    quando = conferida_em
    if preso and conferida_em:
        referencia = historico.linhas(conferida_em, codigo)
    if referencia is None or medir(referencia) is None:
        referencia = None
        desde = max(dias)
        for quando in reversed(historico.coletas):
            if quando.astimezone(FUSO).date() < desde:
                break
            linhas = historico.linhas(quando, codigo)
            if medir(linhas) == antes.cancelado:
                referencia = linhas
                break
    provado = medir(referencia)
    if referencia is None or provado is None:
        if preso and nova.cancelado < antes.cancelado:
            return replace(nova, cancelado=antes.cancelado, a_conferir=motivo), {}
        return nova, {}
    sumidos = _sumidos(referencia, agora)
    restante = _sem(referencia, sumidos)
    mantido = medir(restante)
    mantido = min(provado, nova.cancelado if mantido is None else mantido)
    voltam = {}
    if quando and (perda := provado - mantido):
        por_dia = _por_dia(historico, codigo, dias, perda, quando, (referencia, restante), medir)
        voltam = {dia: x for dia, x in por_dia.items() if x and dia >= abertura}
    resta = antes.cancelado - sum(voltam.values())
    # O estorno que entrou só desconta o que passa do que ficou sem prova; a parcela paga abate.
    sem_os_novos = medir(_sem(agora, _sumidos(agora, referencia)))
    queda = min(0, (nova.cancelado if sem_os_novos is None else sem_os_novos) - mantido)
    cancelado = max(resta + queda, nova.cancelado)
    preso = cancelado != nova.cancelado
    return replace(nova, cancelado=cancelado, a_conferir=motivo if preso else None), voltam


def _por_dia(
    historico: _Historico, codigo: str, dias: dict[date, int], perda: int, quando: datetime,
    hoje: _Par, medir: Callable[[list[Linha] | None], int | None],
) -> dict[date, int]:  # fmt: skip
    """Em que dia tinha saído cada parte da `perda`. `hoje` são as linhas da coleta de `quando`, com
    e sem os estornos que sumiram. Em cada dia, de cada estorno vale só o menor valor que ele teve
    dali em diante."""

    def limitar(linhas: list[Linha], par: _Par) -> _Par:
        com, sem = (_sem(linhas, _sumidos(linhas, x)) for x in par)
        return com, sem

    do_dia: dict[date, list[list[Linha]]] = {dia: [] for dia in dias}
    for q in reversed([q for q in historico.coletas if q <= quando]):
        if (dia := q.astimezone(FUSO).date()) >= min(dias) and (x := historico.linhas(q, codigo)):
            do_dia.setdefault(dia, []).append(x)
    par, excessos = hoje, []  # o que tinha saído até o dia sem prova, antes da perda e com ela
    for dia in sorted(do_dia, reverse=True):
        saiu = sum(x for d, x in dias.items() if d <= dia)
        vale = par  # sem arquivo, o que a coleta seguinte mostrava
        for i, linhas in enumerate(do_dia[dia]):
            par = limitar(linhas, par)
            if i == 0:
                # O que sumiu e não saiu do desconto (mês fechado) segue valendo ali, se voltou.
                direto = limitar(linhas, hoje)
                vale = direto if (medir(direto[0]) or 0) <= saiu else par
        if (provado := medir(vale[0])) is not None:
            excessos.append((dia, max(0, saiu - provado), max(0, saiu - (medir(vale[1]) or 0))))
    saida: dict[date, int] = {}
    preso = 0  # o que perda anterior deixou em mês fechado
    for i, (dia, antes, _) in reversed([*enumerate(excessos)]):
        preso = max(preso, antes) if dias.get(dia) else preso
        # O que um dia seguinte já devolveu não volta de novo.
        agora = min(x for *_, x in excessos[: i + 1])
        saida[dia] = max(0, min(agora - max(preso, antes), perda) - sum(saida.values()))
    return saida


def _em_vigor(dias: dict[date, int]) -> dict[date, int]:
    """Os dias depois da última vez que o desconto zerou: o que a reativação já devolveu não volta
    de novo."""
    saldo = 0
    vivos: dict[date, int] = {}
    for dia, x in sorted(dias.items()):
        saldo += x
        vivos = vivos | {dia: x} if saldo else {}
    return vivos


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
    saiu: dict[str, dict[date, int]] = {}  # o que saiu das Metas em cada dia e ainda vale
    conferidas: dict[str, datetime | None] = {}
    historico = _Historico(db, tenant)
    guardadas = {}
    for r in db.execute(
        text("""
            SELECT a.codigo,a.emissao,a.parcelas_originais,a.emitido_centavos,a.a_conferir,
                   a.diferenca_regra,a.conferida_em,coalesce(m.dias,'{}') AS dias
              FROM justos_apolices a LEFT JOIN LATERAL (
                  SELECT jsonb_object_agg(dia,centavos) AS dias
                    FROM justos_apolices_movimentos
                   WHERE tenant_id=a.tenant_id AND codigo=a.codigo) m ON true
             WHERE a.tenant_id=:t"""),
        {"t": tenant},
    ):
        dia_guardado[r.codigo] = r.emissao
        conferidas[r.codigo] = r.conferida_em
        dias = _em_vigor({date.fromisoformat(d): x for d, x in r.dias.items()})
        saiu[r.codigo] = dias
        aberto = sum(x for d, x in dias.items() if d >= abertura)
        guardadas[r.codigo] = Guardada(
            r.parcelas_originais,
            r.emitido_centavos,
            sum(dias.values()),
            r.a_conferir,
            r.diferenca_regra,
            sum(dias.values()) != aberto,
            aberto,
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
        voltou = devolvido(por_apolice[e.apolice])
        nova = situar(e, situacao, lista is not None, antes, pago, voltou, e.dia >= abertura)
        guardado = antes.cancelado if antes else 0
        dela = saiu.get(codigo, {})
        voltam: dict[date, int] = {}  # a parte sem prova, no dia em que tinha saído
        # Ativa de novo é fato novo, do dia em que a coleta a vê; sem prova, o desconto nunca valeu.
        if nova.a_conferir and situacao == "cancelada" or not e.anual:
            abertos = {d: x for d, x in dela.items() if d >= abertura}
            if nova.cancelado < guardado == nova.cancelado + sum(abertos.values()):
                voltam = abertos
        elif antes and situacao == "cancelada" and guardado > 0 and antes.diferenca is not None:
            nova, voltam = _separar_perda(
                historico, codigo, antes, nova, por_apolice[e.apolice], dela, abertura,
                conferidas[codigo],
                _motivo(nova.parcelas, e.parcelas) if nova.parcelas else "original_desconhecido",
            )  # fmt: skip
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
        # Com o registro parado, a perda espera o portal corrigir o mês ilegível.
        if not (fixa and (nova.a_conferir or voltam)):
            movimentos += [{"t": tenant, "c": codigo, "d": d, "v": -v} for d, v in voltam.items()]
            if delta := nova.cancelado - guardado + sum(voltam.values()):
                # Vale o dia do estorno, que o extrato informa; se o mês dele já fechou, o de hoje.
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
