"""Logs em JSON de uma linha, com request id e mascaramento de dados pessoais (spec 012).

Um único handler na raiz (API, CLI e alembic): formata e mascara no `JsonMascarado` e
descarta payload das origens ruidosas no `FiltroOrigem`, mesmo com `LOG_LEVEL=DEBUG`.
"""

import json
import logging
import os
import re
import sys
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from types import TracebackType
from typing import Any
from urllib.parse import unquote

from app.corretores.schemas import cpf_valido

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

OMITIDO = "[omitido]"
FALHA = "[log omitido: falha no mascaramento]"
# Origens que logam URL, SQL, parâmetros ou linhas de resultado abaixo de WARNING.
ORIGENS_RUIDOSAS = ("sqlalchemy.engine", "sqlalchemy.pool", "httpx", "httpcore")

_SEGREDO = re.compile(r"senha|password|token|secret|segredo|authorization|cookie|crm_sessao")
_NOME = frozenset(
    {
        "nome",
        "nome_segurado",
        "segurado",
        "segurado_nome",
        "cliente",
        "conta",
        "agencia",
        "digito",
        "pix_chave",
        # spec 026: documento e nascimento do sócio
        "rg",
        "rg_orgao",
        "rg_uf",
        "rg_emissao",
        "nascimento",
    }
)
_TELEFONE = frozenset({"telefone", "celular", "fone", "whatsapp", "telefone_fixo"})
_DOCUMENTO = frozenset({"cpf", "cnpj", "documento", "cpf_cnpj", "documento_corretor"})
_SEM_MASCARA = frozenset({"apolice", "numero_apolice", "proposta"})  # não é dado pessoal
_NUMERICOS_OPERACIONAIS = frozenset({"status", "duracao_ms"})

_QUERY = re.compile(r"(?<=[\w/%.\-])\?[^\s\"'<>]+")
_CHAVE_VALOR = re.compile(
    r"(?i)\b([\w-]*(?:senha|password|token|secret|segredo|authorization|cookie|crm_sessao)[\w-]*)"
    r"([\"']?[^\S\r\n]*[:=][^\S\r\n]*)(?:"
    r'("(?:\\.|[^"\\\r\n])*")|'
    r"('(?:\\.|[^'\\\r\n])*')|"
    r"[^\r\n]+)"
)
_BEARER = re.compile(r"(?i)\bBearer[^\S\r\n]+[^\r\n]+")
_EMAIL = re.compile(r"(?<![\w.+-])([\w.+-])[\w.+-]*@([\w-])[\w.-]*?(\.[A-Za-z]{2,})(?![\w.-])")
_CNPJ = re.compile(r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?(\d{2})(?!\d)")
_CPF = re.compile(r"(?<!\d)\d{3}[.\s]?\d{3}[.\s]?\d{3}[-\s]?(\d{2})(?!\d)")
_TELEFONE_FMT = re.compile(
    r"(?:\+\s?55[\s-]?)?\(\d{2}\)\s?9?\d{4}[\s-]?(\d{4})(?!\d)|"
    r"(?<!\d)(?:\+\s?55[\s-]?)?\d{2}[\s-]9?\d{4}[\s-](\d{4})(?!\d)"
)
_DIGITOS = re.compile(r"(?<![\d*])\+?\d{10,14}(?!\d)")


def _cpf(final: str) -> str:
    return f"***.***.***-{final}"


def _cnpj(final: str) -> str:
    return f"**.***.***/****-{final}"


def _fone(final: str) -> str:
    return f"(**) *****-{final}"


def _parece_fone(d: str) -> bool:
    """DDD válido e assinante fixo (2–5) ou móvel (9 + 8 dígitos)."""
    if len(d) == 11:
        return d[0] != "0" and d[1] != "0" and d[2] == "9"
    return len(d) == 10 and d[0] != "0" and d[1] != "0" and d[2] in "2345"


def _digitos(m: re.Match[str]) -> str:
    """Sequência pura de dígitos: ambígua, decide pelo tamanho e pela validade."""
    bruto = m.group(0)
    d = bruto.lstrip("+")
    if len(d) in (12, 13) and d.startswith("55") and _parece_fone(d[2:]):
        return _fone(d[-4:])
    if len(d) == 14:
        return _cnpj(d[-2:])
    if len(d) == 11 and cpf_valido(d):
        return _cpf(d[-2:])
    if _parece_fone(d):
        return _fone(d[-4:])
    return bruto  # ex.: número de apólice ou proposta


def _mascarar_segredo(m: re.Match[str]) -> str:
    valor_entre_aspas = m.group(3) or m.group(4)
    aspas = valor_entre_aspas[0] if valor_entre_aspas else ""
    return f"{m.group(1)}{m.group(2)}{aspas}{OMITIDO}{aspas}"


def mascarar(texto: str) -> str:
    """Ordem: decodifica %xx, corta query, segredos, e-mail, documentos pontuados, telefone
    formatado e, por último, sequências puras de dígitos (ambíguas)."""
    texto = _QUERY.sub("", texto)  # antes de decodificar: %20 na query viraria delimitador
    if "%" in texto:
        texto = unquote(texto)
        texto = _QUERY.sub("", texto)  # %3F decodificado vira "?"
    texto = _CHAVE_VALOR.sub(_mascarar_segredo, texto)
    texto = _BEARER.sub(f"Bearer {OMITIDO}", texto)
    texto = _EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}***{m.group(3)}", texto)
    texto = _CNPJ.sub(
        lambda m: _cnpj(m.group(1)) if not m.group(0).isdigit() else m.group(0), texto
    )
    texto = _CPF.sub(lambda m: _cpf(m.group(1)) if not m.group(0).isdigit() else m.group(0), texto)
    texto = _TELEFONE_FMT.sub(lambda m: _fone(m.group(1) or m.group(2)), texto)
    return _DIGITOS.sub(_digitos, texto)


