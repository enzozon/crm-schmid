"""/base-corretores: lista da base e fila de revisão (spec 011, telas). Leitura: todo papel
interno (RLS 0008, Q21); o corretor do portal nunca chega aqui (allowlist em main.py). Fila:
todo papel interno lê, sem máscara (spec 011b P2); decidir/desfazer só gestor (Q22; a RLS
fila_revisao_decidir e revisao_gravar_vinculo também exigem). Nada de
CPF/CNPJ em log; mensagens de erro são códigos fixos."""

import logging
import uuid
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi import Path as PathParam
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.auth.deps import DbDep, UsuarioAtual, exige_papel
from app.base_corretores import consultas as q
from app.base_corretores import receita
from app.base_corretores import schemas as s
from app.base_corretores.exportar_excel import TIPO_XLSX, gerar
from app.base_corretores.revisao import ErroDecisao
from app.exportacoes import auditar_exportacao

PAPEIS_INTERNOS = ("gestor", "administrativo", "comercial")
InternoDep = Annotated[UsuarioAtual, Depends(exige_papel(*PAPEIS_INTERNOS))]
GestorDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]

router = APIRouter(
    prefix="/base-corretores",
    tags=["base-corretores"],
    dependencies=[Depends(exige_papel(*PAPEIS_INTERNOS))],
    responses={401: {}, 403: {}},
)

_HTTP_ERRO = {
    "item_inexistente": 404,
    "ja_resolvido": 409,
    "conflito": 409,
    "decisao_final": 409,
    "alterado_depois": 409,
    "corretor_anonimizado": 409,
    "sem_permissao": 403,
}


@contextmanager
def erros_fila() -> Iterator[None]:
    """Erro de decisão vira HTTP com o código curto; a transação da requisição é desfeita."""
    try:
        yield
    except ErroDecisao as erro:
        codigo = str(erro)
        raise HTTPException(_HTTP_ERRO.get(codigo, 422), detail=codigo) from None
    except (KeyError, TypeError, ValueError):  # payload fora do formato do tipo
        raise HTTPException(422, detail="payload_invalido") from None
    except DBAPIError as erro:
        codigo = q.codigo_sql(erro)
        if codigo == "banco":
            raise
        raise HTTPException(_HTTP_ERRO[codigo], detail=codigo) from None


class ArquivoExcel(Response):
    media_type = TIPO_XLSX


def _ocultar_cnpj_httpx(registro: logging.LogRecord) -> bool:
    args = registro.args
    if isinstance(args, tuple) and len(args) > 1 and isinstance(args[1], httpx.URL):
        url = str(args[1])
        for prefixo in (receita.BRASILAPI, receita.RECEITAWS):
            if url.startswith(prefixo.split("{")[0]):
                registro.args = (args[0], prefixo.format("[mascarado]"), *args[2:])
                break
    return True


logging.getLogger("httpx").addFilter(_ocultar_cnpj_httpx)
_lock_receita = Lock()
_vagas_receita = BoundedSemaphore(4)
_TTL_RECEITA = 24 * 60 * 60
_LIMITE_CACHE_RECEITA = 1024
_cache_receita: OrderedDict[str, tuple[float, s.ReceitaSaida]] = OrderedDict()
_proxima_receitaws = 0.0


def _reservar_receitaws() -> bool:
    global _proxima_receitaws  # noqa: PLW0603
    with _lock_receita:
        agora = monotonic()
        if agora < _proxima_receitaws:
            return False
        _proxima_receitaws = agora + receita.INTERVALO_RECEITAWS
        return True


