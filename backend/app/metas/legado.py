"""Importador do dump do Metas legado (Supabase) para o CRM (spec 021d, #194).

Lê o dump pg_dump (formato custom) com `pg_restore --data-only` (texto COPY, sem banco
temporário), mapeia as cinco tabelas públicas do Metas para metas_* e grava como crm_owner em
UMA transação. Preserva os UUIDs; repetir o mesmo dump não muda nada (id já existente = igual).
Relatório só com contagens e tipos de pendência: nunca imprime nome, valor ou identificador,
salvo `detalhar` (operador, terminal).

Limites conhecidos do dump: só traz perfis, metas financeiras, desafios, lançamentos e cortes de
acumulado. Ponto, recibos, vigências e datas do programa ficam em app_private (fora do dump).
"""

import json
import os
import re
import shutil
import subprocess
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from app.metas.motor import chave
from app.metas.rotas import normalizar_alias

TABELAS = ("profiles", "activity_goals", "financial_targets", "entries", "production_snapshots")
_PG17 = Path.home() / ".local/opt/pg17/usr/lib/postgresql/17/bin/pg_restore"
_ESCAPES = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
_COPY = re.compile(r"^COPY (?:public\.)?(\w+) \(([^)]*)\) FROM stdin;$")


class ErroLegado(Exception):
    pass


def _desescapar(campo: str) -> str | None:
    if campo == r"\N":
        return None
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), campo)


def ler_copy(sql: str) -> dict[str, list[dict[str, str | None]]]:
    """Blocos `COPY public.t (cols) FROM stdin;` ... `\\.` do texto do pg_restore."""
    dados: dict[str, list[dict[str, str | None]]] = {}
    linhas: Iterator[str] = iter(sql.splitlines())
    for linha in linhas:
        m = _COPY.match(linha)
        if not m or m.group(1) not in TABELAS:
            continue
        colunas = [c.strip().strip('"') for c in m.group(2).split(",")]
        registros = dados.setdefault(m.group(1), [])
        for registro in linhas:
            if registro == r"\.":
                break
            campos = registro.split("\t")
            if len(campos) != len(colunas):
                raise ErroLegado("linha do dump com número de colunas inesperado")
            registros.append({c: _desescapar(v) for c, v in zip(colunas, campos, strict=True)})
    return dados


def extrair(dump: Path) -> str:
    """Texto COPY das tabelas do Metas. O dump do Supabase (PG 17) exige pg_restore >= 17."""
    exe = os.environ.get("METAS_PG_RESTORE") or (
        str(_PG17) if _PG17.exists() else shutil.which("pg_restore")
    )
    if not exe:
        raise ErroLegado("pg_restore não encontrado (defina METAS_PG_RESTORE)")
    args = [exe, "--data-only", "-f", "-"]
    for t in TABELAS:
        args += ["-t", t]
    r = subprocess.run([*args, str(dump)], capture_output=True, text=True, check=False)
    if r.returncode:
        # stderr do pg_restore descreve o formato, nunca o conteúdo dos dados
        raise ErroLegado(f"pg_restore falhou: {r.stderr.strip()[:300]}")
    return r.stdout


@dataclass
class Relatorio:
    gravar: bool
    lidas: Counter[str] = field(default_factory=Counter)
    novos: Counter[str] = field(default_factory=Counter)
    iguais: Counter[str] = field(default_factory=Counter)
    pendencias: Counter[str] = field(default_factory=Counter)
    avisos: Counter[str] = field(default_factory=Counter)
    detalhes: dict[str, set[str]] = field(default_factory=dict)

    def pendente(self, tipo: str, detalhe: str | None = None) -> None:
        self.pendencias[tipo] += 1
        if detalhe:
            self.detalhes.setdefault(tipo, set()).add(detalhe)

    @property
    def bloqueado(self) -> bool:
        return bool(self.pendencias)


def _centavos(v: str | None) -> int:
    return int((Decimal(v or "0") * 100).to_integral_value())


def _catalogo(conn: Connection, tenant: UUID) -> dict[str, str]:
    nomes: dict[str, str] = {}
    for codigo, nome in conn.execute(text("SELECT codigo,nome FROM seguradoras")):
        nomes[normalizar_alias(codigo)] = nomes[normalizar_alias(nome)] = codigo
    for alias, codigo in conn.execute(
        text(
            "SELECT alias,seguradora_codigo FROM metas_seguradora_aliases"
            " WHERE tenant_id IS NULL OR tenant_id=:t ORDER BY tenant_id NULLS FIRST"
        ),
        {"t": tenant},
    ):
        nomes[alias] = codigo
    return nomes


def _inserir(
    conn: Connection, rel: Relatorio, tabela: str, id_: str, colunas: dict[str, Any]
) -> None:
    """Insere com o UUID de origem; id já existente com os mesmos dados = igual (idempotente)."""
    nome = f"metas_{tabela}"
    existe = conn.execute(text(f"SELECT 1 FROM {nome} WHERE id=:i"), {"i": id_}).first()
    if existe:
        rel.iguais[tabela] += 1
        return
    cols = ",".join(colunas)
    params = ",".join(f"CAST(:{c} AS jsonb)" if c == "produtos" else f":{c}" for c in colunas)
    try:
        with conn.begin_nested():
            conn.execute(
                text(f"INSERT INTO {nome}(id,{cols}) VALUES (:id,{params})"), colunas | {"id": id_}
            )
    except IntegrityError:
        rel.pendente(f"conflito em {tabela} (chave natural já usada por outro registro)")
        return
    rel.novos[tabela] += 1


