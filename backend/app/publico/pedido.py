"""Pedido do portal (spec 017f, F2b2): entrada, união dos requisitos (regra 6) e link "completar".

O banco (publico_criar_pedido / publico_completar_pedido) valida tudo de novo; aqui ficam os
limites de tamanho, a obrigatoriedade pela matriz da seguradora e o D7 (ISS só com Simples).
"""

import hashlib
import secrets
from collections.abc import Iterable, Mapping
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Texto = Annotated[str, StringConstraints(max_length=200)]
Codigo = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]{1,40}$")]
Opcao = Annotated[str, StringConstraints(max_length=100)]
# token_urlsafe(32): 256 bits em 43 caracteres base64url
TokenCompletar = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]


class Fechado(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Bancario(Fechado):
    """Só conta bancária: o PIX deixou de ser aceito (chave pix_* cai em `extra=forbid` → 422).
    Pedidos antigos com PIX continuam legíveis no CRM (o banco não mudou)."""

    banco_codigo: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10)
    ]
    agencia: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
    conta: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
    digito: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5)]


class Aceite(Fechado):
    termo_versao: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    itens: Annotated[list[Annotated[str, StringConstraints(max_length=40)]], Field(max_length=10)]
    texto_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    seguradoras_ciencia: Annotated[list[Codigo], Field(max_length=30)]


class PedidoEntrada(Fechado):
    cnpj: Annotated[str, StringConstraints(pattern=r"^\d{14}$")]
    razao_social: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    susep: Texto | None = None
    cep: Texto | None = None
    logradouro: Texto | None = None
    numero: Texto | None = None
    complemento: Texto | None = None
    bairro: Texto | None = None
    cidade: Texto | None = None
    uf: Texto | None = None
    contato_nome: Texto | None = None
    email: Texto | None = None
    telefone: Texto | None = None
    whatsapp: Texto | None = None
    inscricao_municipal: Texto | None = None
    multicalculo: Annotated[list[Opcao], Field(max_length=20)] = []
    foco: Annotated[list[Opcao], Field(max_length=20)] = []
    producao_ano: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    simples: bool | None = None
    aliquota_iss: Annotated[float, Field(ge=0.01, le=5, allow_inf_nan=False)] | None = None
    autopreenchimento_falhou: bool = False
    seguradoras: Annotated[list[Codigo], Field(min_length=1, max_length=30)]
    bancario: Bancario
    aceite: Aceite
    # spec 020, regra 7: string livre; token corrompido não pode falhar o pedido
    rascunho_token: str | None = None


class PedidoCriado(BaseModel):
    """Sempre o mesmo formato, com ou sem duplicado (regra 4). O token só sai aqui (D8)."""

    protocolo: str
    token: str


class CompletarLer(Fechado):
    token: TokenCompletar


class CompletarEntrada(Fechado):
    token: TokenCompletar
    seguradoras: Annotated[list[Codigo], Field(min_length=1, max_length=30)]
    aceite: Aceite


class DocumentoExigido(BaseModel):
    tipo: str
    max: int


class CompletarValido(BaseModel):
    """Validade do link e documentos exigidos pelo pedido (regra 5)."""

    expira_em: str
    documentos: list[DocumentoExigido]


# campos da matriz `requisitos.campos` que o formulário conhece; nome fora daqui é ignorado
CAMPOS_EXIGIVEIS = frozenset(
    {
        "susep", "cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf",
        "contato_nome", "email", "telefone", "whatsapp", "inscricao_municipal", "multicalculo",
        "foco", "producao_ano", "simples", "aliquota_iss",
    }
)  # fmt: skip


# a inscrição municipal serve de comprovante de endereço: o requisito da configuração é ignorado
DOCUMENTOS_REMOVIDOS = frozenset({"comprovante_endereco"})


def uniao(
    linhas: Iterable[Mapping[str, Any]], escolhidas: Iterable[str]
) -> tuple[list[str], list[dict[str, Any]]]:
    """Regra 6: união dos campos e documentos das seguradoras escolhidas. Em conflito vale o
    mais exigente: campo exigido por uma é exigido; documento fica com o maior `max`."""
    escolhidas = set(escolhidas)
    campos: set[str] = set()
    documentos: dict[str, int] = {}
    for linha in linhas:
        if linha["seguradora"] not in escolhidas:
            continue
        req = linha["requisitos"] if isinstance(linha["requisitos"], dict) else {}
        campos.update(c for c in req.get("campos") or [] if c in CAMPOS_EXIGIVEIS)
        for doc in req.get("documentos") or []:
            tipo, maximo = (doc, 1) if isinstance(doc, str) else (doc.get("tipo"), doc.get("max"))
            if isinstance(tipo, str) and tipo and tipo not in DOCUMENTOS_REMOVIDOS:
                maximo = maximo if isinstance(maximo, int) and maximo > 0 else 1
                documentos[tipo] = max(documentos.get(tipo, 0), maximo)
    return sorted(campos), [{"tipo": t, "max": m} for t, m in sorted(documentos.items())]


def _vazio(valor: object) -> bool:
    return valor is None or valor == [] or (isinstance(valor, str) and not valor.strip())


def campo_invalido(pedido: PedidoEntrada, campos: Iterable[str]) -> str | None:
    """Primeiro campo exigido e vazio (regra 6) ou ISS sem Simples (D7); None = ok."""
    if pedido.aliquota_iss is not None and pedido.simples is not True:
        return "aliquota_iss"
    for campo in sorted(campos):
        if campo == "aliquota_iss" and pedido.simples is not True:
            continue  # D7: ISS só é pedido quando Simples = sim
        if _vazio(getattr(pedido, campo)):
            return campo
    return None


def novo_token() -> tuple[str, bytes]:
    """(token para o corretor, hash guardado no banco). O token nunca é gravado nem logado."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()
