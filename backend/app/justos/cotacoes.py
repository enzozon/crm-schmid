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

# Sem o total a leitura falha; sem a divisão ela fica vazia.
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
        const corpo = await resposta.json();
        const porTipo = corpo?.summary?.by_policy_type;
        return {status: resposta.status, total: num(corpo?.meta?.total),
            mensais: num(porTipo?.monthly), anuais: num(porTipo?.annual)};
    } catch (e) {
        return {erro: e instanceof SyntaxError ? 'formato_novo'
            : e?.name === 'TimeoutError' ? 'tempo_esgotado' : 'erro_portal'};
    }
}"""

# Descobre os slugs e documentos do período dentro da página: ao Python só chegam [slug, doc].
_DESCOBRIR = """async ({created_from, created_to, pausa_ms}) => {
    const token = localStorage.getItem('token');
    if (!token) return {status: 401};
    const esperar = () => pausa_ms > 0
        ? new Promise(r => setTimeout(r, pausa_ms))
        : Promise.resolve();
    const cnpj = v => typeof v !== 'string' ? null
        : /^[0-9]{14}$/.test(v) ? v : /^[0-9]{11}$/.test(v) ? 'pf' : null;
    const norm = v => typeof v === 'string' ? v.trim().replace(/\\s+/g, ' ').toUpperCase() : '';
    const pedir = async (caminho, params) => {
        const r = await fetch(
            'https://api.justos.com.br/consulting/' + caminho + '?' + new URLSearchParams(params),
            {headers: {Authorization: `Bearer ${token}`}, redirect: 'error',
             signal: AbortSignal.timeout(30000)});
        if (!r.ok) return {status: r.status};
        return {status: 200, corpo: await r.json()};
    };
    try {
        const nomesPorSlug = new Map();
        let total = null, vistas = 0, completo = false;
        for (let pagina = 1; pagina <= 1000; pagina++) {
            if (pagina > 1) await esperar();
            const res = await pedir('cotacoes', {
                created_from, created_to, page: String(pagina), per_page: '100', with_total: 'true'
            });
            if (res.status !== 200) return {status: res.status};
            const corpo = res.corpo, meta = corpo?.meta;
            if (!Array.isArray(corpo?.data) || !meta || typeof meta.has_more !== 'boolean'
                    || !Number.isInteger(meta.total) || meta.total < 0
                    || (meta.page !== undefined && !Number.isInteger(meta.page))
                    || (meta.per_page !== undefined
                        && (!Number.isInteger(meta.per_page) || meta.per_page <= 0))) {
                return {erro: 'formato_novo'};
            }
            if (pagina === 1) total = meta.total;
            const porPagina = meta.per_page ?? 100;
            if (meta.total !== total || (meta.page !== undefined && meta.page !== pagina)
                    || corpo.data.length !== Math.min(porPagina, total - vistas)) {
                return {erro: 'paginacao_incompleta'};
            }
            for (const l of corpo.data) {
                const p = l?.partner;
                if (!l || typeof l !== 'object' || !p || typeof p !== 'object'
                        || typeof p.slug !== 'string' || !p.slug
                        || (typeof p.legal_name !== 'string' && p.legal_name !== null)) {
                    return {erro: 'formato_novo'};
                }
                let nomes = nomesPorSlug.get(p.slug);
                if (!nomes) { nomes = new Set(); nomesPorSlug.set(p.slug, nomes); }
                const nome = norm(p.legal_name);
                if (nome) nomes.add(nome);
            }
            vistas += corpo.data.length;
            if (!meta.has_more) {
                if (vistas !== total) return {erro: 'paginacao_incompleta'};
                completo = true;
                break;
            }
            if (vistas >= total) return {erro: 'paginacao_incompleta'};
        }
        if (!completo) return {erro: 'paginacao_incompleta'};
        if (nomesPorSlug.size === 0) return {status: 200, pares: []};

        const docsPorNome = new Map();
        let totalB = null, vistasB = 0, completoB = false;
        for (let pagina = 1; pagina <= 1000; pagina++) {
            await esperar();
            const res = await pedir('brokerages', {page: String(pagina), per_page: '100'});
            if (res.status !== 200) return {status: res.status};
            const corpo = res.corpo, meta = corpo?.meta;
            if (!Array.isArray(corpo?.data) || !meta
                    || !Number.isInteger(meta.total) || meta.total < 0
                    || (meta.page !== undefined && !Number.isInteger(meta.page))
                    || (meta.per_page !== undefined
                        && (!Number.isInteger(meta.per_page) || meta.per_page <= 0))) {
                return {erro: 'formato_novo'};
            }
            if (pagina === 1) totalB = meta.total;
            const porPagina = meta.per_page ?? 100;
            if (meta.total !== totalB || (meta.page !== undefined && meta.page !== pagina)
                    || corpo.data.length !== Math.min(porPagina, totalB - vistasB)) {
                return {erro: 'paginacao_incompleta'};
            }
            for (const b of corpo.data) {
                if (!b || typeof b !== 'object'
                        || (typeof b.legal_name !== 'string' && b.legal_name !== null)
                        || (typeof b.cpf_cnpj !== 'string' && b.cpf_cnpj !== null)) {
                    return {erro: 'formato_novo'};
                }
                const nome = norm(b.legal_name);
                if (!nome) continue;
                let docs = docsPorNome.get(nome);
                if (!docs) { docs = new Set(); docsPorNome.set(nome, docs); }
                docs.add(cnpj(b.cpf_cnpj));
            }
            vistasB += corpo.data.length;
            if (vistasB === totalB) {
                completoB = true;
                break;
            }
        }
        if (!completoB) return {erro: 'paginacao_incompleta'};

        const pares = [];
        for (const [slug, nomes] of nomesPorSlug) {
            const docs = new Set();
            for (const nome of nomes) {
                const encontrados = docsPorNome.get(nome);
                if (encontrados) {
                    for (const d of encontrados) docs.add(d);
                }
            }
            if (docs.size === 0) {
                pares.push([slug, null]);
            } else {
                for (const d of docs) pares.push([slug, d]);
            }
        }
        return {status: 200, pares};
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


def fim_do_mes(mes: date) -> date:
    """Último dia do mês de `mes`."""
    return (mes + timedelta(days=31)).replace(day=1) - timedelta(days=1)


def _consultar_consulta(pagina: Page, slug: str, consulta: dict[str, str]) -> Leitura:
    try:
        bruto = pagina.evaluate(_LER_TOTAL, consulta)
    except PlaywrightTimeout:
        return Leitura(slug, falha="tempo_esgotado")
    except PlaywrightError:  # a mensagem pode trazer a corretora
        return Leitura(slug, falha="erro_portal")
    return _interpretar(slug, bruto)


def _consultar(pagina: Page, slug: str, mes: date, hoje: date) -> Leitura:
    consulta = {
        "partner": slug,
        "created_from": str(mes),
        "created_to": str(min(fim_do_mes(mes), hoje)),
        "per_page": "1",
        "with_total": "true",
    }
    return _consultar_consulta(pagina, slug, consulta)


def consultar_total_mes(pagina: Page, mes: date, hoje: date) -> Leitura:
    """Total de cotações do mês sem filtro de corretora, para conferência do mês fechado."""
    consulta = {
        "created_from": str(mes),
        "created_to": str(min(fim_do_mes(mes), hoje)),
        "per_page": "1",
        "with_total": "true",
    }
    return _consultar_consulta(pagina, "", consulta)


def _interpretar_descoberta(bruto: Any) -> list[tuple[str, str | None]]:
    from app.cadastros.listas import FalhaLista

    if not isinstance(bruto, dict):
        raise FalhaLista("formato_novo")
    if "erro" in bruto:
        erro = bruto["erro"]
        raise FalhaLista(erro if isinstance(erro, str) and erro.isidentifier() else "formato_novo")
    status = bruto.get("status")
    if status != 200:
        if not isinstance(status, int):
            raise FalhaLista("formato_novo")
        raise FalhaLista(_POR_STATUS.get(status, "erro_portal"))
    pares = bruto.get("pares")
    if not isinstance(pares, list):
        raise FalhaLista("formato_novo")
    resultado: list[tuple[str, str | None]] = []
    for item in pares:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise FalhaLista("formato_novo")
        slug, doc = item
        if not isinstance(slug, str) or not (1 <= len(slug) <= 200):
            raise FalhaLista("formato_novo")
        if (
            doc is not None
            and doc != PESSOA_FISICA
            and not (isinstance(doc, str) and len(doc) == 14 and doc.isdigit())
        ):
            raise FalhaLista("formato_novo")
        resultado.append((slug, doc))
    return resultado


def descobrir(
    pagina: Page, inicio: date, fim: date, *, pausa_ms: int = PAUSA_MS
) -> list[tuple[str, str | None]]:
    """Slugs e documentos (14 dígitos, 'pf' ou None) das corretoras que cotaram no período."""
    from app.cadastros.listas import FalhaLista

    try:
        bruto = pagina.evaluate(
            _DESCOBRIR,
            {"created_from": str(inicio), "created_to": str(fim), "pausa_ms": pausa_ms},
        )
    except PlaywrightTimeout:
        raise FalhaLista("tempo_esgotado") from None
    except PlaywrightError:
        raise FalhaLista("erro_portal") from None
    return _interpretar_descoberta(bruto)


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
    pagina: Page, slugs: Iterable[str] | Mapping[date, Iterable[str]], meses: Iterable[date],
    hoje: date, lidas: Mapping[tuple[date, str], datetime], teto: int = TETO,
) -> dict[date, list[Leitura]]:  # fmt: skip
    """Uma leitura por corretora em cada mês; cada mês é o dia 1.

    `lidas`: o que `lidas_sem_falha` devolve. A cada duas que faltam, na ordem recebida, vai uma
    já lida, da mais antiga para a mais nova: repetir a mesma lista chega a todas, mesmo acima do
    teto.
    Sessão vencida, limite do portal, falhas seguidas ou o teto encerram a carga inteira: as que
    faltam, também nos meses seguintes, saem com o mesmo código. Só o teto não marca falha em quem
    já tem leitura boa: ela fica de fora do resultado."""
    nunca = datetime.min.replace(tzinfo=UTC)
    meses_unicos = list(dict.fromkeys(meses))
    if isinstance(slugs, Mapping):
        pares_base = [
            (mes, slug) for mes in meses_unicos for slug in dict.fromkeys(slugs.get(mes, ()))
        ]
    else:
        pares_base = list(product(meses_unicos, dict.fromkeys(slugs)))
    ordem = sorted(pares_base, key=lambda par: lidas.get(par, nunca))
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
