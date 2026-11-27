"""/auth: login, logout, me e aceite de convite."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.auth import seguranca
from app.auth.deps import (
    DbDep,
    UsuarioAtualDep,
    apagar_cookie,
    gravar_cookie,
    token_do_cookie,
)

router = APIRouter(prefix="/auth", tags=["auth"])

Senha = Annotated[str, Field(min_length=12, max_length=256)]
Token = Annotated[str, Field(min_length=1, max_length=200)]


class LoginIn(BaseModel):
    email: Annotated[str, Field(min_length=3, max_length=320)]
    senha: Senha


class MeOut(BaseModel):
    id: str
    nome: str
    email: str
    papel: str


class ConviteTokenIn(BaseModel):
    token: Token


class ConvitePreviewOut(BaseModel):
    nome: str


class AceitarConviteIn(BaseModel):
    token: Token
    senha: Senha


_CREDENCIAIS_INVALIDAS = "E-mail ou senha inválidos"


def _user_agent(request: Request) -> str:
    return request.headers.get("user-agent", "")[:200]


@router.post("/login", status_code=204, responses={401: {}, 429: {}})
def login(dados: LoginIn, request: Request, response: Response, db: DbDep) -> None:
    ip = seguranca.ip_cliente(request)
    chave = seguranca.chave_email(dados.email)
    db.execute(text("SELECT auth_limpar()"))
    limite = db.execute(
        text("SELECT bloqueado, retry_after FROM auth_registrar_tentativa(:c, :ip)"),
        {"c": chave, "ip": ip},
    ).one()
    db.commit()  # a tentativa conta mesmo se o login falhar (rollback do 401)
    if limite.bloqueado:
        raise HTTPException(
            429,
            detail="Muitas tentativas; tente mais tarde",
            headers={"Retry-After": str(limite.retry_after)},
        )
    credencial = db.execute(
        text("SELECT usuario_id, senha_hash, credencial_versao FROM auth_credencial(:e)"),
        {"e": seguranca.canonizar_email(dados.email)},
    ).first()
    senha_hash = credencial.senha_hash if credencial else None
    if not seguranca.verificar_senha(senha_hash, dados.senha) or credencial is None:
        raise HTTPException(401, detail=_CREDENCIAIS_INVALIDAS)
    token = seguranca.novo_token()
    anterior = token_do_cookie(request)
    sessao = db.execute(
        text("SELECT tenant_id FROM auth_criar_sessao(:u, :v, :h, :a, :ip, :ua, :c)"),
        {
            "u": credencial.usuario_id,
            "v": credencial.credencial_versao,
            "h": seguranca.hash_token(token),
            "a": seguranca.hash_token(anterior) if anterior else None,
            "ip": seguranca.truncar_ip(ip),
            "ua": _user_agent(request),
            "c": chave,
        },
    ).first()
    if sessao is None:  # credencial mudou (desativado, rebaixado, redefinido) no meio do login
        raise HTTPException(401, detail=_CREDENCIAIS_INVALIDAS)
    gravar_cookie(response, token)


@router.post("/logout", status_code=204, responses={401: {}})
def logout(_usuario: UsuarioAtualDep, request: Request, response: Response, db: DbDep) -> None:
    token = token_do_cookie(request)
    if token:
        db.execute(text("SELECT auth_encerrar_sessao(:h)"), {"h": seguranca.hash_token(token)})
    apagar_cookie(response)


@router.get("/me", responses={401: {}})
def me(usuario: UsuarioAtualDep) -> MeOut:
    return MeOut(id=str(usuario.id), nome=usuario.nome, email=usuario.email, papel=usuario.papel)


@router.post("/convites/preview", responses={404: {}})
def convite_preview(dados: ConviteTokenIn, db: DbDep) -> ConvitePreviewOut:
    nome = db.execute(
        text("SELECT auth_convite_preview(:h)"), {"h": seguranca.hash_token(dados.token)}
    ).scalar_one()
    if nome is None:
        raise HTTPException(404, detail="Convite inválido ou expirado")
    return ConvitePreviewOut(nome=nome)


@router.post("/convites/aceitar", status_code=204, responses={404: {}})
def convite_aceitar(
    dados: AceitarConviteIn, request: Request, response: Response, db: DbDep
) -> None:
    token = seguranca.novo_token()
    anterior = token_do_cookie(request)
    sessao = db.execute(
        text("SELECT usuario_id FROM auth_aceitar_convite(:t, :s, :h, :ip, :ua, :a)"),
        {
            "t": seguranca.hash_token(dados.token),
            "s": seguranca.gerar_hash_senha(dados.senha),
            "h": seguranca.hash_token(token),
            "ip": seguranca.truncar_ip(seguranca.ip_cliente(request)),
            "ua": _user_agent(request),
            "a": seguranca.hash_token(anterior) if anterior else None,
        },
    ).first()
    if sessao is None:
        raise HTTPException(404, detail="Convite inválido ou expirado")
    gravar_cookie(response, token)
