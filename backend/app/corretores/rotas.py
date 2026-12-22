"""/corretores: carteira (spec 006). Permissões vêm da RLS (0003/0008: leitura para todo papel
interno — gestor, administrativo, comercial; o papel `corretor` do portal fica de fora —, edição
fora da carteira vira 42501 -> 403); a API só traduz erros. Nada de dados pessoais em log."""

import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import RowMapping, text
from sqlalchemy.exc import DBAPIError

from app.auth.deps import DbDep, UsuarioAtual, erros_de_negocio, exige_papel
from app.base_corretores.importador import _hash
from app.corretores import schemas as s
from app.producao.consultas import nomes

PAPEIS_INTERNOS = ("gestor", "administrativo", "comercial")
InternoDep = Annotated[UsuarioAtual, Depends(exige_papel(*PAPEIS_INTERNOS))]
AdmDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor", "administrativo"))]

router = APIRouter(
    prefix="/corretores",
    tags=["corretores"],
    dependencies=[Depends(exige_papel(*PAPEIS_INTERNOS))],
    responses={401: {}, 403: {}},
)

# Mensagens fixas: o detalhe do Postgres pode trazer a linha recusada (dados pessoais).
_ERROS_SQL = {
    "23505": (409, "Corretor já cadastrado, fale com o administrativo"),
    "23514": (422, "Dados do corretor inválidos"),
    "23502": (422, "Dados do corretor inválidos"),
    # RLS/privilégio: a mensagem crua do Postgres cita tabela/política
    "42501": (403, "Operação não permitida"),
}

_SELECT = """
SELECT c.*, u.id AS resp_id, u.nome AS resp_nome,
       (u.ativo AND NOT u.pendente AND NOT u.sistema
        AND coalesce(m.comercial_ativo, u.papel = 'comercial')) AS resp_valido
  FROM corretores c JOIN usuarios u ON u.tenant_id = c.tenant_id AND u.id = c.responsavel_id
  LEFT JOIN metas_usuarios m ON m.tenant_id = u.tenant_id AND m.usuario_id = u.id
"""


@contextmanager
def erros_corretor() -> Iterator[None]:
    with erros_de_negocio():
        try:
            yield
        except DBAPIError as erro:
            traducao = _ERROS_SQL.get(getattr(erro.orig, "sqlstate", None) or "")
            if traducao is None:
                raise
            raise HTTPException(*traducao) from None


def _responsavel(linha: RowMapping) -> s.Responsavel:
    return s.Responsavel(id=linha["resp_id"], nome=linha["resp_nome"], valido=linha["resp_valido"])


def _corretor(linha: RowMapping) -> s.Corretor:
    return s.Corretor.model_validate({**linha, "responsavel": _responsavel(linha)})


def _buscar(db: DbDep, corretor_id: uuid.UUID) -> s.Corretor:
    linha = db.execute(text(f"{_SELECT} WHERE c.id = :id"), {"id": corretor_id}).mappings().first()
    if linha is None:
        raise HTTPException(404, detail="Corretor não encontrado")
    return _corretor(linha)


@router.get("")
def listar(
    db: DbDep,
    busca: Annotated[str | None, Query(max_length=200)] = None,
    etapa: Annotated[list[s.Etapa] | None, Query()] = None,
    responsavel_id: uuid.UUID | None = None,
    pagina: Annotated[int, Query(ge=1, le=100_000)] = 1,
    por_pagina: Annotated[int, Query(ge=1, le=100)] = 50,
) -> s.PaginaCorretores:
    filtros = ["true"]
    params: dict[str, Any] = {"lim": por_pagina, "off": (pagina - 1) * por_pagina}
    if busca and busca.strip():
        achados = nomes(db).achar(busca)
        params["ids"] = list(achados[0]) if achados else []
        termo = "c.id = ANY(CAST(:ids AS uuid[]))"
        digitos = s.so_digitos(busca)
        if digitos:
            params["d"] = digitos
            termo += " OR starts_with(c.documento, :d) OR starts_with(c.susep, :d)"
        filtros.append(f"({termo})")
    if responsavel_id:
        filtros.append("c.responsavel_id = :r")
        params["r"] = responsavel_id
    # Contagem por etapa ignora o filtro de etapa: os chips mostram todas.
    where_sem_etapa = " AND ".join(filtros)
    if etapa:
        filtros.append("c.etapa::text = ANY(:etapas)")
        params["etapas"] = list(etapa)
    where = " AND ".join(filtros)
    linhas = db.execute(
        text(f"{_SELECT} WHERE {where} ORDER BY c.nome, c.id LIMIT :lim OFFSET :off"),
        params,
    ).mappings()
    itens = [
        s.CorretorResumo.model_validate(
            {
                **linha,
                "documento": s.mascarar_documento(linha["documento"]),
                "responsavel": _responsavel(linha),
            }
        )
        for linha in linhas
    ]
    total = db.execute(
        text(f"SELECT count(*) FROM corretores c WHERE {where}"), params
    ).scalar_one()
    por_etapa = db.execute(
        text(
            f"SELECT c.etapa::text, count(*) FROM corretores c WHERE {where_sem_etapa}"
            " GROUP BY c.etapa"
        ),
        params,
    ).all()
    return s.PaginaCorretores(itens=itens, total=total, por_etapa=dict(por_etapa))


