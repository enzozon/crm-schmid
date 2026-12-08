"""Rotas internas de cadastro nas seguradoras, sob sessão e RLS."""

from collections.abc import Iterator
from contextlib import contextmanager
from json import dumps
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.auth.deps import DbDep, UsuarioAtual, exige_papel, token_do_cookie
from app.cadastros import consultas as q
from app.cadastros import schemas as s
from app.cadastros.documentos import LINKS
from app.publico.documentos import EXTENSAO_DO_MIME, caminho_da_chave
from app.robos.previa import previa_para

_interno = exige_papel("gestor", "administrativo", "comercial")
InternoDep = Annotated[UsuarioAtual, Depends(_interno)]
_edita_par = exige_papel("gestor", "administrativo")
_gestor = exige_papel("gestor")
router = APIRouter(
    prefix="/cadastros",
    tags=["cadastros"],
    dependencies=[Depends(_interno)],
    responses={401: {}, 403: {}},
)


def indisponivel(status: int = 404) -> HTTPException:
    return HTTPException(status, detail="Sem permissão")


@contextmanager
def erros_cadastro(*, campo: str | None = None, config: bool = False) -> Iterator[None]:
    # O DETAIL do PostgreSQL pode conter dados bancários ou valores de configuração.
    try:
        yield
    except DBAPIError as erro:
        estado = getattr(erro.orig, "sqlstate", None)
        if estado == "42501":
            raise indisponivel(403) from None
        if estado == "P0002" or (config and estado == "23503"):
            raise indisponivel() from None
        if config and estado == "22P05":
            raise HTTPException(422, detail="JSON inválido") from None
        if campo is not None and estado in {"22023", "22007", "22008", "22P02"}:
            raise HTTPException(422, detail={"campo": campo}) from None
        raise


@router.get("/pares")
def listar_pares(db: DbDep, filtros: Annotated[s.FiltrosPares, Query()]) -> s.ListaPares:
    return q.listar(db, filtros)


@router.get("/pedidos/{id}", responses={404: {}})
def detalhe_pedido(id: UUID, db: DbDep, usuario: InternoDep) -> s.Pedido:
    pedido = q.detalhe(db, id, pode_ver_aceite=usuario.papel != "comercial")
    if pedido is None:
        raise indisponivel()
    return pedido


@router.get("/pedidos/{id}/bancarios", dependencies=[Depends(_edita_par)], responses={404: {}})
def bancarios(id: UUID, db: DbDep) -> s.Bancarios:
    with erros_cadastro():
        linha = (
            db.execute(text("SELECT * FROM cadastro_ler_bancarios(:id)"), {"id": id})
            .mappings()
            .one_or_none()
        )
    if linha is None:
        raise indisponivel()
    return s.Bancarios.model_validate(linha)


@router.post(
    "/pares/{id}/status",
    dependencies=[Depends(_edita_par)],
    response_model=s.StatusAlterado,
    responses={404: {}, 409: {"model": s.TransicaoInvalida}},
)
def mudar_status(id: UUID, dados: s.AlterarStatus, db: DbDep) -> s.StatusAlterado | JSONResponse:
    # A função rejeita estados exclusivos do robô antes de resolver o par.
    if dados.para in {"enviado", "envio_indeterminado"} and q.par(db, id) is None:
        raise indisponivel()
    with erros_cadastro():
        try:
            db.execute(
                text(
                    "SELECT cadastro_mudar_status("
                    ":id, CAST(:para AS status_pedido_seguradora), :obs)"
                ),
                {"id": id, "para": dados.para, "obs": dados.observacao},
            )
        except DBAPIError as erro:
            if getattr(erro.orig, "sqlstate", None) not in {"22023", "23505"}:
                raise
            db.rollback()
            return JSONResponse(status_code=409, content=s.TransicaoInvalida().model_dump())
    return s.StatusAlterado(
        par=s.Par.model_validate(q.par(db, id)), historico=q.ultimo_historico(db, id)
    )


@router.post("/pares/{id}/aviso", dependencies=[Depends(_edita_par)], responses={404: {}})
def registrar_aviso(id: UUID, dados: s.RegistrarAviso, db: DbDep) -> s.Par:
    with erros_cadastro(campo="em"):
        db.execute(
            text("SELECT cadastro_registrar_aviso(:id, :em, :obs)"),
            {"id": id, "em": dados.em, "obs": dados.observacao},
        )
    return s.Par.model_validate(q.par(db, id))


@router.get("/config")
def listar_config(db: DbDep, usuario: InternoDep) -> list[s.ConfigGestor | s.Config]:
    return q.config(db, gestor=usuario.papel == "gestor")


def serializar_config(dados: dict[str, Any], campo: str) -> str:
    try:
        return dumps(dados, allow_nan=False)
    except ValueError:
        raise HTTPException(422, detail={"campo": campo}) from None


@router.put("/config/{seguradora}", dependencies=[Depends(_gestor)], responses={404: {}})
def salvar_config(
    seguradora: Annotated[str, Path(max_length=100)], dados: s.SalvarConfig, db: DbDep
) -> s.NovaVersao:
    with erros_cadastro(campo="requisitos", config=True):
        versao = db.execute(
            text(
                "SELECT cadastro_salvar_config("
                ":seguradora, CAST(:fixos AS jsonb), CAST(:req AS jsonb))"
            ),
            {
                "seguradora": seguradora,
                "fixos": serializar_config(dados.valores_fixos, "valores_fixos"),
                "req": serializar_config(dados.requisitos, "requisitos"),
            },
        ).scalar_one()
    return s.NovaVersao(versao=versao)


