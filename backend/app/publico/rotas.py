"""Rotas públicas do portal (spec 017e): só as publico_* pelo crm_publico, sem sessão.

Chega pelo host hero-api (Caddy encaminha só /api/publico/*). CORS restrito à origem do portal,
sem credenciais (no main). Nenhuma resposta ecoa dado enviado.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.corretores.schemas import cnpj_valido
from app.publico import cnpj as consulta_cnpj
from app.publico.config import get_publico_settings
from app.publico.db import sessao_publico
from app.publico.seguranca import Limite, exigir, ip_publico, validar_turnstile

CORPO_MAXIMO = 2048  # aplicado no main, antes do parser (CorpoPequenoNoPublico)
MINUTO = 60.0

LIMITES = {
    "cnpj_ip": Limite(10, MINUTO),
    "cnpj_cnpj": Limite(5, MINUTO),
    "cnpj_global": Limite(60, MINUTO),
    "requisitos_ip": Limite(60, MINUTO),
    "eventos_ip": Limite(30, MINUTO),
    "eventos_global": Limite(600, MINUTO),
}


def _origem_do_portal(request: Request) -> None:
    """POST só com Origin exata do portal (o CSRF do CRM não vale aqui)."""
    origem = get_publico_settings().origem
    if request.method == "POST" and (not origem or request.headers.get("origin") != origem):
        raise HTTPException(403, detail="Requisição recusada")


router = APIRouter(
    prefix="/publico",
    tags=["publico"],
    dependencies=[Depends(_origem_do_portal)],
    responses={429: {}, 503: {}},
)
SessaoPublico = Annotated[Session, Depends(sessao_publico)]


@contextmanager
def erros_publico() -> Iterator[None]:
    """P0001 pedido_invalido: DETAIL é o nome do campo (nunca o valor); 'portal' = sem tenant."""
    try:
        yield
    except DBAPIError as erro:
        estado = getattr(erro.orig, "sqlstate", None)
        diag = getattr(erro.orig, "diag", None)
        campo = getattr(diag, "message_detail", None)
        if estado == "P0001" and campo == "portal":
            raise HTTPException(503, detail="portal_indisponivel") from None
        if estado == "P0001" and campo:
            raise HTTPException(422, detail={"campo": campo}) from None
        if estado and estado.startswith("40"):
            raise HTTPException(503, detail="repetir", headers={"Retry-After": "1"}) from None
        raise


@router.get("/cnpj/{cnpj}", responses={403: {}, 422: {}})
async def autopreencher(
    request: Request, cnpj: Annotated[str, Path(pattern=r"^\d{14}$")]
) -> consulta_cnpj.CnpjSaida:
    ip = ip_publico(request)
    exigir(LIMITES["cnpj_ip"], ip)
    if not cnpj_valido(cnpj):
        raise HTTPException(422, detail={"campo": "cnpj"})
    await run_in_threadpool(validar_turnstile, request, "cnpj", ip)
    exigir(
        LIMITES["cnpj_global"], "*"
    )  # depois do captcha: pedido sem token não gasta a cota de todos
    exigir(LIMITES["cnpj_cnpj"], cnpj)
    saida = await run_in_threadpool(consulta_cnpj.consultar, cnpj)
    if saida is None:
        raise HTTPException(503, detail="ocupado", headers={"Retry-After": "5"})
    return saida


class Requisito(BaseModel):
    seguradora: str
    nome: str
    requisitos: dict[str, object]
    versao: int


@router.get("/requisitos")
def requisitos(
    request: Request,
    db: SessaoPublico,
    seguradoras: Annotated[str | None, Query(max_length=400, pattern=r"^[a-z0-9_,-]*$")] = None,
) -> list[Requisito]:
    """Seguradoras habilitadas no tenant do portal e seus requisitos (sem valores fixos).
    Lista vazia = portal sem tenant ou sem seguradora configurada: 503."""
    exigir(LIMITES["requisitos_ip"], ip_publico(request))
    filtro = {s for s in (seguradoras or "").split(",") if s}
    with erros_publico():
        linhas = db.execute(text("SELECT * FROM publico_requisitos()")).mappings().all()
    if not linhas:
        raise HTTPException(503, detail="portal_indisponivel")
    return [Requisito(**r) for r in linhas if not filtro or r["seguradora"] in filtro]


UTM_CONHECIDOS = frozenset(
    {"instagram", "google", "facebook", "whatsapp", "linkedin", "email", "direto"}
)


class Evento(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tipo: Literal["abriu_landing", "comecou_cadastro", "enviou_cadastro"]
    # fora da lista vira "outro" (como no SQL): nada parecido com telefone ou CPF é gravado
    utm_source: str | None = None

    @field_validator("utm_source")
    @classmethod
    def _utm(cls, valor: str | None) -> str | None:
        return valor if valor is None or valor in UTM_CONHECIDOS else "outro"


@router.post("/eventos", status_code=204, responses={403: {}, 413: {}, 422: {}})
def registrar_evento(request: Request, db: SessaoPublico, evento: Evento) -> None:
    """Contagem agregada por dia; sem IP nem dado pessoal. Só limite, sem Turnstile."""
    exigir(LIMITES["eventos_ip"], ip_publico(request))
    exigir(LIMITES["eventos_global"], "*")
    with erros_publico():
        db.execute(
            text("SELECT publico_evento(:t, :u)"), {"t": evento.tipo, "u": evento.utm_source}
        )
