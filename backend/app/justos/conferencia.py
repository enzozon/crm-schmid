"""Segundo cálculo da Justos (spec 053): refaz os números só do arquivo de prova gravado e compara
com a posição que o CRM vai publicar e com o resumo do portal.

Escrito a partir das specs 045, 046 e 053 e da auditoria, sem importar nada do primeiro cálculo
(coletor.py, apolices.py, prova.py): copiar a regra dele repetiria o erro dele. Aqui nada muda o que
é publicado, e só saem códigos: nenhum valor vai para log ou aviso.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.robos.previa import raiz_estado

SEGURADORA = "justos"
REGRA, VERSAO = "justos_segundo_calculo", 1
HISTORICO = date(2025, 4, 1)  # a primeira cobrança de uma mensal pode estar em qualquer mês daqui
MEDIDAS = ("emitida", "cancelada", "liquida", "emissoes", "movimento", "linhas", "comissao")
_SAO_PAULO = ZoneInfo("America/Sao_Paulo")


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


@dataclass(frozen=True)
class _Venda:
    apolice: str
    anual: bool
    dia: date
    extrato: date  # mês do arquivo em que a emissão está
    parcelas: int
    premio: Decimal = field(repr=False)


@dataclass(frozen=True)
class _NoCrm:
    """O que o CRM guardou da apólice (spec 052)."""

    emissao: date
    emitido: int = field(repr=False)
    parcelas: int | None
    mudaram: bool  # o número de parcelas mudou sem cancelamento: não se sabe qual vale

    @property
    def duvida(self) -> str | None:
        """Por que a emitida desta anual não pode sair "confere"."""
        if self.mudaram:
            return "parcelas_mudaram"
        return None if self.parcelas else "original_desconhecido"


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
        certo = doc["formato"] in (1, 2) and (doc["seguradora"], doc["mes"]) == (
            SEGURADORA,
            f"{mes:%Y-%m}",
        )
    except (ValueError, KeyError, TypeError):
        certo = False
    if not certo:
        raise _SemProva("arquivo_invalido")
    return doc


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
        }
        defeito = doc["defeito"]
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
        raise _SemProva("arquivo_invalido") from None
    m = _Mes(sha256, lancamentos, resumo)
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
        vendas.append(_Venda(apolice, li.anual, li.quando.date(), extrato, li.parcelas, li.premio))
    return vendas


def _anteriores(db: Session, tenant: UUID, mes: date, antes: datetime) -> Iterator[_Mes]:
    """Os arquivos do mês em coletas passadas, do mais novo ao mais velho, um por conteúdo."""
    for sha256 in db.execute(
        text(
            "SELECT sha256 FROM justos_provas WHERE tenant_id=:t AND mes=:m AND lida_em<:a"
            " GROUP BY sha256 ORDER BY max(lida_em) DESC"
        ),
        {"t": tenant, "m": mes, "a": antes},
    ).scalars():
        try:
            lido = _abrir(tenant, mes, sha256)
        except _SemProva:
            continue
        if lido.integro and not lido.sem_prova:
            yield lido


def _provadas(
    db: Session, tenant: UUID, vendas: list[_Venda], crm: dict[str, _NoCrm], agora: datetime
) -> tuple[dict[str, _Lancamento], set[str]]:
    """O portal encolhe as parcelas quando cancela, e a emitida é pelo número original (spec 052).
    A parcela 1 das anuais que os arquivos de coletas passadas mostram com mais parcelas do que
    hoje; a procura não depende do original que o CRM guardou. Se elas mudaram sem cancelamento, o
    arquivo antigo não prova nada. Também não prova quando os antigos mostram mais de um número
    acima do de hoje, porque não se sabe qual vale: essas voltam à parte."""
    vistas: dict[date, dict[str, int]] = defaultdict(dict)
    for v in vendas:
        if v.anual and not (v.apolice in crm and crm[v.apolice].mudaram):
            vistas[v.extrato][v.apolice] = v.parcelas
    provadas: dict[str, _Lancamento] = {}
    incertas: set[str] = set()
    for mes, parcelas in vistas.items():
        for velho in _anteriores(db, tenant, mes, agora):
            for li in velho.lancamentos:
                maior = li.parcelas > parcelas.get(li.apolice, li.parcelas)
                if maior and li.parcela == 1 and li.premio > 0:
                    if provadas.setdefault(li.apolice, li).parcelas != li.parcelas:
                        incertas.add(li.apolice)
    return {a: li for a, li in provadas.items() if a not in incertas}, incertas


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


def _medir_mes(
    mes: date, m: _Mes, banco: dict[str, Any], pela_prova: dict[str, int],
    pelo_crm: dict[str, int], n_vendas: int, em_duvida: bool, original: str | None, conferida: bool,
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
    portal = {
        "linhas": m.resumo["linhas"],
        "movimento": _em_centavos(m.resumo["premio"]),
        "comissao": _em_centavos(m.resumo["comissao"]),
    }
    arquivo: dict[str, int | None] = {
        "linhas": n,
        "movimento": _em_centavos(_soma(li.premio for li in m.lancamentos)),
        **pela_prova,
    }
    situacao: dict[str, tuple[str, str | None]] = {
        # A situação da apólice e o fim da vigência não estão no arquivo: não dá para refazer.
        "cancelada": ("sem_prova", "falta_situacao_da_apolice"),
        "liquida": ("sem_prova", "falta_situacao_da_apolice"),
    }
    # 1 centavo por linha no dinheiro e zero nas quantidades (regra 1).
    for medida, folga in (("linhas", 0), ("movimento", n)):
        bate = _perto(folga, portal[medida], arquivo[medida] or 0, do_banco[medida])
        situacao[medida] = ("confere", None) if bate else ("diverge", "soma_das_linhas")
    da_comissao, porque, arquivo["comissao"] = _comissao(
        m, portal["comissao"], do_banco["comissao"]
    )
    situacao["comissao"] = da_comissao, porque
    for medida, folga in (("emitida", n_vendas), ("emissoes", 0)):
        alvo = do_banco[medida]
        if not m.integro:  # o portal não informa a emitida: vale a soma das linhas dele
            situacao[medida] = "diverge", "arquivo_diverge_do_portal"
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
    return [
        Resultado(
            mes, medida, *situacao[medida],
            portal.get(medida), arquivo.get(medida), do_banco[medida], m.sha256,
        )
        for medida in MEDIDAS
    ]  # fmt: skip


def _calcular(
    db: Session, tenant: UUID, publicar: list[dict[str, Any]], agora: datetime, conferida: bool
) -> tuple[list[Resultado], set[str] | None]:
    """Os resultados e as apólices do extrato; None no lugar delas se algum mês ficou sem ler."""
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
                m.lancamentos = boa.lancamentos
            else:
                buracos.add(mes)
        meses[mes] = m
        mes = date(mes.year + mes.month // 12, mes.month % 12 + 1, 1)

    vendas = _vendas(meses)
    crm: dict[str, _NoCrm] = {}
    provadas: dict[str, _Lancamento] = {}
    incertas: set[str] = set()
    if conferida:  # senão o CRM publica o que o portal mostra hoje, sem o número original
        crm = {
            r.codigo: _NoCrm(
                r.emissao,
                r.emitido_centavos,
                r.parcelas_originais,
                r.a_conferir == "parcelas_mudaram",
            )
            for r in db.execute(
                text(
                    "SELECT codigo,emissao,emitido_centavos,parcelas_originais,a_conferir"
                    " FROM justos_apolices WHERE tenant_id=:t"
                    " AND a_conferir IS DISTINCT FROM 'fora_do_extrato'"
                ),
                {"t": tenant},
            )
        }
        provadas, incertas = _provadas(
            db, tenant, [v for v in vendas if v.dia.replace(day=1) in do_banco], crm, agora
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
            any(v.apolice in duvidas for v in do_mes),
            max(filter(None, originais), default=None), conferida,
        )  # fmt: skip
    no_extrato = {li.apolice for m in meses.values() for li in m.lancamentos}
    return resultados, None if ruins else no_extrato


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
    ativas: Callable[[], set[str] | None],
) -> list[str]:  # fmt: skip
    """Confere a posição `importacao` com os arquivos da coleta de `agora` e guarda o resultado, na
    transação e com a trava da coleta. `conferida` é falso quando a coleta não conferiu os
    cancelamentos; `ativas` dá os códigos das anuais ativas na lista do portal, se ela foi lida.
    Nunca derruba a coleta: em falha os meses ficam sem prova, e volta só o código."""
    try:
        with db.begin_nested():
            publicar = db.execute(
                text("SELECT payload FROM justos_renda_importacoes WHERE tenant_id=:t AND id=:i"),
                {"t": tenant, "i": importacao},
            ).scalar_one()["months"]
        try:
            with db.begin_nested():
                resultados, no_extrato = _calcular(db, tenant, publicar, agora, conferida)
                _gravar(db, tenant, importacao, agora, resultados)
                # Com mês sem ler, a falta pode ser nossa e não do portal: fica a lista de antes.
                da_lista = ativas()
                if da_lista is not None and no_extrato is not None:
                    _gravar_faltas(db, tenant, agora, da_lista - no_extrato)
            return []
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
