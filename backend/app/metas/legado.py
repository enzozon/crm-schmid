"""Importador do dump do Metas legado (Supabase) para o CRM (spec 021d, #194).

Lê o dump pg_dump (formato custom) com `pg_restore --data-only` (texto COPY, sem banco
temporário), mapeia as cinco tabelas públicas do Metas para metas_* e as seis
app_private.presence_* do ponto para metas_vigencias/ponto_* e grava como
crm_owner em UMA transação.
Preserva os UUIDs; repetir o mesmo dump não muda nada (id do mesmo tenant com
todas as colunas iguais = igual; outro tenant ou dados diferentes = pendência).
Relatório só com contagens e tipos de pendência: nunca imprime nome, valor ou identificador,
salvo `detalhar` (operador, terminal).

Ponto (mapa coluna a coluna na spec 021d): presence_members -> vigência de ponto, records ->
ponto_jornadas, events -> ponto_eventos (id bigint preservado), reference_days (só datas) ->
ponto_jornadas_referencia por membro vigente na data, com os horários presumidos informados pelo
operador (--referencia, padrão REFERENCIA_PADRAO; o dump não os traz), month_receipts ->
ponto_fechamentos (JSONB intacto, origem legado_migrado). Atores do Supabase Auth
(actor_user, requested_by, signed_by) passam por
profiles.user_id -> profiles.id -> código comercial -> usuário, o mesmo mapa das metas.
Fica de fora: o demonstrativo do delta de active_from (pendência do corte no relatório quando há
recibos legados; sem recibo não há saldo congelado e o demonstrativo não se aplica).
"""

import json
import os
import re
import shutil
import subprocess
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.metas.motor import chave
from app.metas.ponto import _campo
from app.metas.rotas import normalizar_alias

TABELAS = ("profiles", "activity_goals", "financial_targets", "entries", "production_snapshots")
# app_private, na ordem da carga da spec 021d
TABELAS_PONTO = (
    "presence_settings",
    "presence_members",
    "presence_records",
    "presence_events",
    "presence_reference_days",
    "presence_month_receipts",
)
# colunas com destino no CRM; o resto vira aviso (só o nome da coluna)
_MAPEADAS = {
    "presence_settings": {"singleton", "enabled"},
    "presence_members": {"profile_id", "active_from", "active"},
    "presence_records": {
        *("id", "profile_id", "business_date", "check_in_at", "lunch_out_at", "lunch_in_at"),
        *("check_out_at", "version", "source", "lunch_required"),
    },
    "presence_events": {
        *("id", "record_id", "actor_profile", "actor_user", "request_id", "operation"),
        *("occurred_at", "reason", "before_record", "after_record"),
    },
    "presence_reference_days": {"business_date"},
    "presence_month_receipts": {
        *("profile_id", "month_start", "revision", "snapshot", "requested_at", "requested_by"),
        *("signed_at", "signed_by"),
    },
}
# todos os valores do CHECK presence_events_operation_check; administrative_import é carga
# administrativa (sem ator no legado; a C3 aceita ator nulo em origem legado_migrado)
_ACOES = {
    "check_in": "entrada",
    "lunch_out": "saida_almoco",
    "lunch_in": "volta_almoco",
    "check_out": "saida",
    "adjust": "correcao",
    "manual": "manual",
    "administrative_import": "manual",
}
_JSONB = {"produtos", "antes", "depois", "documento"}
# ids determinísticos de linhas que não têm UUID no legado (recibos, vigências, referências)
_NS = UUID("6f1c0e52-2d3b-4c8e-9a51-0c2b8f7d4e21")
_PG17 = Path.home() / ".local/opt/pg17/usr/lib/postgresql/17/bin/pg_restore"
_ESCAPES = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
_COPY = re.compile(r'^COPY (?:"?(\w+)"?\.)?"?(\w+)"? \(([^)]*)\) FROM stdin;$')
_TIPOS_DESAFIO = ("sale", "contact", "check")
_TIPOS_ENTRADA = {
    "contact": "contact",
    "check": "check",
    "daily_contact": "contact",
    "weekly_visit": "visit",
}


