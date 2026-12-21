"""CLI `producao-revincular` (spec 042): reaplica o casamento ao que já está publicado.

Só preenche linha sem corretor; a saída traz contagens e nomes de PJ, nunca documento nem PF.
"""

import csv
import json
import secrets
import sys
from collections import Counter
from pathlib import Path
from typing import Any, NamedTuple
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import sqlalchemy_url
from app.producao.consultas import importacoes_da_chave, linhas
from app.producao.importadores.normalizacao import normalizar

_ALVOS = """
WITH candidatos AS (
    SELECT f.corta, c.chave, array_agg(c.corretor_id) AS ids
      FROM (VALUES (true), (false)) f (corta)
      CROSS JOIN LATERAL producao_candidatos(:t, f.corta) c
     GROUP BY f.corta, c.chave
), livres AS (
    SELECT c.importacao_id, i.fonte, c.chave_origem
      FROM producao_corretor c
      JOIN importacoes_producao i ON (i.tenant_id, i.id) = (c.tenant_id, c.importacao_id)
     WHERE c.tenant_id = :t AND i.situacao = 'ativo' AND i.seguradora = 'bradesco'
     GROUP BY c.importacao_id, i.fonte, c.chave_origem
    HAVING bool_and(c.corretor_id IS NULL)
       AND count(*) = count(DISTINCT (c.produto, c.periodo))
), alvos AS (
    SELECT l.importacao_id, l.chave_origem,
           CASE WHEN NOT v.automatico_pa OR k.ids IS NULL THEN v.corretor_id
                WHEN cardinality(k.ids) = 1 AND coalesce(v.corretor_id, k.ids[1]) = k.ids[1]
                THEN k.ids[1] END AS corretor_id
      FROM livres l
      LEFT JOIN candidatos k ON k.chave = l.chave_origem AND k.corta = (l.fonte = 'bi_xlsx')
      LEFT JOIN vinculos_producao v ON v.tenant_id = :t AND v.chave_origem = l.chave_origem
), ligadas AS (
    UPDATE producao_corretor p SET corretor_id = a.corretor_id
      FROM alvos a JOIN corretores c ON c.id = a.corretor_id
     WHERE c.tenant_id = :t AND c.anonimizado_em IS NULL
       AND p.tenant_id = :t AND p.importacao_id = a.importacao_id
       AND p.chave_origem = a.chave_origem AND p.corretor_id IS NULL
    RETURNING p.corretor_id
)
SELECT corretor_id, count(*) AS n FROM ligadas GROUP BY corretor_id
"""

_PREMIO = """
WITH ligadas AS (
    UPDATE {tabela} p SET corretor_id = d.corretor_id
      FROM producao_documentos(:t) d, importacoes_producao i
     WHERE p.tenant_id = :t AND p.corretor_id IS NULL AND p.documento_corretor = d.documento
       AND (i.tenant_id, i.id) = (p.tenant_id, p.importacao_id) AND i.situacao = 'ativo'
       AND i.seguradora = 'bradesco'
    RETURNING p.corretor_id
)
SELECT corretor_id, count(*) AS n FROM ligadas GROUP BY corretor_id
"""


class ArquivoInvalido(Exception):
    pass


class Ligacao(NamedTuple):
    chave: str
    corretor: UUID


def abrir_sessao(
    session: Session, tenant: UUID, papeis: tuple[str, ...] = ("gestor", "administrativo")
) -> bytes | None:
    """As funções exigem uma sessão válida e atribuem a operação ao usuário; None sem usuário."""
    sessao = secrets.token_bytes(32)
    usuario = session.execute(
        text("""
            INSERT INTO sessoes (token_hash, tenant_id, usuario_id)
            SELECT :hash, tenant_id, id FROM usuarios
            WHERE session_user = 'crm_owner' AND tenant_id = :tenant
              AND papel::text = ANY(:papeis) AND ativo AND NOT pendente
              AND (NOT :so_gestor OR NOT sistema)
            ORDER BY papel, id LIMIT 1
            RETURNING usuario_id
        """),
        {
            "hash": sessao,
            "tenant": tenant,
            "papeis": list(papeis),
            "so_gestor": papeis == ("gestor",),
        },
    ).scalar_one_or_none()
    if usuario is None:
        return None
    session.execute(
        text("SELECT set_config('app.tenant', :tenant, true), set_config('app.sessao', :s, true)"),
        {"tenant": str(tenant), "s": sessao.hex()},
    )
    return sessao


def fechar_sessao(session: Session, sessao: bytes) -> None:
    session.execute(text("DELETE FROM sessoes WHERE token_hash = :hash"), {"hash": sessao})


