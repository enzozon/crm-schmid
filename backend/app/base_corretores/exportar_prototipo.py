"""Exporta a base para os protótipos HTML: `window.DADOS = {...};` (contrato em P1-prototipos).

KPIs (sobre corretores não anonimizados):
- total / ativos / prospectos: contagem por etapa (`ativo`, `prospecto`);
- verificadosPct: % dos vínculos com `status_verificado` preenchido (0 sem vínculos);
- divergencias: vínculos com verificado preenchido e diferente da planilha;
- inativasReceita: corretores com situação na Receita preenchida e diferente de ATIVA;
- semContato: sem linha em contatos_corretor; semCidade: cidade vazia;
- visitasAtrasadas: próxima visita (dias úteis) anterior a hoje; filaAberta: itens em `fila`.
`fila` traz só os tipos do contrato (não os internos, como atribuir_responsavel).
"""

import json
import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, bindparam, text

from app.base_corretores.dias_uteis import proxima_visita
from app.base_corretores.estado import listar_base, mascarar_documento
from app.base_corretores.revisao import Item, _resumo

TIPOS_FILA = (
    "match_nome divergencia_status inativar_receita divergencia_susep susep_faltando duplicado"
    " sem_cnpj cnpj_invalido contato_sem_corretor divergencia_receita divergencia_planilha"
).split()


CPF = re.compile(r"(?<!\d)(?:\d{3}\.\d{3}\.\d{3}-\d{2}|\d{11})(?!\d)")


def _doc(d: str | None) -> str | None:
    """CNPJ formatado; CPF nunca sai inteiro (só o miolo mascarado)."""
    if d and len(d) == 14 and d.isdigit():
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return mascarar_documento(d) if d and len(d) == 11 and d.isdigit() else d


def _sem_cpf(texto: str | None) -> str | None:
    """CPF que apareça solto num texto da fila (payload livre) sai mascarado."""
    return CPF.sub(lambda m: mascarar_documento(m.group()) or "", texto) if texto else texto


def _dia(d: date | None) -> str | None:
    return d.isoformat() if d else None


