"""Gravador de meses históricos da Youse vindos de arquivo da seguradora (spec 055, #586).

python -m app.cli youse-arquivo-gravar <totais.json> --tenant <id> [--dry-run]

Roda como crm_owner numa única transação com a mesma trava `youse:<tenant>` de
`importar_pacote`. Recebe só totais já somados por mês encerrado (sem apólice, segurado ou
corretora). A saída leva só meses, situações e totais líquidos.
"""

import getpass
import hashlib
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.cadastros.vistoria import FalhaVistoria, _tenant
from app.db import sqlalchemy_url

MAX_ARQUIVO = 1024 * 1024
FUSO = ZoneInfo("America/Sao_Paulo")
CENTAVO = Decimal("0.01")
CAMPOS_VALOR = (
    "vendas_qtd",
    "vendas_parcela",
    "vendas_total",
    "vendas_liquido",
    "renovacoes",
    "cancelamentos_qtd",
    "cancelamento_total",
    "cancelamento_liquido",
)

Dinheiro = Annotated[
    Decimal,
    Field(ge=0, max_digits=14, decimal_places=2, allow_inf_nan=False),
]
Quantidade = Annotated[int, Field(strict=True, ge=0, le=2**31 - 1)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


def hoje_sp() -> date:
    return datetime.now(FUSO).date()


class FalhaArquivoYouse(Exception):
    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


class MesArquivoYouse(BaseModel):
    """Totais mensais do arquivo da Youse.

    `vendas_qtd`, `vendas_parcela`, `vendas_total` e `vendas_liquido` contam só "Venda nova", sem
    renovação, como no portal (`renovacoes` vem separado).
    """

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    competencia: date
    vendas_qtd: Quantidade
    vendas_parcela: Dinheiro
    vendas_total: Dinheiro
    vendas_liquido: Dinheiro
    renovacoes: Quantidade
    cancelamentos_qtd: Quantidade
    cancelamento_total: Dinheiro
    cancelamento_liquido: Dinheiro

    @model_validator(mode="after")
    def _mes_encerrado(self) -> Self:
        if self.competencia.day != 1:
            raise ValueError("competencia deve começar no dia 1")
        if self.competencia >= hoje_sp().replace(day=1):
            raise ValueError("aceita somente mês encerrado")
        return self

    def valores(self) -> tuple[int, Decimal, Decimal, Decimal, int, int, Decimal, Decimal]:
        return (
            self.vendas_qtd,
            self.vendas_parcela.quantize(CENTAVO),
            self.vendas_total.quantize(CENTAVO),
            self.vendas_liquido.quantize(CENTAVO),
            self.renovacoes,
            self.cancelamentos_qtd,
            self.cancelamento_total.quantize(CENTAVO),
            self.cancelamento_liquido.quantize(CENTAVO),
        )


class TotaisArquivoYouse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    arquivo_sha256: Sha256 | None = None
    meses: Annotated[list[MesArquivoYouse], Field(min_length=1)]

    @model_validator(mode="after")
    def _sem_mes_repetido(self) -> Self:
        if len({m.competencia for m in self.meses}) != len(self.meses):
            raise ValueError("competencia repetida no arquivo")
        return self


def _sem_repetir(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({chave for chave, _ in pares}) != len(pares):
        raise ValueError("chave repetida")
    return dict(pares)


def _abrir(dados: bytes) -> tuple[TotaisArquivoYouse, str]:
    try:
        bruto = json.loads(
            dados.decode("utf-8"),
            parse_float=Decimal,
            object_pairs_hook=_sem_repetir,
        )
        totais = TotaisArquivoYouse.model_validate(bruto)
    except (UnicodeDecodeError, ValueError, RecursionError, ValidationError):
        raise FalhaArquivoYouse("totais_invalidos") from None
    sha = totais.arquivo_sha256 or hashlib.sha256(dados).hexdigest()
    return totais, sha


def _ler(arquivo: Path) -> bytes:
    try:
        with arquivo.open("rb") as fonte:
            dados = fonte.read(MAX_ARQUIVO + 1)
    except OSError:
        raise FalhaArquivoYouse("arquivo_ilegivel") from None
    if len(dados) > MAX_ARQUIVO:
        raise FalhaArquivoYouse("arquivo_grande")
    return dados


def _valores_linha(
    row: Any,
) -> tuple[int, Decimal, Decimal, Decimal, int, int, Decimal, Decimal]:
    return (
        int(row.vendas_qtd),
        Decimal(row.vendas_parcela).quantize(CENTAVO),
        Decimal(row.vendas_total).quantize(CENTAVO),
        Decimal(row.vendas_liquido).quantize(CENTAVO),
        int(row.renovacoes),
        int(row.cancelamentos_qtd),
        Decimal(row.cancelamento_total).quantize(CENTAVO),
        Decimal(row.cancelamento_liquido).quantize(CENTAVO),
    )


def gravar_totais(
    conn: Connection,
    tenant: UUID,
    dados: bytes,
    *,
    dry_run: bool = False,
    operador: str | None = None,
) -> dict[str, Any]:
    if dry_run:
        conn.execute(text("SET TRANSACTION READ ONLY"))
    totais, sha = _abrir(dados)
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"youse:{tenant}"},
    )
    ativos_portal = set(
        conn.execute(
            text(
                "SELECT competencia FROM producao_youse_mensal"
                " WHERE tenant_id = :t AND situacao = 'ativo'"
            ),
            {"t": tenant},
        ).scalars()
    )
    existentes = {
        r.competencia: _valores_linha(r)
        for r in conn.execute(
            text(
                f"SELECT competencia, {', '.join(CAMPOS_VALOR)}"
                " FROM producao_youse_arquivo WHERE tenant_id = :t"
            ),
            {"t": tenant},
        )
    }
    quem = (operador or f"cli:{getpass.getuser()}")[:120]
    meses_ordenados = sorted(totais.meses, key=lambda m: m.competencia)
    saida_meses: list[dict[str, str]] = []
    novos: list[dict[str, Any]] = []
    for mes in meses_ordenados:
        if mes.competencia in ativos_portal:
            raise FalhaArquivoYouse(f"mes_ativo_portal:{mes.competencia:%Y-%m}")
        atual = existentes.get(mes.competencia)
        valores = mes.valores()
        if atual is not None:
            if atual != valores:
                raise FalhaArquivoYouse(f"mes_valor_diferente:{mes.competencia:%Y-%m}")
            situacao = "repetido"
        else:
            situacao = "ensaio" if dry_run else "gravado"
            novos.append(
                {
                    "tenant": tenant,
                    "competencia": mes.competencia,
                    "vendas_qtd": mes.vendas_qtd,
                    "vendas_parcela": mes.vendas_parcela.quantize(CENTAVO),
                    "vendas_total": mes.vendas_total.quantize(CENTAVO),
                    "vendas_liquido": mes.vendas_liquido.quantize(CENTAVO),
                    "renovacoes": mes.renovacoes,
                    "cancelamentos_qtd": mes.cancelamentos_qtd,
                    "cancelamento_total": mes.cancelamento_total.quantize(CENTAVO),
                    "cancelamento_liquido": mes.cancelamento_liquido.quantize(CENTAVO),
                    "sha": sha,
                    "por": quem,
                }
            )
        saldo_liquido = (mes.vendas_liquido - mes.cancelamento_liquido).quantize(CENTAVO)
        saida_meses.append(
            {
                "competencia": mes.competencia.isoformat(),
                "vendas_liquido": f"{mes.vendas_liquido.quantize(CENTAVO):.2f}",
                "cancelamento_liquido": f"{mes.cancelamento_liquido.quantize(CENTAVO):.2f}",
                "saldo_liquido": f"{saldo_liquido:.2f}",
                "situacao": situacao,
            }
        )
    if not dry_run and novos:
        conn.execute(
            text(
                f"INSERT INTO producao_youse_arquivo (tenant_id, competencia,"
                f" {', '.join(CAMPOS_VALOR)}, arquivo_sha256, importado_por)"
                f" VALUES (:tenant, :competencia,"
                f" {', '.join(f':{c}' for c in CAMPOS_VALOR)}, :sha, :por)"
            ),
            novos,
        )
    return {"dry_run": dry_run, "meses": saida_meses}


def youse_arquivo_gravar_cli(url: str | None, arquivo: Path, tenant: str, dry_run: bool) -> int:
    """Sai 0 se gravado/repetido/ensaio; 1 se recusado ou falha; 2 se sem configuração."""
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
            dados = _ler(arquivo)
            with engine.begin() as conn:
                saida = gravar_totais(conn, tenant_id, dados, dry_run=dry_run)
        except (FalhaArquivoYouse, SQLAlchemyError) as erro:
            motivo = erro.codigo if isinstance(erro, FalhaArquivoYouse) else "falha_banco"
            print(json.dumps({"resultado": "recusado", "motivo": motivo}))
            return 1
        print(json.dumps(saida))
        return 0
    finally:
        engine.dispose()
