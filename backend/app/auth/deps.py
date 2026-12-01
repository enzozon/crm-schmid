"""Sessão por cookie, usuário atual e papéis, tudo na transação da requisição."""

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.auth.seguranca import SESSAO_MAX_AGE, hash_token
from app.db import sessao_db, sessao_db_auth
from app.settings import get_settings

# scope="function": commit antes de a resposta sair (cookie só vale se a sessão foi gravada).
DbDep = Annotated[Session, Depends(sessao_db, scope="function")]
# Conexão crm_auth (spec 009): só login, convites e as rotas de gestão de usuários que escrevem.
DbAuthDep = Annotated[Session, Depends(sessao_db_auth, scope="function")]

_HTTP_POR_SQLSTATE = {"CR404": 404, "CR409": 409, "CR422": 422, "42501": 403}


@dataclass(frozen=True)
class UsuarioAtual:
    id: uuid.UUID
    tenant_id: uuid.UUID
    nome: str
    email: str
    papel: str


def _desenvolvimento() -> bool:
    return get_settings().app_env == "development"


def nome_cookie() -> str:
    return "crm_sessao" if _desenvolvimento() else "__Host-crm_sessao"


def _atributos_cookie() -> dict[str, Any]:
    return {"path": "/", "httponly": True, "secure": not _desenvolvimento(), "samesite": "lax"}


def gravar_cookie(response: Response, token: str) -> None:
    response.set_cookie(nome_cookie(), token, max_age=SESSAO_MAX_AGE, **_atributos_cookie())


def apagar_cookie(response: Response) -> None:
    response.delete_cookie(nome_cookie(), **_atributos_cookie())


def token_do_cookie(request: Request) -> str | None:
    return request.cookies.get(nome_cookie()) or None


@contextmanager
def erros_de_negocio() -> Iterator[None]:
    """Traduz os SQLSTATE das funções auth_* (CR404/CR409/CR422/42501) em HTTP."""
    try:
        yield
    except DBAPIError as erro:
        status = _HTTP_POR_SQLSTATE.get(getattr(erro.orig, "sqlstate", None) or "")
        if status is None:
            raise
        diag = getattr(erro.orig, "diag", None)
        detalhe = getattr(diag, "message_primary", None) or "Operação recusada"
        raise HTTPException(status, detail=detalhe) from None


def _nao_autenticado() -> HTTPException:
    return HTTPException(401, detail="Não autenticado")


def usuario_atual(request: Request, db: DbDep) -> UsuarioAtual:
    """Valida a sessão, fixa app.tenant/app.sessao/app.usuario/app.papel (SET LOCAL) e relê o
    usuário. As políticas de RLS (0003) resolvem identidade só por app.sessao (hash hex do token).

    Ordem de locks (ver migração 0002): advisory de gestores -> usuarios -> sessoes. O toque da
    sessão (auth_sessao trava a linha em sessoes) confirma numa transação própria, então o resto
    da requisição não segura sessão enquanto uma função de gestor pede o advisory ou o usuário.
    """
    token = token_do_cookie(request)
    if token is None:
        raise _nao_autenticado()
    token_hash = hash_token(token)
    sessao = db.execute(
        text("SELECT usuario_id, tenant_id FROM auth_sessao(:h)"), {"h": token_hash}
    ).first()
    db.commit()
    if sessao is None:
        raise _nao_autenticado()
    db.execute(
        text(
            "SELECT set_config('app.tenant', :t, true), set_config('app.usuario', :u, true),"
            " set_config('app.sessao', :s, true)"
        ),
        {"t": str(sessao.tenant_id), "u": str(sessao.usuario_id), "s": token_hash.hex()},
    )
    usuario = db.execute(
        text(
            "SELECT id, tenant_id, nome, email, papel::text AS papel FROM usuarios"
            " WHERE id = :u AND ativo AND NOT pendente"
        ),
        {"u": sessao.usuario_id},
    ).first()
    if usuario is None:
        raise _nao_autenticado()
    db.execute(text("SELECT set_config('app.papel', :p, true)"), {"p": usuario.papel})
    return UsuarioAtual(
        id=usuario.id,
        tenant_id=usuario.tenant_id,
        nome=usuario.nome,
        email=usuario.email,
        papel=usuario.papel,
    )


UsuarioAtualDep = Annotated[UsuarioAtual, Depends(usuario_atual)]


def exige_papel(*papeis: str) -> Callable[[UsuarioAtual], UsuarioAtual]:
    def dependencia(usuario: UsuarioAtualDep) -> UsuarioAtual:
        if usuario.papel not in papeis:
            raise HTTPException(403, detail="Sem permissão")
        return usuario

    return dependencia


def db_auth_de_gestor(request: Request, usuario: UsuarioAtualDep, db_auth: DbAuthDep) -> Session:
    """Conexão crm_auth com a sessão já validada em crm_app: app.tenant e app.sessao (SET LOCAL)
    para auth_exige_gestor() revalidar o gestor dentro da função SECURITY DEFINER."""
    token = token_do_cookie(request)
    if token is None:
        raise _nao_autenticado()
    db_auth.execute(
        text("SELECT set_config('app.tenant', :t, true), set_config('app.sessao', :s, true)"),
        {"t": str(usuario.tenant_id), "s": hash_token(token).hex()},
    )
    return db_auth


DbGestorAuthDep = Annotated[Session, Depends(db_auth_de_gestor)]
