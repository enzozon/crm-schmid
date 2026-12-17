"""Rotas MetLife: sessão CRM, RLS, fila local e downloads restritos."""

import hashlib
from contextlib import contextmanager
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.auth.deps import DbDep, UsuarioAtual, exige_papel
from app.robos.metlife_executor import pasta_par
from app.robos.metlife_fluxo import EXTERNAS, PedidoAcao, SalvarComplemento

router = APIRouter(
    prefix="/cadastros/pares/{par_id}/metlife",
    tags=["metlife"],
    dependencies=[Depends(exige_papel("gestor", "administrativo"))],
)
Gestor = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]
Leitor = Annotated[UsuarioAtual, Depends(exige_papel("gestor", "administrativo"))]


@contextmanager
def erros() -> Any:
    try:
        yield
    except DBAPIError as erro:
        estado = getattr(erro.orig, "sqlstate", None)
        codigo = getattr(getattr(erro.orig, "diag", None), "message_primary", None)
        if estado == "42501":
            raise HTTPException(403, "Sem permissão") from None
        if estado == "P0002":
            raise HTTPException(404, "Sem permissão") from None
        conhecidos = {
            "hash_divergente",
            "versao_divergente",
            "ja_na_fila",
            "robo_parado",
            "homologacao_metlife_pendente",
            "status_crm_invalido",
            "acao_ja_iniciada",
        }
        if estado == "P0001" and codigo in conhecidos:
            raise HTTPException(409, codigo) from None
        raise HTTPException(503, "metlife_indisponivel") from None


@router.get("/estado")
def estado(par_id: UUID, db: DbDep, response: Response) -> dict[str, Any]:
    with erros():
        cabecalho = db.scalar(text("SELECT metlife_estado(:p)"), {"p": par_id})
        jobs = (
            db.execute(
                text(
                    "SELECT id,acao,situacao,motivo,resultado,criado_em,concluido_em "
                    "FROM metlife_acoes WHERE par_id=:p ORDER BY criado_em DESC,id DESC LIMIT 30"
                ),
                {"p": par_id},
            )
            .mappings()
            .all()
        )
    response.headers["Cache-Control"] = "no-store"
    return {
        **dict(cabecalho),
        "homologacao": "pendente",
        "acoes_externas_habilitadas": False,
        "acoes": [dict(j) for j in jobs],
    }


@router.get("/dados")
def ler_dados(par_id: UUID, db: DbDep, _usuario: Gestor, response: Response) -> dict[str, Any]:
    with erros():
        dados = db.scalar(text("SELECT metlife_ler_dados(:p)"), {"p": par_id})
    response.headers["Cache-Control"] = "no-store"
    return dict(dados)


@router.put("/dados")
def salvar_dados(
    par_id: UUID, dados: SalvarComplemento, db: DbDep, _usuario: Gestor
) -> dict[str, int]:
    with erros():
        versao = db.scalar(
            text("SELECT metlife_salvar_dados(:p,:v,CAST(:d AS jsonb))"),
            {"p": par_id, "v": dados.versao, "d": dados.dados.model_dump_json()},
        )
    return {"versao": int(versao)}


@router.post("/acoes", status_code=202)
def pedir_acao(par_id: UUID, dados: PedidoAcao, db: DbDep, usuario: Leitor) -> dict[str, UUID]:
    if dados.acao in EXTERNAS:
        raise HTTPException(409, "homologacao_metlife_pendente")
    if usuario.papel != "gestor" and (
        dados.acao != "validar_documentos" or dados.titularidade_bancaria_conferida
    ):
        raise HTTPException(403, "Sem permissão")
    with erros():
        ident = db.scalar(
            text("SELECT metlife_pedir_acao(:p,:a,:f,CAST(:d AS jsonb))"),
            {
                "p": par_id,
                "a": dados.acao,
                "f": dados.versao_fonte,
                "d": dados.model_dump_json(exclude={"acao", "versao_fonte"}),
            },
        )
    return {"id": ident}


@router.post("/acoes/{acao_id}/cancelar", status_code=204)
def cancelar(par_id: UUID, acao_id: UUID, db: DbDep, _usuario: Gestor) -> Response:
    with erros():
        if (
            db.scalar(
                text("SELECT id FROM metlife_acoes WHERE id=:a AND par_id=:p"),
                {"a": acao_id, "p": par_id},
            )
            is None
        ):
            raise HTTPException(404, "Sem permissão")
        db.execute(text("SELECT metlife_cancelar_acao(:a)"), {"a": acao_id})
    return Response(status_code=204)


@router.get("/acoes/{acao_id}/arquivo")
def arquivo(par_id: UUID, acao_id: UUID, db: DbDep, usuario: Gestor) -> Response:
    with erros():
        fonte_atual = db.scalar(text("SELECT metlife_fonte(:p)"), {"p": par_id})
        row = db.execute(
            text(
                "SELECT resultado,fonte FROM metlife_acoes "
                "WHERE id=:a AND par_id=:p AND situacao='concluida'"
            ),
            {"a": acao_id, "p": par_id},
        ).one_or_none()
        if row is None or not row.resultado:
            raise HTTPException(404, "Artefato indisponível")
        if row.fonte != fonte_atual:
            raise HTTPException(409, "hash_divergente")
        meta = row.resultado
        if meta.get("arquivo_tipo") not in {"eml", "pdf"}:
            raise HTTPException(404, "Artefato indisponível")
        if not isinstance(meta.get("tamanho"), int) or not 0 < meta["tamanho"] <= 40 * 1024 * 1024:
            raise HTTPException(404, "Artefato indisponível")
        try:
            caminho = pasta_par(usuario.tenant_id, par_id) / (
                str(acao_id) + "." + meta["arquivo_tipo"]
            )
            if caminho.is_symlink():
                raise OSError
            with caminho.open("rb") as entrada:
                conteudo = entrada.read(meta["tamanho"] + 1)
        except (ValueError, OSError):
            raise HTTPException(404, "Artefato indisponível") from None
        if len(conteudo) != meta["tamanho"] or hashlib.sha256(conteudo).hexdigest() != meta.get(
            "arquivo_sha256"
        ):
            raise HTTPException(409, "integridade_divergente")
        db.execute(text("SELECT metlife_registrar_download(:a)"), {"a": acao_id})
    nome_arquivo = f"metlife-{acao_id}.{meta['arquivo_tipo']}"
    return Response(
        conteudo,
        media_type="message/rfc822" if meta["arquivo_tipo"] == "eml" else "application/pdf",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="{nome_arquivo}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
