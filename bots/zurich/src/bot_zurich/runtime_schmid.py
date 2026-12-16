"""Adaptador fino para as funções existentes do backend Schmid.

Importa o backend somente na construção do runtime instalado dentro do CRM.
Não mantém uma cópia das rotinas de fila, lease ou conclusão.
"""
import json
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Engine

from .leitura_sql import LeitorSQL
from .modelos import Pendencia
from .preparo_crm import Trabalho


def explicar(pendencias: list[Pendencia]) -> str:
    """Texto da tela (até 300 caracteres), divergências primeiro; a lista inteira vai à parte."""
    ordem = sorted(pendencias, key=lambda p: p.codigo != "documento_divergente")
    itens = [f"{p.codigo} ({p.campo})" for p in ordem]
    frase = "Pendências: " + "; ".join(itens)
    cabem = len(itens)
    while len(frase) > 300:
        cabem -= 1
        frase = f"Pendências: {'; '.join(itens[:cabem])}; e mais {len(itens) - cabem}"
    return frase


class RuntimeSchmid:
    def __init__(
        self, engine: Engine, *, base: Any = None,
        resolver: Callable[[str], Path] | None = None, max_bytes: int = 20 * 1024 * 1024,
    ) -> None:
        self.engine = engine
        self.base = base if base is not None else import_module("app.robos.excelsior")
        self.resolver = resolver or import_module("app.publico.documentos").caminho_da_chave
        self.leitor = LeitorSQL(engine)
        self.max_bytes = max_bytes

    def reivindicar(self) -> Trabalho | None:
        dono = uuid4()
        item = self.base.reivindicar(self.engine, dono, seguradora="zurich")
        if item is None:
            return None
        return Trabalho(id=item.id, tenant_id=item.tenant_id, par_id=item.par_id, dono=dono)

    def canario_falhou(self, trabalho: Trabalho) -> bool:
        """Só a falha de regra bloqueia: o preparo documental não usa o site da Zurich."""
        with self.engine.connect() as conn:
            return bool(conn.execute(text(
                "SELECT coalesce((SELECT NOT fixtures_ok FROM robo_canario_execucoes "
                "WHERE tenant_id=:t AND seguradora='zurich' "
                "ORDER BY executado_em DESC, id DESC LIMIT 1), false)"
            ), {"t": trabalho.tenant_id}).scalar_one())

    def ler(self, trabalho: Trabalho) -> tuple[dict[str, Any], str]:
        return self.leitor.ler(trabalho.tenant_id, trabalho.par_id)

    def versao(self, trabalho: Trabalho) -> str:
        return self.leitor.versao(trabalho.tenant_id, trabalho.par_id)

    def baixar(self, tenant: UUID, pedido: UUID, documento: UUID) -> bytes:
        with self.engine.connect() as conn:
            meta = conn.execute(text(
                "SELECT storage_chave, tamanho FROM pedido_documentos "
                "WHERE tenant_id=:t AND pedido_id=:p AND id=:d AND situacao='ok'"
            ), {"t": tenant, "p": pedido, "d": documento}).mappings().one_or_none()
        if meta is None:
            raise ValueError("documento_nao_autorizado")
        tamanho = int(meta["tamanho"])
        if not 0 < tamanho <= self.max_bytes:
            raise ValueError("tamanho_documento_invalido")
        caminho = self.resolver(str(meta["storage_chave"]))
        if caminho.stat().st_size != tamanho:
            raise ValueError("tamanho_documento_invalido")
        with caminho.open("rb") as arquivo:
            dados = arquivo.read(tamanho + 1)
        if len(dados) != tamanho:
            raise ValueError("tamanho_documento_invalido")
        return dados

    def concluir(
        self, trabalho: Trabalho, situacao: str, motivo: str | None,
        previa: list[dict[str, Any]] | None, hash_: str | None, config_versao: int | None,
        pendencias: list[Pendencia],
    ) -> bool:
        diagnostico = {
            "causa": "dado_invalido",
            "explicacao_pt": explicar(pendencias),
            "seletor_sugerido": None, "confianca": 1,
            "pendencias": [p.model_dump() for p in pendencias],
        } if pendencias else None
        # Persistir antes da conclusão: se o banco falhar, a execução continua recuperável.
        with self.engine.begin() as conn:
            gravado = conn.execute(text(
                "UPDATE robo_execucoes SET diagnostico=CAST(:diag AS jsonb) "
                "WHERE id=:id AND tenant_id=:t AND par_id=:p AND trava_dono=:d "
                "AND situacao='rodando' RETURNING id"
            ), {"diag": json.dumps(diagnostico) if diagnostico else None,
                "id": trabalho.id, "t": trabalho.tenant_id,
                "p": trabalho.par_id, "d": trabalho.dono}).first()
        if gravado is None:
            return False
        item = self.base.Execucao(trabalho.id, trabalho.tenant_id, trabalho.par_id)
        return bool(self.base.concluir(
            self.engine, item, trabalho.dono, situacao, motivo, previa,
            bytes.fromhex(hash_) if hash_ else None, config_versao,
        ))