def mascarar_valor(valor: Any, chave: str | None = None) -> Any:
    """Valor de `extra`/args com o contexto da chave; objetos viram repr mascarado."""
    if chave is not None:
        k = chave.lower()
        if _SEGREDO.search(k) or k in _NOME:
            return OMITIDO
        if k in _SEM_MASCARA and isinstance(valor, str | int):
            return str(valor)
        if k in _NUMERICOS_OPERACIONAIS and isinstance(valor, int | float):
            return valor
        if k in _TELEFONE | _DOCUMENTO and valor is not None:
            d = re.sub(r"\D", "", str(valor))
            if k in _TELEFONE:
                return _fone(d[-4:])
            return _cnpj(d[-2:]) if len(d) == 14 else _cpf(d[-2:])
    if isinstance(valor, int) and not isinstance(valor, bool):
        texto = str(valor)
        mascarado = _DIGITOS.sub(_digitos, texto)
        return valor if mascarado == texto else mascarado
    if valor is None or isinstance(valor, bool | float):
        return valor
    if isinstance(valor, str):
        return mascarar(valor)
    if isinstance(valor, dict):
        saida = {}
        for chave_dict, item in valor.items():
            k = str(chave_dict)
            saida[mascarar(k)] = mascarar_valor(item, k)
        return saida
    if isinstance(valor, list | tuple | set | frozenset):
        return [mascarar_valor(v) for v in valor]
    return mascarar(repr(valor))


def _argumento(valor: Any, chave: str | None = None) -> Any:
    """Sanitiza argumentos antes da interpolação e serializa contêineres em JSON."""
    mascarado = mascarar_valor(valor, chave)
    if isinstance(mascarado, dict | list):
        return json.dumps(mascarado, ensure_ascii=False)
    return mascarado


def excecao_segura(
    exc_info: tuple[type[BaseException], BaseException, TracebackType | None]
    | tuple[None, None, None],
) -> str | None:
    """Classe, SQLSTATE e frames (arquivo:linha em função) da cadeia; nunca a mensagem, o SQL,
    o DETAIL do driver nem variáveis locais."""
    exc = exc_info[1]
    partes: list[str] = []
    vistos: set[int] = set()
    while exc is not None and id(exc) not in vistos:
        vistos.add(id(exc))
        tipo = type(exc).__qualname__
        orig = getattr(exc, "orig", None)
        sqlstate = getattr(orig, "sqlstate", None) or getattr(exc, "sqlstate", None)
        frames = [
            f"  {f.filename}:{f.lineno} em {f.name}"
            for f in traceback.extract_tb(exc.__traceback__)
        ]
        partes.append(
            "\n".join([f"{tipo}" + (f" [SQLSTATE {sqlstate}]" if sqlstate else ""), *frames])
        )
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return "\nCausada por: ".join(partes) if partes else None


_PADRAO = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "taskName"}


class JsonMascarado(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        request_id = getattr(record, "request_id", None) or request_id_var.get()
        try:
            msg = str(record.msg)
            if record.args:
                if isinstance(record.args, dict):
                    msg = msg % {k: _argumento(v, str(k)) for k, v in record.args.items()}
                else:
                    msg = msg % tuple(_argumento(a) for a in record.args)
            saida: dict[str, Any] = {
                "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
                "nivel": record.levelname,
                "logger": record.name,
                "msg": mascarar(msg),
                "request_id": request_id,
            }
            for chave, valor in record.__dict__.items():
                if chave not in _PADRAO and chave != "request_id" and chave not in saida:
                    saida.setdefault(mascarar(chave), mascarar_valor(valor, chave))
            if record.exc_info:
                saida["excecao"] = excecao_segura(record.exc_info)
            if record.stack_info:
                saida["pilha"] = mascarar(record.stack_info)
            return json.dumps(saida, ensure_ascii=False, default=str)
        except Exception:
            return json.dumps(
                {
                    "ts": datetime.now(UTC).isoformat(),
                    "nivel": record.levelname,
                    "logger": record.name,
                    "msg": FALHA,
                    "request_id": request_id,
                }
            )


class FiltroOrigem(logging.Filter):
    """Payload de SQLAlchemy/httpx/httpcore abaixo de WARNING nunca sai, nem com DEBUG."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.WARNING or not record.name.startswith(ORIGENS_RUIDOSAS)


def nivel_do_ambiente(app_env: str) -> str:
    return os.environ.get("LOG_LEVEL", "").upper() or (
        "DEBUG" if app_env == "development" else "INFO"
    )


def configurar_logs(app_env: str, stream: Any = None) -> logging.Handler:
    """Idempotente: troca o handler JSON da raiz e reencaminha os loggers do uvicorn para ela.
    O acesso é emitido pelo middleware da API (`app.acesso`), não pelo `uvicorn.access`."""
    raiz = logging.getLogger()
    for antigo in [h for h in raiz.handlers if getattr(h, "crm_json", False)]:
        raiz.removeHandler(antigo)
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.crm_json = True  # type: ignore[attr-defined]
    handler.setFormatter(JsonMascarado())
    handler.addFilter(FiltroOrigem())
    raiz.addHandler(handler)
    raiz.setLevel(nivel_do_ambiente(app_env))
    for nome in ORIGENS_RUIDOSAS:
        logging.getLogger(nome).setLevel(logging.WARNING)
    for nome in ("uvicorn", "uvicorn.error", "uvicorn.access", "alembic"):
        alvo = logging.getLogger(nome)
        alvo.handlers.clear()
        alvo.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
    return handler
