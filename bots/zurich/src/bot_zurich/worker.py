"""Orquestração: intenção antes de efeitos; nenhum timeout produz reenvio cego."""
import hashlib
import json
from collections.abc import Callable
from datetime import date
from typing import Protocol

from .journal import Journal
from .modelos import Cadastro, Documento, Pendencia, Resultado
from .validacao import validar


class Portal(Protocol):
    def abrir(self, cadastro: Cadastro, protocolo: str | None) -> None: ...
    def criar(self, cadastro: Cadastro) -> str: ...
    def preencher(self, cadastro: Cadastro, protocolo: str) -> None: ...
    def anexar(self, documento: Documento, protocolo: str) -> None: ...
    def enviar(self, cadastro: Cadastro, protocolo: str) -> bool: ...


def fingerprint(c: Cadastro, docs: list[Documento]) -> str:
    dados = {
        "cadastro": c.model_dump(mode="json"),
        "documentos": sorted([
            d.model_dump(mode="json", exclude={"conteudo"}) for d in docs
        ], key=lambda d: d["id"]),
    }
    return hashlib.sha256(json.dumps(
        dados, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
    ).encode()).hexdigest()


def executar(
    c: Cadastro, docs: list[Documento], portal: Portal, journal: Journal, hoje: date,
    *, autorizado: bool = False, versao_atual: Callable[[], str] | None = None,
) -> Resultado:
    if not autorizado:
        return Resultado(situacao="pendente", pendencias=[
            Pendencia(codigo="sem_autorizacao", campo="politica_automatica"),
        ])
    hash_ = fingerprint(c, docs)
    enviado = journal.enviado(c, hash_)
    if enviado:
        return Resultado(situacao="enviado", protocolo=enviado)
    pendencias = validar(c, docs, hoje)
    if pendencias:
        return Resultado(situacao="pendente", pendencias=pendencias)
    token = journal.reservar(c, hash_)
    if token in {"ocupado", "dados_mudaram"}:
        return Resultado(situacao=token)  # type: ignore[arg-type]
    protocolo = None
    try:
        ops = journal.estado(c.chave)
        if "criar" in ops:
            protocolo = ops["criar"].get("resultado")
        if any(op["status"] == "pendente" for op in ops.values()):
            return Resultado(situacao="reconciliar", protocolo=protocolo)
        if "enviar" in ops:
            return Resultado(situacao="enviado", protocolo=protocolo)
        if versao_atual is not None and versao_atual() != c.versao:
            return Resultado(situacao="dados_mudaram")
        portal.abrir(c, protocolo)

        def efeito(nome: str, acao: Callable[[], str]) -> str:
            if nome in ops:
                return str(ops[nome]["resultado"])
            if versao_atual is not None and versao_atual() != c.versao:
                raise ValueError("dados_mudaram")
            journal.intencao(c.chave, token, nome)
            resultado = acao()
            journal.confirmar(c.chave, token, nome, resultado)
            return resultado

        protocolo = efeito("criar", lambda: portal.criar(c))
        def preencher() -> str:
            portal.preencher(c, protocolo)
            return "ok"

        efeito("dados", preencher)
        for documento in sorted(docs, key=lambda d: d.tipo):
            def anexar(d: Documento = documento) -> str:
                portal.anexar(d, protocolo)
                return "ok"

            efeito(f"anexo:{documento.tipo}", anexar)
        # Uma confirmação de criar ou preencher nunca confirma o envio final.
        def enviar() -> str:
            if not portal.enviar(c, protocolo):
                raise ValueError("envio_sem_confirmacao")
            return "enviado"
        efeito("enviar", enviar)
        return Resultado(situacao="enviado", protocolo=protocolo)
    except Exception:
        # Nunca expor mensagem de navegador/SDK: pode carregar dados pessoais.
        return Resultado(situacao="reconciliar", protocolo=protocolo)
    finally:
        journal.liberar(c.chave, token)

