"""/metas/configuracao (spec 021a, item 4): vigências de ponto, acumulado e carteira de produtos,
aliases de seguradora e datas do programa. Lê quem é editor ou tem código comercial ativo; só o
editor (app_current_editor_metas) grava, e a RLS repete a regra. editor_metas_ponto e
codigo_comercial não são editáveis por aqui: só pela CLI metas-vincular-usuario (crm_owner)."""

import unicodedata
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.auth.deps import DbDep, erros_de_negocio, exige_papel

router = APIRouter(
    prefix="/metas",
    tags=["metas"],
    dependencies=[Depends(exige_papel("gestor", "administrativo", "comercial"))],
    responses={401: {}, 403: {}},
)

# Mensagens fixas: o detalhe do Postgres pode citar a linha recusada.
_ERROS_SQL = {
    "23503": (422, "PessoaMetas ou seguradora inválida"),
    "23514": (422, "Configuração inválida"),
    "23505": (409, "AliasMetas já cadastrado"),
    "42501": (403, "Operação não permitida"),
}
_ERROS_NEGOCIO = {
    ("CR422", "pessoa não pode ter esta vigência"): (
        422,
        "Essa pessoa não está como comercial ativa nas metas",
    ),
    ("CR409", "vigência sobreposta"): (409, "Já existe vigência nesse período"),
}

Tipo = Literal["ponto", "acumulado", "produto"]
ChaveData = Literal["inicio_programa", "inicio_ponto", "referencia_recorrencia"]


def normalizar_alias(valor: str) -> str:
    """Sem acento, minúsculo e só letras/dígitos ('Swiss Re' -> 'swissre'); C2 usa o mesmo."""
    sem_acento = unicodedata.normalize("NFKD", valor).encode("ascii", "ignore").decode()
    return "".join(c for c in sem_acento.lower() if c.isalnum())


def _alias_valido(valor: str) -> str:
    normal = normalizar_alias(valor)
    if not 1 <= len(normal) <= 60:
        raise ValueError("alias precisa ter de 1 a 60 letras ou dígitos")
    return normal


class PessoaMetas(BaseModel):
    id: uuid.UUID
    nome: str
    codigo_comercial: str | None
    comercial_ativo: bool
    editor_metas_ponto: bool


class Vigencia(BaseModel):
    id: uuid.UUID
    tipo: Tipo
    usuario_id: uuid.UUID
    seguradora_codigo: str | None
    produto: str | None
    active_from: date
    active_until: date | None
    criado_por: uuid.UUID
    criado_em: datetime
    encerrado_por: uuid.UUID | None
    encerrado_em: datetime | None


class AliasMetas(BaseModel):
    id: uuid.UUID
    alias: str
    seguradora_codigo: str
    do_tenant: bool  # false = alias global do catálogo (só o operador grava)


class DataPrograma(BaseModel):
    chave: ChaveData
    valor: date
    criado_por: uuid.UUID
    criado_em: datetime


class SeguradoraMetas(BaseModel):
    codigo: str
    nome: str


class Configuracao(BaseModel):
    editor: bool
    codigo_comercial: str | None
    pessoas: list[PessoaMetas]
    seguradoras: list[SeguradoraMetas]
    vigencias: list[Vigencia]
    aliases: list[AliasMetas]
    datas: list[DataPrograma]  # histórico completo; a vigente é a mais recente por chave


