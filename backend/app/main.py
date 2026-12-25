import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from functools import cache
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.alertas.rotas import router as alertas_router
from app.auth.deps import papel_da_sessao, token_do_cookie
from app.auth.mfa import validar_config as validar_chaveiro_totp
from app.auth.rotas import router as auth_router
from app.auth.rotas_2fa import router as auth_2fa_router
from app.base_corretores.rotas import router as base_corretores_router
from app.cadastros.rotas import router as cadastros_router
from app.corretores.rotas import router as corretores_router
from app.db import conferir_papeis
from app.justos.cancelamentos_rotas import router as justos_cancelamentos_router
from app.justos.configuracao import router as justos_coleta_router
from app.justos.corretoras_rotas import router as justos_corretoras_router
from app.justos.cotacoes_rotas import router as justos_cotacoes_router
from app.justos.rotas import router as justos_renda_router
from app.logs import configurar_logs, mascarar, request_id_var
from app.metas.api import router as metas_vendas_router
from app.metas.ponto import router as ponto_router
from app.metas.rotas import router as metas_router
from app.painel.rotas import router as painel_router
from app.portal.rotas import router as portal_router
from app.producao.rotas import router as producao_router
from app.publico.config import get_publico_settings
from app.publico.rotas import CORPO_MAXIMO, ROTAS_STREAMING
from app.publico.rotas import router as publico_router
from app.robos.metlife_rotas import router as metlife_router
from app.robos.rotas import router as robos_router
from app.settings import get_settings
from app.usuarios.rotas import router as usuarios_router
from app.usuarios.rotas import router_responsaveis


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Não aceita tráfego sem os dois papéis certos (crm_app e crm_auth, spec 009) nem sem o
    chaveiro do TOTP (spec 013, regra 9)."""
    settings = get_settings()
    validar_chaveiro_totp()
    conferir_papeis(settings.database_url, settings.auth_database_url)
    yield


app_env = get_settings().app_env
configurar_logs(app_env)
app = FastAPI(
    title="CRM Schmid API",
    lifespan=lifespan,
    debug=False,
    docs_url="/docs" if app_env == "development" else None,
    redoc_url="/redoc" if app_env == "development" else None,
    openapi_url="/openapi.json" if app_env == "development" else None,
)


METODOS_SEGUROS = {"GET", "HEAD", "OPTIONS"}


def _publico(caminho: str) -> bool:
    """Superfície pública do portal (spec 017e): sem sessão, sem CSRF do CRM, contrato próprio."""
    return caminho == "/publico" or caminho.startswith("/publico/")


MENSAGENS_422 = {
    "missing": "Campo obrigatório",
    "extra_forbidden": "Campo não permitido",
    "string_too_short": "Texto curto demais",
    "string_too_long": "Texto longo demais",
    "string_pattern_mismatch": "Formato inválido",
    "uuid_parsing": "Identificador inválido",
    "date_from_datetime_parsing": "Data inválida",
    "date_parsing": "Data inválida",
    "enum": "Opção inválida",
    "literal_error": "Opção inválida",
    "json_invalid": "JSON inválido",
}


@cache
def _campos_conhecidos() -> frozenset[str]:
    """Nomes estáticos de campos e parâmetros do contrato (OpenAPI); o resto do `loc` é do
    cliente (chave de dict, campo extra) e pode trazer um CPF."""
    nomes: set[str] = set()

    def visitar(no: Any) -> None:
        if isinstance(no, dict):
            nomes.update(no.get("properties", {}) or {})
            for parametro in no.get("parameters", []) or []:
                if isinstance(parametro, dict) and "name" in parametro:
                    nomes.add(parametro["name"])
            for valor in no.values():
                visitar(valor)
        elif isinstance(no, list):
            for valor in no:
                visitar(valor)

    visitar(app.openapi())
    return frozenset(nomes)


def _textos(valor: Any) -> list[str]:
    if isinstance(valor, dict):
        return [t for v in valor.values() for t in _textos(v)] + [str(k) for k in valor]
    if isinstance(valor, list | tuple):
        return [t for v in valor for t in _textos(v)]
    return [str(valor)] if valor is not None else []


def _mensagem_422(erro: dict[str, Any]) -> str:
    """Mensagem por código conhecido. `value_error` é escrito por nós (UX), mas só passa se não
    ecoar a entrada nem tiver dado pessoal."""
    tipo = erro.get("type", "")
    if tipo in MENSAGENS_422:
        return MENSAGENS_422[tipo]
    if tipo in ("value_error", "assertion_error"):
        msg = str(erro.get("msg", ""))
        ecoa = any(len(t) >= 3 and t in msg for t in _textos(erro.get("input")))
        if not ecoa and mascarar(msg) == msg:
            return msg
    return "Valor inválido"


@app.exception_handler(RequestValidationError)
async def validacao_sem_eco(request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 sem nada da entrada (senhas, tokens, CPF em chave): só `type`, `loc` com campos
    estáticos e índices, e `msg` gerada pelo código do erro."""
    campos = _campos_conhecidos()
    if _publico(request.url.path):
        # contrato público: só {campo}, o primeiro campo estático do erro (spec 017e, regra 7)
        primeiro = exc.errors()[0] if exc.errors() else {}
        nomes = [
            p
            for p in list(primeiro.get("loc", ()))[1:]
            if isinstance(p, str) and p in campos and primeiro.get("type") != "extra_forbidden"
        ]
        campo = nomes[-1] if nomes else "corpo"
        loc = list(primeiro.get("loc", ()))[1:]
        # item de lista com o índice (socios.<i>.<campo>), para o portal achar o bloco
        lista = loc[0] if loc and loc[0] in ("socios", "ranking_seguradoras") else None
        if lista and len(loc) >= 3 and isinstance(loc[1], int) and nomes:
            campo = f"{lista}.{loc[1]}.{campo}"
        return JSONResponse(status_code=422, content={"detail": {"campo": campo}})
    erros = []
    for erro in exc.errors():
        loc = list(erro.get("loc", ()))
        limpo_loc = loc[:1] + [
            p if isinstance(p, int) or p in campos else "campo_desconhecido" for p in loc[1:]
        ]
        if erro.get("type") == "extra_forbidden":
            limpo_loc[-1] = "campo_desconhecido"
        erros.append({"type": erro.get("type"), "loc": limpo_loc, "msg": _mensagem_422(erro)})
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(erros)})


