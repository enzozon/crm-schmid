"""Gravador da Consulta Expressa do Bradesco (spec 067, parte 2):
python -m app.cli bradesco-consulta-gravar <pagina.html> --tenant <id> --de <data> --ate <data>

Papel crm_owner, um mês por vez, numa transação só. Nunca apaga: a releitura marca a vigente como
substituída. A saída leva só motivo, contagens e totais.
"""

import json
import sys
from collections.abc import Collection
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.cadastros.vistoria import FalhaVistoria, _tenant
from app.db import sqlalchemy_url

from .importadores.consulta_expressa_html import ler
from .importadores.modelos import ErroImportacao

MAX_PAGINA = 16 * 1024 * 1024
FUSO = ZoneInfo("America/Sao_Paulo")
JANELA = timedelta(days=180)  # o que o portal mostra


class Falha(Exception):
    def __init__(self, codigo: str, detalhe: str = "") -> None:
        super().__init__(codigo)
        self.codigo = codigo
        self.detalhe = detalhe


def _agora() -> datetime:
    return datetime.now(UTC)


def _travar(conn: Connection, tenant: UUID) -> None:
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('bradesco-consulta:' || :t, 0))"),
        {"t": str(tenant)},
    )


def gravar(
    conn: Connection,
    tenant: UUID,
    html: str,
    lida_de: date,
    lida_ate: date,
    fora: Collection[str] = (),
    dry_run: bool = False,
) -> dict[str, Any]:
    """A conexão é a de uma transação do crm_owner; Falha não deixa nada gravado."""
    if dry_run:
        conn.execute(text("SET TRANSACTION READ ONLY"))
    agora = _agora()
    hoje = agora.astimezone(FUSO).date()
    mes = lida_de.replace(day=1)
    if not (lida_de <= lida_ate <= hoje and lida_ate.replace(day=1) == mes):
        raise Falha("periodo_invalido")
    try:
        consulta = ler(html, corretoras_fora=fora)
    except ErroImportacao as erro:
        raise Falha("pagina_recusada", str(erro)) from None  # só bloco, linha e coluna
    if any(not lida_de <= x.emissao <= lida_ate for x in consulta.linhas):
        raise Falha("emissao_fora_do_periodo")

    parcial = lida_de > mes
    _travar(conn, tenant)
    vigente = conn.execute(
        text(
            "SELECT id, lida_ate FROM bradesco_consulta_leituras"
            " WHERE tenant_id = :t AND mes = :mes AND substituida_em IS NULL"
        ),
        {"t": tenant, "mes": mes},
    ).one_or_none()
    if vigente:
        if parcial:
            raise Falha("parcial_nao_substitui")
        if mes < hoje - JANELA:
            raise Falha("fora_da_janela")
        if lida_ate < vigente.lida_ate:  # página antiga gravada depois apagaria o fim do mês
            raise Falha("leitura_antiga")
        # portal com defeito também responde "Não existem registros"
        if not consulta.linhas and conn.scalar(
            text(
                "SELECT EXISTS (SELECT 1 FROM bradesco_consulta_linhas"
                " WHERE tenant_id = :t AND leitura_id = :id)"
            ),
            {"t": tenant, "id": vigente.id},
        ):
            raise Falha("vazia_nao_substitui")

    resumo = {k: v if isinstance(v, int) else str(v) for k, v in asdict(consulta.resumo).items()}
    saida = {
        "resultado": "ensaio" if dry_run else "gravada",
        "mes": f"{mes:%Y-%m}",
        "parcial": parcial,
        "substitui": vigente is not None,
        "linhas": len(consulta.linhas),
        **resumo,
    }
    if dry_run:
        return saida
    if vigente:
        conn.execute(
            text(
                "UPDATE bradesco_consulta_leituras SET substituida_em = :em"
                " WHERE tenant_id = :t AND id = :id"
            ),
            {"em": agora, "t": tenant, "id": vigente.id},
        )
    leitura = conn.execute(
        text(
            "INSERT INTO bradesco_consulta_leituras"
            " (tenant_id, mes, lida_em, lida_de, lida_ate, parcial, resumo)"
            " VALUES (:t, :mes, :em, :de, :ate, :parcial, CAST(:resumo AS jsonb)) RETURNING id"
        ),
        {
            "t": tenant,
            "mes": mes,
            "em": agora,
            "de": lida_de,
            "ate": lida_ate,
            "parcial": parcial,
            "resumo": json.dumps(resumo),
        },
    ).scalar_one()
    if consulta.linhas:
        conn.execute(
            text(
                "INSERT INTO bradesco_consulta_linhas (tenant_id, leitura_id, corretor_codigo,"
                " corretor_nome, cia, ramo, apolice, item, endosso, emissao, liquido, total, fora)"
                " VALUES (:t, :leitura, :corretor_codigo, :corretor_nome, :cia, :ramo, :apolice,"
                " :item, :endosso, :emissao, :liquido, :total, :fora)"
            ),
            [
                asdict(x)  # vigência e contrato sobram: o SQL não os usa
                | {
                    "t": tenant,
                    "leitura": leitura,
                    "corretor_codigo": x.corretor_codigo.lstrip("0") or "0",
                }
                for x in consulta.linhas
            ],
        )
    return saida


def _abrir(arquivo: Path) -> str:
    try:
        with arquivo.open("rb") as fonte:
            dados = fonte.read(MAX_PAGINA + 1)
        if len(dados) > MAX_PAGINA:
            raise Falha("pagina_ilegivel")
        return dados.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        raise Falha("pagina_ilegivel") from None  # sem o caminho nem os bytes


def bradesco_consulta_gravar_cli(
    url: str | None,
    arquivo: Path,
    tenant: str,
    lida_de: date,
    lida_ate: date,
    fora: Collection[str],
    dry_run: bool,
) -> int:
    """Sai 0 gravada ou ensaio; 1 recusada ou falha do banco; 2 sem configuração."""
    if not url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
    try:
        try:
            with engine.begin() as conn:
                tenant_id = _tenant(conn, tenant)
        except FalhaVistoria as erro:
            print(str(erro), file=sys.stderr)
            return 2
        except SQLAlchemyError:
            print("falha_banco", file=sys.stderr)
            return 1
        try:
            html = _abrir(arquivo)
            with engine.begin() as conn:
                saida = gravar(conn, tenant_id, html, lida_de, lida_ate, fora, dry_run)
        except Falha as erro:
            saida = {"resultado": "recusada", "motivo": erro.codigo}
            if erro.detalhe:
                saida["detalhe"] = erro.detalhe
        except SQLAlchemyError:
            saida = {"resultado": "recusada", "motivo": "falha_banco"}
        print(json.dumps(saida, ensure_ascii=False))
        return 1 if "motivo" in saida else 0
    finally:
        engine.dispose()
