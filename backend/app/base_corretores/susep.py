"""Cruzamento com a consulta pública da SUSEP (spec 011, regra 9), uma consulta por CNPJ/CPF.

A API ignora em silêncio filtros desconhecidos e devolve a base inteira (~171 mil): só vale
resposta com totalRegistros 0 ou 1 e o mesmo CNPJ consultado; o resto é falha, nunca casamento.
PJ (CNPJ) e PF (CPF) são consultados (Q31); resposta problemática (não encontrada ou situação
fora de ATIVAS) é reconsultada antes de gravar. O documento nunca vai a log nem a payload.
Falha não entra no cache.
"""

import json
import re
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, NamedTuple
from uuid import UUID

import httpx
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.base_corretores.importador import inserir_revisao
from app.base_corretores.receita import ESPERAS, _gravar_cache, _situacao, corretor_inalterado

URL = "https://www2.susep.gov.br/safe/corretoresapig/dadospublicos/pesquisar"
INTERVALO = 1.0
ATIVAS = {"ATIVO", "ATIVA"}

_ultima: float | None = None


class RegistroSusep(NamedTuple):
    # "Número de corretor" do site da SUSEP: vem de `protocolo`; `corretorId` é UUID interno
    numero: str | None
    cpf_cnpj: str
    nome: str
    situacao: str
    recadastrado: bool
    produtos: str


def _digitos(valor: object) -> str:
    return "".join(c for c in str(valor) if c.isdigit())


def _mesmo_documento(devolvido: object, documento: str) -> bool:
    # A API devolve o CPF de PF mascarado (***dddddd**, miolo = documento[3:9]).
    if len(documento) == 11 and (m := re.fullmatch(r"\*{3}(\d{6})\*{2}", str(devolvido))):
        return m.group(1) == documento[3:9]
    return _digitos(devolvido).zfill(len(documento)) == documento


def _interpretar(d: object, documento: str) -> RegistroSusep | None | Literal["falha"]:
    ret = d.get("retorno") if isinstance(d, dict) else None
    if not isinstance(ret, dict):
        return "falha"
    total, regs = ret.get("totalRegistros"), ret.get("registros")
    if isinstance(total, bool) or not isinstance(regs, list):
        return "falha"
    if total == 0 and not regs:
        return None
    if total != 1 or len(regs) != 1 or not isinstance(regs[0], dict):
        return "falha"
    g = regs[0]
    if len(documento) not in (11, 14):
        return "falha"
    if not _mesmo_documento(g.get("cpfCnpj"), documento):
        return "falha"
    protocolo = str(g.get("protocolo") or "").strip()
    return RegistroSusep(
        protocolo if re.fullmatch(r"[0-9]{1,18}", protocolo) else None,
        documento,
        str(g.get("nome") or "").strip(),
        _situacao(g.get("situacao")) or "",
        bool(g.get("recadastrado")),
        str(g.get("produtos") or "").strip(),
    )


def _chave(r: RegistroSusep | None) -> tuple[str, str | None] | None:
    return (r.situacao, r.numero) if r else None


def _buscar(
    cnpj: str, cliente: httpx.Client, dormir: Callable[[float], None]
) -> dict[str, Any] | None:
    """Repete só em 429/5xx/erro de rede; outro status ou corpo inválido desiste na hora."""
    global _ultima  # noqa: PLW0603
    for espera in ESPERAS:
        if _ultima is not None and (falta := INTERVALO - (time.monotonic() - _ultima)) > 0:
            dormir(falta)
        try:
            r = cliente.get(URL, params={"cpfCnpj": cnpj, "page": 1})
        except httpx.HTTPError:
            r = None
        _ultima = time.monotonic()
        if r is not None and r.status_code == 200:
            try:
                d = r.json()
            except ValueError:
                return None
            return d if isinstance(d, dict) else None
        if r is not None and r.status_code != 429 and r.status_code < 500:
            return None
        dormir(espera)
    return None


