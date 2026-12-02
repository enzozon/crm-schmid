"""/base-corretores: lista da base e fila de revisão (spec 011, telas). Leitura: todo papel
interno (RLS 0008, Q21); o corretor do portal nunca chega aqui (allowlist em main.py). Fila:
só gestor (Q22; a RLS fila_revisao_decidir e revisao_gravar_vinculo também exigem). Nada de
CPF/CNPJ em log; mensagens de erro são códigos fixos."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.auth.deps import DbDep, UsuarioAtual, exige_papel
from app.base_corretores import consultas as q
from app.base_corretores import schemas as s
from app.base_corretores.revisao import ErroDecisao

PAPEIS_INTERNOS = ("gestor", "administrativo", "comercial")
GestorDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]

router = APIRouter(
    prefix="/base-corretores",
    tags=["base-corretores"],
    dependencies=[Depends(exige_papel(*PAPEIS_INTERNOS))],
    responses={401: {}, 403: {}},
)

_HTTP_ERRO = {"item_inexistente": 404, "ja_resolvido": 409, "conflito": 409, "sem_permissao": 403}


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


@router.get("")
def listar(
    db: DbDep,
    busca: Annotated[str | None, Query(max_length=200)] = None,
    seguradora: Annotated[str | None, Query(max_length=40)] = None,
    situacao: Annotated[list[s.FiltroSituacao] | None, Query()] = None,
    pagina: Annotated[int, Query(ge=1, le=100_000)] = 1,
    por_pagina: Annotated[int, Query(ge=1, le=200)] = 50,
) -> s.PaginaBase:
    return q.listar_base(db, busca, seguradora, situacao, pagina, por_pagina)


@router.get("/seguradoras")
def seguradoras(db: DbDep) -> list[s.Seguradora]:
    return q.seguradoras(db)


@router.get("/revisao")
def fila(
    _gestor: GestorDep,
    db: DbDep,
    tipo: Annotated[str | None, Query(max_length=40)] = None,
    pagina: Annotated[int, Query(ge=1, le=100_000)] = 1,
    por_pagina: Annotated[int, Query(ge=1, le=200)] = 50,
) -> s.FilaRevisao:
    return q.fila(db, tipo, pagina, por_pagina)


@router.post("/revisao/{fila_id}/decisao", responses={404: {}, 409: {}, 422: {}})
def decidir(fila_id: int, corpo: s.DecisaoEntrada, gestor: GestorDep, db: DbDep) -> s.DecisaoSaida:
    with erros_fila():
        decisao = q.decidir(db, gestor.tenant_id, gestor.id, fila_id, corpo)
    return s.DecisaoSaida(id=fila_id, decisao=decisao)


@router.post("/revisao/{fila_id}/desfazer", responses={404: {}, 409: {}})
def desfazer(fila_id: int, _gestor: GestorDep, db: DbDep) -> None:
    """Sempre recusa: na 0008 a decisão é final (fila_revisao_decidir só alcança item aberto, e
    os efeitos — vínculo, alias, cadastro — não guardam o valor anterior). Desfazer exige
    migração da sessão de dados; até lá a tela desfaz antes de enviar."""
    if db.execute(text("SELECT 1 FROM fila_revisao WHERE id = :i"), {"i": fila_id}).first() is None:
        raise HTTPException(404, detail="item_inexistente")
    raise HTTPException(409, detail="decisao_final")


@router.post("/revisao/pre-aprovados/aprovar")
def aprovar_pre_aprovados(gestor: GestorDep, db: DbDep) -> s.LoteSaida:
    aplicados, erros = q.aprovar_pre_aprovados(db, gestor.tenant_id, gestor.id)
    return s.LoteSaida(aplicados=aplicados, erros=[s.ErroLote(id=i, codigo=c) for i, c in erros])


@router.get("/{corretor_id}", responses={404: {}})
def ficha(corretor_id: uuid.UUID, db: DbDep) -> s.Ficha:
    """Ficha do corretor; 404 também para outro tenant/fora da carteira (RLS esconde a linha)."""
    f = q.ficha(db, corretor_id)
    if f is None:
        raise HTTPException(404, detail="corretor_inexistente")
    return f
