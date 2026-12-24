"""Rotas públicas do portal (spec 017e): só as publico_* pelo crm_publico, sem sessão.

Chega pelo host hero-api (Caddy encaminha só /api/publico/*). CORS restrito à origem do portal,
sem credenciais (no main). Nenhuma resposta ecoa dado enviado.
"""

import json
import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.base_corretores.receita import _situacao
from app.base_corretores.susep import ATIVAS
from app.corretores.schemas import cnpj_valido
from app.publico import cep as consulta_cep
from app.publico import cnpj as consulta_cnpj
from app.publico import documentos as docs
from app.publico import rascunho
from app.publico.aceite import TERMO_VERSAO, sha256_aceite
from app.publico.config import get_publico_settings
from app.publico.db import sessao_publico
from app.publico.pedido import (
    CHAVES_COMPLEMENTO,
    DOCUMENTOS_REMOVIDOS,
    Aceite,
    CompletarDados,
    CompletarEntrada,
    CompletarLer,
    CompletarPerguntas,
    CompletarValido,
    PedidoCriado,
    PedidoEntrada,
    campo_complemento,
    campo_inss_e_outra,
    campo_invalido,
    campo_perguntas,
    campo_regime_tributario,
    hash_token,
    novo_token,
    uniao,
)
from app.publico.seguranca import Limite, exigir, ip_publico, validar_turnstile

# aplicado no main, antes do parser (CorpoPequenoNoPublico); o pedido completo com as 13
# seguradoras e a Ciência de cada uma passa de 2 KB (spec 017f); com 10 sócios passa de 8 KB
# (spec 026). O Caddy corta em 16 KB.
CORPO_MAXIMO = 16384
# fora do corte de CORPO_MAXIMO no main: lê o corpo em streaming com o próprio limite (017g)
ROTAS_STREAMING = frozenset({"/publico/documentos"})
MINUTO = 60.0

LIMITES = {
    "cep_ip": Limite(10, MINUTO),
    "cep_global": Limite(60, MINUTO),
    "cnpj_ip": Limite(10, MINUTO),
    "cnpj_cnpj": Limite(5, MINUTO),
    "cnpj_global": Limite(60, MINUTO),
    "requisitos_ip": Limite(60, MINUTO),
    "eventos_ip": Limite(30, MINUTO),
    "eventos_global": Limite(600, MINUTO),
    "pedido_ip": Limite(5, MINUTO),
    "pedido_cnpj": Limite(3, MINUTO),
    "pedido_global": Limite(30, MINUTO),
    "completar_ler_ip": Limite(20, MINUTO),
    "completar_ip": Limite(5, MINUTO),
    "completar_global": Limite(30, MINUTO),
    "documento_ip": Limite(20, MINUTO),
    "documento_global": Limite(120, MINUTO),
    "rascunho_ip": Limite(5, MINUTO),
    "rascunho_global": Limite(60, MINUTO),
    "salvar_ip": Limite(30, MINUTO),
    "salvar_global": Limite(600, MINUTO),
    "ler_ip": Limite(20, MINUTO),
    "ler_global": Limite(300, MINUTO),
    "descartar_ip": Limite(10, MINUTO),
    "descartar_global": Limite(120, MINUTO),
    "funil_ip": Limite(60, MINUTO),
    "funil_global": Limite(1200, MINUTO),
}


def _origem_do_portal(request: Request) -> None:
    """POST só com Origin exata de uma origem do portal (o CSRF do CRM não vale aqui)."""
    origens = get_publico_settings().origens
    if request.method == "POST" and request.headers.get("origin") not in origens:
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


@router.get("/cep/{cep}", responses={404: {}})
async def consultar_cep(
    request: Request, cep: Annotated[str, Path(pattern=r"^[0-9]{8}$")]
) -> consulta_cep.CepSaida:
    """Consulta CEP sem Turnstile, pois o dado é público e a consulta é barata."""

    exigir(LIMITES["cep_ip"], ip_publico(request))
    exigir(LIMITES["cep_global"], "*")
    saida = await consulta_cep.consultar(cep)
    if saida == "ausente":
        raise HTTPException(404, detail="cep_nao_encontrado")
    if saida == "falha":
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


