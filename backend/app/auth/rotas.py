"""/auth: login, logout, me e aceite de convite."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import seguranca
from app.auth.deps import (
    DbAuthDep,
    DbDep,
    UsuarioAtual,
    UsuarioAtualDep,
    apagar_cookie,
    apagar_cookie_desafio,
    desafio_do_cookie,
    gravar_cookie_desafio,
    token_do_cookie,
)

router = APIRouter(prefix="/auth", tags=["auth"])

Senha = Annotated[str, Field(min_length=12, max_length=256, repr=False)]
Token = Annotated[str, Field(min_length=1, max_length=200, repr=False)]


class LoginIn(BaseModel):
    email: Annotated[str, Field(min_length=3, max_length=320, repr=False)]
    senha: Senha


class EtapaOut(BaseModel):
    """Primeiro passo aceito (spec 013): segue para o segundo fator ou para o cadastro."""

    etapa: Literal["verificar", "cadastrar"]
    expira_em: datetime
    # prazo da carência ("Configurar depois"); NULL = cadastro obrigatório agora
    carencia_ate: datetime | None = None


class MeOut(BaseModel):
    id: str
    nome: str
    email: str
    papel: str
    # corretor sem aceite do termo vigente (spec 010, regra 14); internos: sempre false
    termo_pendente: bool = False
    # spec 013: fator cadastrado; sessão de carência (sem 2FA) e o prazo dela
    mfa_ativo: bool = False
    mfa_pendente: bool = False
    mfa_carencia_ate: datetime | None = None


class ConviteTokenIn(BaseModel):
    token: Token


class ConvitePreviewOut(BaseModel):
    nome: str


class AceitarConviteIn(BaseModel):
    token: Token
    senha: Senha


_CREDENCIAIS_INVALIDAS = "E-mail ou senha inválidos"
_CONVITE_INVALIDO = "Convite inválido ou expirado"


def _muitas_tentativas(retry_after: int) -> HTTPException:
    return HTTPException(
        429,
        detail="Muitas tentativas; tente mais tarde",
        headers={"Retry-After": str(retry_after)},
    )


def _desafio_anterior(request: Request) -> bytes | None:
    anterior = desafio_do_cookie(request)
    return seguranca.hash_token(anterior) if anterior else None


@router.post("/login", status_code=202, responses={401: {}, 429: {}, 503: {}})
def login(dados: LoginIn, request: Request, response: Response, db: DbAuthDep) -> EtapaOut:
    """Senha conferida abre só o desafio do segundo fator (cookie próprio, 10 min)."""
    ip = seguranca.ip_cliente(request)
    chave = seguranca.chave_email(dados.email)
    # Transação 1: limite e credencial. O commit devolve a conexão antes do Argon2 (spec 009) e
    # a tentativa conta mesmo se o login falhar.
    db.execute(text("SELECT auth_limpar()"))
    limite = db.execute(
        text("SELECT bloqueado, retry_after FROM auth_registrar_tentativa(:c, :ip)"),
        {"c": chave, "ip": ip},
    ).one()
    if limite.bloqueado:
        db.commit()
        raise _muitas_tentativas(limite.retry_after)
    credencial = db.execute(
        text("SELECT usuario_id, senha_hash, credencial_versao FROM auth_credencial(:e)"),
        {"e": seguranca.canonizar_email(dados.email)},
    ).first()
    db.commit()
    senha_hash = credencial.senha_hash if credencial else None
    if not seguranca.verificar_senha(senha_hash, dados.senha) or credencial is None:
        raise HTTPException(401, detail=_CREDENCIAIS_INVALIDAS)
    # Transação 2: recusa se a credencial mudou durante o Argon2.
    desafio = seguranca.novo_token()
    etapa = db.execute(
        text("SELECT etapa, expira_em, carencia_ate FROM auth_2fa_iniciar(:u, :v, :h, :a, :c)"),
        {
            "u": credencial.usuario_id,
            "v": credencial.credencial_versao,
            "h": seguranca.hash_token(desafio),
            "a": _desafio_anterior(request),
            "c": chave,
        },
    ).first()
    if etapa is None:  # credencial mudou (desativado, rebaixado, redefinido) no meio do login
        raise HTTPException(401, detail=_CREDENCIAIS_INVALIDAS)
    gravar_cookie_desafio(response, desafio, etapa.expira_em)
    return EtapaOut(etapa=etapa.etapa, expira_em=etapa.expira_em, carencia_ate=etapa.carencia_ate)


@router.post("/logout", status_code=204, responses={401: {}})
def logout(_usuario: UsuarioAtualDep, request: Request, response: Response, db: DbDep) -> None:
    token = token_do_cookie(request)
    if token:
        # a sessão some e, com ela, o desafio de troca que nasceu dela (auth_2fa_desafio)
        db.execute(text("SELECT auth_encerrar_sessao(:h)"), {"h": seguranca.hash_token(token)})
    apagar_cookie(response)
    apagar_cookie_desafio(response)


@router.get("/me", responses={401: {}})
def me(usuario: UsuarioAtualDep, db: DbDep) -> MeOut:
    pendente = usuario.papel == "corretor" and termo_pendente(db, usuario)
    estado = db.execute(
        text("SELECT mfa_ativo, carencia_ate, sessao_verificada FROM auth_mfa_estado()")
    ).first()
    sem_2fa = estado is not None and not estado.sessao_verificada
    return MeOut(
        id=str(usuario.id),
        nome=usuario.nome,
        email=usuario.email,
        papel=usuario.papel,
        termo_pendente=pendente,
        mfa_ativo=bool(estado and estado.mfa_ativo),
        mfa_pendente=sem_2fa,
        mfa_carencia_ate=estado.carencia_ate if sem_2fa and estado else None,
    )


def termo_pendente(db: Session, usuario: UsuarioAtual) -> bool:
    """Sem aceite da versão vigente (maior publicado_em, a mesma regra do banco)."""
    aceito: bool = db.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM aceites_termo a WHERE a.usuario_id = :u"
            " AND a.versao = (SELECT t.versao FROM termos_uso t"
            "  ORDER BY t.publicado_em DESC, t.versao DESC LIMIT 1))"
        ),
        {"u": usuario.id},
    ).scalar_one()
    return not aceito


def _limite_convite(db: Session, ip: str, falhou: bool) -> None:
    """Sem falha: só confere o bloqueio. Com falha: registra e confirma antes do erro HTTP."""
    limite = db.execute(
        text("SELECT bloqueado, retry_after FROM auth_limite_convite(:c, :f)"),
        {"c": seguranca.chave_convite(ip), "f": falhou},
    ).one()
    db.commit()
    if limite.bloqueado:
        raise _muitas_tentativas(limite.retry_after)


def _preview(db: Session, token_hash: bytes, ip: str) -> str:
    """Limite antes, token inválido conta falha e dá 404 sem Argon2."""
    _limite_convite(db, ip, falhou=False)
    nome: str | None = db.execute(
        text("SELECT auth_convite_preview(:h)"), {"h": token_hash}
    ).scalar_one()
    if nome is None:
        _limite_convite(db, ip, falhou=True)
        raise HTTPException(404, detail=_CONVITE_INVALIDO)
    db.commit()
    return nome


@router.post("/convites/preview", responses={404: {}, 429: {}, 503: {}})
def convite_preview(dados: ConviteTokenIn, request: Request, db: DbAuthDep) -> ConvitePreviewOut:
    ip = seguranca.ip_cliente(request)
    return ConvitePreviewOut(nome=_preview(db, seguranca.hash_token(dados.token), ip))


@router.post("/convites/aceitar", status_code=202, responses={404: {}, 429: {}, 503: {}})
def convite_aceitar(
    dados: AceitarConviteIn, request: Request, response: Response, db: DbAuthDep
) -> EtapaOut:
    """Grava a senha e consome o convite; a sessão só vem depois do cadastro do 2FA."""
    ip = seguranca.ip_cliente(request)
    token_convite = seguranca.hash_token(dados.token)
    _preview(db, token_convite, ip)  # confirma: Argon2 sem conexão presa em transação
    senha_hash = seguranca.gerar_hash_senha(dados.senha)
    desafio = seguranca.novo_token()
    etapa = db.execute(
        text("SELECT etapa, expira_em FROM auth_2fa_aceitar_convite(:t, :s, :h, :ip, :a)"),
        {
            "t": token_convite,
            "s": senha_hash,
            "h": seguranca.hash_token(desafio),
            "ip": seguranca.truncar_ip(ip),
            "a": _desafio_anterior(request),
        },
    ).first()
    if etapa is None:  # usado, reemitido ou expirado durante o Argon2
        db.rollback()
        _limite_convite(db, ip, falhou=True)
        raise HTTPException(404, detail=_CONVITE_INVALIDO)
    gravar_cookie_desafio(response, desafio, etapa.expira_em)
    return EtapaOut(etapa=etapa.etapa, expira_em=etapa.expira_em)
