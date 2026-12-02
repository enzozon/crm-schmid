"""Enriquecimento pela Receita (spec 011, regra 8): BrasilAPI, reserva ReceitaWS, cache em disco.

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
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple
from uuid import UUID

import httpx
from sqlalchemy import Engine, text

from app.base_corretores.importador import MAX_RESUMO, _Carga, _hash, inserir_revisao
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


# Q26: campo da divergencia_receita -> coluna da Receita adotada no cadastro
ADOCAO = {"nome": "razao_social_receita", "cidade": "municipio_receita", "bairro": "bairro_receita"}
CHAVES_ADOCAO = (
    "itens", "aplicados", "ignorados_nao_ativa", "campos_nome", "campos_cidade", "campos_bairro",
)  # fmt: skip


def adotar_receita(engine: Engine, tenant: UUID) -> Counter[str]:
    """Q26: adota nome/cidade/bairro da Receita nos itens abertos de divergencia_receita de
    corretor com situação ATIVA (os demais ficam para a revisão manual). Uma transação por
    corretor; o valor antigo fica numa interação e a procedência passa a "receita", para a
    próxima carga da planilha divergir em vez de reverter. itens/aplicados/ignorados contam
    itens da fila; campos_* contam corretores alterados."""
    contagem: Counter[str] = Counter(dict.fromkeys(CHAVES_ADOCAO, 0))
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant', :s, true)"), {"s": str(tenant)})
        abertos = conn.execute(
            text(
                "SELECT corretor_id, array_agg(id) AS ids, jsonb_agg(payload->'campos')"
                " AS campos"
                " FROM fila_revisao WHERE tenant_id = :t AND tipo = 'divergencia_receita'"
                " AND decisao IS NULL AND corretor_id IS NOT NULL GROUP BY corretor_id"
            ),
            {"t": tenant},
        ).all()
    for corretor, ids, campos in abertos:
        contagem["itens"] += len(ids)
        with engine.begin() as conn:
            carga = _Carga(conn, tenant, date.today())
            c = (
                carga.sql(
                    "SELECT tipo, nome, nome_fantasia, cidade, bairro, situacao_receita,"
                    " razao_social_receita, municipio_receita, bairro_receita FROM corretores"
                    " WHERE tenant_id = :t AND id = :c AND anonimizado_em IS NULL FOR UPDATE",
                    c=corretor,
                )
                .mappings()
                .first()
            )
            if c is None or c["situacao_receita"] != "ATIVA":
                contagem["ignorados_nao_ativa"] += len(ids)
                continue
            pedidos = {k for item in campos if item for k in item}
            antes: dict[str, Any] = {}
            for campo, coluna in ADOCAO.items():
                novo = c[coluna]
                if campo not in pedidos or novo is None or novo == c[campo]:
                    continue
                carga.sql(
                    f"UPDATE corretores SET {campo} = :v WHERE tenant_id = :t AND id = :c",
                    v=novo,
                    c=corretor,
                )
                carga.sql(
                    "INSERT INTO procedencia_campos (tenant_id, corretor_id, campo, valor_hash,"
                    " fonte) VALUES (:t, :c, :campo, :h, 'receita')"
                    " ON CONFLICT (tenant_id, corretor_id, campo) DO UPDATE"
                    " SET valor_hash = EXCLUDED.valor_hash, fonte = EXCLUDED.fonte,"
                    " gravado_em = now()",
                    c=corretor,
                    campo=campo,
                    h=_hash(novo),
                )
                antes[campo] = c[campo]
                contagem[f"campos_{campo}"] += 1
            if "nome" in antes and c["nome_fantasia"] is None and c["tipo"] == "pj":
                # a busca pelo nome antigo da planilha continua achando o corretor
                carga.sql(
                    "UPDATE corretores SET nome_fantasia = :n WHERE tenant_id = :t AND id = :c",
                    n=antes["nome"],
                    c=corretor,
                )
            if antes:
                resumo = "Q26: dados da Receita adotados; antes: " + ", ".join(
                    f"{k}={v}" for k, v in antes.items()
                )
                carga.sql(
                    "INSERT INTO interacoes_corretor (tenant_id, corretor_id, autor_id, tipo, em,"
                    " resumo) VALUES (:t, :c, :a, 'outro', CURRENT_DATE, :r)",
                    c=corretor,
                    a=carga.importacao,
                    r=resumo[:MAX_RESUMO],
                )
            carga.sql(
                "UPDATE fila_revisao SET decisao = 'aprovar', resolvido_por = :u,"
                " resolvido_em = now(),"
                " payload = payload || jsonb_build_object('decisao_lote', 'Q26')"
                " WHERE tenant_id = :t AND id = ANY(:ids) AND decisao IS NULL",
                u=carga.importacao,
                ids=list(ids),
            )
            contagem["aplicados"] += len(ids)
    return contagem