def _requisitos(db: Session) -> list[dict[str, object]]:
    with erros_publico():
        linhas = db.execute(text("SELECT * FROM publico_requisitos()")).mappings().all()
    if not linhas:
        raise HTTPException(503, detail="portal_indisponivel")
    return [dict(r) for r in linhas]


def _conferir_aceite(aceite: Aceite, linhas: list[dict[str, object]]) -> None:
    """Regra 14: versão e hash têm de ser os do texto canônico do servidor (app.publico.aceite),
    com a Ciência das seguradoras na ordem em que o cliente as exibiu."""
    nomes = {str(r["seguradora"]): str(r["nome"]) for r in linhas}
    if not set(aceite.seguradoras_ciencia) <= set(nomes):
        raise HTTPException(422, detail={"campo": "aceite.seguradoras_ciencia"})
    esperado = sha256_aceite(nomes[s] for s in aceite.seguradoras_ciencia)
    if aceite.termo_versao != TERMO_VERSAO or aceite.texto_sha256 != esperado:
        raise HTTPException(422, detail={"campo": "aceite"})


@router.post("/pedidos", status_code=201, responses={403: {}, 413: {}, 422: {}})
def criar_pedido(request: Request, db: SessaoPublico, pedido: PedidoEntrada) -> PedidoCriado:
    """Regras 3–6 e 14 (spec 017f). Resposta igual com ou sem pedido anterior do CNPJ (regra
    4); o token "completar" sai só aqui, uma vez (D8), e o banco guarda só o hash."""
    ip = ip_publico(request)
    exigir(LIMITES["pedido_ip"], ip)
    validar_turnstile(request, "pedido", ip)
    exigir(LIMITES["pedido_global"], "*")
    exigir(LIMITES["pedido_cnpj"], pedido.cnpj)
    # só SUSEP ativa (não confia no front); SUSEP fora do ar não barra: a equipe confere.
    # Antes da 1ª query: a sessão é lazy e não segura conexão durante a consulta (até 5 s).
    reg = consulta_cnpj.situacao_susep(pedido.cnpj)
    if reg is None:
        raise HTTPException(422, detail={"campo": "cnpj", "codigo": "susep_nao_encontrada"})
    if reg != "indisponivel" and (_situacao(reg[1]) or "") not in ATIVAS:  # caixa e acento
        detalhe = {"campo": "cnpj", "codigo": "susep_inativa", "situacao": reg[1]}
        raise HTTPException(422, detail=detalhe)
    linhas = _requisitos(db)
    if not set(pedido.seguradoras) <= {str(r["seguradora"]) for r in linhas}:
        raise HTTPException(422, detail={"campo": "seguradoras"})
    campos, _documentos = uniao(linhas, pedido.seguradoras)
    if campo := campo_invalido(pedido, campos):
        raise HTTPException(422, detail={"campo": campo})
    # spec 026, regra 2: Receita só do cache da etapa 1 (sem consulta nova); sem dado = nulo
    receita = consulta_cnpj.receita_do_pedido(pedido.cnpj)
    capital = receita.capital_social if receita else None
    if campo := campo_complemento(pedido, cnpj=pedido.cnpj, capital=capital):
        raise HTTPException(422, detail={"campo": campo})
    _conferir_aceite(pedido.aceite, linhas)
    # a função grava esta versão só se ainda for a vigente (mesmo snapshot da validação)
    escolhidas = set(pedido.seguradoras)
    versoes = {str(r["seguradora"]): r["versao"] for r in linhas if r["seguradora"] in escolhidas}
    # spec 020, regra 7: o token do rascunho só vincula; nunca entra no jsonb do pedido
    corpo = pedido.model_dump(mode="json", exclude={"rascunho_token"})
    dados = {k: v for k, v in corpo.items() if v is not None or k not in CHAVES_COMPLEMENTO} | {
        "requisitos_versao": versoes,
        "data_fundacao": (
            receita.data_abertura.isoformat() if receita and receita.data_abertura else None
        ),
        "capital_social": capital,
        "nome_fantasia": (receita.nome_fantasia or receita.razao_social) if receita else None,
    }
    if reg == "indisponivel":  # sem coluna própria: o selo "Autopreenchimento falhou" pede revisão
        dados["autopreenchimento_falhou"] = True
    rascunho_hash = hash_token(pedido.rascunho_token) if pedido.rascunho_token else None
    token, token_hash = novo_token()
    with erros_publico():
        protocolo = db.execute(
            text("SELECT publico_criar_pedido(CAST(:d AS jsonb), :h, :r)"),
            {"d": json.dumps(dados), "h": token_hash, "r": rascunho_hash},
        ).scalar_one()
        db.commit()  # antes de devolver o token: link de pedido não gravado não sai
    return PedidoCriado(protocolo=protocolo, token=token)


