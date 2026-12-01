import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.auth.rotas import router as auth_router
from app.corretores.rotas import router as corretores_router
from app.db import conferir_papeis
from app.producao.rotas import router as producao_router
from app.settings import get_settings
from app.usuarios.rotas import router as usuarios_router
from app.usuarios.rotas import router_responsaveis


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Não aceita tráfego sem os dois papéis certos (crm_app e crm_auth, spec 009)."""
    settings = get_settings()
    conferir_papeis(settings.database_url, settings.auth_database_url)
    yield


app = FastAPI(title="CRM Schmid API", lifespan=lifespan)


def sem_query_string(registro: logging.LogRecord) -> bool:
    """Log de acesso sem `?…`: a busca leva CPF/CNPJ (args: cliente, método, caminho…).
    Registro já formatado (sem args): corta a query string dentro da própria mensagem."""
    args = registro.args
    if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
        registro.args = (*args[:2], args[2].split("?", 1)[0], *args[3:])
    elif not args and isinstance(registro.msg, str):
        registro.msg = re.sub(r"\?[^\s\"]*", "", registro.msg)
    return True


logging.getLogger("uvicorn.access").addFilter(sem_query_string)

METODOS_SEGUROS = {"GET", "HEAD", "OPTIONS"}


@app.exception_handler(RequestValidationError)
async def validacao_sem_eco(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 sem o valor enviado (senhas, tokens): remove input/ctx/url de cada erro.
    Campo extra: a chave é do cliente (pode ser um CPF), então vira `campo_desconhecido`."""
    erros = []
    for erro in exc.errors():
        limpo = {k: v for k, v in erro.items() if k not in ("input", "ctx", "url")}
        if erro.get("type") == "extra_forbidden":
            limpo["loc"] = (*erro["loc"][:-1], "campo_desconhecido")
        erros.append(limpo)
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(erros)})


@app.exception_handler(PoolTimeoutError)
async def pool_esgotado(_request: Request, _exc: PoolTimeoutError) -> JSONResponse:
    """Pool de conexões esgotado (ex.: rajada de logins no pool de 3 de crm_auth)."""
    return JSONResponse(
        {"detail": "Serviço ocupado; tente de novo"}, status_code=503, headers={"Retry-After": "5"}
    )


@app.middleware("http")
async def csrf_e_cabecalhos(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """CSRF em todo método não seguro (inclusive login/aceite): Origin exata + X-Requested-With."""
    if request.method not in METODOS_SEGUROS:
        origem = get_settings().frontend_origin
        if (
            not origem
            or request.headers.get("origin") != origem
            or request.headers.get("x-requested-with") != "crm"
        ):
            resposta: Response = JSONResponse({"detail": "Requisição recusada"}, status_code=403)
        else:
            resposta = await call_next(request)
    else:
        resposta = await call_next(request)
    resposta.headers["Cache-Control"] = "no-store"
    resposta.headers["Referrer-Policy"] = "no-referrer"
    return resposta


# Por último = mais externo: o preflight e as respostas 403 do CSRF levam os cabeçalhos CORS.
_origem = get_settings().frontend_origin
app.add_middleware(
    CORSMiddleware,
    allow_origins=[_origem] if _origem else [],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-Requested-With"],
    expose_headers=["Retry-After", "Content-Disposition"],
)

app.include_router(auth_router)
app.include_router(router_responsaveis)
app.include_router(usuarios_router)
app.include_router(corretores_router)
app.include_router(producao_router)


class HealthOut(BaseModel):
    status: str


@app.get("/health", response_model=HealthOut)
async def health() -> HealthOut:
    return HealthOut(status="ok")