Produto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class VigenciaNova(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tipo: Tipo
    usuario_id: uuid.UUID
    seguradora_codigo: str | None = None
    produto: Produto | None = None
    active_from: date
    active_until: date | None = None


class VigenciaFim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: uuid.UUID
    active_until: date


class AliasNovo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alias: Annotated[str, Field(max_length=120), AfterValidator(_alias_valido)]
    seguradora_codigo: str


class ConfiguracaoPatch(BaseModel):
    """extra=forbid: editor_metas_ponto/codigo_comercial no corpo dão 422."""

    model_config = ConfigDict(extra="forbid")
    vigencias_novas: Annotated[list[VigenciaNova], Field(max_length=200)] = []
    vigencias_encerrar: Annotated[list[VigenciaFim], Field(max_length=200)] = []
    aliases_novos: Annotated[list[AliasNovo], Field(max_length=200)] = []
    aliases_remover: Annotated[list[uuid.UUID], Field(max_length=200)] = []
    datas: dict[ChaveData, date] = {}


@contextmanager
def _erros_metas() -> Iterator[None]:
    with erros_de_negocio():
        try:
            yield
        except DBAPIError as erro:
            sqlstate = getattr(erro.orig, "sqlstate", None) or ""
            diag = getattr(erro.orig, "diag", None)
            mensagem = getattr(diag, "message_primary", None) or ""
            traducao = _ERROS_NEGOCIO.get((sqlstate, mensagem)) or _ERROS_SQL.get(sqlstate)
            if traducao is None:
                raise
            raise HTTPException(*traducao) from None


def _identidade(db: Session) -> tuple[bool, str | None]:
    linha = db.execute(
        text("SELECT app_current_editor_metas() AS editor, app_current_codigo_comercial() AS cod")
    ).one()
    return bool(linha.editor), linha.cod


def _ler(db: Session, editor: bool, codigo: str | None) -> Configuracao:
    def linhas(sql: str) -> list[dict[str, object]]:
        return [dict(r) for r in db.execute(text(sql)).mappings()]

    return Configuracao(
        editor=editor,
        codigo_comercial=codigo,
        pessoas=[
            PessoaMetas.model_validate(p)
            for p in linhas(
                "SELECT u.id, u.nome, m.codigo_comercial,"
                " coalesce(m.comercial_ativo, false) AS comercial_ativo,"
                " coalesce(m.editor_metas_ponto, false) AS editor_metas_ponto"
                " FROM usuarios u LEFT JOIN metas_usuarios m"
                "   ON m.tenant_id = u.tenant_id AND m.usuario_id = u.id"
                " WHERE u.ativo AND NOT u.sistema AND u.papel <> 'corretor' ORDER BY u.nome, u.id"
            )
        ],
        seguradoras=[
            SeguradoraMetas.model_validate(s)
            for s in linhas(
                "SELECT codigo, nome FROM seguradoras ORDER BY ordem NULLS LAST, codigo"
            )
        ],
        vigencias=[
            Vigencia.model_validate(v)
            for v in linhas(
                "SELECT id, tipo, usuario_id, seguradora_codigo, produto, active_from,"
                " active_until, criado_por, criado_em, encerrado_por, encerrado_em"
                " FROM metas_vigencias ORDER BY tipo, usuario_id, active_from, id"
            )
        ],
        aliases=[
            AliasMetas.model_validate(a)
            for a in linhas(
                "SELECT id, alias, seguradora_codigo, tenant_id IS NOT NULL AS do_tenant"
                " FROM metas_seguradora_aliases ORDER BY alias, tenant_id NULLS FIRST"
            )
        ],
        datas=[
            DataPrograma.model_validate(d)
            for d in linhas(
                "SELECT chave, valor, criado_por, criado_em FROM metas_programa_datas"
                " ORDER BY chave, id"
            )
        ],
    )


@router.get("/configuracao")
def ler_configuracao(db: DbDep) -> Configuracao:
    editor, codigo = _identidade(db)
    if not editor and codigo is None:
        raise HTTPException(403, detail="Sem acesso às metas")
    return _ler(db, editor, codigo)


@router.patch("/configuracao", responses={404: {}, 409: {}, 422: {}})
def alterar_configuracao(dados: ConfiguracaoPatch, db: DbDep) -> Configuracao:
    editor, codigo = _identidade(db)
    if not editor:
        raise HTTPException(403, detail="Só o editor de metas altera a configuração")
    with _erros_metas():
        for fim in dados.vigencias_encerrar:
            alterou = db.execute(
                text("UPDATE metas_vigencias SET active_until = :a WHERE id = :i RETURNING id"),
                {"a": fim.active_until, "i": fim.id},
            ).first()
            if alterou is None:  # inexistente ou de outro tenant (RLS)
                raise HTTPException(404, detail="Vigência não encontrada")
        for nova in dados.vigencias_novas:
            db.execute(
                text(
                    "INSERT INTO metas_vigencias (tenant_id, tipo, usuario_id, seguradora_codigo,"
                    " produto, active_from, active_until, criado_por)"
                    " VALUES (app_current_tenant(), :tipo, :usuario_id, :seguradora_codigo,"
                    " :produto, :active_from, :active_until, app_current_usuario())"
                ),
                nova.model_dump(),
            )
        for alias_id in dados.aliases_remover:
            if (
                db.execute(
                    text("DELETE FROM metas_seguradora_aliases WHERE id = :i RETURNING id"),
                    {"i": alias_id},
                ).first()
                is None
            ):
                raise HTTPException(404, detail="AliasMetas não encontrado")
        for alias in dados.aliases_novos:
            db.execute(
                text(
                    "INSERT INTO metas_seguradora_aliases (tenant_id, alias, seguradora_codigo,"
                    " criado_por) VALUES (app_current_tenant(), :alias, :seguradora_codigo,"
                    " app_current_usuario())"
                ),
                alias.model_dump(),
            )
        for chave, valor in dados.datas.items():
            db.execute(
                text(
                    "INSERT INTO metas_programa_datas (tenant_id, chave, valor, criado_por)"
                    " VALUES (app_current_tenant(), :c, :v, app_current_usuario())"
                ),
                {"c": chave, "v": valor},
            )
    return _ler(db, editor, codigo)


class LeituraColeta(BaseModel):
    """Uma importação da coleta Bradesco; produtos em centavos por segmento."""

    id: uuid.UUID
    competencia: date
    data: date  # data do corte
    situacao: Literal["aplicada", "conferencia", "ignorada", "pendente"]
    motivo: str | None
    produtos: dict[str, int] | None
    em: datetime
    resolvida_em: datetime | None
    resolucao: str | None


class Resolucao(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observacao: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]


@router.get("/coleta-bradesco", responses={422: {}})
def listar_leituras_coleta(db: DbDep, competencia: date | None = None) -> list[LeituraColeta]:
    """Editor lê todas as leituras (RLS); quem não é editor não vê nenhuma."""
    editor, _ = _identidade(db)
    if not editor:
        raise HTTPException(403, detail="Só o editor de metas vê a coleta Bradesco")
    inicio = competencia.replace(day=1) if competencia else None
    linhas = db.execute(
        text(
            "SELECT id, date_trunc('month', data)::date AS competencia, data, situacao, motivo,"
            " produtos, em, resolvida_em, resolucao FROM metas_leituras_coleta"
            " WHERE (CAST(:i AS date) IS NULL OR date_trunc('month', data)::date = :i)"
            " ORDER BY data DESC, em DESC, id LIMIT 500"
        ),
        {"i": inicio},
    ).mappings()
    return [LeituraColeta.model_validate(dict(r)) for r in linhas]


@router.post(
    "/coleta-bradesco/{leitura_id}/resolver", responses={403: {}, 404: {}, 409: {}, 422: {}}
)
def resolver_pendencia(leitura_id: uuid.UUID, dados: Resolucao, db: DbDep) -> LeituraColeta:
    with _erros_metas():
        db.execute(
            text("SELECT metas_resolver_pendencia(:i, :o)"),
            {"i": leitura_id, "o": dados.observacao},
        )
    linha = (
        db.execute(
            text(
                "SELECT id, date_trunc('month', data)::date AS competencia, data, situacao, motivo,"
                " produtos, em, resolvida_em, resolucao FROM metas_leituras_coleta WHERE id = :i"
            ),
            {"i": leitura_id},
        )
        .mappings()
        .one()
    )
    return LeituraColeta.model_validate(dict(linha))
