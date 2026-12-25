"""/auth/2fa (spec 013): cadastro, confirmação, verificação, adiamento, cancelamento e troca.

O desafio (cookie __Host-crm_2fa) nunca autoriza rota protegida: só estas rotas o leem. A
verificação criptográfica é daqui; o banco serializa por conta/IP (auth_2fa_abrir), exige passo
crescente e uso único dos códigos e emite a sessão na mesma transação que consome a prova.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import Row, text
from sqlalchemy.orm import Session

from app.auth import mfa, seguranca
from app.auth.deps import (
    DbAuthDep,
    UsuarioAtual,
    UsuarioAtualDep,
    apagar_cookie_desafio,
    desafio_do_cookie,
    erros_de_negocio,
    gravar_cookie,
    gravar_cookie_desafio,
    token_do_cookie,
)
from app.ip import grupo_ip

router = APIRouter(prefix="/auth/2fa", tags=["auth"])

Codigo = Annotated[str, Field(min_length=1, max_length=64, repr=False)]
Senha = Annotated[str, Field(min_length=12, max_length=256, repr=False)]

_ETAPA_INVALIDA = "Etapa expirada ou inválida; entre de novo"
_CODIGO_INVALIDO = "Código inválido"


class CadastroOut(BaseModel):
    uri_otpauth: str = Field(repr=False)
    chave_manual: str = Field(repr=False)


class ConfirmarIn(BaseModel):
    codigo: Codigo


class CodigosOut(BaseModel):
    codigos_recuperacao: list[str] = Field(repr=False)


class VerificarIn(BaseModel):
    tipo: Literal["totp", "recuperacao"]
    codigo: Codigo


class TrocaIn(BaseModel):
    senha: Senha
    tipo: Literal["totp", "recuperacao"]
    codigo: Codigo


class TrocaOut(BaseModel):
    etapa: Literal["trocar"]
    expira_em: datetime


def user_agent(request: Request) -> str:
    return request.headers.get("user-agent", "")[:200]


def muitas_tentativas(retry_after: int) -> HTTPException:
    return HTTPException(
        429,
        detail="Muitas tentativas; tente mais tarde",
        headers={"Retry-After": str(retry_after)},
    )


def indisponivel() -> HTTPException:
    return HTTPException(503, detail="Serviço indisponível; tente de novo")


def abrir(
    db: Session, ip: str, desafio_hash: bytes | None = None, sessao_hash: bytes | None = None
) -> Row[Any] | None:
    """Trava conta e IP até o fim da transação e devolve o estado (None = inválido)."""
    with erros_de_negocio():
        linha = db.execute(
            text("SELECT * FROM auth_2fa_abrir(:d, :s, :i)"),
            {"d": desafio_hash, "s": sessao_hash, "i": mfa.chave_ip(ip)},
        ).first()
    if linha is not None and linha.bloqueado:
        db.commit()
        raise muitas_tentativas(linha.retry_after)
    return linha


def falhou(
    db: Session,
    ip: str,
    desafio_hash: bytes | None = None,
    sessao_hash: bytes | None = None,
    detalhe: str = _CODIGO_INVALIDO,
) -> HTTPException:
    """Persiste a falha sob os locks da verificação antes de devolver 401/429."""
    limite = db.execute(
        text("SELECT bloqueado, retry_after FROM auth_2fa_falha(:d, :s, :i, :ip)"),
        {
            "d": desafio_hash,
            "s": sessao_hash,
            "i": mfa.chave_ip(ip),
            "ip": seguranca.truncar_ip(ip),
        },
    ).one()
    db.commit()
    if limite.bloqueado:
        return muitas_tentativas(limite.retry_after)
    return HTTPException(401, detail=detalhe)


def segredo_ativo(linha: Row[Any]) -> str:
    if linha.fator_id is None:
        raise HTTPException(409, detail="2FA não cadastrado")
    try:
        return mfa.decifrar(
            mfa.Cifrado(linha.chave_id, linha.cifra, linha.nonce),
            linha.tenant_id,
            linha.usuario_id,
            linha.fator_id,
        )
    except mfa.ChaveIndisponivel:
        raise indisponivel() from None


def _desafio(request: Request) -> bytes:
    desafio = desafio_do_cookie(request)
    if desafio is None:
        raise HTTPException(401, detail=_ETAPA_INVALIDA)
    return seguranca.hash_token(desafio)


def _sessao_anterior(request: Request) -> bytes | None:
    anterior = token_do_cookie(request)
    return seguranca.hash_token(anterior) if anterior else None


def _prova(tipo: str, codigo: str, segredo: str | None) -> tuple[int | None, bytes | None]:
    """(passo, hash do código de recuperação); (None, None) = recusada sem ir ao banco."""
    if tipo == "totp":
        assert segredo is not None
        return mfa.passo_aceito(segredo, codigo), None
    return None, mfa.hash_codigo(codigo)


@router.post("/cadastro/iniciar", responses={401: {}, 409: {}, 429: {}, 503: {}})
def cadastro_iniciar(request: Request, db: DbAuthDep) -> CadastroOut:
    desafio_hash = _desafio(request)
    linha = abrir(db, seguranca.ip_cliente(request), desafio_hash=desafio_hash)
    if linha is None:
        raise HTTPException(401, detail=_ETAPA_INVALIDA)
    if linha.finalidade not in ("cadastro", "troca"):
        raise HTTPException(409, detail="Etapa fora de ordem")
    try:
        if linha.pend_fator_id is None:
            fator = uuid.uuid4()
            cifrado = mfa.cifrar(mfa.novo_segredo(), linha.tenant_id, linha.usuario_id, fator)
            with erros_de_negocio():
                pend = db.execute(
                    text("SELECT * FROM auth_2fa_pendente(:d, :f, :k, :c, :n)"),
                    {
                        "d": desafio_hash,
                        "f": fator,
                        "k": cifrado.chave_id,
                        "c": cifrado.cifra,
                        "n": cifrado.nonce,
                    },
                ).one()
            fator_id, dado = pend.fator_id, mfa.Cifrado(pend.chave_id, pend.cifra, pend.nonce)
        else:
            fator_id = linha.pend_fator_id
            dado = mfa.Cifrado(linha.pend_chave_id, linha.pend_cifra, linha.pend_nonce)
        segredo = mfa.decifrar(dado, linha.tenant_id, linha.usuario_id, fator_id)
    except mfa.ChaveIndisponivel:
        raise indisponivel() from None
    return CadastroOut(uri_otpauth=mfa.uri_cadastro(segredo, fator_id), chave_manual=segredo)


@router.post("/cadastro/confirmar", responses={401: {}, 409: {}, 429: {}, 503: {}})
def cadastro_confirmar(
    dados: ConfirmarIn, request: Request, response: Response, db: DbAuthDep
) -> CodigosOut:
    ip = seguranca.ip_cliente(request)
    desafio_hash = _desafio(request)
    linha = abrir(db, ip, desafio_hash=desafio_hash)
    if linha is None:
        raise HTTPException(401, detail=_ETAPA_INVALIDA)
    if linha.finalidade not in ("cadastro", "troca") or linha.pend_fator_id is None:
        raise HTTPException(409, detail="Etapa fora de ordem")
    try:
        segredo = mfa.decifrar(
            mfa.Cifrado(linha.pend_chave_id, linha.pend_cifra, linha.pend_nonce),
            linha.tenant_id,
            linha.usuario_id,
            linha.pend_fator_id,
        )
    except mfa.ChaveIndisponivel:
        raise indisponivel() from None
    passo = mfa.passo_aceito(segredo, dados.codigo)
    if passo is None:
        raise falhou(db, ip, desafio_hash=desafio_hash)
    codigos = mfa.novos_codigos()
    token = seguranca.novo_token()
    with erros_de_negocio():
        expira = db.execute(
            text("SELECT auth_2fa_confirmar(:d, :p, :c, :s, :a, :ip, :ua)"),
            {
                "d": desafio_hash,
                "p": passo,
                "c": [mfa.hash_codigo(c) for c in codigos],
                "s": seguranca.hash_token(token),
                "a": _sessao_anterior(request),
                "ip": seguranca.truncar_ip(ip),
                "ua": user_agent(request),
            },
        ).scalar_one()
    gravar_cookie(response, token, expira)
    apagar_cookie_desafio(response)
    return CodigosOut(codigos_recuperacao=codigos)


@router.post("/verificar", status_code=204, responses={401: {}, 409: {}, 429: {}, 503: {}})
def verificar(dados: VerificarIn, request: Request, response: Response, db: DbAuthDep) -> None:
    ip = seguranca.ip_cliente(request)
    desafio_hash = _desafio(request)
    linha = abrir(db, ip, desafio_hash=desafio_hash)
    if linha is None:
        raise HTTPException(401, detail=_ETAPA_INVALIDA)
    if linha.finalidade != "login":
        raise HTTPException(409, detail="Etapa fora de ordem")
    segredo = segredo_ativo(linha)
    passo, codigo_hash = _prova(dados.tipo, dados.codigo, segredo)
    if passo is None and codigo_hash is None:
        raise falhou(db, ip, desafio_hash=desafio_hash)
    token = seguranca.novo_token()
    with erros_de_negocio():
        expira = db.execute(
            text("SELECT auth_2fa_verificar(:d, :p, :c, :s, :a, :ip, :ua)"),
            {
                "d": desafio_hash,
                "p": passo,
                "c": codigo_hash,
                "s": seguranca.hash_token(token),
                "a": _sessao_anterior(request),
                "ip": seguranca.truncar_ip(ip),
                "ua": user_agent(request),
            },
        ).scalar_one()
    if expira is None:  # passo repetido/antigo ou código já usado
        raise falhou(db, ip, desafio_hash=desafio_hash)
    gravar_cookie(response, token, expira)
    apagar_cookie_desafio(response)


@router.post("/adiar", status_code=204, responses={401: {}, 409: {}, 503: {}})
def adiar(request: Request, response: Response, db: DbAuthDep) -> None:
    ip = seguranca.ip_cliente(request)
    desafio_hash = _desafio(request)
    token = seguranca.novo_token()
    with erros_de_negocio():
        expira = db.execute(
            text("SELECT auth_2fa_adiar(:d, :s, :a, :ip, :ua)"),
            {
                "d": desafio_hash,
                "s": seguranca.hash_token(token),
                "a": _sessao_anterior(request),
                "ip": seguranca.truncar_ip(ip),
                "ua": user_agent(request),
            },
        ).scalar_one()
    gravar_cookie(response, token, expira)
    apagar_cookie_desafio(response)


@router.post("/cancelar", status_code=204, responses={503: {}})
def cancelar(request: Request, response: Response, db: DbAuthDep) -> None:
    desafio = desafio_do_cookie(request)
    if desafio:
        db.execute(text("SELECT auth_2fa_cancelar(:d)"), {"d": seguranca.hash_token(desafio)})
    apagar_cookie_desafio(response)


def auditar_senha_errada(
    db: Session, email: str, evento: Literal["login_falha", "senha_falha"], ip: str
) -> None:
    """Spec 056: confirma o registro antes do 401. A chamada é a mesma com ou sem conta."""
    db.execute(
        text("SELECT auth_senha_errada(:e, :ev, :ip)"),
        {"e": seguranca.canonizar_email(email), "ev": evento, "ip": seguranca.truncar_ip(ip)},
    )
    db.commit()


def reautenticar(db: Session, usuario: UsuarioAtual, senha: str, ip: str) -> int:
    """Senha atual com o limite do login (spec 013, regra 7); Argon2 fora da transação. Devolve a
    versão da credencial conferida (spec 056)."""
    chave = seguranca.chave_email(usuario.email)
    limite = db.execute(
        text("SELECT bloqueado, retry_after FROM auth_registrar_tentativa(:c, :ip)"),
        {"c": chave, "ip": grupo_ip(ip)},
    ).one()
    if limite.bloqueado:
        db.commit()
        raise muitas_tentativas(limite.retry_after)
    credencial = db.execute(
        text("SELECT usuario_id, senha_hash, credencial_versao FROM auth_credencial(:e)"),
        {"e": usuario.email},
    ).first()
    db.commit()
    senha_hash = credencial.senha_hash if credencial else None
    if (
        not seguranca.verificar_senha(senha_hash, senha)
        or credencial is None
        or credencial.usuario_id != usuario.id
    ):
        auditar_senha_errada(db, usuario.email, "senha_falha", ip)
        raise HTTPException(401, detail="Senha ou código inválido")
    # Acerto zera o contador do e-mail, como no login: reautenticar não pode bloquear a conta.
    db.execute(text("SELECT auth_reautenticacao_ok(:c)"), {"c": chave})
    db.commit()
    versao: int = credencial.credencial_versao
    return versao


@router.post("/troca/iniciar", status_code=202, responses={401: {}, 403: {}, 429: {}, 503: {}})
def troca_iniciar(
    dados: TrocaIn,
    request: Request,
    response: Response,
    usuario: UsuarioAtualDep,
    db: DbAuthDep,
) -> TrocaOut:
    ip = seguranca.ip_cliente(request)
    token = token_do_cookie(request)
    assert token is not None  # usuario_atual já exigiu
    sessao_hash = seguranca.hash_token(token)
    reautenticar(db, usuario, dados.senha, ip)
    linha = abrir(db, ip, sessao_hash=sessao_hash)
    if linha is None:
        raise HTTPException(403, detail="Entre com o 2FA para trocar o autenticador")
    segredo = segredo_ativo(linha)
    passo, codigo_hash = _prova(dados.tipo, dados.codigo, segredo)
    if passo is None and codigo_hash is None:
        raise falhou(db, ip, sessao_hash=sessao_hash, detalhe="Senha ou código inválido")
    desafio = seguranca.novo_token()
    anterior = desafio_do_cookie(request)
    with erros_de_negocio():
        expira = db.execute(
            text("SELECT auth_2fa_troca_iniciar(:s, :p, :c, :d, :a, :ip)"),
            {
                "s": sessao_hash,
                "p": passo,
                "c": codigo_hash,
                "d": seguranca.hash_token(desafio),
                "a": seguranca.hash_token(anterior) if anterior else None,
                "ip": seguranca.truncar_ip(ip),
            },
        ).scalar_one()
    if expira is None:
        raise falhou(db, ip, sessao_hash=sessao_hash, detalhe="Senha ou código inválido")
    gravar_cookie_desafio(response, desafio, expira)
    return TrocaOut(etapa="trocar", expira_em=expira)