def consultar_susep(
    cnpj: str,
    cache_dir: Path | None,
    cliente: httpx.Client,
    dormir: Callable[[float], None] = time.sleep,
    renovar: bool = False,
) -> RegistroSusep | None | Literal["falha"]:
    arquivo = cache_dir / f"{cnpj}.json" if cache_dir is not None else None
    if arquivo is not None and not renovar and arquivo.exists():
        try:
            em_cache = json.loads(arquivo.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            em_cache = None  # cache ilegível: consulta de novo
        # sem a chave "numero" = formato antigo (antes do protocolo): miss; "numero": null vale
        if isinstance(em_cache, dict) and "numero" in em_cache:
            r = _interpretar(em_cache, cnpj)
            if r != "falha":
                return r
    dados = _buscar(cnpj, cliente, dormir)
    if dados is None:
        return "falha"
    resultado = _interpretar(dados, cnpj)
    if arquivo is not None and resultado != "falha":
        _gravar_cache(arquivo, dados | {"numero": resultado.numero if resultado else None})
    return resultado


def cruzar_susep(
    engine: Engine,
    tenant: UUID,
    cache_dir: Path | None,
    cliente: httpx.Client,
    dormir: Callable[[float], None] = time.sleep,
    renovar: bool = False,
) -> Counter[str]:
    """Chaves: regular, divergente, nao_encontrada, nao_consultado (falha de
    consulta ou sem documento), reconsulta_mudou, reconsulta_falhou,
    mudou_durante_consulta (documento trocado ou anonimizado entre a consulta e a gravação),
    rebaixado_prospecto (ativo sem número SUSEP cuja situação deixou de ser ativa: Q14),
    falha_gravacao (violação de restrição na gravação do corretor; o resto da rodada segue).

    Não altera `susep`; só rebaixa a etapa nesse caso.
    HTTP fora de transação; uma transação curta por corretor."""
    fixar = text("SELECT set_config('app.tenant', :s, true)")
    with engine.begin() as conn:
        conn.execute(fixar, {"s": str(tenant)})
        corretores = conn.execute(
            text(
                "SELECT id, documento, susep, etapa::text AS etapa FROM corretores"
                " WHERE tenant_id = :t"
                " AND documento IS NOT NULL AND anonimizado_em IS NULL"
                " AND length(documento) IN (11, 14) ORDER BY id"
            ),
            {"t": tenant},
        ).all()
        puladas = conn.execute(
            text(
                "SELECT count(*) FROM corretores WHERE tenant_id = :t AND anonimizado_em IS NULL"
                " AND (documento IS NULL OR length(documento) NOT IN (11, 14))"
            ),
            {"t": tenant},
        ).scalar_one()
    contagem: Counter[str] = Counter()
    contagem["nao_consultado"] += puladas
    for c in corretores:
        r = consultar_susep(c.documento, cache_dir, cliente, dormir, renovar)
        if r != "falha" and (r is None or r.situacao not in ATIVAS):
            r2 = consultar_susep(c.documento, cache_dir, cliente, dormir, renovar=True)
            if r2 == "falha":
                # mantém a 1ª: não grava falha sobre resposta real
                contagem["reconsulta_falhou"] += 1
            elif _chave(r2) != _chave(r):
                contagem["reconsulta_mudou"] += 1
                r = r2
        if r == "falha":
            contagem["nao_consultado"] += 1
            continue
        ativa = r is not None and r.situacao in ATIVAS
        # Q14: ativo exige SUSEP; sem número e sem situação ativa, o CHECK não o aceita
        rebaixar = c.etapa == "ativo" and c.susep is None and not ativa
        parcial: Counter[str] = Counter()
        try:
            with engine.begin() as conn:
                conn.execute(fixar, {"s": str(tenant)})
                if not corretor_inalterado(conn, tenant, c.id, c.documento):
                    contagem["mudou_durante_consulta"] += 1
                    continue
                with conn.begin_nested():  # um corretor que falha não aborta a rodada
                    conn.execute(
                        text(
                            "UPDATE corretores SET susep_situacao = :s,"
                            " susep_consultada_em = now(),"
                            " etapa = CASE WHEN :reb AND etapa = 'ativo' AND susep IS NULL"
                            " THEN 'prospecto' ELSE etapa END"
                            " WHERE tenant_id = :t AND id = :c"
                        ),
                        {"t": tenant, "c": c.id, "s": r.situacao if r else None, "reb": rebaixar},
                    )
                    motivos: list[dict[str, Any]] = []
                    if r is None:
                        parcial["nao_encontrada"] += 1
                        motivos.append({"motivo": "nao_encontrada"})
                    else:
                        if r.situacao not in ATIVAS:
                            motivos.append({"motivo": "situacao", "situacao": r.situacao})
                        planilha = (c.susep or "").strip()
                        # int(): zero à esquerda perdido na planilha não é divergência
                        if (
                            r.numero is not None
                            and re.fullmatch(r"[0-9]{1,18}", planilha)
                            and int(r.numero) != int(planilha)
                        ):
                            motivos.append(
                                {"motivo": "numero", "oficial": r.numero, "planilha": planilha}
                            )
                        parcial["divergente" if motivos else "regular"] += 1
                    for m in motivos:
                        inserir_revisao(conn, tenant, "divergencia_susep", c.id, m)
        except IntegrityError:
            contagem["falha_gravacao"] += 1
            continue
        if rebaixar:
            parcial["rebaixado_prospecto"] += 1
        contagem.update(parcial)
    return contagem


_UUID = r"^\s*[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\s*$"
_COM_UUID = {
    "pedidos": "SELECT id, cnpj AS documento, susep FROM pedidos_cadastro"
    " WHERE tenant_id = :t AND susep ~ :re ORDER BY id",
    "corretores": "SELECT id, documento, susep FROM corretores"
    " WHERE tenant_id = :t AND anonimizado_em IS NULL AND susep ~ :re ORDER BY id",
}
_TABELA = {"pedidos": "pedidos_cadastro", "corretores": "corretores"}


def corrigir_susep_uuid(
    engine: Engine,
    tenant: UUID,
    cache_dir: Path,
    cliente: httpx.Client,
    aplicar: bool = False,
    dormir: Callable[[float], None] = time.sleep,
) -> Counter[str]:
    """O portal gravou o corretorId (UUID interno) como número SUSEP. Reconsulta pelo documento e
    troca pelo número (protocolo), ou NULL se a SUSEP não o tem. Idempotente; sem `aplicar` só
    conta. Chaves `<pedidos|corretores>_<uuid|numero|nulo|falha_consulta|falha_gravacao|
    mudou_durante_consulta>`; falha de consulta não grava (a próxima rodada tenta de novo)."""
    fixar = text("SELECT set_config('app.tenant', :s, true)")
    contagem: Counter[str] = Counter()
    for chave, sql in _COM_UUID.items():
        with engine.begin() as conn:
            conn.execute(fixar, {"s": str(tenant)})
            linhas = conn.execute(text(sql), {"t": tenant, "re": _UUID}).all()
        contagem[f"{chave}_uuid"] += len(linhas)
        for linha in linhas:
            doc = _digitos(linha.documento or "")
            # documento inválido não consulta nem grava: o UUID fica até a próxima rodada
            r = (
                consultar_susep(doc, cache_dir, cliente, dormir)
                if len(doc) in (11, 14)
                else "falha"
            )
            if r == "falha":
                contagem[f"{chave}_falha_consulta"] += 1
                continue
            numero = r.numero if r else None
            resultado = "numero" if numero else "nulo"
            if aplicar:
                try:
                    with engine.begin() as conn:
                        conn.execute(fixar, {"s": str(tenant)})
                        trocou = conn.execute(
                            text(
                                f"UPDATE {_TABELA[chave]} SET susep = :n"
                                " WHERE tenant_id = :t AND id = :id AND susep = :antes"
                            ),
                            {"n": numero, "t": tenant, "id": linha.id, "antes": linha.susep},
                        ).rowcount
                except IntegrityError:  # ex.: corretor ativo sem número nem situação ativa
                    resultado = "falha_gravacao"
                else:
                    resultado = resultado if trocou else "mudou_durante_consulta"
            contagem[f"{chave}_{resultado}"] += 1
    return contagem