@router.post("/completar/ler", responses={403: {}, 413: {}, 422: {}})
def ler_completar(request: Request, db: SessaoPublico, entrada: CompletarLer) -> CompletarValido:
    """Token no corpo (nunca no caminho nem na query): devolve validade e requisitos documentais."""
    exigir(LIMITES["completar_ler_ip"], ip_publico(request))
    token_hash = hash_token(entrada.token)
    with erros_publico():
        linha = db.execute(
            text("SELECT * FROM publico_completar_documentos(:h)"), {"h": token_hash}
        ).one()
        socios = db.execute(
            text("SELECT * FROM publico_completar_situacao(:h)"), {"h": token_hash}
        ).one()
        perguntas = db.execute(
            text("SELECT publico_completar_perguntas_faltando(:h)"), {"h": token_hash}
        ).scalar_one()
        equipe = db.execute(
            text("SELECT publico_completar_equipe(:h)"), {"h": token_hash}
        ).scalar_one()
    # o que a equipe já anexou não é pedido de novo (a cota do banco conta os dois)
    anexados = equipe["documentos"] if equipe else {}
    documentos = [
        d | {"max": d["max"] - anexados.get(d["tipo"], 0)}
        for d in linha.documentos
        if d["tipo"] not in DOCUMENTOS_REMOVIDOS
    ]
    return CompletarValido(
        expira_em=linha.expira_em.date().isoformat(),
        documentos=[d for d in documentos if d["max"] > 0],
        socios=socios.socios,
        faltam_dados=socios.faltam_dados,
        socios_susep=socios.socios_susep,
        perguntas=perguntas,
        equipe=equipe,
    )


@router.post("/completar", status_code=204, responses={403: {}, 413: {}, 422: {}})
def completar(request: Request, db: SessaoPublico, entrada: CompletarEntrada) -> None:
    """Só adiciona seguradoras ao pedido do token, com aceite próprio (regras 5 e 14).
    A resposta não diz se algum par foi criado. Pedido da equipe (spec 044): aceita só as
    seguradoras que aguardam aceite, e a corretora pode apontar erro em texto livre."""
    ip = ip_publico(request)
    exigir(LIMITES["completar_ip"], ip)
    validar_turnstile(request, "completar", ip)
    exigir(LIMITES["completar_global"], "*")
    aceita = entrada.erro_apontado is None or bool(entrada.seguradoras) or entrada.aceite
    if aceita and not entrada.seguradoras:
        raise HTTPException(422, detail={"campo": "seguradoras"})
    if aceita and entrada.aceite is None:
        raise HTTPException(422, detail={"campo": "aceite"})
    if entrada.aceite is not None:
        _conferir_aceite(entrada.aceite, _requisitos(db))
    dados = entrada.model_dump(include={"seguradoras", "aceite"})
    token_hash = hash_token(entrada.token)
    with erros_publico():
        if aceita:
            db.execute(
                text("SELECT publico_completar_pedido(:h, CAST(:d AS jsonb))"),
                {"h": token_hash, "d": json.dumps(dados)},
            )
        if entrada.erro_apontado is not None:
            db.execute(
                text("SELECT publico_completar_apontar(:h, :t)"),
                {"h": token_hash, "t": entrada.erro_apontado},
            )
        db.commit()  # confirma a gravação antes de responder 204


