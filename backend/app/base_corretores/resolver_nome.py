"""CNPJ pelo nome para fontes sem CNPJ (Mapfre, Zurich), spec 011 Q29. Puro: sem banco.

Candidatos vêm da base (nome e razão social) e da busca pública SUSEP por nome. A SUSEP ignora
em silêncio filtros desconhecidos e devolve a base inteira: página cheia após refinar é falha.
"""

import re
import threading
import time
import unicodedata
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal, NamedTuple

import httpx

from app.base_corretores.matcher import RegistroFonte
from app.base_corretores.normalizacao import normalizar_documento
from app.base_corretores.susep import URL

PAGINA = 50
_SUFIXOS = {"LTDA", "ME", "EPP", "EIRELI", "S", "A", "SA", "SS"}
_SUFIXOS |= {"DE", "DA", "DO", "E", "DOS", "DAS"}


_LONGAS = {"ADM": "ADMINISTRADORA", "ADMR": "ADMINISTRADORA", "ADMC": "ADMINISTRADORA"}
_LONGAS |= {"ADMIN": "ADMINISTRADORA", "SEG": "SEGUROS", "SEGS": "SEGUROS"}


def chave(nome: str, canonico: bool = True) -> list[str]:
    """Palavras sem sufixos. Canônico expande abreviações (menos a 1ª palavra, que identifica)."""
    s = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode().upper()
    palavras = [t for t in re.sub(r"[^A-Z0-9]+", " ", s).split() if t not in _SUFIXOS]
    if canonico:
        palavras = palavras[:1] + [_LONGAS.get(t, t) for t in palavras[1:]]
    return palavras


def _palavras(nome: str, truncado_em: int | None, canonico: bool = True) -> tuple[list[str], bool]:
    """Palavras da chave; truncado só se o nome enche o limite da fonte. Descarta a última."""
    truncado = truncado_em is not None and len((nome or "").strip()) >= truncado_em
    q = chave(nome, canonico)
    return (q[:-1] if truncado and len(q) > 1 else q), truncado


def compativel(nome_fonte: str, nome_candidato: str, truncado_em: int | None) -> bool:
    """1ª palavra igual; as demais, em qualquer ordem, prefixo de palavras distintas do candidato.

    Truncado (nome com `truncado_em` caracteres ou mais): a última palavra, que pode estar
    cortada, é descartada e podem sobrar palavras do candidato."""
    q, truncado = _palavras(nome_fonte, truncado_em)
    cand = chave(nome_candidato)
    if not q or not cand or q[0] != cand[0]:
        return False
    livres = cand[1:]
    for t in q[1:]:
        k = next((i for i, c in enumerate(livres) if c.startswith(t)), None)
        if k is None:
            return False
        livres.pop(k)
    return truncado or len(livres) <= 1


class Resolucao(NamedTuple):
    cnpj: str | None
    origem: Literal["base+susep", "fonte_unica_base", "fonte_unica_susep"] | None
    candidatos_base: list[str]
    candidatos_susep: list[tuple[str, str, str]]  # cnpj, nome, situação


def _cnpj_susep(r: dict[str, Any]) -> str | None:
    d = "".join(c for c in str(r.get("cpfCnpj") or "") if c.isdigit())
    return d if len(d) == 14 and normalizar_documento(d).tipo == "pj" else None