@router.get(
    "/exportar.xlsx",
    response_class=ArquivoExcel,
    responses={200: {"content": {TIPO_XLSX: {"schema": {"type": "string", "format": "binary"}}}}},
)
def exportar(
    usuario: InternoDep,
    db: DbDep,
    busca: Annotated[str | None, Query(max_length=200)] = None,
    seguradora: Annotated[str | None, Query(max_length=40)] = None,
    situacao: Annotated[list[s.FiltroSituacao] | None, Query()] = None,
) -> ArquivoExcel:
    itens = q.listar_base(db, usuario.tenant_id, busca, seguradora, situacao).itens
    seguradoras = q.seguradoras(db)
    if seguradora and seguradora not in {x.codigo for x in seguradoras}:
        seguradora = "desconhecida"  # texto livre na URL: não vai para a auditoria
    filtros = {"busca": busca, "seguradora": seguradora, "situacao": situacao}
    auditar_exportacao(db, "base", filtros, len(itens))
    return ArquivoExcel(
        gerar(itens, seguradoras),
        headers={
            "Content-Disposition": f'attachment; filename="base-digital-{date.today()}.xlsx"',
            "Cache-Control": "no-store",
        },
    )


def _buscar_receita(cliente: httpx.Client, url: str) -> tuple[s.ReceitaSaida | None, bool]:
    try:
        resposta = cliente.get(url, timeout=2.0)
        if resposta.status_code == 404:
            return None, True
        if resposta.status_code != 200:
            return None, False
        dados = resposta.json()
    except (httpx.HTTPError, ValueError):
        return None, False
    if isinstance(dados, dict) and receita._valido(dados):
        return s.ReceitaSaida(**receita._interpretar(dados)._asdict()), False
    ausente = (
        isinstance(dados, dict)
        and resposta.request.url.host == "receitaws.com.br"
        and dados.get("status") == "ERROR"
        and "não encontrad" in str(dados.get("message", "")).lower()
    )
    return None, ausente


@router.post("/receita", responses={404: {}, 503: {}})
def consultar_receita(corpo: s.ReceitaEntrada) -> s.ReceitaSaida:
    with _lock_receita:
        entrada = _cache_receita.get(corpo.cnpj)
        if entrada is not None:
            expira, dados_cache = entrada
            if expira > monotonic():
                _cache_receita.move_to_end(corpo.cnpj)
                return dados_cache
            del _cache_receita[corpo.cnpj]
    if not _vagas_receita.acquire(blocking=False):
        raise HTTPException(503, detail="receita_indisponivel")
    try:
        with receita.cliente_http() as cliente:
            dados, ausente = _buscar_receita(cliente, receita.BRASILAPI.format(corpo.cnpj))
            if dados is None and _reservar_receitaws():
                dados, ausente_reserva = _buscar_receita(
                    cliente, receita.RECEITAWS.format(corpo.cnpj)
                )
                ausente = ausente or ausente_reserva
    finally:
        _vagas_receita.release()
    if dados is None:
        if ausente:
            raise HTTPException(404, detail="cnpj_nao_encontrado")
        raise HTTPException(503, detail="receita_indisponivel")
    with _lock_receita:
        _cache_receita[corpo.cnpj] = (monotonic() + _TTL_RECEITA, dados)
        _cache_receita.move_to_end(corpo.cnpj)
        if len(_cache_receita) > _LIMITE_CACHE_RECEITA:
            _cache_receita.popitem(last=False)
    return dados


@router.get("")
def listar(
    usuario: InternoDep,
    db: DbDep,
    busca: Annotated[str | None, Query(max_length=200)] = None,
    seguradora: Annotated[str | None, Query(max_length=40)] = None,
    situacao: Annotated[list[s.FiltroSituacao] | None, Query()] = None,
    pagina: Annotated[int, Query(ge=1, le=100_000)] = 1,
    por_pagina: Annotated[int, Query(ge=1, le=200)] = 50,
) -> s.PaginaBase:
    return q.listar_base(db, usuario.tenant_id, busca, seguradora, situacao, pagina, por_pagina)


@router.get("/seguradoras")
def seguradoras(db: DbDep) -> list[s.Seguradora]:
    return q.seguradoras(db)


@router.get("/revisao")
def fila(
    _interno: InternoDep,
    db: DbDep,
    tipo: Annotated[str | None, Query(max_length=40)] = None,
    pagina: Annotated[int, Query(ge=1, le=100_000)] = 1,
    por_pagina: Annotated[int, Query(ge=1, le=200)] = 50,
) -> s.FilaRevisao:
    return q.fila(db, tipo, pagina, por_pagina)