@router.post("/completar/dados", status_code=204, responses={403: {}, 413: {}, 422: {}})
def completar_dados(request: Request, db: SessaoPublico, entrada: CompletarDados) -> None:
    """Spec 026, regra 7: sócios e perguntas novas de pedido antigo, uma vez só (depois, só
    a equipe corrige: 422 ja_preenchido). A soma das quotas o banco confere com o capital."""
    ip = ip_publico(request)
    exigir(LIMITES["completar_ip"], ip)
    validar_turnstile(request, "completar", ip)
    exigir(LIMITES["completar_global"], "*")
    if campo := campo_regime_tributario(
        entrada.simples, entrada.regime_tributario
    ) or campo_complemento(entrada):
        raise HTTPException(422, detail={"campo": campo})
    dados = entrada.model_dump(mode="json", exclude={"token", "simples"})
    with erros_publico():
        db.execute(
            text("SELECT publico_completar_dados(:h, CAST(:d AS jsonb))"),
            {"h": hash_token(entrada.token), "d": json.dumps(dados)},
        )
        db.commit()


@router.post("/completar/perguntas", status_code=204, responses={403: {}, 413: {}, 422: {}})
def completar_perguntas(request: Request, db: SessaoPublico, entrada: CompletarPerguntas) -> None:
    """Spec 039: só as perguntas em aberto, sem reabrir os sócios. Todas de uma vez; resposta já
    dada não é trocada pelo link (422 ja_preenchido quando nada falta)."""
    ip = ip_publico(request)
    exigir(LIMITES["completar_ip"], ip)
    validar_turnstile(request, "completar", ip)
    exigir(LIMITES["completar_global"], "*")
    if campo := (
        campo_regime_tributario(entrada.simples, entrada.regime_tributario)
        or campo_perguntas(entrada)
        or campo_inss_e_outra(entrada)
    ):
        raise HTTPException(422, detail={"campo": campo})
    dados = entrada.model_dump(mode="json", exclude={"token", "simples"})
    with erros_publico():
        db.execute(
            text("SELECT publico_completar_perguntas(:h, CAST(:d AS jsonb))"),
            {"h": hash_token(entrada.token), "d": json.dumps(dados)},
        )
        db.commit()


_log = logging.getLogger(__name__)
TIPOS_DO_SOCIO = frozenset({"socio_rg", "socio_cpf", "socio_susep"})
CABECALHO_TOKEN = "x-completar-token"


class DocumentoEnviado(BaseModel):
    id: str


def _preparar(db: Session, token_hash: bytes, tipo: str) -> str:
    with erros_publico():
        tenant = db.execute(
            text("SELECT publico_documento_preparar(:h, :t)"), {"h": token_hash, "t": tipo}
        ).scalar_one()
        db.rollback()  # devolve a conexão ao pool antes de receber o corpo
    return str(tenant)


def _registrar(
    db: Session,
    token_hash: bytes,
    tipo: str,
    tenant: str,
    recebido: docs.Recebido,
    socio: int | None = None,
) -> str:
    with erros_publico():
        id_ = db.execute(
            text("SELECT publico_registrar_documento(:h, :t, :c, :m, :n, :s, :o)"),
            {
                "o": socio,
                "h": token_hash,
                "t": tipo,
                "c": f"{tenant}/{recebido.nome}",
                "m": recebido.mime,
                "n": recebido.tamanho,
                "s": recebido.sha256,
            },
        ).scalar_one()
        db.commit()
    return str(id_)


@router.post("/documentos", status_code=201, responses={403: {}, 408: {}, 413: {}, 422: {}})
async def enviar_documento(
    request: Request,
    db: SessaoPublico,
    tipo: Annotated[str, Query(pattern=r"^[a-z0-9_]{1,60}$")],
    extensao: Annotated[str, Query(pattern=r"^(pdf|jpg|jpeg|png)$")],
    socio: Annotated[int | None, Query(ge=1, le=10)] = None,
) -> DocumentoEnviado:
    """Spec 017g: o arquivo é o corpo (sem multipart nem nome original), escopo pelo token do
    pedido. Recusa sem gravar nada: tamanho, tipo real, extensão disfarçada, cota, disco."""
    ip = ip_publico(request)
    exigir(LIMITES["documento_ip"], ip)
    tamanho = request.headers.get("content-length", "")
    if not tamanho.isdigit() or int(tamanho) > docs.MAX_ARQUIVO:
        raise HTTPException(413, detail="corpo_grande")
    token = request.headers.get(CABECALHO_TOKEN, "")
    if not 20 <= len(token) <= 100:
        raise HTTPException(422, detail={"campo": "token"})
    if tipo in DOCUMENTOS_REMOVIDOS:
        raise HTTPException(422, detail={"campo": "tipo"})
    if (tipo in TIPOS_DO_SOCIO) != (socio is not None):  # spec 026: antes de receber o arquivo
        raise HTTPException(422, detail={"campo": "socio"})
    await run_in_threadpool(validar_turnstile, request, "documento", ip)
    exigir(LIMITES["documento_global"], "*")
    token_hash = hash_token(token)
    tenant = await run_in_threadpool(_preparar, db, token_hash, tipo)
    id_ = await docs.receber_e_registrar(
        request,
        tenant,
        extensao,
        lambda recebido: _registrar(db, token_hash, tipo, tenant, recebido, socio),
    )
    return DocumentoEnviado(id=id_)


