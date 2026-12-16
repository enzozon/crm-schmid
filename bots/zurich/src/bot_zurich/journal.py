"""Journal durável compartilhado; usa o mesmo conceito de lease dos bots do CRM."""
import time
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Column,
    Float,
    MetaData,
    String,
    Table,
    and_,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from .modelos import Cadastro

metadata = MetaData()
execucoes = Table(
    "zurich_execucoes", metadata,
    Column("chave", String(120), primary_key=True),
    Column("tenant_id", String(36), nullable=False),
    Column("par_id", String(36), nullable=False),
    Column("fingerprint", String(64), nullable=False),
    Column("token", String(36)),
    Column("ate", Float),
    Column("operacoes", JSON, nullable=False),
)


class Journal:
    def __init__(self, engine: Engine) -> None:
        if engine.dialect.name not in {"sqlite", "postgresql"}:
            raise ValueError("dialeto_nao_suportado")
        self.engine = engine

    def criar_schema(self) -> None:
        """Desenvolvimento; produção aplica schema em migração com papel restrito."""
        metadata.create_all(self.engine)

    def reservar(self, c: Cadastro, hash_: str, *, agora: float | None = None) -> str:
        agora = time.time() if agora is None else agora
        token = str(uuid4())
        construtor = pg_insert if self.engine.dialect.name == "postgresql" else sqlite_insert
        stmt = construtor(execucoes).values(
            chave=c.chave, tenant_id=str(c.tenant_id), par_id=str(c.par_id),
            fingerprint=hash_, operacoes={},
        ).on_conflict_do_nothing(index_elements=["chave"])
        with self.engine.begin() as conn:
            conn.execute(stmt)
            estado = conn.execute(
                select(execucoes).where(execucoes.c.chave == c.chave)
            ).mappings().one()
            if estado["par_id"] != str(c.par_id) or estado["fingerprint"] != hash_:
                return "dados_mudaram"
            adquirido = conn.execute(
                update(execucoes).where(
                    execucoes.c.chave == c.chave,
                    or_(execucoes.c.token.is_(None), execucoes.c.ate < agora),
                ).values(token=token, ate=agora + 300).returning(execucoes.c.chave)
            ).first()
        return token if adquirido else "ocupado"

    def estado(self, chave: str) -> dict[str, Any]:
        with self.engine.connect() as conn:
            return dict(conn.execute(
                select(execucoes.c.operacoes).where(execucoes.c.chave == chave)
            ).scalar_one())

    def enviado(self, c: Cadastro, hash_: str) -> str | None:
        with self.engine.connect() as conn:
            linha = conn.execute(select(execucoes.c.operacoes).where(
                execucoes.c.chave == c.chave, execucoes.c.par_id == str(c.par_id),
                execucoes.c.fingerprint == hash_,
            )).first()
        if linha:
            ops = linha[0]
            if ops.get("enviar", {}).get("status") == "confirmado":
                return str(ops["criar"]["resultado"])
        return None

    def _gravar(
        self, chave: str, token: str, operacao: str, valor: dict[str, str],
        agora: float | None = None,
    ) -> None:
        agora = time.time() if agora is None else agora
        # O UPDATE reserva/renova a linha antes de ler o JSON, serializando escritores.
        with self.engine.begin() as conn:
            filtro = and_(
                execucoes.c.chave == chave, execucoes.c.token == token, execucoes.c.ate >= agora,
            )
            linha = conn.execute(
                update(execucoes).where(filtro).values(ate=agora + 300)
                .returning(execucoes.c.operacoes)
            ).first()
            if linha is None:
                raise ValueError("lease_perdida")
            ops = dict(linha[0])
            anterior = ops.get(operacao)
            if valor["status"] == "pendente" and anterior:
                raise ValueError("operacao_ja_iniciada")
            if valor["status"] == "confirmado" and (
                not anterior or anterior["status"] != "pendente"
            ):
                raise ValueError("intencao_ausente")
            ops[operacao] = valor
            conn.execute(update(execucoes).where(filtro).values(operacoes=ops))

    def intencao(
        self, chave: str, token: str, operacao: str, *, agora: float | None = None,
    ) -> None:
        self._gravar(chave, token, operacao, {"status": "pendente"}, agora)

    def confirmar(self, chave: str, token: str, operacao: str, resultado: str) -> None:
        if not resultado:
            raise ValueError("confirmacao_vazia")
        self._gravar(chave, token, operacao, {"status": "confirmado", "resultado": resultado})

    def liberar(self, chave: str, token: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(update(execucoes).where(
                execucoes.c.chave == chave, execucoes.c.token == token,
            ).values(token=None, ate=None))

    def reconciliar(
        self, chave: str, token: str, operacao: str, resultado: str, evidencia: str,
    ) -> None:
        """Somente após confirmação externa; chamador autentica operador e audita referência."""
        if not evidencia.strip() or not resultado.strip():
            raise ValueError("evidencia_necessaria")
        self._gravar(chave, token, operacao, {
            "status": "confirmado", "resultado": resultado, "evidencia": evidencia,
        })