def ler_ligacoes(session: Session, tenant: UUID, arquivo: Path) -> list[Ligacao]:
    """chave_origem, nome, corretor_id, nome do cadastro. Uma linha inválida recusa o arquivo."""
    with arquivo.open(encoding="utf-8-sig", newline="") as entrada:
        tabela = list(csv.reader(entrada, delimiter="\t", quoting=csv.QUOTE_NONE))
    cadastro = {
        r["id"]: normalizar(r["nome"])
        for r in linhas(
            session,
            "SELECT id, nome FROM corretores WHERE tenant_id = :t AND anonimizado_em IS NULL",
            t=tenant,
        )
    }
    saida: dict[str, Ligacao] = {}
    for n, campos in enumerate(tabela, 1):
        if not any(c.strip() for c in campos) or (n == 1 and campos[0].strip() == "chave_origem"):
            continue
        try:
            chave, _nome, corretor_id, nome_cadastro = (c.strip() for c in campos)
            corretor = UUID(corretor_id)
        except ValueError:
            raise ArquivoInvalido(f"linha {n} inválida") from None
        ligacao = Ligacao(chave, corretor)
        if (
            cadastro.get(corretor) != normalizar(nome_cadastro)
            or session.scalar(text("SELECT producao_chave(:c)"), {"c": chave}) != chave
            or saida.setdefault(chave, ligacao) != ligacao
        ):
            raise ArquivoInvalido(f"linha {n} inválida")
    return list(saida.values())


def aplicar(session: Session, tenant: UUID, arquivo: Path | None) -> dict[str, Any]:
    ligados: Counter[UUID] = Counter()
    contagem: Counter[str] = Counter()
    for chave, corretor in ler_ligacoes(session, tenant, arquivo) if arquivo else []:
        manual = session.scalar(
            text(
                "SELECT corretor_id FROM vinculos_producao WHERE tenant_id = :t"
                " AND chave_origem = :c AND NOT automatico_pa"
            ),
            {"t": tenant, "c": chave},
        )
        if manual not in (None, corretor):  # decisão mais recente na tela não é desfeita
            contagem["deparas_em_conflito"] += 1
            continue
        alvos = importacoes_da_chave(session, chave, corretor)
        contagem["linhas_de_outro_corretor"] += sum(a["outros"] for a in alvos)
        livres = [a for a in alvos if a["livres"] and not a["outros"]]
        if manual == corretor and not livres:
            continue
        # o arquivo aprovado vale como a confirmação pedida para destino com acesso ao portal
        n = session.execute(
            text("SELECT producao_vincular(:c, :id, CAST(:i AS uuid[]), :n)"),
            {
                "c": chave,
                "id": corretor,
                "i": [a["importacao_id"] for a in livres],
                "n": sum(a["livres"] for a in livres),
            },
        ).scalar_one()
        contagem["deparas"] += 1
        ligados[corretor] += n

    # linhas ligadas pela regra 7, com uma linha de auditoria por corretor
    regra: dict[UUID, Counter[str]] = {}
    for campo, sql in (
        ("linhas", _ALVOS),
        ("parcelas", _PREMIO.format(tabela="premio_aceito_parcelas")),
        ("resumos", _PREMIO.format(tabela="premio_aceito_corretor")),
    ):
        for r in linhas(session, sql, t=tenant):
            regra.setdefault(r["corretor_id"], Counter())[campo] = r["n"]
    for corretor, detalhe in regra.items():
        ligados[corretor] += detalhe["linhas"]
        contagem["premio_aceito"] += detalhe["resumos"]
        session.execute(
            text(
                "INSERT INTO auditoria_producao (tenant_id, usuario_id, acao, alvo, detalhe)"
                " VALUES (:t, app_current_usuario(), 'revincular', :id, CAST(:d AS jsonb))"
            ),
            {"t": tenant, "id": corretor, "d": json.dumps({"origem": "spec_042", **detalhe})},
        )
    nomes = linhas(
        session,
        "SELECT nome, tipo::text AS tipo FROM corretores WHERE tenant_id = :t AND id = ANY(:ids)"
        " ORDER BY nome",
        t=tenant,
        ids=list(ligados),
    )
    return {
        "linhas": sum(ligados.values()),
        "premio_aceito": contagem["premio_aceito"],
        "deparas": contagem["deparas"],
        "deparas_em_conflito": contagem["deparas_em_conflito"],
        "linhas_de_outro_corretor": contagem["linhas_de_outro_corretor"],
        "corretoras_pj": [r["nome"] for r in nomes if r["tipo"] == "pj"],
        "corretores_pf": sum(r["tipo"] != "pj" for r in nomes),
    }


def revincular(url: str | None, tenant: UUID, arquivo: Path | None, dry_run: bool) -> int:
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        with Session(engine) as session:
            sessao = abrir_sessao(session, tenant, ("gestor",))
            if sessao is None:
                print("O comando exige crm_owner e gestor ativo no tenant.", file=sys.stderr)
                return 2
            resumo = aplicar(session, tenant, arquivo)
            fechar_sessao(session, sessao)
            if dry_run:
                session.rollback()
            else:
                session.commit()
    except ArquivoInvalido as erro:
        print(f"Arquivo recusado: {erro}.", file=sys.stderr)
        return 1
    except (OSError, UnicodeDecodeError, csv.Error):
        print("Não foi possível ler o arquivo.", file=sys.stderr)
        return 2
    except DBAPIError:
        print("Falha de banco ao revincular.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(json.dumps({"dry_run": dry_run, **resumo}, ensure_ascii=False))
    return 0