@router.post("/revisao/{fila_id}/decisao", responses={404: {}, 409: {}, 422: {}})
def decidir(fila_id: int, corpo: s.DecisaoEntrada, gestor: GestorDep, db: DbDep) -> s.DecisaoSaida:
    with erros_fila():
        q.travar_decisao(db, fila_id, corpo)
        decisao = q.decidir(db, gestor.tenant_id, gestor.id, fila_id, corpo)
    pedidos = q.concluir_pedidos(db)
    return s.DecisaoSaida(id=fila_id, decisao=decisao, **pedidos.model_dump())


@router.post("/revisao/{fila_id}/desfazer", responses={404: {}, 409: {}})
def desfazer(fila_id: int, _gestor: GestorDep, db: DbDep) -> None:
    """revisao_desfazer (0010): 409 decisao_final (sem estado guardado ou mais de 90 dias),
    alterado_depois (o banco mudou depois da decisão) ou corretor_anonimizado."""
    with erros_fila():
        q.desfazer(db, fila_id)


@router.post("/revisao/pre-aprovados/aprovar")
def aprovar_pre_aprovados(gestor: GestorDep, db: DbDep) -> s.LoteSaida:
    # não conclui pedidos: o casamento é por nome e concluído não tem volta (spec 033, regra 5)
    aplicados, erros = q.aprovar_pre_aprovados(db, gestor.tenant_id, gestor.id)
    return s.LoteSaida(aplicados=aplicados, erros=[s.ErroLote(id=i, codigo=c) for i, c in erros])


@router.get("/inativacoes")
def inativacoes(
    db: DbDep, status: Annotated[s.StatusInativacao, Query()] = "pendente"
) -> list[s.SolicitacaoInativacao]:
    return q.inativacoes(db, status)


@router.post(
    "/inativacoes/{solicitacao_id}/decisao",
    status_code=204,
    responses={404: {}, 409: {}, 422: {}},
)
def decidir_inativacao(
    solicitacao_id: uuid.UUID, corpo: s.InativacaoDecisao, gestor: GestorDep, db: DbDep
) -> None:
    """Aprovar leva o corretor para a etapa inativo; a decisão é final."""
    with erros_fila():
        q.decidir_inativacao(db, gestor.id, solicitacao_id, corpo)


@router.get("/{corretor_id}", responses={404: {}})
def ficha(corretor_id: uuid.UUID, db: DbDep) -> s.Ficha:
    """Ficha do corretor; 404 também para outro tenant/fora da carteira (RLS esconde a linha)."""
    f = q.ficha(db, corretor_id)
    if f is None:
        raise HTTPException(404, detail="corretor_inexistente")
    return f


@contextmanager
def erros_cadastro_base() -> Iterator[None]:
    try:
        yield
    except DBAPIError as erro:
        codigo = getattr(erro.orig, "sqlstate", None) or ""
        resposta = {
            "42501": (403, "sem_permissao"),
            "23503": (404, "referencia_inexistente"),
            "23514": (422, "dados_invalidos"),
            "23502": (422, "dados_invalidos"),
            "CR404": (404, "referencia_inexistente"),
            "CR409": (409, "conflito"),
            "CR422": (422, "dados_invalidos"),
        }.get(codigo)
        if resposta is None:
            raise
        raise HTTPException(*resposta) from None


def _corretor_para_gravacao(db: DbDep, corretor_id: uuid.UUID, usuario: UsuarioAtual) -> None:
    # A 0008 permite registrar contato em qualquer carteira (Q22). O cadastro
    # manual exige a própria carteira para comercial, inclusive durante a gravação.
    linha = db.execute(
        text(
            "SELECT responsavel_id FROM corretores WHERE id = :id"
            " AND anonimizado_em IS NULL FOR NO KEY UPDATE"
        ),
        {"id": corretor_id},
    ).first()
    if linha is None:
        raise HTTPException(404, detail="corretor_inexistente")
    if usuario.papel == "comercial" and linha.responsavel_id != usuario.id:
        raise HTTPException(403, detail="sem_permissao")