class DocumentoRecebido(BaseModel):
    id: str
    tipo: str
    tamanho: int


def _listar(db: Session, token_hash: bytes) -> list[DocumentoRecebido]:
    with erros_publico():
        linhas = db.execute(
            text("SELECT id, tipo, tamanho FROM publico_listar_documentos(:h)"), {"h": token_hash}
        ).all()
        db.rollback()
    return [
        DocumentoRecebido(id=str(i), tipo=t, tamanho=n)
        for i, t, n in linhas
        if t not in DOCUMENTOS_REMOVIDOS
    ]


@router.get("/documentos", responses={403: {}, 422: {}})
async def listar_documentos(request: Request, db: SessaoPublico) -> list[DocumentoRecebido]:
    """Conferência depois de falha de rede no envio: o que o servidor gravou no pedido do token.
    Só leitura (sem Turnstile), com o mesmo limite por IP do envio."""
    exigir(LIMITES["documento_ip"], ip_publico(request))
    token = request.headers.get(CABECALHO_TOKEN, "")
    if not 20 <= len(token) <= 100:
        raise HTTPException(422, detail={"campo": "token"})
    return await run_in_threadpool(_listar, db, hash_token(token))


def _remover(db: Session, token_hash: bytes, documento: uuid.UUID) -> str:
    with erros_publico():
        chave = db.execute(
            text("SELECT publico_remover_documento(:h, :d)"), {"h": token_hash, "d": documento}
        ).scalar_one()
        db.commit()
    return str(chave)


@router.delete("/documentos/{documento}", status_code=204, responses={403: {}, 422: {}})
async def remover_documento(request: Request, db: SessaoPublico, documento: uuid.UUID) -> None:
    """Mesmo token e Turnstile do envio. Só documento do próprio pedido, antes de ir à
    seguradora; o arquivo sai do armazenamento depois do commit do banco. 422
    `remocao_indisponivel`: o documento não pode ser removido agora."""
    ip = ip_publico(request)
    exigir(LIMITES["documento_ip"], ip)
    token = request.headers.get(CABECALHO_TOKEN, "")
    if not 20 <= len(token) <= 100:
        raise HTTPException(422, detail={"campo": "token"})
    await run_in_threadpool(validar_turnstile, request, "documento", ip)
    exigir(LIMITES["documento_global"], "*")
    chave = await run_in_threadpool(_remover, db, hash_token(token), documento)
    try:
        docs.caminho_da_chave(chave).unlink(missing_ok=True)
    except (OSError, ValueError):
        # linha já apagada e commitada: o arquivo órfão não pode virar 500
        _log.warning("falha ao apagar arquivo do documento %s", documento)


# --- spec 020: rascunho do cadastro (token de sessão) e funil por etapa ---


@router.post("/rascunhos", status_code=201, responses={403: {}, 413: {}, 422: {}})
def criar_rascunho(
    request: Request, db: SessaoPublico, entrada: rascunho.RascunhoCriar
) -> rascunho.RascunhoCriado:
    """Regra 1: só depois do aviso aceito, com versão e hash do texto canônico do servidor."""
    ip = ip_publico(request)
    exigir(LIMITES["rascunho_ip"], ip)
    dados = rascunho.validar_dados(entrada.dados, criar=True)
    if (
        entrada.aviso_versao != rascunho.AVISO_RASCUNHO_VERSAO
        or entrada.aviso_hash != rascunho.sha256_aviso()
    ):
        raise HTTPException(422, detail={"campo": "aviso"})
    validar_turnstile(request, "rascunho", ip)
    exigir(LIMITES["rascunho_global"], "*")
    token, token_hash = novo_token()
    with erros_publico():
        db.execute(
            text("SELECT publico_rascunho_criar(:h, CAST(:d AS jsonb), :v, :a)"),
            {
                "h": token_hash,
                "d": json.dumps(dados),
                "v": entrada.aviso_versao,
                "a": bytes.fromhex(entrada.aviso_hash),
            },
        )
        db.commit()  # antes de devolver o token
    return rascunho.RascunhoCriado(token=token)


