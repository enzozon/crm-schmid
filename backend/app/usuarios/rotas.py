"""/usuarios: gestão da equipe interna (só gestor). Regras de estado e do último gestor
ficam nas funções auth_* do banco, que revalidam o gestor dentro da transação."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import TextClause, text

from app.auth import seguranca
from app.auth.deps import DbDep, DbGestorAuthDep, erros_de_negocio, exige_papel
from app.settings import get_settings

router = APIRouter(
    prefix="/usuarios",
    tags=["usuarios"],
    dependencies=[Depends(exige_papel("gestor"))],
    responses={401: {}, 403: {}},
)

# Fora do router acima: administrativo também lista os comerciais (troca de carteira, spec 006).
router_responsaveis = APIRouter(
    prefix="/usuarios",
    tags=["usuarios"],
    dependencies=[Depends(exige_papel("gestor", "administrativo"))],
    responses={401: {}, 403: {}},
)

# corretor existe no enum, mas é reservado ao portal: fora do Literal -> 422.
Papel = Literal["gestor", "administrativo", "comercial"]
Nome = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class UsuarioOut(BaseModel):
    id: uuid.UUID
    nome: str
    email: str
    papel: str
    ativo: bool
    pendente: bool


class ConviteIn(BaseModel):
    email: Annotated[str, Field(max_length=320, pattern=seguranca.EMAIL_PADRAO)]
    nome: Nome
    papel: Papel


class ConviteOut(BaseModel):
    link: str
    expira_em: datetime


class ConviteCriadoOut(ConviteOut):
    usuario_id: uuid.UUID


class UsuarioPatch(BaseModel):
    nome: Nome | None = None
    papel: Papel | None = None
    ativo: bool | None = None


def _link(token: str) -> str:
    # Fragmento: o token não vai ao servidor do frontend nem a logs/Referer.
    return f"{get_settings().frontend_origin}/convite#t={token}"


def _ip(request: Request) -> str | None:
    return seguranca.truncar_ip(seguranca.ip_cliente(request))


@router.get("")
def listar(db: DbDep) -> list[UsuarioOut]:
    linhas = db.execute(
        text(
            "SELECT id, nome, email, papel::text AS papel, ativo, pendente FROM usuarios"
            " ORDER BY nome, email"
        )
    ).mappings()
    return [UsuarioOut.model_validate(dict(linha)) for linha in linhas]


@router.post("/convites", status_code=201, responses={409: {}})
def convidar(dados: ConviteIn, request: Request, db: DbGestorAuthDep) -> ConviteCriadoOut:
    token = seguranca.novo_token()
    with erros_de_negocio():
        criado = db.execute(
            text(
                "SELECT usuario_id, expira_em FROM "
                "auth_convidar(:e, :n, CAST(:p AS papel_usuario), :h, :ip)"
            ),
            {
                "e": seguranca.canonizar_email(dados.email),
                "n": dados.nome.strip(),
                "p": dados.papel,
                "h": seguranca.hash_token(token),
                "ip": _ip(request),
            },
        ).one()
    return ConviteCriadoOut(
        usuario_id=criado.usuario_id, link=_link(token), expira_em=criado.expira_em
    )


_REEMITIR = text("SELECT auth_reemitir_convite(:u, :h, :ip)")
_REDEFINIR = text("SELECT auth_redefinir_acesso(:u, :h, :ip)")


def _novo_link(
    sql: TextClause, usuario_id: uuid.UUID, request: Request, db: DbGestorAuthDep
) -> ConviteOut:
    token = seguranca.novo_token()
    with erros_de_negocio():
        expira_em = db.execute(
            sql, {"u": usuario_id, "h": seguranca.hash_token(token), "ip": _ip(request)}
        ).scalar_one()
    return ConviteOut(link=_link(token), expira_em=expira_em)


@router.post("/{usuario_id}/convite", status_code=201, responses={404: {}, 409: {}})
def reemitir_convite(usuario_id: uuid.UUID, request: Request, db: DbGestorAuthDep) -> ConviteOut:
    return _novo_link(_REEMITIR, usuario_id, request, db)


@router.post("/{usuario_id}/redefinir-acesso", status_code=201, responses={404: {}, 409: {}})
def redefinir_acesso(usuario_id: uuid.UUID, request: Request, db: DbGestorAuthDep) -> ConviteOut:
    return _novo_link(_REDEFINIR, usuario_id, request, db)


@router.patch("/{usuario_id}", responses={404: {}, 409: {}})
def alterar(
    usuario_id: uuid.UUID,
    dados: UsuarioPatch,
    request: Request,
    db_auth: DbGestorAuthDep,
    db: DbDep,
) -> UsuarioOut:
    with erros_de_negocio():
        db_auth.execute(
            text("SELECT auth_alterar_usuario(:u, :n, CAST(:p AS papel_usuario), :a, :ip)"),
            {
                "u": usuario_id,
                "n": dados.nome.strip() if dados.nome else None,
                "p": dados.papel,
                "a": dados.ativo,
                "ip": _ip(request),
            },
        )
    db_auth.commit()  # crm_auth não lê usuarios: relê pela conexão crm_app, já confirmado
    linha = db.execute(
        text(
            "SELECT id, nome, email, papel::text AS papel, ativo, pendente FROM usuarios"
            " WHERE id = :u"
        ),
        {"u": usuario_id},
    ).mappings()
    return UsuarioOut.model_validate(dict(linha.one()))


class ResponsavelOut(BaseModel):
    id: uuid.UUID
    nome: str


@router_responsaveis.get("/responsaveis")
def listar_responsaveis(db: DbDep) -> list[ResponsavelOut]:
    """Comerciais ativos (quem pode ser responsável por carteira)."""
    linhas = db.execute(
        text(
            "SELECT id, nome FROM usuarios WHERE papel = 'comercial' AND ativo AND NOT pendente"
            " ORDER BY nome, id"
        )
    ).mappings()
    return [ResponsavelOut.model_validate(dict(linha)) for linha in linhas]