@router.get("/resumo")
def resumo(db: DbDep) -> list[s.TotalStatus]:
    return q.resumo(db)


@router.get("/pedidos/{id}/extracoes", dependencies=[Depends(_edita_par)], responses={404: {}})
def extracoes(id: UUID, db: DbDep) -> list[s.ExtracaoIA]:
    """Spec 017h: gestor e administrativo; o comercial recebe 403 (D4). Leitura auditada."""
    with erros_cadastro():
        linhas = (
            db.execute(text("SELECT * FROM cadastro_ler_extracoes(:id)"), {"id": id})
            .mappings()
            .all()
        )
    return [s.ExtracaoIA.model_validate(linha) for linha in linhas]


@router.post("/extracoes/{id}/revisar", dependencies=[Depends(_edita_par)], responses={404: {}})
def revisar_extracao(id: UUID, db: DbDep) -> s.ExtracaoIA:
    with erros_cadastro():
        pedido = db.execute(text("SELECT cadastro_revisar_extracao(:id)"), {"id": id}).scalar_one()
        linhas = (
            db.execute(
                text("SELECT * FROM cadastro_ler_extracoes(:p) WHERE id = :id"),
                {"p": pedido, "id": id},
            )
            .mappings()
            .one()
        )
    return s.ExtracaoIA.model_validate(linhas)


RECUSAS_ROBO = {"robo_indisponivel", "status_invalido", "sem_aceite", "ja_na_fila"}


@router.post(
    "/pares/{id}/robo",
    dependencies=[Depends(_edita_par)],
    status_code=201,
    response_model=s.RoboDisparado,
    responses={404: {}, 409: {"model": s.RoboRecusado}},
)
def disparar_robo(id: UUID, db: DbDep) -> s.RoboDisparado | JSONResponse:
    """Spec 017i: "Disparar (preparar)" põe o par na fila do worker; o comercial recebe 403."""
    with erros_cadastro():
        try:
            execucao = db.execute(text("SELECT cadastro_disparar_robo(:id)"), {"id": id})
        except DBAPIError as erro:
            diag = getattr(erro.orig, "diag", None)
            codigo = getattr(diag, "message_primary", None)
            if getattr(erro.orig, "sqlstate", None) != "P0001" or codigo not in RECUSAS_ROBO:
                raise
            db.rollback()
            return JSONResponse(status_code=409, content={"detail": codigo})
    return s.RoboDisparado(id=execucao.scalar_one())


@router.get("/pares/{id}/previa", dependencies=[Depends(_edita_par)], responses={404: {}})
def previa_robo(id: UUID, db: DbDep, usuario: InternoDep) -> s.ExecucaoRobo | None:
    """Leitura auditada; o administrativo vê dados bancários e contato mascarados."""
    with erros_cadastro():
        linha = (
            db.execute(text("SELECT * FROM cadastro_ler_previa(:id)"), {"id": id})
            .mappings()
            .one_or_none()
        )
    if linha is None:
        return None
    return s.ExecucaoRobo.model_validate(
        dict(linha) | {"previa": previa_para(usuario.papel, linha["previa"])}
    )


@router.post("/documentos/{id}/link", dependencies=[Depends(_edita_par)], responses={404: {}})
def link_documento(id: UUID, request: Request, db: DbDep, usuario: InternoDep) -> s.LinkDocumento:
    """Regra 8 (017g): link de 5 min, uso único, preso a este usuário e sessão. O comercial
    recebe 403 (D4); a leitura em si é auditada no download."""
    existe = db.execute(
        text("SELECT 1 FROM pedido_documentos WHERE id = :id AND situacao = 'ok'"), {"id": id}
    ).first()
    if existe is None:
        raise indisponivel()
    token, validade = LINKS.criar(id, usuario.id, token_do_cookie(request) or "")
    return s.LinkDocumento(
        caminho=f"/cadastros/documentos/baixar/{token}", expira_em_segundos=int(validade)
    )


@router.get(
    "/documentos/baixar/{token}",
    dependencies=[Depends(_edita_par)],
    response_class=FileResponse,
    responses={404: {}},
)
def baixar_documento(
    token: Annotated[str, Path(max_length=100)], request: Request, db: DbDep, usuario: InternoDep
) -> FileResponse:
    """Anexo com nosniff; cada download é gravado em auditoria_cadastro (ler_documento)."""
    documento = LINKS.usar(token, usuario.id, token_do_cookie(request) or "")
    if documento is None:
        raise indisponivel()
    with erros_cadastro():
        linha = (
            db.execute(text("SELECT * FROM cadastro_ler_documento(:id)"), {"id": documento})
            .mappings()
            .one_or_none()
        )
    if linha is None:
        raise indisponivel()
    caminho = caminho_da_chave(linha["storage_chave"])
    if not caminho.is_file():
        raise indisponivel()
    db.commit()  # a auditoria vale antes de o arquivo sair
    return FileResponse(
        caminho,
        media_type=linha["mime"],
        filename=f"{linha['tipo']}.{EXTENSAO_DO_MIME[linha['mime']]}",
        content_disposition_type="attachment",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )
