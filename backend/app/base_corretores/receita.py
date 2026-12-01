"""Enriquecimento pela Receita (spec 010, regra 8): BrasilAPI, reserva ReceitaWS, cache em disco.

Só PJ com CNPJ é consultado (CPF não sai do sistema). A Receita nunca sobrescreve a planilha:
grava em colunas *_receita; diferença vira revisão. Falha nunca entra no cache, então reexecutar
retoma de onde parou.
"""

import json
import os
import time
import unicodedata
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple
from uuid import UUID

import httpx
from sqlalchemy import Engine, text

from app.base_corretores.importador import inserir_revisao
from app.base_corretores.normalizacao import normalizar_nome

BRASILAPI = "https://brasilapi.com.br/api/cnpj/v1/{}"
RECEITAWS = "https://receitaws.com.br/v1/cnpj/{}"
USER_AGENT = "crm-corretores/1.0"
TIMEOUT = 15.0
ESPERAS = (1, 2, 4)  # espera exponencial após cada falha da BrasilAPI
INTERVALO_RECEITAWS = 20.0  # 3 req/min
INATIVAS = {"BAIXADA", "INAPTA", "SUSPENSA", "NULA"}

_ultima_receitaws: float | None = None


class DadosReceita(NamedTuple):
    razao_social: str | None
    nome_fantasia: str | None
    municipio: str | None
    bairro: str | None
    uf: str | None
    situacao: str | None


def cliente_http() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})


def _texto(valor: object) -> str | None:
    return (str(valor).strip() or None) if valor is not None else None


def _situacao(valor: object) -> str | None:
    t = _texto(valor)
    return (
        None
        if t is None
        else unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().upper()
    )


def _interpretar(d: dict[str, Any]) -> DadosReceita:
    if "razao_social" in d:  # BrasilAPI
        chaves = ("razao_social", "nome_fantasia", "municipio", "bairro", "uf")
        situacao = d.get("descricao_situacao_cadastral")
    else:  # ReceitaWS
        chaves = ("nome", "fantasia", "municipio", "bairro", "uf")
        situacao = d.get("situacao")
    a, b, c, e, f = (_texto(d.get(k)) for k in chaves)
    return DadosReceita(a, b, c, e, f, _situacao(situacao))


def _valido(d: object) -> bool:
    """Objeto com razão social (BrasilAPI) ou nome (ReceitaWS), sem erro declarado."""
    return (
        isinstance(d, dict) and d.get("status") != "ERROR" and ("razao_social" in d or "nome" in d)
    )


def _buscar(
    cliente: httpx.Client, url: str, dormir: Callable[[float], None], esperas: tuple[int, ...]
) -> dict[str, Any] | None:
    """Repete só em 429/5xx/erro de rede; 404 e afins desistem na hora."""
    for espera in esperas:
        try:
            r = cliente.get(url)
        except httpx.HTTPError:
            r = None
        if r is not None and r.status_code == 200:
            try:
                d = r.json()
            except ValueError:
                return None
            return d if _valido(d) else None
        if r is not None and r.status_code != 429 and r.status_code < 500:
            return None
        if len(esperas) > 1:
            dormir(espera)
    return None


def _gravar_cache(arquivo: Path, dados: dict[str, Any]) -> None:
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    tmp = arquivo.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, arquivo)


def consultar(
    cnpj: str,
    cache_dir: Path,
    cliente: httpx.Client,
    dormir: Callable[[float], None] = time.sleep,
    renovar: bool = False,
) -> DadosReceita | None:
    global _ultima_receitaws  # noqa: PLW0603
    arquivo = cache_dir / f"{cnpj}.json"
    if not renovar and arquivo.exists():
        try:
            em_cache = json.loads(arquivo.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            em_cache = None  # cache ilegível: consulta de novo
        if _valido(em_cache):
            return _interpretar(em_cache)
    dados = _buscar(cliente, BRASILAPI.format(cnpj), dormir, ESPERAS)
    if dados is None:
        if _ultima_receitaws is not None:
            falta = INTERVALO_RECEITAWS - (time.monotonic() - _ultima_receitaws)
            if falta > 0:
                dormir(falta)
        dados = _buscar(cliente, RECEITAWS.format(cnpj), dormir, (0,))
        _ultima_receitaws = time.monotonic()
    if dados is None:
        return None
    _gravar_cache(arquivo, dados)
    return _interpretar(dados)


def _divergencias(corretor: Any, r: DadosReceita) -> dict[str, dict[str, str | None]]:
    nomes = {normalizar_nome(n) for n in (r.razao_social, r.nome_fantasia) if n}
    pares = {
        "nome": (corretor.nome, r.razao_social),
        "cidade": (corretor.cidade, r.municipio),
        "bairro": (corretor.bairro, r.bairro),
    }
    return {
        campo: {"planilha": planilha, "receita": receita}
        for campo, (planilha, receita) in pares.items()
        if planilha
        and receita
        and normalizar_nome(planilha) != normalizar_nome(receita)
        and (campo != "nome" or normalizar_nome(planilha) not in nomes)
    }


def enriquecer(
    engine: Engine,
    tenant: UUID,
    cache_dir: Path,
    cliente: httpx.Client,
    dormir: Callable[[float], None] = time.sleep,
    renovar: bool = False,
) -> Counter[str]:
    """Chaves: ativa, inativar, divergente (corretores, por detecção), nao_consultado.

    HTTP e esperas ficam fora de transação: uma transação curta por corretor (o que já foi
    gravado sobrevive a erro ou Ctrl-C depois)."""
    fixar = text("SELECT set_config('app.tenant', :s, true)")
    with engine.begin() as conn:
        conn.execute(fixar, {"s": str(tenant)})
        corretores = conn.execute(
            text(
                "SELECT id, documento, nome, cidade, bairro FROM corretores WHERE tenant_id = :t"
                " AND tipo = 'pj' AND documento IS NOT NULL AND anonimizado_em IS NULL"
                " ORDER BY id"
            ),
            {"t": tenant},
        ).all()
    contagem: Counter[str] = Counter()
    for c in corretores:
        r = consultar(c.documento, cache_dir, cliente, dormir, renovar)
        if r is None:
            contagem["nao_consultado"] += 1
            continue
        with engine.begin() as conn:
            conn.execute(fixar, {"s": str(tenant)})
            conn.execute(
                text(
                    "UPDATE corretores SET razao_social_receita = :rs,"
                    " nome_fantasia_receita = :nf, municipio_receita = :m, bairro_receita = :b,"
                    " uf_receita = :u, situacao_receita = :s, receita_consultada_em = now()"
                    " WHERE tenant_id = :t AND id = :c"
                ),
                {"t": tenant, "c": c.id, "rs": r.razao_social, "nf": r.nome_fantasia,
                 "m": r.municipio, "b": r.bairro, "u": r.uf, "s": r.situacao},
            )  # fmt: skip
            if r.situacao in INATIVAS:
                contagem["inativar"] += 1
                inserir_revisao(conn, tenant, "inativar_receita", c.id, {"situacao": r.situacao})
            elif r.situacao == "ATIVA":
                contagem["ativa"] += 1
            if campos := _divergencias(c, r):
                contagem["divergente"] += 1
                inserir_revisao(conn, tenant, "divergencia_receita", c.id, {"campos": campos})
    return contagem