class ErroLegado(Exception):
    pass


Referencia = tuple[str, str | None, str | None, str]
REFERENCIA_PADRAO: Referencia = ("08:00", "12:00", "13:00", "18:00")  # Enzo, 11/12


def horarios_referencia(valor: str) -> Referencia:
    """`entrada,almoço_saída,almoço_volta,saída` (HH:MM, almoço opcional e em par, crescentes)."""
    partes = [p.strip() or None for p in valor.split(",")]
    if len(partes) != 4 or partes[0] is None or partes[3] is None:
        raise ValueError("use entrada,almoço_saída,almoço_volta,saída")
    if (partes[1] is None) != (partes[2] is None):
        raise ValueError("almoço exige saída e volta")
    horas = [time.fromisoformat(h) for h in partes if h]
    if horas != sorted(set(horas)):
        raise ValueError("horários precisam ser crescentes")
    return partes[0], partes[1], partes[2], partes[3]


class _Pendente(Exception):
    """Registro que não dá para mapear sem adivinhar: vira pendência e bloqueia a gravação."""


def _desescapar(campo: str) -> str | None:
    if campo == r"\N":
        return None
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), campo)


def ler_copy(sql: str) -> dict[str, list[dict[str, str | None]]]:
    """Blocos `COPY public.t (cols) FROM stdin;` ... `\\.` do texto do pg_restore."""
    dados: dict[str, list[dict[str, str | None]]] = {}
    # split("\n"), não splitlines(): U+2028, \x0b etc. são texto válido dentro de um campo
    linhas: Iterator[str] = iter(sql.split("\n"))
    for linha in linhas:
        m = _COPY.match(linha)
        if not m:
            continue
        colunas = [c.strip().strip('"') for c in m.group(3).split(",")]
        quer = (m.group(1) in (None, "public") and m.group(2) in TABELAS) or (
            m.group(1) == "app_private" and m.group(2) in TABELAS_PONTO
        )
        # todo bloco é consumido até o terminador, mesmo de tabela ignorada (app_private etc.)
        registros = dados.setdefault(m.group(2), []) if quer else []
        for registro in linhas:
            if registro == r"\.":
                break
            campos = registro.split("\t")
            if len(campos) != len(colunas):
                raise ErroLegado("linha do dump com número de colunas inesperado")
            registros.append({c: _desescapar(v) for c, v in zip(colunas, campos, strict=True)})
        else:
            raise ErroLegado("bloco COPY sem terminador (dump truncado?)")
    return dados


def extrair(dump: Path) -> str:
    """Texto COPY das tabelas do Metas. O dump do Supabase (PG 17) exige pg_restore >= 17."""
    exe = os.environ.get("METAS_PG_RESTORE") or (
        str(_PG17) if _PG17.exists() else shutil.which("pg_restore")
    )
    if not exe:
        raise ErroLegado("pg_restore não encontrado (defina METAS_PG_RESTORE)")
    args = [exe, "--data-only", "-f", "-", "-n", "public", "-n", "app_private"]
    for t in (*TABELAS, *TABELAS_PONTO):
        args += ["-t", t]
    r = subprocess.run([*args, str(dump)], capture_output=True, encoding="utf-8", check=False)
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
    corte: Counter[str] = field(default_factory=Counter)  # não bloqueia a carga, bloqueia o corte
    demonstrativo: str | None = None
    detalhes: dict[str, set[str]] = field(default_factory=dict)

    def pendente(self, tipo: str, detalhe: str | None = None) -> None:
        self.pendencias[tipo] += 1
        if detalhe:
            self.detalhes.setdefault(tipo, set()).add(detalhe)

    @property
    def bloqueado(self) -> bool:
        return bool(self.pendencias)