@app.exception_handler(PoolTimeoutError)
async def pool_esgotado(_request: Request, _exc: PoolTimeoutError) -> JSONResponse:
    """Pool de conexões esgotado (ex.: rajada de logins no pool de 3 de crm_auth)."""
    return JSONResponse(
        {"detail": "Serviço ocupado; tente de novo"}, status_code=503, headers={"Retry-After": "5"}
    )


# Spec 010, regra 18: (método, caminho) exatos que o papel corretor alcança.
ROTAS_CORRETOR = frozenset(
    {
        ("GET", "/portal/termo"),
        ("POST", "/portal/termo/aceite"),
        ("GET", "/portal/referencias"),
        ("GET", "/portal/producao"),
        ("GET", "/portal/evolucao"),
        ("GET", "/portal/comparativo"),
        ("POST", "/portal/parcelas/consulta"),
        ("GET", "/auth/me"),
        ("POST", "/auth/logout"),
        ("POST", "/auth/login"),
        ("POST", "/auth/senha"),  # spec 056
        # spec 013: segundo fator (o desafio não é sessão; com sessão de carência também)
        ("POST", "/auth/2fa/cadastro/iniciar"),
        ("POST", "/auth/2fa/cadastro/confirmar"),
        ("POST", "/auth/2fa/verificar"),
        ("POST", "/auth/2fa/adiar"),
        ("POST", "/auth/2fa/cancelar"),
        ("POST", "/auth/2fa/troca/iniciar"),
        ("GET", "/health"),
    }
)
CSP = "default-src 'self'; frame-ancestors 'none'"


def _origem_da_requisicao(request: Request) -> str | None:
    """Origin; sem ela, a origem do Referer (esquema://host[:porta])."""
    origem = request.headers.get("origin")
    if origem is not None:
        return origem
    referer = request.headers.get("referer")
    if not referer:
        return None
    try:
        partes = urlsplit(referer)
    except ValueError:
        return None
    return f"{partes.scheme}://{partes.netloc}" if partes.scheme and partes.netloc else None