def montar_dados(conn: Connection, tenant: UUID, hoje: date | None = None) -> dict[str, Any]:
    hoje = hoje or date.today()
    p = {"t": tenant}

    def rows(sql: str) -> list[Any]:
        return list(conn.execute(text(sql), p).mappings())

    seguradoras = rows("SELECT codigo, nome, ordem FROM seguradoras ORDER BY ordem, codigo")
    contatos: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for r in rows(
        "SELECT corretor_id, nome, telefone, email FROM contatos_corretor"
        " WHERE tenant_id = :t ORDER BY principal DESC, criado_em, id"
    ):
        contatos[r["corretor_id"]].append(
            {"nome": r["nome"], "telefone": r["telefone"], "email": r["email"]}
        )
    interacoes: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for r in rows(
        "SELECT corretor_id, em::date AS dia, coalesce(resumo, tipo::text) AS texto FROM ("
        " SELECT *, row_number() OVER (PARTITION BY corretor_id ORDER BY em DESC, id DESC) n"
        " FROM interacoes_corretor WHERE tenant_id = :t) x WHERE n <= 20 ORDER BY corretor_id, n"
    ):
        interacoes[r["corretor_id"]].append({"em": _dia(r["dia"]), "texto": r["texto"]})
    vinculos: dict[Any, dict[str, Any]] = defaultdict(dict)
    for r in rows(
        "SELECT corretor_id, seguradora, status_planilha::text AS pl,"
        " status_verificado::text AS ve, fonte::text AS fonte, codigo_na_seguradora AS cod,"
        " verificado_em::date AS em FROM vinculos_seguradora WHERE tenant_id = :t"
    ):
        vinculos[r["corretor_id"]][r["seguradora"]] = {
            "planilha": r["pl"],
            "verificado": r["ve"],
            "fonte": r["fonte"],
            "codigo": r["cod"],
            "verificadoEm": _dia(r["em"]),
        }
    base = {b["id"]: b for b in listar_base(conn, tenant)}  # estado/regra únicos (Q28)
    corretores = []
    for c in rows(
        "SELECT c.id, c.nome, c.nome_fantasia, c.documento, c.susep, c.cidade, c.bairro, c.uf,"
        " c.etapa::text AS etapa, u.nome AS responsavel, c.situacao_receita, c.susep_situacao,"
        " c.ultima_visita, c.intervalo_visita_dias FROM corretores c"
        " JOIN usuarios u ON u.tenant_id = c.tenant_id AND u.id = c.responsavel_id"
        " WHERE c.tenant_id = :t AND c.anonimizado_em IS NULL ORDER BY c.nome, c.id"
    ):
        prox = proxima_visita(c["ultima_visita"], c["intervalo_visita_dias"])
        b = base[str(c["id"])]
        for cod, vinc in vinculos[c["id"]].items():
            if cod in b["vinculos"]:  # código fora do catálogo: sem estado
                vinc["estado"] = b["vinculos"][cod]["estado"]
                vinc["tag"] = b["vinculos"][cod]["tag"]
        corretores.append(
            {
                "id": str(c["id"]),
                "nome": c["nome"],
                "nomeFantasia": c["nome_fantasia"],
                "cnpj": _doc(c["documento"]),
                "susep": c["susep"],
                "cidade": c["cidade"],
                "bairro": c["bairro"],
                "uf": c["uf"],
                "etapa": c["etapa"],
                "responsavel": c["responsavel"],
                "situacaoReceita": c["situacao_receita"],
                "susepSituacao": c["susep_situacao"],
                "ultimaVisita": _dia(c["ultima_visita"]),
                "proximaVisita": _dia(prox),
                "contatos": contatos[c["id"]],
                "interacoes": interacoes[c["id"]],
                "vinculos": vinculos[c["id"]],
                "razao_social": b["razao_social"],
                "nome_fantasia": b["nome_fantasia"],
                "susep_alerta": b["susep_alerta"],
            }
        )
    vivos = {c["id"]: c for c in corretores}
    todos = [v for c in corretores for v in c["vinculos"].values()]
    fila = []
    consulta = text(
        "SELECT id, tipo::text, corretor_id, payload FROM fila_revisao"
        " WHERE tenant_id = :t AND resolvido_em IS NULL AND tipo::text IN :tipos"
        " ORDER BY tipo, id"
    ).bindparams(bindparam("tipos", expanding=True))
    for r in conn.execute(consulta, {**p, "tipos": TIPOS_FILA}):
        item = Item(*r)
        pl = item.payload
        cid = str(item.corretor_id) if item.corretor_id else None
        cands = []
        for cd in pl.get("candidatos") or []:
            alvo, score = (
                (cd["corretor_id"], cd.get("score")) if isinstance(cd, dict) else (cd, None)
            )
            if alvo in vivos:
                cands.append(
                    {
                        "corretorId": alvo,
                        "nome": vivos[alvo]["nome"],
                        "cnpj": vivos[alvo]["cnpj"],
                        "score": score,
                    }
                )
        fila.append(
            {
                "id": item.id,
                "tipo": item.tipo,
                "motivo": _sem_cpf(pl.get("motivo") or pl.get("campo")),
                "seguradora": pl.get("seguradora"),
                "resumo": _sem_cpf(_resumo(item, vivos[cid]["nome"] if cid in vivos else None)),
                "corretorId": cid,
                "preAprovar": bool(pl.get("pre_aprovar")),
                "candidatos": cands,
            }
        )
    ver = [v for v in todos if v["verificado"]]
    limite = hoje.isoformat()
    kpis = {
        "total": len(corretores),
        "ativos": sum(c["etapa"] == "ativo" for c in corretores),
        "prospectos": sum(c["etapa"] == "prospecto" for c in corretores),
        "verificadosPct": round(100 * len(ver) / len(todos), 1) if todos else 0,
        "divergencias": sum(v["verificado"] != v["planilha"] for v in ver),
        "inativasReceita": sum(c["situacaoReceita"] not in (None, "ATIVA") for c in corretores),
        "semContato": sum(not c["contatos"] for c in corretores),
        "semCidade": sum(not c["cidade"] for c in corretores),
        "visitasAtrasadas": sum(
            bool(c["proximaVisita"]) and c["proximaVisita"] < limite for c in corretores
        ),
        "filaAberta": len(fila),
    }
    return {
        "geradoEm": datetime.now().isoformat(timespec="seconds"),
        "seguradoras": [dict(s) for s in seguradoras],
        "kpis": kpis,
        "corretores": corretores,
        "fila": fila,
    }


def exportar(conn: Connection, tenant: UUID, saida: Path) -> tuple[int, int]:
    """Grava o dados.js; devolve (corretores, fila)."""
    dados = montar_dados(conn, tenant)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(
        "window.DADOS = " + json.dumps(dados, ensure_ascii=False, indent=1) + ";\n",
        encoding="utf-8",
    )
    return len(dados["corretores"]), len(dados["fila"])