def resolver(
    nome: str,
    truncado_em: int | None,
    base: list[tuple[str, str]],
    buscar: Callable[[str], list[dict[str, Any]] | None],
) -> Resolucao | Literal["falha"]:
    palavras, _ = _palavras(nome, truncado_em)
    if not palavras:
        return "falha"
    # termo com as palavras originais (sem expansão); a última, que pode estar cortada, não vai
    orig, _ = _palavras(nome, truncado_em, canonico=False)
    termo = orig[0] if len(orig[0]) >= 3 else " ".join(orig[:2])
    regs = buscar(termo)
    if regs is not None and len(regs) >= PAGINA:
        regs = buscar(" ".join(orig[:2])) if len(orig) > 1 else None
        if regs is not None and len(regs) >= PAGINA:
            regs = None  # ainda cheia: não dá para saber, nunca casa
    if regs is None:
        return "falha"
    a = sorted({d for d, n in base if compativel(nome, n or "", truncado_em)})
    sus: dict[str, tuple[str, str, str]] = {}
    for r in regs:
        cnpj, n = _cnpj_susep(r), r.get("nome")
        if cnpj and isinstance(n, str) and compativel(nome, n, truncado_em):
            sus[cnpj] = (cnpj, n, str(r.get("situacao") or ""))
    b = sorted(sus)
    cands = [sus[c] for c in b]
    comum = set(a) & set(b)
    if len(comum) == 1:
        return Resolucao(comum.pop(), "base+susep", a, cands)
    if (
        len(palavras) >= 2
    ):  # nome de uma palavra só (após o corte) é genérico demais para fonte única
        if len(a) == 1 and not b:
            return Resolucao(a[0], "fonte_unica_base", a, cands)
        if len(b) == 1 and not a:
            return Resolucao(b[0], "fonte_unica_susep", a, cands)
    return Resolucao(None, None, a, cands)


def buscar_susep_nome(termo: str, cliente: httpx.Client) -> list[dict[str, Any]] | None:
    """Registros da página; página cheia pode ser parcial (o `resolver` refina). `None` = falha."""
    try:
        r = cliente.get(URL, params={"nome": termo, "page": 1, "tamanhoPagina": PAGINA}, timeout=30)
        d = r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None
    ret = d.get("retorno") if isinstance(d, dict) else None
    if not isinstance(ret, dict):
        return None
    total, regs = ret.get("totalRegistros"), ret.get("registros")
    if isinstance(total, bool) or not isinstance(total, int) or not isinstance(regs, list):
        return None
    if any(not isinstance(x, dict) for x in regs):
        return None
    if total <= len(regs) or len(regs) == PAGINA:
        return regs
    return None  # total maior que a página não cheia: resposta incompleta


def _dicts(x: Resolucao) -> list[dict[str, str]]:
    return [{"cnpj": c, "nome": n, "situacao": s} for c, n, s in x.candidatos_susep]


def resolver_registros(
    registros: list[RegistroFonte],
    base: list[tuple[str, str]],
    buscar: Callable[[str], list[dict[str, Any]] | None],
    extras: dict[str, dict[str, Any]] | None = None,
    intervalo: float = 1.0,
    pular: frozenset[str] = frozenset(),
) -> tuple[list[RegistroFonte], Counter[str]]:
    """Resolve o CNPJ dos registros sem CNPJ (6 threads, >= `intervalo` s entre pedidos de cada
    uma). `extras[codigo]['candidatos_susep']` recebe os candidatos dos não resolvidos e dos
    `fonte_unica_susep` (com `cnpj_resolvido`). Códigos em `pular` passam sem resolver."""
    local = threading.local()

    def espacada(termo: str) -> list[dict[str, Any]] | None:
        espera = intervalo - (time.monotonic() - getattr(local, "ultimo", -intervalo))
        if espera > 0:
            time.sleep(espera)
        try:
            return buscar(termo)
        finally:
            local.ultimo = time.monotonic()

    pendentes = [r for r in registros if r.cnpj is None and r.codigo not in pular]
    with ThreadPoolExecutor(max_workers=6) as pool:
        res = list(pool.map(lambda r: resolver(r.nome, r.truncado_em, base, espacada), pendentes))
    por_id = {id(r): x for r, x in zip(pendentes, res, strict=True)}
    contagem: Counter[str] = Counter()
    saida: list[RegistroFonte] = []
    for r in registros:
        x = por_id.get(id(r))
        if x is None:
            saida.append(r)
        elif x == "falha":
            contagem["falha"] += 1
            saida.append(r)
        elif x.cnpj:
            contagem[x.origem or ""] += 1
            saida.append(r._replace(cnpj=x.cnpj, origem_cnpj=x.origem))
            if extras is not None and x.origem == "fonte_unica_susep":
                extras[r.codigo] = {"cnpj_resolvido": x.cnpj, "candidatos_susep": _dicts(x)}
        else:
            contagem["fila"] += 1
            saida.append(r)
            if extras is not None and x.candidatos_susep:
                extras.setdefault(r.codigo, {})["candidatos_susep"] = _dicts(x)
    return saida, contagem
