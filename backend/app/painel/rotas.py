from datetime import date, datetime, time
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy import text

from app.auth.deps import DbDep, erros_de_negocio, usuario_atual
from app.painel.schemas import (
    AberturaPottencialItem,
    AuditoriaItem,
    PaginaAberturasPottencial,
    PaginaAuditoria,
    PainelAcessosDia,
    PainelResumo,
    PainelUltimoAcessoItem,
)

# A dependência fixa a sessão completa no crm_app. As funções SQL conferem o papel.
router = APIRouter(dependencies=[Depends(usuario_atual)], responses={401: {}, 403: {}})
TAMANHO_PAGINA = 50
FUSO_AUDITORIA = ZoneInfo("America/Sao_Paulo")
Dias = Annotated[int, Query(json_schema_extra={"enum": [7, 30]}, ge=7, le=30)]
Pagina = Annotated[int, Query(ge=1, le=(2**31 - 1) // TAMANHO_PAGINA + 1)]


@router.get("/painel/resumo", tags=["painel"])
def resumo(db: DbDep, dias: Dias = 30) -> PainelResumo:
    with erros_de_negocio():
        linha = (
            db.execute(text("SELECT * FROM painel_gestor_resumo(:dias)"), {"dias": dias})
            .mappings()
            .one()
        )
    return PainelResumo.model_validate(linha)


@router.get("/painel/acessos-por-dia", tags=["painel"])
def acessos_por_dia(db: DbDep, dias: Dias = 30) -> list[PainelAcessosDia]:
    with erros_de_negocio():
        linhas = (
            db.execute(text("SELECT * FROM painel_gestor_acessos_por_dia(:dias)"), {"dias": dias})
            .mappings()
            .all()
        )
    return [PainelAcessosDia.model_validate(linha) for linha in linhas]


@router.get("/painel/ultimo-acesso", tags=["painel"])
def ultimo_acesso(db: DbDep) -> list[PainelUltimoAcessoItem]:
    with erros_de_negocio():
        linhas = db.execute(text("SELECT * FROM painel_gestor_ultimo_acesso()")).mappings().all()
    return [PainelUltimoAcessoItem.model_validate(linha) for linha in linhas]


def _limite(data: datetime | date | None, horario: time) -> datetime | None:
    if data is None or isinstance(data, datetime):
        return data
    return datetime.combine(data, horario, tzinfo=FUSO_AUDITORIA)


@router.get("/auditoria", tags=["auditoria"])
def listar_auditoria(
    db: DbDep,
    de: AwareDatetime | date | None = None,
    ate: AwareDatetime | date | None = None,
    evento: str | None = None,
    usuario_id: UUID | None = None,
    pagina: Pagina = 1,
) -> PaginaAuditoria:
    with erros_de_negocio():
        linhas = (
            db.execute(
                text(
                    "SELECT * FROM auditoria_auth_listar(:de, :ate, :evento, :u, :limite, :offset)"
                ),
                {
                    "de": _limite(de, time.min),
                    "ate": _limite(ate, time.max),
                    "evento": evento,
                    "u": usuario_id,
                    "limite": TAMANHO_PAGINA + 1,
                    "offset": (pagina - 1) * TAMANHO_PAGINA,
                },
            )
            .mappings()
            .all()
        )
    return PaginaAuditoria(
        itens=[AuditoriaItem.model_validate(linha) for linha in linhas[:TAMANHO_PAGINA]],
        pagina=pagina,
        tem_proxima=len(linhas) > TAMANHO_PAGINA,
    )


@router.get("/auditoria/pottencial", tags=["auditoria"])
def listar_aberturas_pottencial(
    db: DbDep,
    de: AwareDatetime | date | None = None,
    ate: AwareDatetime | date | None = None,
    usuario_id: UUID | None = None,
    pagina: Pagina = 1,
) -> PaginaAberturasPottencial:
    with erros_de_negocio():
        linhas = (
            db.execute(
                text("SELECT * FROM auditoria_pottencial_listar(:de, :ate, :u, :limite, :offset)"),
                {
                    "de": _limite(de, time.min),
                    "ate": _limite(ate, time.max),
                    "u": usuario_id,
                    "limite": TAMANHO_PAGINA + 1,
                    "offset": (pagina - 1) * TAMANHO_PAGINA,
                },
            )
            .mappings()
            .all()
        )
    return PaginaAberturasPottencial(
        itens=[AberturaPottencialItem.model_validate(linha) for linha in linhas[:TAMANHO_PAGINA]],
        pagina=pagina,
        tem_proxima=len(linhas) > TAMANHO_PAGINA,
    )