@router.post("", status_code=201, responses={409: {}, 422: {}})
def criar(dados: s.CorretorCriar, usuario: InternoDep, db: DbDep) -> s.Corretor:
    campos = dados.model_dump(exclude={"responsavel_id"})
    # Comercial cria sempre na própria carteira, mesmo que envie outro responsável.
    campos["responsavel_id"] = (
        usuario.id if usuario.papel == "comercial" else dados.responsavel_id or usuario.id
    )
    campos["tenant_id"] = usuario.tenant_id
    colunas = ", ".join(campos)
    valores = ", ".join(
        f"CAST(:{c} AS {'tipo_pessoa' if c == 'tipo' else 'etapa_corretor'})"
        if c in ("tipo", "etapa")
        else f":{c}"
        for c in campos
    )
    with erros_corretor():
        novo = db.execute(
            text(f"INSERT INTO corretores ({colunas}) VALUES ({valores}) RETURNING id"), campos
        ).scalar_one()
        for campo in ("documento", "nome"):
            db.execute(
                text("SELECT public.corretor_registrar_procedencia(:id, :campo, :hash, 'manual')"),
                {"id": novo, "campo": campo, "hash": _hash(campos[campo])},
            )
    return _buscar(db, novo)


@router.get("/{corretor_id}", responses={404: {}})
def detalhar(corretor_id: uuid.UUID, db: DbDep) -> s.Corretor:
    return _buscar(db, corretor_id)


def _visivel_editavel(db: DbDep, corretor_id: uuid.UUID, travar: bool = False) -> None:
    # FOR SHARE: responsável/anonimização não mudam entre a checagem e o INSERT da interação
    trava = " FOR SHARE" if travar else ""
    anonimizado = db.execute(
        text(f"SELECT anonimizado_em IS NOT NULL FROM corretores WHERE id = :id{trava}"),
        {"id": corretor_id},
    ).scalar_one_or_none()
    if anonimizado is None:
        raise HTTPException(404, detail="Corretor não encontrado")
    if anonimizado:
        raise HTTPException(409, detail="Corretor anonimizado")


@router.patch("/{corretor_id}", responses={404: {}, 409: {}, 422: {}})
def editar(corretor_id: uuid.UUID, dados: s.CorretorEditar, db: DbDep) -> s.Corretor:
    _visivel_editavel(db, corretor_id)
    campos = dados.model_dump(exclude_unset=True)
    if campos:
        casts = {"tipo": "tipo_pessoa", "etapa": "etapa_corretor"}
        sets = ", ".join(
            f"{c} = CAST(:{c} AS {casts[c]})" if c in casts else f"{c} = :{c}" for c in campos
        )
        with erros_corretor():
            db.execute(
                text(f"UPDATE corretores SET {sets} WHERE id = :id"), {**campos, "id": corretor_id}
            )
    return _buscar(db, corretor_id)


@router.put("/{corretor_id}/responsavel", responses={404: {}, 409: {}, 422: {}})
def trocar_responsavel(
    corretor_id: uuid.UUID, dados: s.ResponsavelIn, _usuario: AdmDep, db: DbDep
) -> s.Corretor:
    _visivel_editavel(db, corretor_id)
    with erros_corretor():
        db.execute(
            text("UPDATE corretores SET responsavel_id = :r WHERE id = :id"),
            {"r": dados.responsavel_id, "id": corretor_id},
        )
    return _buscar(db, corretor_id)


_BANCARIO = """
SELECT b.*, u.nome AS por_nome
  FROM dados_bancarios_ler(:id) b LEFT JOIN usuarios u ON u.id = b.atualizado_por
"""