@router.post("/rascunhos/salvar", status_code=204, responses={403: {}, 413: {}, 422: {}})
def salvar_rascunho(request: Request, db: SessaoPublico, entrada: rascunho.RascunhoSalvar) -> None:
    """Regras 2 e 3: grava a etapa concluída; sem Turnstile (o token autentica a sessão)."""
    exigir(LIMITES["salvar_ip"], ip_publico(request))
    exigir(LIMITES["salvar_global"], "*")
    dados = rascunho.validar_dados(entrada.dados)
    with erros_publico():
        db.execute(
            text("SELECT publico_rascunho_salvar(:h, :e, CAST(:d AS jsonb))"),
            {"h": hash_token(entrada.token), "e": entrada.etapa, "d": json.dumps(dados)},
        )
        db.commit()


@router.post("/rascunhos/ler", responses={403: {}, 413: {}, 422: {}})
def ler_rascunho(
    request: Request, db: SessaoPublico, entrada: rascunho.RascunhoToken
) -> rascunho.RascunhoLido:
    """Única resposta com dado: só para quem tem o token."""
    exigir(LIMITES["ler_ip"], ip_publico(request))
    exigir(LIMITES["ler_global"], "*")
    with erros_publico():
        lido = db.execute(
            text("SELECT publico_rascunho_ler(:h)"), {"h": hash_token(entrada.token)}
        ).scalar_one()
    return rascunho.RascunhoLido.model_validate(lido)


@router.post("/rascunhos/descartar", status_code=204, responses={403: {}, 413: {}})
def descartar_rascunho(
    request: Request, db: SessaoPublico, entrada: rascunho.RascunhoDescartar
) -> None:
    """Regra 13 (D-20-10): apaga o rascunho e o histórico; igual se o token não existe."""
    exigir(LIMITES["descartar_ip"], ip_publico(request))
    exigir(LIMITES["descartar_global"], "*")
    with erros_publico():
        db.execute(text("SELECT publico_rascunho_descartar(:h)"), {"h": hash_token(entrada.token)})
        db.commit()


def _registrar_funil(db: Session, evento: rascunho.FunilEvento) -> None:
    with erros_publico():
        db.execute(
            text("SELECT publico_funil_evento(:e, :a, :c, :s)"),
            {"e": evento.etapa, "a": evento.acao, "c": evento.campo, "s": evento.segundos},
        )
        db.commit()


@router.post(
    "/funil",
    status_code=204,
    responses={403: {}, 413: {}, 422: {}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                tipo: {"schema": rascunho.FunilEvento.model_json_schema()}
                for tipo in ("application/json", "text/plain")
            },
        }
    },
)
async def registrar_funil(request: Request, db: SessaoPublico) -> None:
    """Regra 12: contagem anônima. Aceita text/plain (sendBeacon sem preflight); por isso lê o
    corpo e valida à mão (o CORPO_MAXIMO do main já cortou acima de 8 KB)."""
    exigir(LIMITES["funil_ip"], ip_publico(request))
    exigir(LIMITES["funil_global"], "*")
    tipo = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if tipo not in ("application/json", "text/plain"):
        raise HTTPException(422, detail={"campo": "corpo"})
    try:
        evento = rascunho.FunilEvento.model_validate_json(await request.body())
    except ValidationError as erro:
        loc = erro.errors()[0].get("loc", ()) if erro.errors() else ()
        nome = loc[0] if loc and loc[0] in rascunho.FunilEvento.model_fields else "corpo"
        raise HTTPException(422, detail={"campo": nome}) from None
    await run_in_threadpool(_registrar_funil, db, evento)
