"""/auth: login, logout, me, troca da própria senha e aceite de convite."""

from datetime import UTC, datetime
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
    erros_de_negocio,
    gravar_cookie,
    gravar_cookie_desafio,
    token_do_cookie,
)
from app.auth.rotas_2fa import auditar_senha_errada, reautenticar, user_agent
from app.ip import grupo_ip

router = APIRouter(prefix="/auth", tags=["auth"])

Senha = Annotated[str, Field(min_length=12, max_length=256, repr=False)]
Token = Annotated[str, Field(min_length=1, max_length=200, repr=False)]


class LoginIn(BaseModel):
    email: Annotated[str, Field(min_length=3, max_length=320, repr=False)]
    senha: Senha
    # cadastro voluntário (Minha conta) com o 2FA dispensado pela política (spec 015)
    configurar_2fa: bool = False


class EtapaOut(BaseModel):
    """Primeiro passo aceito (spec 013): segue para o segundo fator ou para o cadastro."""

    # concluido: 2FA dispensado pela política do inquilino; sessão emitida (spec 015)
    etapa: Literal["verificar", "cadastrar", "concluido"]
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
    # spec 015: sessão sem 2FA fora da carência = dispensada pela política (cadastro voluntário)
    mfa_dispensado: bool = False


class TrocarSenhaIn(BaseModel):
    senha_atual: Senha
    senha_nova: Senha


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


def _dispensar(
    db: Session, request: Request, response: Response, ip: str, desafio: str
) -> EtapaOut | None:
    """Política do inquilino sem 2FA e usuário sem fator: o desafio de cadastro vira sessão."""
    token = seguranca.novo_token()
    expira: datetime | None = db.execute(
        text("SELECT auth_2fa_dispensar(:d, :s, :a, :ip, :ua)"),
        {
            "d": seguranca.hash_token(desafio),
            "s": seguranca.hash_token(token),
            "a": _sessao_anterior(request),
            "ip": seguranca.truncar_ip(ip),
            "ua": user_agent(request),
        },
    ).scalar_one()
    if expira is None:
        return None
    gravar_cookie(response, token, expira)
    apagar_cookie_desafio(response)
    return EtapaOut(etapa="concluido", expira_em=expira)


def _sessao_anterior(request: Request) -> bytes | None:
    anterior = token_do_cookie(request)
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
        {"c": chave, "ip": grupo_ip(ip)},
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
        auditar_senha_errada(db, dados.email, "login_falha", ip)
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
    if etapa.etapa == "cadastrar" and not dados.configurar_2fa:
        concluido = _dispensar(db, request, response, ip, desafio)
        if concluido:
            return concluido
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
    na_carencia = bool(estado and estado.carencia_ate and estado.carencia_ate > datetime.now(UTC))
    dispensado = sem_2fa and not na_carencia
    return MeOut(
        id=str(usuario.id),
        nome=usuario.nome,
        email=usuario.email,
        papel=usuario.papel,
        termo_pendente=pendente,
        mfa_ativo=bool(estado and estado.mfa_ativo),
        mfa_pendente=sem_2fa and not dispensado,
        mfa_carencia_ate=estado.carencia_ate if sem_2fa and estado else None,
        mfa_dispensado=dispensado,
    )


@router.post("/senha", status_code=204, responses={401: {}, 409: {}, 429: {}, 503: {}})
def trocar_senha(
    dados: TrocarSenhaIn, request: Request, usuario: UsuarioAtualDep, db: DbAuthDep
) -> None:
    """Spec 056: troca a própria senha, mantém a sessão atual e encerra as outras."""
    if dados.senha_nova == dados.senha_atual:
        raise HTTPException(422, detail="A senha nova precisa ser diferente da atual")
    ip = seguranca.ip_cliente(request)
    token = token_do_cookie(request)
    assert token is not None  # usuario_atual já exigiu
    versao = reautenticar(db, usuario, dados.senha_atual, ip)
    senha_hash = seguranca.gerar_hash_senha(dados.senha_nova)
    with erros_de_negocio():
        db.execute(
            text("SELECT auth_trocar_senha(:s, :v, :h, :ip)"),
            {
                "s": seguranca.hash_token(token),
                "v": versao,
                "h": senha_hash,
                "ip": seguranca.truncar_ip(ip),
            },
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
    """Grava a senha e consome o convite; a sessão vem do cadastro do 2FA (ou já, se dispensado)."""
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
    if etapa.etapa == "cadastrar":
        concluido = _dispensar(db, request, response, ip, desafio)
        if concluido:
            return concluido
    gravar_cookie_desafio(response, desafio, etapa.expira_em)
    return EtapaOut(etapa=etapa.etapa, expira_em=etapa.expira_em)