def _ler_bancario(db: DbDep, corretor_id: uuid.UUID) -> s.DadosBancarios | None:
    with erros_corretor():
        linha = db.execute(text(_BANCARIO), {"id": corretor_id}).mappings().first()
    if linha is None:
        return None
    return s.DadosBancarios.model_validate(
        {**linha, "atualizado_por": {"id": linha["atualizado_por"], "nome": linha["por_nome"]}}
    )


@router.get(
    "/{corretor_id}/dados-bancarios",
    responses={204: {"description": "Sem dados bancários"}, 404: {}},
)
def ler_dados_bancarios(
    corretor_id: uuid.UUID, _usuario: AdmDep, db: DbDep, response: Response
) -> s.DadosBancarios | None:
    dados = _ler_bancario(db, corretor_id)
    if dados is None:
        response.status_code = 204
    return dados


@router.put("/{corretor_id}/dados-bancarios", responses={404: {}, 409: {}, 422: {}})
def gravar_dados_bancarios(
    corretor_id: uuid.UUID, dados: s.DadosBancariosIn, usuario: AdmDep, db: DbDep
) -> s.DadosBancarios:
    with erros_corretor():
        atualizado_em = db.execute(
            text(
                "SELECT dados_bancarios_gravar(:id, :banco, :agencia, :conta,"
                " CAST(:tipo_conta AS tipo_conta), :pix, CAST(:titular_tipo AS titular_tipo),"
                " :titular_razao_social, :titular_cnpj)"
            ),
            {"id": corretor_id, **dados.model_dump()},
        ).scalar_one()
    # Devolve o que foi gravado, sem reler (a leitura geraria um segundo registro de auditoria).
    return s.DadosBancarios.model_validate(
        {
            **dados.model_dump(),
            "atualizado_em": atualizado_em,
            "atualizado_por": {"id": usuario.id, "nome": usuario.nome},
        }
    )


@router.get("/{corretor_id}/interacoes", responses={404: {}})
def listar_interacoes(
    corretor_id: uuid.UUID,
    db: DbDep,
    pagina: Annotated[int, Query(ge=1, le=100_000)] = 1,
    por_pagina: Annotated[int, Query(ge=1, le=100)] = 50,
) -> s.PaginaInteracoes:
    _buscar(db, corretor_id)
    linhas = db.execute(
        text(
            "SELECT i.id, i.tipo::text AS tipo, i.em, i.resumo, u.id AS autor_id,"
            " u.nome AS autor_nome FROM interacoes_corretor i"
            " JOIN usuarios u ON u.id = i.autor_id"
            " WHERE i.corretor_id = :id ORDER BY i.em DESC, i.id DESC LIMIT :lim OFFSET :off"
        ),
        {"id": corretor_id, "lim": por_pagina, "off": (pagina - 1) * por_pagina},
    ).mappings()
    itens = [_interacao(linha) for linha in linhas]
    total = db.execute(
        text("SELECT count(*) FROM interacoes_corretor WHERE corretor_id = :id"),
        {"id": corretor_id},
    ).scalar_one()
    return s.PaginaInteracoes(itens=itens, total=total)


def _interacao(linha: Mapping[Any, Any]) -> s.Interacao:
    return s.Interacao.model_validate(
        {**linha, "autor": {"id": linha["autor_id"], "nome": linha["autor_nome"]}}
    )


@router.post("/{corretor_id}/interacoes", status_code=201, responses={404: {}, 409: {}})
def registrar_interacao(
    corretor_id: uuid.UUID, dados: s.InteracaoIn, usuario: InternoDep, db: DbDep
) -> s.Interacao:
    _visivel_editavel(db, corretor_id, travar=True)
    with erros_corretor():
        linha = (
            db.execute(
                text(
                    "INSERT INTO interacoes_corretor (tenant_id, corretor_id, tipo, em, resumo)"
                    " VALUES (:t, :c, CAST(:tipo AS tipo_interacao),"
                    " coalesce(CAST(:em AS timestamptz), now()), :r)"
                    " RETURNING id, tipo::text AS tipo, em, resumo, autor_id"
                ),
                {
                    "t": usuario.tenant_id,
                    "c": corretor_id,
                    "tipo": dados.tipo,
                    "em": dados.em,
                    "r": dados.resumo,
                },
            )
            .mappings()
            .one()
        )
    return _interacao({**linha, "autor_nome": usuario.nome})