_CONTATO_COLUNAS = "id, nome, telefone, email, cargo, principal"


@router.post("/{corretor_id}/contatos", status_code=201, responses={404: {}, 422: {}})
def criar_contato(
    corretor_id: uuid.UUID, corpo: s.ContatoCriar, usuario: InternoDep, db: DbDep
) -> s.Contato:
    with erros_cadastro_base():
        _corretor_para_gravacao(db, corretor_id, usuario)
        linha = (
            db.execute(
                text(
                    "INSERT INTO contatos_corretor"
                    " (tenant_id, corretor_id, nome, telefone, email, cargo, principal)"
                    " VALUES (:tenant_id, :corretor_id, :nome, :telefone, :email,"
                    " :cargo, :principal)"
                    f" RETURNING {_CONTATO_COLUNAS}"
                ),
                {**corpo.model_dump(), "tenant_id": usuario.tenant_id, "corretor_id": corretor_id},
            )
            .mappings()
            .one()
        )
    return s.Contato.model_validate(linha)


@router.patch("/{corretor_id}/contatos/{contato_id}", responses={404: {}, 422: {}})
def editar_contato(
    corretor_id: uuid.UUID,
    contato_id: uuid.UUID,
    corpo: s.ContatoEditar,
    usuario: InternoDep,
    db: DbDep,
) -> s.Contato:
    campos = corpo.model_dump(exclude_unset=True)
    filtro = "WHERE id = :contato_id AND corretor_id = :corretor_id"
    params = {**campos, "contato_id": contato_id, "corretor_id": corretor_id}
    with erros_cadastro_base():
        _corretor_para_gravacao(db, corretor_id, usuario)
        if campos:
            sets = ", ".join(f"{campo} = :{campo}" for campo in campos)
            sql = f"UPDATE contatos_corretor SET {sets} {filtro} RETURNING {_CONTATO_COLUNAS}"
        else:
            sql = f"SELECT {_CONTATO_COLUNAS} FROM contatos_corretor {filtro}"
        linha = db.execute(text(sql), params).mappings().one_or_none()
    if linha is None:
        raise HTTPException(404, detail="contato_inexistente")
    return s.Contato.model_validate(linha)


@router.put(
    "/{corretor_id}/vinculos/{seguradora}",
    responses={404: {}, 409: {}, 422: {}},
)
def gravar_vinculo(
    corretor_id: uuid.UUID,
    seguradora: Annotated[str, PathParam(min_length=1, max_length=40)],
    corpo: s.VinculoEditar,
    _usuario: InternoDep,
    db: DbDep,
) -> s.PedidosConcluidos:
    """vinculo_gravar_manual (0008a) aplica a Q22: comercial só nos seus. Inexistente, alheio e
    sem permissão dão o mesmo 404 (não revela existência)."""
    if not db.execute(
        text("SELECT 1 FROM seguradoras WHERE codigo = :seguradora"), {"seguradora": seguradora}
    ).scalar():
        raise HTTPException(404, detail="seguradora_inexistente")
    q.travar_corretor(db, corretor_id)
    try:
        db.execute(
            text("SELECT public.vinculo_gravar_manual(:corretor, :seguradora, :status)"),
            {
                "corretor": corretor_id,
                "seguradora": seguradora,
                "status": corpo.situacao or "nao_verificado",
            },
        )
    except DBAPIError as erro:
        resposta = {
            "42501": (404, "corretor_inexistente"),
            "CR409": (409, "corretor_anonimizado"),
            "CR422": (422, "dados_invalidos"),
        }.get(getattr(erro.orig, "sqlstate", None) or "")
        if resposta is None:
            raise
        raise HTTPException(*resposta) from None
    return q.concluir_pedidos(db)