def _obrig(v: str | None) -> str:
    if v is None:
        raise _Pendente("campo obrigatório nulo")
    return v


def _int(v: str | None, coluna: str) -> int:
    try:
        return int(_obrig(v))
    except ValueError:
        raise _Pendente(f"{coluna} não é inteiro") from None


def _json(v: str | None, coluna: str) -> Any:
    try:
        return json.loads(_obrig(v))
    except ValueError:
        raise _Pendente(f"{coluna} não é JSON") from None


def _inteiro_json(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _centavos(v: str | Decimal | None) -> int:
    d = v if isinstance(v, Decimal) else Decimal(_obrig(v))
    if d != d.quantize(Decimal("0.01")):
        raise _Pendente("valor com mais de 2 casas decimais")
    return int(d * 100)


def _alvo(v: str | None) -> int:
    d = Decimal(_obrig(v))
    if d != d.to_integral_value():
        raise _Pendente("alvo de desafio não inteiro")
    return int(d)


def _bool(v: str | None) -> bool:
    if _obrig(v) not in ("t", "f"):
        raise _Pendente("booleano inválido")
    return v == "t"


def _produtos(v: str | None) -> str:
    produtos: dict[str, int] = {}
    for p in json.loads(_obrig(v), parse_float=Decimal):
        k = chave(_obrig(p.get("product")))
        if k in produtos:
            raise _Pendente("produto repetido no mesmo acumulado")
        produtos[k] = _centavos(Decimal(_obrig(p.get("amount"))))
    return json.dumps(produtos)


def _totais(bruto: str) -> tuple[int, int]:
    """(segundos trabalhados, saldo semanal) do snapshot do recibo, sem recalcular nada.
    shortcut: chaves presumidas como em ponto.projecao; sem elas, pendência no ensaio."""
    doc = _json(bruto, "presence_month_receipts.snapshot")
    fonte = doc.get("snapshot", doc) if isinstance(doc, dict) else None
    if not isinstance(fonte, dict):
        raise _Pendente("snapshot inválido")
    trab = _campo(fonte, "segundos_trabalhados", "worked_seconds", "total_worked_seconds")
    saldo = _campo(fonte, "weekly_balance", "saldo_semanal")
    if not _inteiro_json(trab) or not _inteiro_json(saldo):
        raise _Pendente("recibo sem total trabalhado/saldo semanal reconhecível")
    return trab, saldo


def _nome(tabela: str) -> str:
    return tabela if tabela.startswith("ponto_") else f"metas_{tabela}"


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
    """Insere com o UUID de origem. Repetir o dump é idempotente: id do mesmo tenant com TODAS as
    colunas mapeadas iguais = igual; id de outro tenant ou com dados diferentes = pendência."""
    nome = _nome(tabela)
    params = {c: f"CAST(:{c} AS jsonb)" if c in _JSONB else f":{c}" for c in colunas}
    # ponto_eventos.id é identity: o id legado entra por cima e a sequência anda no fim
    sobrepor = " OVERRIDING SYSTEM VALUE" if nome == "ponto_eventos" else ""
    iguais = " AND ".join(f"{c} IS NOT DISTINCT FROM {p}" for c, p in params.items())
    achado = conn.execute(
        text(
            f"SELECT tenant_id=:tenant_id AS mesmo_tenant, {iguais} AS igual FROM {nome}"
            " WHERE id=:id"
        ),
        colunas | {"id": id_},
    ).first()
    if achado:
        if not achado.mesmo_tenant:
            rel.pendente(f"id de {tabela} já existe em outro tenant")
        elif not achado.igual:
            rel.pendente(f"id de {tabela} já existe com dados diferentes do dump")
        else:
            rel.iguais[tabela] += 1
        return
    try:
        with conn.begin_nested():
            conn.execute(
                text(
                    f"INSERT INTO {nome}(id,{','.join(params)}){sobrepor}"
                    f" VALUES (:id,{','.join(params.values())})"
                ),
                colunas | {"id": id_},
            )
    except DBAPIError as e:
        if e.connection_invalidated:
            raise
        diag = getattr(e.orig, "diag", None)
        estado = getattr(diag, "sqlstate", None) or ""
        # mensagens dos gatilhos do CRM (CRxxx) são fixas; as do PG podem citar valores
        motivo = (
            getattr(diag, "message_primary", None)
            if estado.startswith("CR")
            else getattr(diag, "constraint_name", None)
        )
        rel.pendente(f"conflito em {tabela} (restrição {motivo or estado or 'desconhecida'})")
        return
    rel.novos[tabela] += 1


def importar(
    conn: Connection,
    tenant: UUID,
    copy_sql: str,
    gravar: bool,
    detalhar: bool = False,
    referencia: Referencia = REFERENCIA_PADRAO,
) -> Relatorio:
    """Roda dentro da transação do chamador; a CLI dá rollback no ensaio ou com pendências."""
    dados = ler_copy(copy_sql)
    rel = Relatorio(gravar)
    for t in (*TABELAS, *TABELAS_PONTO):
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

    perfis_auth = Counter(p["user_id"] for p in dados.get("profiles", []) if p["user_id"])
    auth_perfil = {p["user_id"]: p["id"] for p in dados.get("profiles", []) if p["user_id"]}

    def ator(uid: str | None) -> UUID | None:
        """UUID do Supabase Auth -> perfil do dump -> usuário do CRM."""
        if uid is None or uid not in auth_perfil:
            rel.pendente("usuário do Supabase Auth sem perfil no dump", uid if detalhar else None)
            return None
        if perfis_auth[uid] > 1:
            rel.pendente("usuário do Supabase Auth em mais de um perfil", uid if detalhar else None)
            return None
        return dono(auth_perfil[uid])

    def seguradora(nome: str | None) -> str | None:
        codigo = catalogo.get(normalizar_alias(nome or ""))
        if codigo is None:
            rel.pendente("seguradora fora do catálogo/aliases", nome if detalhar else None)
        return codigo

    base: dict[str, Any] = {"tenant_id": tenant}
    for t, mapeadas in _MAPEADAS.items():
        if dados.get(t) and (sobra := set(dados[t][0]) - mapeadas):
            rel.avisos[f"colunas de {t} sem destino no CRM: {', '.join(sorted(sobra))}"] += 1
    if dados.get("presence_settings"):
        rel.avisos["presence_settings sem destino (ponto vale por vigência; ver inicio_ponto)"] += 1
    membros: dict[str, UUID] = {}
    for m in dados.get("presence_members", []):
        u = dono(m["profile_id"])
        if u is None:
            continue
        membros[_obrig(m["profile_id"])] = u
        try:
            ativo, de = _bool(m["active"]), _obrig(m["active_from"])
        except _Pendente as p:
            rel.pendente(f"{p} em vigências do ponto")
            continue
        atuais = conn.execute(
            text(
                "SELECT active_from::text AS de, active_until IS NULL AS aberta"
                " FROM metas_vigencias WHERE tenant_id=:t AND usuario_id=:u AND tipo='ponto'"
            ),
            {"t": tenant, "u": u},
        ).all()
        if any(a.de == de and a.aberta == ativo for a in atuais):
            rel.iguais["vigencias"] += 1
        elif atuais:
            rel.pendente("vigência de ponto do CRM diverge do legado")
        elif not ativo:
            # o legado não guarda a data de saída: o editor cadastra a vigência encerrada antes
            rel.pendente("membro inativo no legado sem vigência de ponto encerrada no CRM")
        else:
            rel.avisos["vigência de ponto criada com criado_por = o membro (legado sem autor)"] += 1
            cols = base | {
                "tipo": "ponto",
                "usuario_id": u,
                "active_from": de,
                "active_until": None,
                "criado_por": u,
            }
            id_ = str(uuid5(_NS, f"{tenant}:vig:{m['profile_id']}"))
            _inserir(conn, rel, "vigencias", id_, cols)
    for g in dados.get("activity_goals", []):
        u = dono(g["owner"])
        if u is None:
            continue
        rel.avisos["título do desafio não tem coluna no CRM (descartado)"] += 1
        try:
            if g["kind"] not in _TIPOS_DESAFIO:
                raise _Pendente("kind desconhecido")
            cols = base | {
                "usuario_id": u,
                "tipo": g["kind"],
                "starts_on": _obrig(g["starts_on"]),
                "ends_on": _obrig(g["ends_on"]),
                "alvo": _alvo(g["target"]),
            }
        except _Pendente as p:
            rel.pendente(f"{p} em desafios")
            continue
        _inserir(conn, rel, "desafios", str(g["id"]), cols)
    for f in dados.get("financial_targets", []):
        u, seg = dono(f["owner"]), seguradora(f["insurer"])
        if u is None or seg is None:
            continue
        try:
            cols = base | {
                "usuario_id": u,
                "seguradora_codigo": seg,
                "competencia": _obrig(f["month"]),
                "mensal": _centavos(f["amount"]),
                "divisor": _int(f["daily_divisor"], "financial_targets.daily_divisor"),
                "week4": _centavos(f["week4"]),
                "ativa": _bool(f["is_active"]),
            }
        except _Pendente as p:
            rel.pendente(f"{p} em financeiras")
            continue
        _inserir(conn, rel, "financeiras", str(f["id"]), cols)
    for e in dados.get("entries", []):
        u = dono(e["owner"])
        if u is None:
            continue
        if e["kind"] == "sale":
            seg = seguradora(e["insurer"])
            if seg is None:
                continue
            try:
                cols = base | {
                    "usuario_id": u,
                    "seguradora_codigo": seg,
                    "id_venda": e["external_sale_id"] or f"legado:{e['id']}",
                    "data": _obrig(e["occurred_on"]),
                    "valor": _centavos(e["amount"]),
                    "produto": e["product"],
                    "produto_key": chave(e["product"]) if e["product"] else None,
                }
            except _Pendente as p:
                rel.pendente(f"{p} em vendas")
                continue
            if e["external_sale_id"] is None:
                rel.avisos["venda sem id externo (id sintético legado:<uuid>)"] += 1
            _inserir(conn, rel, "vendas", str(e["id"]), cols)
        elif e["kind"] in _TIPOS_ENTRADA:
            try:
                cols = base | {
                    "usuario_id": u,
                    "data": _obrig(e["occurred_on"]),
                    "tipo": _TIPOS_ENTRADA[e["kind"]],
                    "desafio_id": e["goal_id"],
                    "broker_key": chave(_obrig(e["label"])),
                    "observacao": e["observation"],
                }
            except _Pendente as p:
                rel.pendente(f"{p} em atividades")
                continue
            _inserir(conn, rel, "atividades", str(e["id"]), cols)
        else:
            rel.pendente("kind desconhecido em entries", e["kind"] if detalhar else None)
    for s in dados.get("production_snapshots", []):
        u, seg = dono(s["owner"]), seguradora(s["insurer"])
        if u is None or seg is None:
            continue
        try:
            cols = base | {
                "usuario_id": u,
                "seguradora_codigo": seg,
                "data": _obrig(s["occurred_on"]),
                "produtos": _produtos(s["products"]),
            }
        except _Pendente as p:
            rel.pendente(f"{p} em acumulados")
            continue
        _inserir(conn, rel, "acumulados", str(s["id"]), cols)
    _importar_ponto(conn, rel, dados, base, dono, ator, detalhar)
    _importar_referencias(conn, rel, dados, base, membros, referencia)
    if rel.gravar and not rel.bloqueado and rel.novos["ponto_eventos"]:
        conn.execute(
            text(
                "SELECT setval(pg_get_serial_sequence('ponto_eventos', 'id'),"
                " (SELECT max(id) FROM ponto_eventos))"
            )
        )
    if not dados.get("presence_month_receipts"):
        # sem recibo legado não há saldo congelado: nada a conciliar com o recálculo da C3
        if any(dados.get(t) for t in TABELAS_PONTO):
            rel.demonstrativo = "não se aplica (0 recibos legados)"
    else:
        rel.corte[
            "demonstrativo (saldo_legado, saldo_recalculado_C3, delta_active_from) não"
            " implementado: o dump não traz a fórmula do saldo legado"
        ] += 1
    return rel


def _importar_ponto(
    conn: Connection,
    rel: Relatorio,
    dados: dict[str, list[dict[str, str | None]]],
    base: dict[str, Any],
    dono: Any,
    ator: Any,
    detalhar: bool,
) -> None:
    """Jornadas, eventos, referências e recibos, nessa ordem (spec 021d, item 4)."""
    tenant = base["tenant_id"]
    jornadas: dict[str, tuple[UUID, str]] = {}  # id legado -> (usuário, data de trabalho)
    for r in dados.get("presence_records", []):
        u = dono(r["profile_id"])
        if u is None:
            continue
        batida = r["source"] == "point"
        if not batida:
            rel.avisos["jornada administrative_import entra como legado_migrado (carga adm.)"] += 1
        try:
            id_, dia = _obrig(r["id"]), _obrig(r["business_date"])
            cols = base | {
                "usuario_id": u,
                "data_trabalho": dia,
                "entrada_em": _obrig(r["check_in_at"]),
                "almoco_saida_em": r["lunch_out_at"],
                "almoco_volta_em": r["lunch_in_at"],
                "saida_em": r["check_out_at"],
                # sem almoço obrigatório, a jornada sem intervalo desconta 1 h (regra da criação)
                "almoco_fallback": not _bool(r["lunch_required"]),
                "versao": _int(r["version"], "presence_records.version"),
                "origem": "batida" if batida else "legado_migrado",
                "criado_por": u if batida else None,
            }
        except _Pendente as p:
            rel.pendente(f"{p} em jornadas")
            continue
        jornadas[id_] = (u, dia)
        _inserir(conn, rel, "ponto_jornadas", id_, cols)
    for e in dados.get("presence_events", []):
        jornada = jornadas.get(e["record_id"] or "")
        if jornada is None:
            rel.pendente("evento de jornada fora do dump ou sem usuário")
            continue
        quem = [
            ator(e["actor_user"]) if e["actor_user"] else None,
            dono(e["actor_profile"]) if e["actor_profile"] else None,
        ]
        if (e["actor_user"] and quem[0] is None) or (e["actor_profile"] and quem[1] is None):
            continue
        if None not in quem and quem[0] != quem[1]:
            rel.pendente("ator do evento ambíguo (actor_user x actor_profile)")
            continue
        try:
            acao = _ACOES.get(_obrig(e["operation"]))
            if acao is None:
                op = e["operation"] if detalhar else None
                rel.pendente("operation de evento desconhecida", op)
                continue
            depois = _json(e["after_record"], "presence_events.after_record")
            versao = depois.get("version") if isinstance(depois, dict) else None
            if not _inteiro_json(versao):
                raise _Pendente("after_record sem version")
            cols = base | {
                "usuario_id": jornada[0],
                "jornada_id": e["record_id"],
                "data_trabalho": jornada[1],
                "acao": acao,
                "versao": versao,
                "origem": "legado_migrado",
                "ator_id": quem[0] or quem[1],
                "request_id": _obrig(e["request_id"]),
                "motivo": e["reason"],
                "antes": e["before_record"],
                "depois": e["after_record"],
                "em": _obrig(e["occurred_at"]),
            }
        except _Pendente as p:
            rel.pendente(f"{p} em eventos")
            continue
        _inserir(conn, rel, "ponto_eventos", _obrig(e["id"]), cols)
    for rc in dados.get("presence_month_receipts", []):
        u = dono(rc["profile_id"])
        solicitante = ator(rc["requested_by"])
        assinante = ator(rc["signed_by"]) if rc["signed_by"] else None
        if u is None or solicitante is None or (rc["signed_by"] and assinante is None):
            continue
        try:
            bruto = _obrig(rc["snapshot"])
            trabalhados, saldo = _totais(bruto)
            mes, revisao = (
                _obrig(rc["month_start"]),
                _int(rc["revision"], "presence_month_receipts.revision"),
            )
            cols = base | {
                "usuario_id": u,
                "competencia": mes,
                "revisao": revisao,
                "origem": "legado_migrado",
                "documento": bruto,
                "segundos_trabalhados": trabalhados,
                "saldo_semanal_segundos": saldo,
                "solicitado_por": solicitante,
                "solicitado_em": _obrig(rc["requested_at"]),
                "assinado_por": assinante,
                "assinado_em": rc["signed_at"],
            }
        except _Pendente as p:
            rel.pendente(f"{p} em recibos")
            continue
        id_ = str(uuid5(_NS, f"{tenant}:recibo:{rc['profile_id']}:{mes}:{revisao}"))
        _inserir(conn, rel, "ponto_fechamentos", id_, cols)


def _importar_referencias(
    conn: Connection,
    rel: Relatorio,
    dados: dict[str, list[dict[str, str | None]]],
    base: dict[str, Any],
    membros: dict[str, UUID],
    referencia: Referencia,
) -> None:
    """O legado guarda só as datas (globais); a C3 guarda por membro com horários. Cada data
    vira uma linha por membro vigente nela pela própria C3 (ponto_vigencias)."""
    dias = [d["business_date"] for d in dados.get("presence_reference_days", [])]
    if not dias:
        return
    entrada, almoco_saida, almoco_volta, saida = referencia
    for perfil, u in membros.items():
        vigentes = conn.execute(
            text(
                "SELECT d::text FROM unnest(CAST(:dias AS date[])) d WHERE EXISTS"
                " (SELECT 1 FROM ponto_vigencias(:t, :u) v WHERE d BETWEEN v.de AND v.ate)"
            ),
            {"dias": dias, "t": base["tenant_id"], "u": u},
        ).scalars()
        for dia in vigentes:
            cols = base | {
                "usuario_id": u,
                "data": dia,
                "entrada": entrada,
                "almoco_saida": almoco_saida,
                "almoco_volta": almoco_volta,
                "saida": saida,
            }
            id_ = str(uuid5(_NS, f"{base['tenant_id']}:ref:{perfil}:{dia}"))
            _inserir(conn, rel, "ponto_jornadas_referencia", id_, cols)


def formatar(rel: Relatorio) -> str:
    saida = [f"Modo: {'APLICAR' if rel.gravar else 'ENSAIO (nada gravado)'}"]
    for t in (*TABELAS, *TABELAS_PONTO):
        saida.append(f"  {t}: lidas={rel.lidas[t]}")
    for t in sorted(rel.novos | rel.iguais, key=_nome):
        saida.append(f"  {_nome(t)}: novos={rel.novos[t]} iguais={rel.iguais[t]}")
    for tipo, n in sorted(rel.pendencias.items()):
        det = rel.detalhes.get(tipo)
        saida.append(f"PENDÊNCIA ({n}): {tipo}" + (f" -> {sorted(det)}" if det else ""))
    if rel.demonstrativo:
        saida.append(f"demonstrativo: {rel.demonstrativo}")
    for tipo, n in sorted(rel.corte.items()):
        saida.append(f"PENDÊNCIA DO CORTE ({n}, não bloqueia a carga): {tipo}")
    for tipo, n in sorted(rel.avisos.items()):
        saida.append(f"aviso ({n}): {tipo}")
    return "\n".join(saida)
