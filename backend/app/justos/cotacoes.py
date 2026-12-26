"""Cotações da Justos por corretora e mês (#564): só a contagem, nenhum dado de cliente.

Um GET por corretora, em série, na aba já logada do Chrome dos robôs. As linhas da resposta ficam
na página: ao Python só chegam o total e a divisão entre mensal e anual.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from itertools import product
from typing import Any
from uuid import UUID

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.corretores.schemas import cnpj_valido
from app.justos.coletor import PESSOA_FISICA
from app.justos.corretoras_calculo import participacao

PAUSA_MS = 1_000
TETO = 250  # pedidos por carga, somados todos os meses
FALHAS_SEGUIDAS = 3  # portal fora do ar: não insiste com as outras corretoras
_POR_STATUS = {
    401: "navegador_sem_login",
    403: "navegador_sem_login",
    429: "excesso_de_consultas",
}
_ENCERRAM = set(_POR_STATUS.values())
REGRA_CONVERSAO = (
    "Apólices emitidas no mês ÷ cotações do mês. A taxa é sobre cotações, com repetição: o mesmo"
    " cliente pode ser cotado várias vezes. O portal não liga a cotação à apólice."
)

# shortcut: `meta.total`, `meta.monthly` e `meta.annual` são nomes supostos, e só aparecem aqui. Sem
# o total a leitura falha; sem a divisão ela fica vazia. Conferir na primeira leitura real.
_LER_TOTAL = """async (consulta) => {
    const token = localStorage.getItem('token');
    if (!token) return {status: 401};
    const num = v => v === undefined || v === null ? null : typeof v === 'number' ? v : 'ilegivel';
    try {
        const resposta = await fetch(
            'https://api.justos.com.br/consulting/cotacoes?' + new URLSearchParams(consulta),
            {headers: {Authorization: `Bearer ${token}`}, redirect: 'error',
             signal: AbortSignal.timeout(30000)});
        if (!resposta.ok) return {status: resposta.status};
        const meta = (await resposta.json())?.meta;
        return {status: resposta.status, total: num(meta?.total),
            mensais: num(meta?.monthly), anuais: num(meta?.annual)};
    } catch (e) {
        return {erro: e instanceof SyntaxError ? 'formato_novo'
            : e?.name === 'TimeoutError' ? 'tempo_esgotado' : 'erro_portal'};
    }
}"""


@dataclass(frozen=True)
class Leitura:
    """Uma corretora no mês. Sem total há sempre o código da falha: nunca vira zero."""

    slug: str = field(repr=False)
    total: int | None = None
    mensais: int | None = None  # a divisão só vale se somar o total
    anuais: int | None = None
    falha: str | None = None


def _contagem(valor: Any) -> int | None:
    """Inteiro que cabe na coluna do banco; o resto é ilegível."""
    return valor if type(valor) is int and 0 <= valor < 2**31 else None


def _interpretar(slug: str, bruto: Any) -> Leitura:
    if not isinstance(bruto, dict):
        return Leitura(slug, falha="formato_novo")
    if "erro" in bruto:
        return Leitura(slug, falha=bruto["erro"])
    if bruto["status"] != 200:
        return Leitura(slug, falha=_POR_STATUS.get(bruto["status"], "erro_portal"))
    total = _contagem(bruto["total"])
    if total is None:
        ausente = bruto["total"] is None
        return Leitura(slug, falha="total_ausente" if ausente else "total_ilegivel")
    mensais, anuais = _contagem(bruto["mensais"]), _contagem(bruto["anuais"])
    if mensais is None or anuais is None or mensais + anuais != total:
        mensais = anuais = None
    return Leitura(slug, total, mensais, anuais)


def _consultar(pagina: Page, slug: str, mes: date, hoje: date) -> Leitura:
    fim = (mes + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    consulta = {
        "partner": slug,
        "created_from": str(mes),
        "created_to": str(min(fim, hoje)),
        "per_page": "1",
        "with_total": "true",
    }
    try:
        bruto = pagina.evaluate(_LER_TOTAL, consulta)
    except PlaywrightTimeout:
        return Leitura(slug, falha="tempo_esgotado")
    except PlaywrightError:  # a mensagem pode trazer a corretora
        return Leitura(slug, falha="erro_portal")
    return _interpretar(slug, bruto)


def lidas_sem_falha(
    db: Session, tenant: UUID, meses: Iterable[date]
) -> dict[tuple[date, str], datetime]:
    """Mês, corretora e data das leituras boas que nenhuma falha posterior pôs em dúvida."""
    linhas = db.execute(
        text("""SELECT competencia,slug,lida_em FROM justos_cotacoes
            WHERE tenant_id=:t AND competencia=ANY(:m) AND falha IS NULL"""),
        {"t": tenant, "m": list(meses)},
    )
    return {(mes, slug): lida_em for mes, slug, lida_em in linhas}


def ler_cotacoes(
    pagina: Page, slugs: Iterable[str], meses: Iterable[date], hoje: date,
    lidas: Mapping[tuple[date, str], datetime], teto: int = TETO,
) -> dict[date, list[Leitura]]:  # fmt: skip
    """Uma leitura por corretora em cada mês; cada mês é o dia 1.

    `lidas`: o que `lidas_sem_falha` devolve. A cada duas que faltam, na ordem recebida, vai uma
    já lida, da mais antiga para a mais nova: repetir a mesma lista chega a todas, mesmo acima do
    teto.
    Sessão vencida, limite do portal, falhas seguidas ou o teto encerram a carga inteira: as que
    faltam, também nos meses seguintes, saem com o mesmo código. Só o teto não marca falha em quem
    já tem leitura boa: ela fica de fora do resultado."""
    nunca = datetime.min.replace(tzinfo=UTC)
    ordem = sorted(
        product(dict.fromkeys(meses), dict.fromkeys(slugs)), key=lambda par: lidas.get(par, nunca)
    )
    faltam = [par for par in ordem if par not in lidas]
    boas = [par for par in ordem if par in lidas]
    # Duas que faltam e uma boa: a boa zera as falhas seguidas, e corretora que sempre falha não
    # encerra a carga. shortcut: sem nenhuma boa, três dessas no começo ainda encerram; se
    # acontecer, guardar quantas vezes cada uma falhou e deixá-las por último.
    pares = []
    while faltam or boas:
        pares += faltam[:2] + boas[:1]
        del faltam[:2], boas[:1]
    leituras: dict[date, list[Leitura]] = defaultdict(list)
    encerrada: str | None = None
    seguidas = 0
    for n, (mes, slug) in enumerate(pares):
        if encerrada is None and n >= teto:
            encerrada = "teto_da_rodada"
        if encerrada:
            if encerrada != "teto_da_rodada" or (mes, slug) not in lidas:
                leituras[mes].append(Leitura(slug, falha=encerrada))
            continue
        if n:
            pagina.wait_for_timeout(PAUSA_MS)
        leitura = _consultar(pagina, slug, mes, hoje)
        leituras[mes].append(leitura)
        seguidas = seguidas + 1 if leitura.falha else 0
        if leitura.falha in _ENCERRAM or seguidas == FALHAS_SEGUIDAS:
            encerrada = leitura.falha
    return leituras


def _ligar(ligacoes: Iterable[tuple[str, str | None]]) -> dict[str, tuple[str | None, str | None]]:
    """CNPJ ou motivo de ficar a conferir, por slug. Documento ausente ou inválido não é prova."""
    por_slug: dict[str, set[str]] = defaultdict(set)
    for slug, documento in ligacoes:
        if documento and (documento == PESSOA_FISICA or cnpj_valido(documento)):
            por_slug[slug].add(documento)
    ligadas: dict[str, tuple[str | None, str | None]] = {}
    for slug, documentos in por_slug.items():
        if len(documentos) > 1:
            ligadas[slug] = None, "mais_de_um_documento"
        elif PESSOA_FISICA in documentos:
            ligadas[slug] = None, "pessoa_fisica"
        else:
            ligadas[slug] = documentos.pop(), None
    return ligadas


def gravar_cotacoes(
    db: Session, tenant: UUID, mes: date, leituras: Sequence[Leitura],
    ligacoes: Iterable[tuple[str, str | None]], lida_em: datetime,
) -> bool:  # fmt: skip
    """Grava a rodada do mês e devolve se ele ficou incompleto (sem taxa).

    `ligacoes`: slug e documento de cada linha da produção, como em `Linha.corretora`; nunca o nome.
    `lida_em`: o início da rodada, com fuso, o mesmo instante do `hoje` de `ler_cotacoes`.
    A leitura que falhou só anota o código: o total e a data anteriores ficam."""
    if not leituras:
        return True
    ligadas = _ligar(ligacoes)
    chave = {"t": tenant, "m": mes, "em": lida_em}
    db.execute(  # primeiro o mês: a trava dele põe duas rodadas em fila
        text("""
        INSERT INTO justos_cotacoes_meses(tenant_id,competencia,lida_em,incompleto,tem_sem_ligacao)
        VALUES(:t,:m,:em,true,true)
        ON CONFLICT (tenant_id,competencia) DO UPDATE SET lida_em=EXCLUDED.lida_em"""),
        chave,
    )
    linhas = []
    for li in leituras:
        documento, a_conferir = ligadas.get(li.slug, (None, "sem_ligacao"))
        linhas.append(
            {
                "t": tenant,
                "m": mes,
                "s": li.slug,
                "d": documento,
                "a": a_conferir,
                "n": li.total,
                "me": li.mensais,
                "an": li.anuais,
                "em": None if li.falha else lida_em,
                "f": li.falha,
            }
        )
    db.execute(
        text("""
        INSERT INTO justos_cotacoes AS c (tenant_id,competencia,slug,documento,a_conferir,total,
            mensais,anuais,lida_em,falha)
        VALUES(:t,:m,:s,:d,:a,:n,:me,:an,:em,:f)
        ON CONFLICT (tenant_id,competencia,slug) DO UPDATE SET falha=EXCLUDED.falha,
            documento=CASE WHEN EXCLUDED.a_conferir='sem_ligacao'  -- sem prova nova, fica
                THEN c.documento ELSE EXCLUDED.documento END,
            a_conferir=CASE WHEN EXCLUDED.a_conferir='sem_ligacao'
                THEN c.a_conferir ELSE EXCLUDED.a_conferir END,
            total=coalesce(EXCLUDED.total,c.total),
            mensais=CASE WHEN EXCLUDED.falha IS NULL THEN EXCLUDED.mensais ELSE c.mensais END,
            anuais=CASE WHEN EXCLUDED.falha IS NULL THEN EXCLUDED.anuais ELSE c.anuais END,
            lida_em=coalesce(EXCLUDED.lida_em,c.lida_em)"""),
        linhas,
    )
    return bool(
        db.scalar(
            text("""
            UPDATE justos_cotacoes_meses m SET (incompleto,tem_sem_ligacao)=(
                SELECT bool_or(c.falha IS NOT NULL OR  -- lida antes de o mês acabar:
                    c.lida_em AT TIME ZONE 'America/Sao_Paulo'<m.competencia+interval '1 month'),
                    -- com zero cotações, não muda soma nem taxa
                    bool_or(coalesce(c.a_conferir<>'pessoa_fisica'
                        AND c.total IS DISTINCT FROM 0,false))
                  FROM justos_cotacoes c
                 WHERE c.tenant_id=m.tenant_id AND c.competencia=m.competencia)
             WHERE m.tenant_id=:t AND m.competencia=:m RETURNING incompleto"""),
            chave,
        )
    )


def conversao(emitidas: int, cotacoes: int | None, *, incompleto: bool) -> int | None:
    """Taxa do mês em pontos-base (1250 = 12,5%), pela REGRA_CONVERSAO; None é "sem taxa"."""
    if incompleto or cotacoes is None:
        return None
    return participacao(emitidas, cotacoes)