def _recusada() -> Response:
    return JSONResponse({"detail": "Requisição recusada"}, status_code=403)


class CorpoPequenoNoPublico:
    """POST em /publico: corta acima de CORPO_MAXIMO pelo que chega, antes do parser do FastAPI
    (JSON inválido grande é 413, não 422). Sem Content-Length também é 413."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] in METODOS_SEGUROS
            or not _publico(scope["path"])
            or scope["path"] in ROTAS_STREAMING  # a rota corta o próprio corpo (017g)
        ):
            await self.app(scope, receive, send)
            return
        grande = JSONResponse({"detail": "corpo_grande"}, status_code=413)
        # DELETE não leva corpo: sem Content-Length vale 0 (com corpo, o limite vale igual)
        sem_corpo = b"0" if scope["method"] == "DELETE" else b""
        tamanho = dict(scope["headers"]).get(b"content-length", sem_corpo)
        if not tamanho.isdigit() or int(tamanho) > CORPO_MAXIMO:
            await grande(scope, receive, send)
            return
        corpo = b""
        while True:
            mensagem = await receive()
            if mensagem["type"] == "http.disconnect":
                return
            corpo += mensagem.get("body", b"")
            if len(corpo) > CORPO_MAXIMO:
                await grande(scope, receive, send)
                return
            if not mensagem.get("more_body", False):
                break
        entregue = False

        async def repetir() -> Message:
            nonlocal entregue
            if entregue:
                return await receive()
            entregue = True
            return {"type": "http.request", "body": corpo, "more_body": False}

        await self.app(scope, repetir, send)


# antes dos middlewares abaixo = mais interno: o 413 leva os cabeçalhos de segurança
app.add_middleware(CorpoPequenoNoPublico)


@app.middleware("http")
async def publico_sem_redirect(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """/publico: sem o redirect de barra final do roteador (ecoaria o caminho com o CNPJ e a
    query no Location, sem o /api do Caddy). Caminho sem rota é 404; o CRM não muda."""
    if _publico(request.url.path) and all(
        r.matches(request.scope)[0] == Match.NONE for r in app.router.routes
    ):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    return await call_next(request)


@app.middleware("http")
async def allowlist_do_corretor(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Corretor só alcança ROTAS_CORRETOR: 403 antes de qualquer validação de parâmetro.
    /publico não lê cookie nem abre sessão na engine do crm_app (spec 017e)."""
    if _publico(request.url.path):
        return await call_next(request)
    token = token_do_cookie(request)
    if token is not None and (request.method, request.url.path) not in ROTAS_CORRETOR:
        if await run_in_threadpool(papel_da_sessao, token) == "corretor":
            return JSONResponse({"detail": "Sem permissão"}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def csrf_e_cabecalhos(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """CSRF em todo método não seguro (inclusive login/aceite): origem exata + X-Requested-With.
    Cabeçalhos de segurança e no-store em toda resposta, inclusive erros (spec 010, regra 19)."""
    # /publico/*: sem cookie nem sessão; origem exata do portal checada no próprio router
    if request.method not in METODOS_SEGUROS and not _publico(request.url.path):
        origem = get_settings().frontend_origin
        if (
            not origem
            or _origem_da_requisicao(request) != origem
            or request.headers.get("x-requested-with") != "crm"
        ):
            resposta: Response = _recusada()
        else:
            resposta = await call_next(request)
    else:
        resposta = await call_next(request)
    resposta.headers["Cache-Control"] = "no-store"
    resposta.headers["Referrer-Policy"] = "no-referrer"
    resposta.headers["X-Content-Type-Options"] = "nosniff"
    if not request.url.path.startswith(("/docs", "/redoc")):  # Swagger UI usa CDN
        resposta.headers["Content-Security-Policy"] = CSP
    if get_settings().app_env == "production":
        resposta.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return resposta


_acesso = logging.getLogger("app.acesso")
_erro = logging.getLogger("app.erro")


class Observabilidade:
    """ASGI: request id (UUID4 gerado sempre; o do cliente é ignorado), log de acesso com a rota
    template (sem caminho bruto, query nem IP) e 500 genérico. Engole a exceção depois de logar
    uma vez: o Uvicorn/ServerErrorMiddleware não a registram de novo."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = str(uuid.uuid4())
        contexto = request_id_var.set(request_id)
        inicio = time.perf_counter()
        estado = {"status": 500, "iniciada": False}

        async def enviar(mensagem: Message) -> None:
            if mensagem["type"] == "http.response.start":
                estado["iniciada"] = True
                estado["status"] = mensagem["status"]
                MutableHeaders(scope=mensagem)["X-Request-ID"] = request_id
            await send(mensagem)

        try:
            await self.app(scope, receive, enviar)
        except Exception:
            _erro.exception("Erro não tratado")
            if not estado["iniciada"]:
                resposta = JSONResponse(
                    {"detail": "Erro interno", "request_id": request_id},
                    status_code=500,
                    headers={
                        "X-Request-ID": request_id,
                        "Cache-Control": "no-store",
                        "X-Content-Type-Options": "nosniff",
                    },
                )
                await resposta(scope, receive, send)
        finally:
            rota = getattr(scope.get("route"), "path", None) or "<nao_mapeada>"
            _acesso.info(
                "acesso",
                extra={
                    "metodo": scope.get("method"),
                    "rota": rota,
                    "status": estado["status"],
                    "duracao_ms": round((time.perf_counter() - inicio) * 1000, 1),
                },
            )
            request_id_var.reset(contexto)


app.add_middleware(Observabilidade)


class CorsPorCaminho:
    """/publico/*: só as origens do portal, sem credenciais (spec 017e); o resto: CORS do CRM."""

    def __init__(self, app: ASGIApp) -> None:
        origem = get_settings().frontend_origin
        self.crm = CORSMiddleware(
            app,
            allow_origins=[origem] if origem else [],
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
            allow_headers=["Content-Type", "X-Requested-With"],
            expose_headers=["Retry-After", "Content-Disposition", "X-Request-ID"],
        )
        self.publico = CORSMiddleware(
            app,
            allow_origins=list(get_publico_settings().origens),
            allow_credentials=False,
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Content-Type", "X-Turnstile-Token", "X-Completar-Token"],
            expose_headers=["Retry-After", "X-Request-ID"],
            max_age=600,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        publico = scope["type"] == "http" and _publico(scope["path"])
        await (self.publico if publico else self.crm)(scope, receive, send)


# Por último = mais externo: o preflight e as respostas 403 do CSRF levam os cabeçalhos CORS.
app.add_middleware(CorsPorCaminho)


class PrivacidadeNoPublico:
    """/publico/*: no-store e no-referrer em toda resposta (erros, 413, 500 e preflight
    incluídos): o token "completar" não fica em cache nem vaza por Referer (regra 5)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _publico(scope["path"]):
            await self.app(scope, receive, send)
            return

        async def enviar(mensagem: Message) -> None:
            if mensagem["type"] == "http.response.start":
                cabecalhos = MutableHeaders(scope=mensagem)
                cabecalhos["Cache-Control"] = "no-store"
                cabecalhos["Referrer-Policy"] = "no-referrer"
            await send(mensagem)

        await self.app(scope, receive, enviar)


# mais externo que o CORS: cobre também o preflight
app.add_middleware(PrivacidadeNoPublico)

app.include_router(auth_router)
app.include_router(auth_2fa_router)
app.include_router(router_responsaveis)
app.include_router(usuarios_router)
app.include_router(corretores_router)
app.include_router(base_corretores_router)
app.include_router(producao_router)
app.include_router(alertas_router)
app.include_router(robos_router)
app.include_router(metlife_router)
app.include_router(portal_router)
app.include_router(painel_router)
app.include_router(cadastros_router)
app.include_router(justos_renda_router)
app.include_router(justos_coleta_router)
app.include_router(justos_corretoras_router)
app.include_router(justos_cotacoes_router)
app.include_router(justos_cancelamentos_router)
app.include_router(metas_router)
app.include_router(ponto_router)
app.include_router(metas_vendas_router)
app.include_router(publico_router)


class HealthOut(BaseModel):
    status: str


@app.get("/health", response_model=HealthOut)
async def health() -> HealthOut:
    return HealthOut(status="ok")
