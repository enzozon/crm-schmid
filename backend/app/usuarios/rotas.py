"""/usuarios: gestão da equipe interna (só gestor). Regras de estado e do último gestor
ficam nas funções auth_* do banco, que revalidam o gestor dentro da transação."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import TextClause, text
from sqlalchemy.orm import Session

from app.auth import mfa, seguranca
from app.auth.deps import (
    DbDep,
    DbGestorAuthDep,
    UsuarioAtualDep,
    erros_de_negocio,
    exige_papel,
    fixar_gestor,
    token_do_cookie,
)
from app.auth.rotas_2fa import abrir, falhou, reautenticar, segredo_ativo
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
    corretor_id: uuid.UUID | None = None
    corretor_nome: str | None = None


class ConviteIn(BaseModel):
    email: Annotated[str, Field(max_length=320, pattern=seguranca.EMAIL_PADRAO, repr=False)]
    nome: Nome
    papel: Papel


class ConviteCorretorIn(BaseModel):
    email: Annotated[str, Field(max_length=320, pattern=seguranca.EMAIL_PADRAO, repr=False)]
    nome: Nome
    corretor_id: uuid.UUID


class ConviteOut(BaseModel):
    link: str
    expira_em: datetime


class ConviteCriadoOut(ConviteOut):
    usuario_id: uuid.UUID


class UsuarioPatch(BaseModel):
    # extra=forbid: editor_metas_ponto/codigo_comercial no corpo dão 422 (só a CLI concede).
    model_config = ConfigDict(extra="forbid")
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
            "SELECT u.id, u.nome, u.email, u.papel::text AS papel, u.ativo, u.pendente,"
            " u.corretor_id, c.nome AS corretor_nome FROM usuarios u"
            " LEFT JOIN corretores c ON c.tenant_id = u.tenant_id AND c.id = u.corretor_id"
            " ORDER BY u.nome, u.email"
        )
    ).mappings()
    return [UsuarioOut.model_validate(dict(linha)) for linha in linhas]


def _validar_dominio(email: str, papel: str, dominio: str) -> None:
    if dominio and papel != "corretor" and email.rpartition("@")[2] != dominio:
        raise HTTPException(422, detail={"codigo": "dominio_nao_permitido", "dominio": dominio})


# Conta histórica do legado (spec 021d, item 3): só a CLI metas-conta-historica cria, inativa e
# sem senha; nenhuma rota reativa, convida, redefine ou altera, mesmo sem DOMINIO_EMAIL_INTERNO.
def _recusar_historica(email: str | None) -> None:
    if email and seguranca.email_historico(email):
        raise HTTPException(422, detail={"codigo": "conta_historica"})


def _dominio_interno() -> str:
    return seguranca.canonizar_email(get_settings().dominio_email_interno)


@router.post("/convites", status_code=201, responses={409: {}})
def convidar(dados: ConviteIn, request: Request, db: DbGestorAuthDep) -> ConviteCriadoOut:
    _recusar_historica(dados.email)  # o e-mail cru: a normalização da reserva é mais ampla
    email = seguranca.canonizar_email(dados.email)
    _validar_dominio(email, dados.papel, _dominio_interno())
    token = seguranca.novo_token()
    with erros_de_negocio():
        criado = db.execute(
            text(
                "SELECT usuario_id, expira_em FROM "
                "auth_convidar(:e, :n, CAST(:p AS papel_usuario), :h, :ip)"
            ),
            {
                "e": email,
                "n": dados.nome.strip(),
                "p": dados.papel,
                "h": seguranca.hash_token(token),
                "ip": _ip(request),
            },
        ).one()
    return ConviteCriadoOut(
        usuario_id=criado.usuario_id, link=_link(token), expira_em=criado.expira_em
    )


def convidar_corretor(
    db: Session, email: str, nome: str, corretor_id: uuid.UUID, ip: str | None, origem: str
) -> tuple[uuid.UUID, str, datetime]:
    """Função de domínio do convite de corretor externo (spec 010, regra 3): o gestor hoje; o
    onboarding (#45) chama esta mesma função com origem 'onboarding'.
    Devolve (usuário, token, expiração)."""
    _recusar_historica(email)
    token = seguranca.novo_token()
    # Argon2 de referência em todo caminho: o tempo não distingue e-mail existente (regra 17).
    seguranca.verificar_senha(None, token)
    with erros_de_negocio():
        criado = db.execute(
            text(
                "SELECT usuario_id, expira_em FROM auth_convidar_corretor(:e, :n, :c, :h, :ip, :o)"
            ),
            {
                "e": seguranca.canonizar_email(email),
                "n": nome,
                "c": corretor_id,
                "h": seguranca.hash_token(token),
                "ip": ip,
                "o": origem,
            },
        ).one()
    return criado.usuario_id, token, criado.expira_em


@router.post("/convites-corretor", status_code=201, responses={404: {}, 409: {}, 422: {}})
def convidar_corretor_rota(
    dados: ConviteCorretorIn, request: Request, db: DbGestorAuthDep
) -> ConviteCriadoOut:
    usuario_id, token, expira_em = convidar_corretor(
        db, dados.email, dados.nome, dados.corretor_id, _ip(request), "gestor"
    )
    return ConviteCriadoOut(usuario_id=usuario_id, link=_link(token), expira_em=expira_em)


_USUARIO = text(
    "SELECT u.id, u.nome, u.email, u.papel::text AS papel, u.ativo, u.pendente, u.corretor_id,"
    " c.nome AS corretor_nome FROM usuarios u"
    " LEFT JOIN corretores c ON c.tenant_id = u.tenant_id AND c.id = u.corretor_id"
    " WHERE u.id = :u"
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
def reemitir_convite(
    usuario_id: uuid.UUID,
    request: Request,
    db: DbGestorAuthDep,
    leitura: DbDep,
    gestor: UsuarioAtualDep,
) -> ConviteOut:
    dominio = _dominio_interno()
    if dominio:
        # Mesmo advisory de auth_exige_gestor, na conexão que grava o convite.
        # Serializa a leitura do papel com as mudanças de usuário e a reemissão.
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended('auth_gestores:' || :t, 0))"),
            {"t": str(gestor.tenant_id)},
        )
    alvo = leitura.execute(
        text("SELECT email, papel FROM usuarios WHERE id = :u"), {"u": usuario_id}
    ).one_or_none()
    if alvo is not None:
        _recusar_historica(alvo.email)
        if dominio:
            _validar_dominio(seguranca.canonizar_email(alvo.email), alvo.papel, dominio)
    return _novo_link(_REEMITIR, usuario_id, request, db)


@router.post("/{usuario_id}/redefinir-acesso", status_code=201, responses={404: {}, 409: {}})
def redefinir_acesso(
    usuario_id: uuid.UUID, request: Request, db: DbGestorAuthDep, leitura: DbDep
) -> ConviteOut:
    email = leitura.execute(text("SELECT email FROM usuarios WHERE id = :u"), {"u": usuario_id})
    _recusar_historica(email.scalar())
    return _novo_link(_REDEFINIR, usuario_id, request, db)


class Reset2faIn(BaseModel):
    senha: Annotated[str, Field(min_length=12, max_length=256, repr=False)]
    codigo_totp: Annotated[str, Field(min_length=1, max_length=64, repr=False)]


@router.post("/{usuario_id}/2fa/resetar", responses={401: {}, 404: {}, 409: {}, 429: {}, 503: {}})
def resetar_2fa(
    usuario_id: uuid.UUID,
    dados: Reset2faIn,
    request: Request,
    gestor: UsuarioAtualDep,
    db: DbGestorAuthDep,
    leitura: DbDep,
) -> ConviteOut:
    """Spec 013, regra 6: gestor com sessão completa, senha atual e TOTP novo. Zera fator,
    códigos, desafios e sessões do alvo e devolve o convite de redefinição (só o titular cadastra
    o novo fator). Auditado com ator e alvo."""
    if gestor.papel != "gestor":
        raise HTTPException(403, detail="Sem permissão")
    alvo = leitura.execute(text("SELECT email FROM usuarios WHERE id = :u"), {"u": usuario_id})
    _recusar_historica(alvo.scalar())
    ip = seguranca.ip_cliente(request)
    token = token_do_cookie(request)
    assert token is not None  # usuario_atual já exigiu
    sessao_hash = seguranca.hash_token(token)
    reautenticar(db, gestor, dados.senha, ip)
    fixar_gestor(db, request, gestor)  # o commit da reautenticação limpou os SET LOCAL
    linha = abrir(db, ip, sessao_hash=sessao_hash)
    if linha is None:
        raise HTTPException(403, detail="Entre com o 2FA para zerar o de outra pessoa")
    passo = mfa.passo_aceito(segredo_ativo(linha), dados.codigo_totp)
    if passo is None:
        raise falhou(db, ip, sessao_hash=sessao_hash, detalhe="Senha ou código inválido")
    novo = seguranca.novo_token()
    with erros_de_negocio():
        expira_em = db.execute(
            text("SELECT auth_2fa_resetar(:u, :p, :h, :ip)"),
            {
                "u": usuario_id,
                "p": passo,
                "h": seguranca.hash_token(novo),
                "ip": seguranca.truncar_ip(ip),
            },
        ).scalar_one()
    if expira_em is None:
        raise falhou(db, ip, sessao_hash=sessao_hash, detalhe="Senha ou código inválido")
    return ConviteOut(link=_link(novo), expira_em=expira_em)


@router.patch("/{usuario_id}", responses={404: {}, 409: {}})
def alterar(
    usuario_id: uuid.UUID,
    dados: UsuarioPatch,
    request: Request,
    db_auth: DbGestorAuthDep,
    db: DbDep,
) -> UsuarioOut:
    # Lê antes: quem altera a si mesmo perde a sessão, e sem sessão crm_app não vê usuarios.
    antes = db.execute(_USUARIO, {"u": usuario_id}).mappings().first()
    _recusar_historica(antes["email"] if antes else None)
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
    if antes is None:  # a função já recusou com 404; defesa caso a RLS esconda a linha
        raise HTTPException(404, detail="usuário não encontrado")
    mudou = {k: v for k, v in dados.model_dump().items() if v is not None}
    return UsuarioOut.model_validate({**antes, **mudou})


class ResponsavelOut(BaseModel):
    id: uuid.UUID
    nome: str


@router_responsaveis.get("/responsaveis")
def listar_responsaveis(db: DbDep) -> list[ResponsavelOut]:
    """Quem pode ser responsável por carteira: ativo, não pendente, não-sistema e com código
    comercial ativo ou, na transição, papel comercial ainda sem vínculo de metas (spec 021a)."""
    linhas = db.execute(
        text(
            "SELECT u.id, u.nome FROM usuarios u LEFT JOIN metas_usuarios m"
            " ON m.tenant_id = u.tenant_id AND m.usuario_id = u.id"
            " WHERE u.ativo AND NOT u.pendente AND NOT u.sistema"
            " AND (m.comercial_ativo OR (u.papel = 'comercial' AND m.usuario_id IS NULL))"
            " ORDER BY u.nome, u.id"
        )
    ).mappings()
    return [ResponsavelOut.model_validate(dict(linha)) for linha in linhas]