def importar(
    conn: Connection, tenant: UUID, copy_sql: str, gravar: bool, detalhar: bool = False
) -> Relatorio:
    """Roda dentro da transação do chamador; a CLI dá rollback no ensaio ou com pendências."""
    dados = ler_copy(copy_sql)
    rel = Relatorio(gravar)
    for t in TABELAS:
        rel.lidas[t] = len(dados.get(t, []))
    usuarios = {
        codigo: uid
        for uid, codigo in conn.execute(
            text(
                "SELECT usuario_id,codigo_comercial FROM metas_usuarios"
                " WHERE tenant_id=:t AND codigo_comercial IS NOT NULL"
            ),
            {"t": tenant},
        )
    }
    catalogo = _catalogo(conn, tenant)

    def dono(owner: str | None) -> UUID | None:
        if owner in usuarios:
            return UUID(str(usuarios[owner]))
        rel.pendente("perfil sem usuário com esse código comercial", owner if detalhar else None)
        return None

    def seguradora(nome: str | None) -> str | None:
        codigo = catalogo.get(normalizar_alias(nome or ""))
        if codigo is None:
            rel.pendente("seguradora fora do catálogo/aliases", nome if detalhar else None)
        return codigo

    base = {"tenant_id": tenant}
    for g in dados.get("activity_goals", []):
        u = dono(g["owner"])
        if u is None:
            continue
        rel.avisos["título do desafio não tem coluna no CRM (descartado)"] += 1
        _inserir(
            conn,
            rel,
            "desafios",
            str(g["id"]),
            base
            | {
                "usuario_id": u,
                "tipo": g["kind"],
                "starts_on": g["starts_on"],
                "ends_on": g["ends_on"],
                "alvo": int(Decimal(g["target"] or 0)),
            },
        )
    for f in dados.get("financial_targets", []):
        u, seg = dono(f["owner"]), seguradora(f["insurer"])
        if u is None or seg is None:
            continue
        _inserir(
            conn,
            rel,
            "financeiras",
            str(f["id"]),
            base
            | {
                "usuario_id": u,
                "seguradora_codigo": seg,
                "competencia": f["month"],
                "mensal": _centavos(f["amount"]),
                "divisor": int(f["daily_divisor"] or 0),
                "week4": _centavos(f["week4"]),
                "ativa": f["is_active"] == "t",
            },
        )
    tipos = {
        "contact": "contact",
        "check": "check",
        "daily_contact": "contact",
        "weekly_visit": "visit",
    }
    for e in dados.get("entries", []):
        u = dono(e["owner"])
        if u is None:
            continue
        if e["kind"] == "sale":
            seg = seguradora(e["insurer"])
            if seg is None:
                continue
            if e["external_sale_id"] is None:
                rel.avisos["venda sem id externo (id sintético legado:<uuid>)"] += 1
            _inserir(
                conn,
                rel,
                "vendas",
                str(e["id"]),
                base
                | {
                    "usuario_id": u,
                    "seguradora_codigo": seg,
                    "id_venda": e["external_sale_id"] or f"legado:{e['id']}",
                    "data": e["occurred_on"],
                    "valor": _centavos(e["amount"]),
                    "produto": e["product"],
                    "produto_key": chave(e["product"]) if e["product"] else None,
                },
            )
        else:
            _inserir(
                conn,
                rel,
                "atividades",
                str(e["id"]),
                base
                | {
                    "usuario_id": u,
                    "data": e["occurred_on"],
                    "tipo": tipos[e["kind"] or ""],
                    "desafio_id": e["goal_id"],
                    "broker_key": chave(e["label"] or ""),
                    "observacao": e["observation"],
                },
            )
    for s in dados.get("production_snapshots", []):
        u, seg = dono(s["owner"]), seguradora(s["insurer"])
        if u is None or seg is None:
            continue
        produtos = {
            chave(p["product"]): _centavos(str(p["amount"]))
            for p in json.loads(s["products"] or "[]")
        }
        _inserir(
            conn,
            rel,
            "acumulados",
            str(s["id"]),
            base
            | {
                "usuario_id": u,
                "seguradora_codigo": seg,
                "data": s["occurred_on"],
                "produtos": json.dumps(produtos),
            },
        )
    return rel


def formatar(rel: Relatorio) -> str:
    saida = [f"Modo: {'APLICAR' if rel.gravar else 'ENSAIO (nada gravado)'}"]
    for t in TABELAS:
        saida.append(f"  {t}: lidas={rel.lidas[t]}")
    for t in sorted(rel.novos | rel.iguais):
        saida.append(f"  metas_{t}: novos={rel.novos[t]} iguais={rel.iguais[t]}")
    for tipo, n in sorted(rel.pendencias.items()):
        det = rel.detalhes.get(tipo)
        saida.append(f"PENDÊNCIA ({n}): {tipo}" + (f" -> {sorted(det)}" if det else ""))
    for tipo, n in sorted(rel.avisos.items()):
        saida.append(f"aviso ({n}): {tipo}")
    return "\n".join(saida)
