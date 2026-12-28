"""Rotas internas de cadastro nas seguradoras, sob sessão e RLS."""

import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from json import dumps
from typing import Annotated, Any, get_args
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth.deps import (
    DbDep,
    UsuarioAtual,
    exige_papel,
    fixar_identidade,
    token_do_cookie,
    usuario_atual,
)
from app.auth.seguranca import hash_token
from app.cadastros import consultas as q
from app.cadastros import dashboard, equipe, funil
from app.cadastros import schemas as s
from app.cadastros.disparo import enfileirar, recusa_robo
from app.cadastros.documentos import LINKS
from app.cadastros.leitura_pdf import TIPOS as TIPOS_LEGIVEIS
from app.cadastros.leitura_pdf import Ilegivel, Ocupado, SemTexto
from app.cadastros.pottencial import (
    RECUSAS as RECUSAS_POTTENCIAL,
)
from app.cadastros.pottencial import (
    DadoRecusado,
    FichaPottencial,
    FichaRecusada,
    montar_ficha,
)
from app.db import get_engine
from app.publico import cep as consulta_cep
from app.publico import documentos as docs
from app.publico.config import get_publico_settings
from app.publico.documentos import EXTENSAO_DO_MIME, caminho_da_chave
from app.publico.pedido import Bancario, campo_complemento, novo_token
from app.robos.campos import ler_campos
from app.robos.conferencia import (
    Conferencia,
    ConferenciaIndisponivel,
    DisparoRecusado,
    conferir_par,
)
from app.robos.fila import SEGURADORAS as ROBO_SEGURADORAS
from app.robos.metlife import ConferenciaMetlife, conferir
from app.robos.metlife_fluxo import Complemento
from app.robos.previa import fixos_bradesco_validos, previa_para

_interno = exige_papel("gestor", "administrativo", "comercial")
InternoDep = Annotated[UsuarioAtual, Depends(_interno)]
_edita_par = exige_papel("gestor", "administrativo")
_gestor = exige_papel("gestor")
EMAIL_SIMPLES = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_log = logging.getLogger(__name__)
TRAVAS = ("sem_aceite", "enviado_por_fora", "divergencia_bloqueia")  # spec 044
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
    except Ocupado:
        raise HTTPException(503, detail="ocupado", headers={"Retry-After": "5"}) from None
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


def _identidade(request: Request, db: DbDep) -> Callable[[], UsuarioAtual]:
    return lambda: usuario_atual(request, db)


# confirma a transação e refixa a identidade: a leitura de PDF (spec 044) roda sem transação aberta
IdentidadeDep = Annotated[Callable[[], UsuarioAtual], Depends(_identidade)]


@router.get("/pares")
def listar_pares(db: DbDep, filtros: Annotated[s.FiltrosPares, Query()]) -> s.ListaPares:
    return q.listar(db, filtros)


@router.get("/acompanhamento")
def listar_acompanhamento(
    db: DbDep, filtros: Annotated[s.FiltrosAcompanhamento, Query()]
) -> s.Acompanhamento:
    return q.acompanhamento(db, filtros)


@router.get("/pedidos/{id}", responses={404: {}})
def detalhe_pedido(id: UUID, db: DbDep, usuario: InternoDep) -> s.Pedido:
    pedido = q.detalhe(db, id, pode_ver_aceite=usuario.papel != "comercial")
    if pedido is None:
        raise indisponivel()
    return pedido


def _ler_bancarios(db: DbDep, id: UUID) -> s.Bancarios | None:
    with erros_cadastro():
        linha = (
            db.execute(text("SELECT * FROM cadastro_ler_bancarios(:id)"), {"id": id})
            .mappings()
            .one_or_none()
        )
    return None if linha is None else s.Bancarios.model_validate(linha)


@router.get("/pedidos/{id}/bancarios", dependencies=[Depends(_edita_par)], responses={404: {}})
def bancarios(id: UUID, db: DbDep, response: Response) -> s.Bancarios:
    dados = _ler_bancarios(db, id)
    if dados is None:
        raise indisponivel()
    response.headers["Cache-Control"] = "no-store"
    return dados


@contextmanager
def erros_edicao() -> Iterator[None]:
    """Spec 017m: 422 só com o nome do campo (DETAIL do banco), 409 com o robô rodando."""
    with erros_cadastro():
        try:
            yield
        except DBAPIError as erro:
            diag = getattr(erro.orig, "diag", None)
            codigo = getattr(diag, "message_primary", None)
            if getattr(erro.orig, "sqlstate", None) != "P0001":
                raise
            if codigo in (
                "pedido_encerrado",
                "pedido_aberto",
                "divergencia_bloqueia",
                "par_liberado",
                "youse_aguarda_documentos",
            ):
                raise HTTPException(409, detail=codigo) from None
            if codigo == "robo_em_execucao":
                raise HTTPException(409, detail="robo_em_execucao") from None
            if codigo == "pedido_invalido":
                campo = getattr(diag, "message_detail", None) or "dados"
                raise HTTPException(422, detail={"campo": campo}) from None
            raise


def _editar(db: DbDep, funcao: str, id: UUID, dados: dict[str, Any]) -> s.PedidoEditado:
    with erros_edicao():
        campos = db.execute(
            text(f"SELECT {funcao}(:id, CAST(:dados AS jsonb))"),
            {"id": id, "dados": dumps(dados)},
        ).scalar_one()
    return s.PedidoEditado(campos_alterados=campos)


@router.patch(
    "/pedidos/{id}",
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 409: {}, 422: {}},
)
def editar_pedido(id: UUID, dados: s.EditarPedido, db: DbDep) -> s.PedidoEditado:
    """Spec 017m: completa endereço, contato e dados fiscais; CNPJ e razão social travados."""
    return _editar(db, "cadastro_editar_pedido", id, dados.model_dump(exclude_unset=True))


@router.put(
    "/pedidos/{id}/bancarios",
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 409: {}, 422: {}},
)
def editar_bancarios(id: UUID, dados: Bancario, db: DbDep) -> s.PedidoEditado:
    """Spec 017m: substitui os bancários inteiros (conta completa ou PIX completo)."""
    return _editar(db, "cadastro_editar_bancarios", id, dados.model_dump())


@router.patch(
    "/pedidos/{id}/bancarios",
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 409: {}, 422: {}},
)
def atualizar_bancarios(id: UUID, dados: s.EditarBancarios, db: DbDep) -> s.PedidoEditado:
    """Altera apenas os campos enviados, preservando inclusive o PIX de pedidos antigos."""
    # A edição vazia adquire a trava do pedido e dos pares antes da leitura, na mesma transação.
    _editar(db, "cadastro_editar_pedido", id, {})
    mudancas = dados.model_dump(exclude_unset=True)
    if not mudancas:
        return s.PedidoEditado(campos_alterados=[])
    atuais = _ler_bancarios(db, id)
    completos = atuais.model_dump() if atuais else {}
    finais = completos | mudancas
    obrigatorios = ("banco_codigo", "agencia", "conta", "digito")
    # o PIX preservado satisfaz o CHECK do banco, então a conta pela metade é barrada aqui
    if any(finais.get(c) for c in (*obrigatorios, "agencia_digito")):
        if falta := next((c for c in obrigatorios if not finais.get(c)), None):
            raise HTTPException(422, detail={"campo": falta})
    return _editar(db, "cadastro_editar_bancarios", id, finais)


@router.get("/pedidos/{id}/socios", dependencies=[Depends(_edita_par)], responses={404: {}})
def ler_socios(id: UUID, db: DbDep) -> list[s.SocioCompleto]:
    """Spec 026: sócios completos para o diálogo de edição; cada leitura vai à auditoria."""
    with erros_cadastro():
        linhas = (
            db.execute(text("SELECT * FROM cadastro_ler_socios(:id)"), {"id": id}).mappings().all()
        )
    return [s.SocioCompleto.model_validate(linha) for linha in linhas]


@router.put(
    "/pedidos/{id}/complemento",
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 409: {}, 422: {}},
)
def editar_complemento(id: UUID, dados: s.EditarComplemento, db: DbDep) -> s.PedidoEditado:
    """Spec 026: substitui sócios e perguntas e corrige os dados da Receita."""
    # spec 044: no pedido da equipe, pergunta sem resposta fica em aberto e vai para o link
    da_equipe = db.execute(
        text("SELECT origem = 'equipe' FROM pedidos_cadastro WHERE id = :id"), {"id": id}
    ).scalar()
    if campo := campo_complemento(dados, capital=dados.capital_social, parcial=bool(da_equipe)):
        raise HTTPException(422, detail={"campo": campo})
    # chave ausente não muda (data de fundação, capital e fantasia ficam como estão)
    return _editar(
        db, "cadastro_editar_complemento", id, dados.model_dump(mode="json", exclude_unset=True)
    )


@router.get(
    "/pedidos/{id}/bancarios/mascarados", dependencies=[Depends(_edita_par)], responses={404: {}}
)
def bancarios_mascarados(id: UUID, db: DbDep) -> s.Bancarios | None:
    """Bancários atuais mascarados para o modal de edição; sem auditoria (não expõe o dado)."""
    with erros_cadastro():
        linha = (
            db.execute(text("SELECT * FROM cadastro_bancarios_mascarados(:id)"), {"id": id})
            .mappings()
            .one_or_none()
        )
    return None if linha is None else s.Bancarios.model_validate(linha)


@router.get("/cep/{cep}", dependencies=[Depends(_edita_par)], responses={404: {}, 503: {}})
async def consultar_cep(
    cep: Annotated[str, Path(pattern=r"^[0-9]{8}$")],
) -> consulta_cep.CepSaida:
    """Autopreenchimento do endereço no modal de edição: a mesma consulta do portal."""
    saida = await consulta_cep.consultar(cep)
    if saida == "ausente":
        raise HTTPException(404, detail="cep_nao_encontrado")
    if saida == "falha":
        raise HTTPException(503, detail="ocupado", headers={"Retry-After": "5"})
    return saida


@router.post(
    "/pares/{id}/status",
    dependencies=[Depends(_edita_par)],
    response_model=s.StatusAlterado,
    responses={404: {}, 409: {"model": s.TransicaoInvalida}, 503: {}},
)
def mudar_status(
    id: UUID, dados: s.AlterarStatus, db: DbDep, identidade: IdentidadeDep
) -> s.StatusAlterado | JSONResponse:
    if dados.para == "recusado":
        if dados.motivo_recusa is None:
            raise HTTPException(422, detail={"campo": "motivo_recusa"})
        if dados.motivo_recusa == "outro":
            if not (dados.motivo_recusa_texto or "").strip():
                raise HTTPException(422, detail={"campo": "motivo_recusa_texto"})
        elif dados.motivo_recusa_texto is not None:
            raise HTTPException(422, detail={"campo": "motivo_recusa_texto"})
    elif {"motivo_recusa", "motivo_recusa_texto"} & dados.model_fields_set:
        raise HTTPException(422, detail={"campo": "motivo_recusa"})
    # A função rejeita estados exclusivos do robô antes de resolver o par.
    if dados.para in {"enviado", "envio_indeterminado"} and q.par(db, id) is None:
        raise indisponivel()
    with erros_cadastro():
        lidos = None
        if dados.para == "pronto_para_envio":
            lidos = equipe.ler_pendentes(db, id, identidade)
        try:
            db.execute(
                text(
                    "SELECT cadastro_mudar_status("
                    ":id, CAST(:para AS status_pedido_seguradora), :obs, :motivo, :texto)"
                ),
                {
                    "id": id,
                    "para": dados.para,
                    "obs": dados.observacao,
                    "motivo": dados.motivo_recusa,
                    "texto": dados.motivo_recusa_texto,
                },
            )
        except DBAPIError as erro:
            estado = getattr(erro.orig, "sqlstate", None)
            if estado == "22023" and (
                getattr(getattr(erro.orig, "diag", None), "message_primary", None)
                == "motivo de recusa inválido"
            ):
                raise HTTPException(422, detail={"campo": "motivo_recusa"}) from None
            trava = getattr(getattr(erro.orig, "diag", None), "message_primary", None)
            if estado == "P0001" and trava in TRAVAS:
                db.rollback()
                return JSONResponse(status_code=409, content={"codigo": trava})
            if estado not in {"22023", "23505"}:
                raise
            db.rollback()
            return JSONResponse(status_code=409, content=s.TransicaoInvalida().model_dump())
        equipe.conferir_documentos(db, lidos)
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
    # spec 027, regra 4: o e-mail da assessoria vai no formulário da Suhai; vazio = não configurado
    email = dados.valores_fixos.get("assessoria_email") if seguradora == "suhai" else None
    if email not in (None, "") and not (isinstance(email, str) and EMAIL_SIMPLES.fullmatch(email)):
        raise HTTPException(422, detail={"campo": "valores_fixos"})
    # spec 028: sucursal, proposta por foco (só os 6 produtos), bancos repetidos e sondagem
    if seguradora == "bradesco" and not fixos_bradesco_validos(dados.valores_fixos):
        raise HTTPException(422, detail={"campo": "valores_fixos"})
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


def _periodo(de: str | None, ate: str | None) -> tuple[date, date]:
    """Padrão 30 dias até hoje; até 366 dias; 422 {campo: periodo}."""
    try:
        fim = date.fromisoformat(ate) if ate is not None else dashboard.hoje()
        inicio = date.fromisoformat(de) if de is not None else fim - timedelta(days=29)
    except (ValueError, OverflowError):
        raise HTTPException(422, detail={"campo": "periodo"}) from None
    if not 0 <= (fim - inicio).days < 366:
        raise HTTPException(422, detail={"campo": "periodo"})
    return inicio, fim


@router.get("/dashboard")
def dashboard_cadastro(
    db: DbDep,
    usuario: InternoDep,
    de: Annotated[str | None, Query(description="Data inicial YYYY-MM-DD")] = None,
    ate: Annotated[str | None, Query(description="Data final YYYY-MM-DD")] = None,
    seguradora: str | None = None,
    origem: str = "todos",
    dias_parado: str = "30",
) -> s.DashboardCadastro:
    """Consulta o funil e os gargalos do cadastro.

    Corretoras sem produção considera somente vendas do Prêmio Aceito, pois as fontes
    importadas não registram cotações. A competência é mensal: contam vendas em qualquer
    competência que se sobreponha aos últimos 30 dias.
    """
    inicio, fim = _periodo(de, ate)
    if origem not in ("portal", "importado", "equipe", "todos"):
        raise HTTPException(422, detail={"campo": "origem"})
    if dias_parado != "30":
        raise HTTPException(422, detail={"campo": "dias_parado"})
    if seguradora is not None and (
        "\x00" in seguradora
        or not db.execute(
            text("SELECT 1 FROM seguradoras WHERE codigo = :seguradora"),
            {"seguradora": seguradora},
        ).scalar_one_or_none()
    ):
        raise HTTPException(422, detail={"campo": "seguradora"})
    filtros = s.FiltrosDashboard.model_validate(
        {
            "de": inicio,
            "ate": fim,
            "seguradora": seguradora,
            "origem": origem,
        }
    )
    return dashboard.consultar(db, filtros, usuario.papel)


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


@router.get(
    "/pares/{id}/robo/conferencia",
    response_model=Conferencia,
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 503: {"model": DisparoRecusado}},
)
def conferencia_robo(id: UUID, db: DbDep) -> Conferencia | JSONResponse:
    with erros_cadastro():
        try:
            return conferir_par(db, id)
        except ConferenciaIndisponivel:
            return JSONResponse(status_code=503, content={"detail": "conferencia_indisponivel"})


@router.post(
    "/pares/{id}/robo",
    dependencies=[Depends(_edita_par)],
    status_code=201,
    response_model=s.RoboDisparado,
    responses={
        404: {},
        409: {"model": s.RoboRecusado | DisparoRecusado},
        503: {"model": DisparoRecusado},
    },
)
def disparar_robo(id: UUID, db: DbDep) -> s.RoboDisparado | JSONResponse:
    """Confere e põe o par na fila do worker."""
    with erros_cadastro():
        try:
            conferencia = conferir_par(db, id, travar=True)
            if not conferencia.pronto:
                faltas = conferencia.faltas
                for recusa_atual in ("robo_indisponivel", "status_invalido", "sem_aceite"):
                    if any(f.codigo == recusa_atual for f in faltas):
                        return JSONResponse(status_code=409, content={"detail": recusa_atual})
                recusa = DisparoRecusado(detail="falta_dado", faltas=faltas)
                return JSONResponse(status_code=409, content=recusa.model_dump())
            return s.RoboDisparado(id=enfileirar(db, id))
        except ConferenciaIndisponivel:
            return JSONResponse(status_code=503, content={"detail": "conferencia_indisponivel"})
        except DBAPIError as erro:
            codigo = recusa_robo(erro)
            if codigo is None:
                raise
            return JSONResponse(status_code=409, content={"detail": codigo})


def _sessao_retrato(
    id: UUID, request: Request, db: DbDep, usuario: InternoDep
) -> Iterator[Session]:
    """Transação REPEATABLE READ (#550): a marca comparada é a mesma que a função descarta.

    A trava de CNPJ (a mesma da confirmação do envio e da função) é tomada na própria conexão e
    antes do retrato: sem isso um envio ou outro descarte confirmado durante a espera ficaria
    invisível. A prévia não toma essa trava: uma que entre junto não impede o descarte.
    """
    token = token_do_cookie(request)
    assert token is not None  # InternoDep já validou a sessão
    chave = db.execute(
        text(
            "SELECT format('cadastro:%s:%s', tenant_id, cnpj) FROM pedido_seguradoras"
            " WHERE id = :id"
        ),
        {"id": id},
    ).scalar_one_or_none()
    db.commit()  # devolve a conexão ao pool: a espera pela trava não segura duas
    engine = get_engine().execution_options(isolation_level="REPEATABLE READ")
    with engine.connect() as conn:
        if chave is not None:
            conn.execute(text("SELECT pg_advisory_lock(hashtextextended(:c, 0))"), {"c": chave})
            conn.commit()
        try:
            with Session(bind=conn) as sessao:
                fixar_identidade(
                    sessao, usuario.tenant_id, usuario.id, hash_token(token), usuario.papel
                )
                yield sessao
                sessao.commit()
        finally:
            if chave is not None:
                conn.rollback()
                conn.execute(
                    text("SELECT pg_advisory_unlock(hashtextextended(:c, 0))"), {"c": chave}
                )
                conn.commit()


RetratoDep = Annotated[Session, Depends(_sessao_retrato, scope="function")]


@router.post(
    "/pares/{id}/ja-cadastrado/descartar",
    dependencies=[Depends(_edita_par)],
    status_code=204,
    response_model=None,
    responses={404: {}, 409: {"model": s.DescarteRecusado}},
)
def descartar_ja_cadastrado(
    id: UUID, dados: s.DescartarJaCadastrado, db: RetratoDep
) -> JSONResponse | None:
    """Vale só para a marca que o usuário viu: se ela mudou, nada é descartado. Execução ou
    sondagem posterior volta a bloquear o disparo."""
    mudou = JSONResponse(status_code=409, content={"detail": "marca_mudou"})
    with erros_cadastro(campo="motivo"):
        try:
            atual = db.execute(
                text(
                    f"SELECT {q.MARCA_JA_CADASTRADO} FROM cadastro_pares_ja_cadastrado()"
                    " WHERE par_id = :id"
                ),
                {"id": id},
            ).scalar_one_or_none()
            # sem marca: a função dá a recusa certa (sem marca, em andamento, 404)
            if atual is not None and atual != dados.marca:
                db.rollback()
                return mudou
            db.execute(
                text("SELECT cadastro_descartar_ja_cadastrado(:id, :motivo)"),
                {"id": id, "motivo": dados.motivo},
            )
        except DBAPIError as erro:
            if getattr(erro.orig, "sqlstate", None) == "40001":  # o par mudou depois do retrato
                db.rollback()
                return mudou
            codigo = getattr(getattr(erro.orig, "diag", None), "message_primary", None)
            if codigo not in get_args(s.DescarteRecusado.model_fields["detail"].annotation):
                raise
            db.rollback()
            return JSONResponse(status_code=409, content={"detail": codigo})
    return None


@router.post(
    "/pares/{id}/robo/cancelar",
    dependencies=[Depends(_edita_par)],
    response_model=s.RoboCancelado,
    responses={404: {}, 409: {"model": s.CancelamentoRecusado}},
)
def cancelar_robo(id: UUID, db: DbDep) -> s.RoboCancelado | JSONResponse:
    """#542: tira da fila a execução que o robô ainda não começou; nada é reenfileirado."""
    with erros_cadastro():
        try:
            linha = (
                db.execute(text("SELECT * FROM cadastro_cancelar_robo(:id)"), {"id": id})
                .mappings()
                .one()
            )
        except DBAPIError as erro:
            codigo = getattr(getattr(erro.orig, "diag", None), "message_primary", None)
            if codigo not in ("robo_em_execucao", "sem_execucao_pendente"):
                raise
            db.rollback()
            return JSONResponse(status_code=409, content={"detail": codigo})
    return s.RoboCancelado.model_validate(linha)


@router.post(
    "/pares/{id}/pottencial",
    response_model=FichaPottencial,
    responses={404: {}, 409: {"model": FichaRecusada}, 422: {}},
)
def ficha_pottencial(id: UUID, db: DbDep, response: Response) -> FichaPottencial | JSONResponse:
    """Spec 065: dados do cadastro assistido, também para o comercial; cada uso vai à auditoria."""
    with erros_cadastro():
        try:
            linha = (
                db.execute(text("SELECT * FROM cadastro_ficha_pottencial(:id)"), {"id": id})
                .mappings()
                .one()
            )
        except DBAPIError as erro:
            codigo = getattr(getattr(erro.orig, "diag", None), "message_primary", None)
            if codigo not in RECUSAS_POTTENCIAL:
                raise
            db.rollback()
            return JSONResponse(status_code=409, content={"detail": codigo})
    try:
        ficha = montar_ficha(dict(linha))
    except DadoRecusado as recusa:
        raise HTTPException(422, detail={"campo": recusa.campo}) from None
    response.headers["Cache-Control"] = "no-store"
    return ficha


@router.get("/pares/{id}/previa", dependencies=[Depends(_edita_par)], responses={404: {}})
def previa_robo(id: UUID, db: DbDep, usuario: InternoDep) -> s.ExecucaoRobo | None:
    """Leitura auditada; o administrativo vê os campos bancários e de contato mascarados na lista
    (os prints vão sem máscara, #370)."""
    with erros_cadastro():
        linha = (
            db.execute(text("SELECT * FROM cadastro_ler_previa(:id)"), {"id": id})
            .mappings()
            .one_or_none()
        )
    if linha is None:
        return None
    prints = diagnostico = None
    if linha["situacao"] in (
        "previa_pronta",
        "revisao_manual",
        "bloqueado",
        "erro",
        "ja_cadastrado",
    ):
        ler = text("SELECT cadastro_ler_prints(:id)")
        prints = db.execute(ler, {"id": linha["id"]}).scalar_one()
    if linha["situacao"] in ("revisao_manual", "bloqueado", "erro", "ja_cadastrado"):
        diagnostico = db.execute(
            text(
                "SELECT diagnostico FROM robos_diagnosticos()"
                " WHERE origem = 'execucao' AND id = :id"
            ),
            {"id": str(linha["id"])},
        ).scalar_one_or_none()
    return s.ExecucaoRobo.model_validate(
        dict(linha)
        | {
            "previa": previa_para(usuario.papel, linha["previa"]),
            "prints": prints,
            "campos": ler_campos(diagnostico),
            "diagnostico": diagnostico,
        }
    )


def _recusa_envio(erro: DBAPIError) -> str | None:
    diag = getattr(erro.orig, "diag", None)
    codigo = getattr(diag, "message_primary", None)
    if getattr(erro.orig, "sqlstate", None) == "P0001" and codigo in RECUSAS_ENVIO:
        return str(codigo)
    return None


RECUSAS_ENVIO = set(get_args(s.CodigoRecusaEnvio))


@router.post(
    "/pares/{id}/robo/confirmar",
    dependencies=[Depends(_gestor)],
    status_code=202,
    response_model=s.EnvioConfirmado,
    responses={404: {}, 409: {"model": s.EnvioRecusado}},
)
def confirmar_envio(
    id: UUID, dados: s.ConfirmarEnvio, db: DbDep
) -> s.EnvioConfirmado | JSONResponse:
    """Spec 017j: só o gestor; a aprovação fica presa ao hash da prévia que ele viu."""
    with erros_cadastro():
        try:
            execucao = db.execute(
                text("SELECT robo_confirmar_envio(:id, :previa, :hash)"),
                {
                    "id": id,
                    "previa": dados.execucao_previa_id,
                    "hash": bytes.fromhex(dados.previa_hash),
                },
            ).scalar_one()
        except DBAPIError as erro:
            codigo = _recusa_envio(erro)
            if codigo is None:
                raise
            db.rollback()
            return JSONResponse(status_code=409, content={"detail": codigo})
    return s.EnvioConfirmado(execucao_id=execucao)


@router.get("/pares/{id}/finalizacao", dependencies=[Depends(_edita_par)], responses={404: {}})
def finalizacao(id: UUID, db: DbDep) -> s.Finalizacao | None:
    with erros_cadastro():
        linha = (
            db.execute(text("SELECT * FROM cadastro_ler_finalizacao(:id)"), {"id": id})
            .mappings()
            .one_or_none()
        )
    return None if linha is None else s.Finalizacao.model_validate(linha)


@router.post(
    "/pares/{id}/reconciliar",
    dependencies=[Depends(_gestor)],
    response_model=s.StatusAlterado,
    responses={404: {}, 409: {"model": s.TransicaoInvalida}},
)
def reconciliar(id: UUID, dados: s.Reconciliar, db: DbDep) -> s.StatusAlterado | JSONResponse:
    """envio_indeterminado: o gestor conta o que viu na seguradora (D-F4b-1 provisória)."""
    with erros_cadastro():
        try:
            db.execute(
                text(
                    "SELECT cadastro_reconciliar_envio("
                    ":id, CAST(:para AS status_pedido_seguradora), :obs, :protocolo)"
                ),
                {
                    "id": id,
                    "para": dados.para,
                    "obs": dados.observacao.strip(),
                    "protocolo": dados.protocolo_seguradora,
                },
            )
        except DBAPIError as erro:
            if getattr(erro.orig, "sqlstate", None) != "22023":
                raise
            db.rollback()
            return JSONResponse(status_code=409, content=s.TransicaoInvalida().model_dump())
    return s.StatusAlterado(
        par=s.Par.model_validate(q.par(db, id)), historico=q.ultimo_historico(db, id)
    )


@router.put(
    "/config/{seguradora}/robo",
    dependencies=[Depends(_gestor)],
    response_model=s.RoboAtivacao,
    responses={404: {}, 409: {"model": s.AtivacaoRecusada}},
)
def alterar_robo(
    seguradora: Annotated[str, Path(max_length=100)], dados: s.AlterarRobo, db: DbDep
) -> s.RoboAtivacao | JSONResponse:
    """Liga/desliga o envio real; desligar cancela na hora a fila sem intenção de clique."""
    # spec 036: sem homologação não há envio para ligar; desligar continua possível
    if seguradora in {"zurich", "metlife", "youse"} and dados.envio_real_ativo:
        return JSONResponse(
            status_code=409, content={"detail": f"homologacao_{seguradora}_pendente"}
        )
    with erros_cadastro():
        linha = db.execute(
            text("SELECT * FROM robo_alterar_ativacao(:seguradora, :ativo)"),
            {"seguradora": seguradora, "ativo": dados.envio_real_ativo},
        ).one()
    return s.RoboAtivacao(
        seguradora=seguradora,
        versao=linha.versao,
        envio_real_ativo=dados.envio_real_ativo,
        execucoes_canceladas=linha.canceladas,
    )


@router.get("/robo/canario")
def canario(
    db: DbDep, seguradora: Annotated[str, Query(max_length=100)] = "excelsior"
) -> s.Canario:
    with erros_cadastro():
        linha = (
            db.execute(text("SELECT * FROM cadastro_canario(:s)"), {"s": seguradora})
            .mappings()
            .one()
        )
    return _canario_de_linha(seguradora, linha)


def _canario_de_linha(seguradora: str, linha: Any) -> s.Canario:
    ultima = None if linha["situacao"] is None else s.CanarioExecucao.model_validate(linha)
    return s.Canario(seguradora=seguradora, saudavel=linha["saudavel"], ultima_execucao=ultima)


_SEGURADORAS_ROBO = tuple(ROBO_SEGURADORAS.values())


@router.get("/pedidos/{id}/robos", dependencies=[Depends(_edita_par)], responses={404: {}})
def robos_do_pedido(id: UUID, db: DbDep) -> s.ResumoRobosPedido:
    """P8 (#390): resumo da situação dos robôs do pedido sem abrir a prévia nem auditar."""
    with erros_cadastro():
        existe = db.scalar(text("SELECT 1 FROM pedidos_cadastro WHERE id = :id"), {"id": id})
        if existe is None:
            raise HTTPException(404, detail="Pedido não encontrado")
        pares_rows = (
            db.execute(
                text("""
                    SELECT s.id, s.seguradora, s.status,
                           f.id AS fin_id, f.situacao AS fin_situacao, f.motivo AS fin_motivo,
                           f.aprovada_em AS fin_aprovada_em,
                           f.aprovada_por_nome AS fin_aprovada_por_nome,
                           f.intencao_clique_em AS fin_intencao_clique_em,
                           f.protocolo_seguradora AS fin_protocolo_seguradora,
                           f.reconciliada_em AS fin_reconciliada_em,
                           f.criado_em AS fin_criado_em, f.concluido_em AS fin_concluido_em,
                           f.reconciliacao_busca AS fin_reconciliacao_busca
                    FROM pedido_seguradoras s
                    LEFT JOIN LATERAL cadastro_ler_finalizacao(s.id) f ON true
                    WHERE s.pedido_id = :id AND s.seguradora = ANY(:segs)
                      AND s.enviado_por_fora_em IS NULL
                    ORDER BY s.seguradora
                """),
                {"id": id, "segs": list(_SEGURADORAS_ROBO)},
            )
            .mappings()
            .all()
        )
        if not pares_rows:
            return s.ResumoRobosPedido(pares=[], canarios={})

        segs = sorted({str(r["seguradora"]) for r in pares_rows})
        canarios = {
            str(r["seg"]): _canario_de_linha(str(r["seg"]), r)
            for r in db.execute(
                text("""
                    SELECT seg, c.*
                    FROM unnest(CAST(:segs AS text[])) AS seg
                    CROSS JOIN LATERAL cadastro_canario(seg) c
                """),
                {"segs": segs},
            ).mappings()
        }
        pedidos_robo = {
            r["par_id"]: r
            for r in db.execute(
                text("""
                    SELECT par_id, situacao, preparo_situacao, preparo_motivo
                    FROM robos_pedidos(NULL)
                    WHERE pedido_id = :id
                """),
                {"id": id},
            ).mappings()
        }
        par_ids = [r["id"] for r in pares_rows]
        eventos_preparo = {
            r["par_id"]: r
            for r in db.execute(
                text("""
                    WITH envios AS MATERIALIZED (SELECT id::text FROM cadastro_envios_robo())
                    SELECT DISTINCT ON (e.par_id)
                           e.par_id, e.id::uuid AS execucao_id, e.codigo, e.sucesso
                    FROM robos_eventos() e
                    WHERE e.origem = 'execucao'
                      AND e.par_id = ANY(:par_ids)
                      AND NOT EXISTS (SELECT 1 FROM envios v WHERE v.id = e.id)
                    ORDER BY e.par_id, e.em DESC, e.id DESC
                """),
                {"par_ids": par_ids},
            ).mappings()
        }
        pares: list[s.ResumoParRobo] = []
        for row in pares_rows:
            par_id = row["id"]
            final = (
                None
                if row["fin_id"] is None
                else s.Finalizacao(
                    id=row["fin_id"],
                    situacao=row["fin_situacao"],
                    motivo=row["fin_motivo"],
                    aprovada_em=row["fin_aprovada_em"],
                    aprovada_por_nome=row["fin_aprovada_por_nome"],
                    intencao_clique_em=row["fin_intencao_clique_em"],
                    protocolo_seguradora=row["fin_protocolo_seguradora"],
                    reconciliada_em=row["fin_reconciliada_em"],
                    criado_em=row["fin_criado_em"],
                    concluido_em=row["fin_concluido_em"],
                    reconciliacao_busca=row["fin_reconciliacao_busca"],
                )
            )
            ev = eventos_preparo.get(par_id)
            rp = pedidos_robo.get(par_id)
            previa: s.ResumoPreviaRobo | None = None
            if rp is not None:
                sit = rp["preparo_situacao"]
                if sit is not None:
                    previa = s.ResumoPreviaRobo(
                        situacao=sit,
                        motivo=rp["preparo_motivo"],
                        execucao_id=(
                            ev["execucao_id"]
                            if ev is not None and sit not in ("pendente", "rodando")
                            else None
                        ),
                        valida=(
                            rp["situacao"] == "previa_pronta"
                            if sit == "previa_pronta" and row["status"] == "pronto_para_envio"
                            else None
                        ),
                    )
            elif ev is not None:
                if ev["sucesso"]:
                    previa = s.ResumoPreviaRobo(
                        situacao="previa_pronta",
                        motivo=ev["codigo"],
                        execucao_id=ev["execucao_id"],
                        valida=False,
                    )
                else:
                    ponto = (
                        db.scalar(
                            text("SELECT cadastro_ponto_robo(:id)"),
                            {"id": par_id},
                        )
                        if final is None
                        else None
                    )
                    sit_fechado = (
                        ponto.get("situacao", "erro") if isinstance(ponto, dict) else "erro"
                    )
                    previa = s.ResumoPreviaRobo.model_validate(
                        {
                            "situacao": sit_fechado,
                            "motivo": ev["codigo"],
                            "execucao_id": ev["execucao_id"],
                        }
                    )
            pares.append(
                s.ResumoParRobo(
                    par_id=par_id,
                    seguradora=str(row["seguradora"]),
                    previa=previa,
                    finalizacao=final,
                )
            )
    return s.ResumoRobosPedido(pares=pares, canarios=canarios)


@router.get("/robo/envios", dependencies=[Depends(_edita_par)], responses={422: {}})
def envios_robo(db: DbDep, filtros: Annotated[s.FiltrosEnvios, Query()]) -> s.EnviosRobo:
    """#109: cadastros enviados pelo robô; o comercial recebe 403."""
    cursor = None
    if filtros.cursor:
        try:
            hora, ident = filtros.cursor.split("|")
            cursor = (datetime.fromisoformat(hora), UUID(ident))
            if cursor[0].tzinfo is None:
                raise ValueError
        except ValueError:
            raise HTTPException(422, detail="Cursor inválido") from None
    with erros_cadastro():
        return q.envios_robo(db, filtros, cursor)


@router.get(
    "/pedidos/{id}/documentos/tipos", dependencies=[Depends(_edita_par)], responses={404: {}}
)
def listar_tipos_documento(id: UUID, db: DbDep) -> list[s.TipoDocumento]:
    with erros_cadastro():
        tipos = db.execute(text("SELECT * FROM cadastro_documentos_oferecidos(:id)"), {"id": id})
        return [s.TipoDocumento.model_validate(linha) for linha in tipos.mappings()]


@router.post(
    "/pedidos/{id}/documentos",
    dependencies=[Depends(_edita_par)],
    status_code=201,
    responses={404: {}, 408: {}, 409: {}, 413: {}, 422: {}, 503: {}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def anexar_documento(
    id: UUID,
    request: Request,
    db: DbDep,
    usuario: InternoDep,
    tipo: Annotated[str, Query(pattern=r"^[a-z0-9_]{1,60}$")],
    extensao: Annotated[str, Query(pattern=r"^(pdf|jpg|jpeg|png)$")],
    socio: UUID | None = None,
) -> s.AnexoCriado:
    tamanho = request.headers.get("content-length", "")
    if not tamanho.isdigit() or len(tamanho) > 16 or int(tamanho) > docs.MAX_ARQUIVO:
        raise HTTPException(413, detail="corpo_grande")
    parametros = {"id": id, "tipo": tipo, "socio": socio}
    tenant = str(usuario.tenant_id)

    def preparar() -> None:
        with erros_edicao():
            db.execute(
                text("SELECT cadastro_preparar_anexo(:id,:tipo,:socio,:n)"),
                {**parametros, "n": int(tamanho)},
            )
            db.rollback()  # libera a conexão durante o streaming

    def registrar(recebido: docs.Recebido) -> str:
        usuario_atual(request, db)  # revalida o cookie e refixa a identidade da transação
        with erros_edicao():
            documento = db.execute(
                text("SELECT cadastro_anexar_documento(:id,:tipo,:chave,:mime,:n,:sha,:socio)"),
                {
                    **parametros,
                    "chave": f"{tenant}/{recebido.nome}",
                    "mime": recebido.mime,
                    "n": recebido.tamanho,
                    "sha": recebido.sha256,
                },
            ).scalar_one()
            db.commit()
        return str(documento)

    await run_in_threadpool(preparar)
    documento = await docs.receber_e_registrar(request, tenant, extensao, registrar)
    return s.AnexoCriado(id=UUID(documento))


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


# --- spec 020: aba Funil (gestor e administrativo; comercial 403 e RLS 0 linhas) ---


@router.get("/funil", dependencies=[Depends(_edita_par)], responses={422: {}})
def funil_etapas(
    db: DbDep,
    de: Annotated[str | None, Query(description="Data inicial YYYY-MM-DD")] = None,
    ate: Annotated[str | None, Query(description="Data final YYYY-MM-DD")] = None,
) -> s.FunilEtapas:
    """Contagens por etapa no período; `leads` é o estoque atual (sem filtro de período)."""
    inicio, fim = _periodo(de, ate)
    return funil.funil(db, inicio, fim)


@router.get("/leads", dependencies=[Depends(_edita_par)], responses={422: {}})
def listar_leads(db: DbDep, filtros: Annotated[s.FiltrosLeads, Query()]) -> s.ListaLeads:
    return funil.listar(db, filtros)


@router.get("/leads/{id}", dependencies=[Depends(_edita_par)], responses={404: {}})
def detalhe_lead(id: UUID, db: DbDep) -> s.Lead:
    lead = funil.detalhe(db, id)
    if lead is None:
        raise indisponivel()
    return lead


@contextmanager
def erros_lead() -> Iterator[None]:
    """403 (papel), 404 (outro tenant ou apagado) e 422 só com o nome do campo."""
    with erros_cadastro():
        try:
            yield
        except DBAPIError as erro:
            diag = getattr(erro.orig, "diag", None)
            if (
                getattr(erro.orig, "sqlstate", None) == "P0001"
                and getattr(diag, "message_primary", None) == "pedido_invalido"
            ):
                campo = getattr(diag, "message_detail", None) or "dados"
                raise HTTPException(422, detail={"campo": campo}) from None
            raise


@router.patch("/leads/{id}", dependencies=[Depends(_edita_par)], responses={404: {}, 422: {}})
def atualizar_lead(id: UUID, dados: s.AtualizarLead, db: DbDep) -> s.Lead:
    mudancas = dados.model_dump(mode="json", exclude_unset=True)
    if not mudancas:
        raise HTTPException(422, detail={"campo": "dados"})
    with erros_lead():
        db.execute(
            text("SELECT funil_lead_atualizar(:id, CAST(:m AS jsonb))"),
            {"id": id, "m": dumps(mudancas)},
        )
    lead = funil.detalhe(db, id)
    if lead is None:
        raise indisponivel()
    return lead


@router.post(
    "/leads/{id}/link",
    status_code=201,
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 422: {}, 503: {}},
)
def gerar_link(id: UUID, db: DbDep) -> s.LinkContinuar:
    """Troca o token do lead (o anterior deixa de valer); o link sai só nesta resposta."""
    return _link_do_portal(db, id, "SELECT funil_lead_gerar_link(:id,:h)", "continuar")


@router.post(
    "/pedidos/{id}/link",
    status_code=201,
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 422: {}, 503: {}},
)
def gerar_link_pedido(id: UUID, db: DbDep) -> s.LinkContinuar:
    """Troca o token do pedido (o anterior deixa de valer); o link sai só nesta resposta."""
    return _link_do_portal(db, id, "SELECT cadastro_pedido_gerar_link(:id,:h)", "completar")


def _link_do_portal(db: DbDep, id: UUID, consulta: str, pagina: str) -> s.LinkContinuar:
    origem = get_publico_settings().origem
    if not origem:
        raise HTTPException(503, detail="portal_indisponivel")
    token, token_hash = novo_token()
    with erros_lead():
        expira = db.execute(text(consulta), {"id": id, "h": token_hash}).scalar_one()
        db.commit()  # antes de devolver o link
    return s.LinkContinuar(link=f"{origem}/cadastro/{pagina}#{token}", expira_em=expira)


# --- spec 044: pedido criado pela equipe (gestor e administrativo) ---


@router.get("/corretores/{id}/novo-pedido", dependencies=[Depends(_edita_par)], responses={404: {}})
def novo_pedido(id: UUID, db: DbDep) -> s.NovoPedido:
    """Ficha, seguradoras com a situação do corretor e o pedido em aberto do CNPJ, se houver."""
    dados = equipe.novo_pedido(db, id)
    if dados is None:
        raise indisponivel()
    return dados


@router.post(
    "/pedidos",
    status_code=201,
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 409: {}, 422: {}},
)
def criar_pedido_equipe(dados: s.CriarPedidoEquipe, db: DbDep) -> s.PedidoEquipeCriado:
    """Nasce sem aceite: só a corretora aceita, pelo link (`POST /cadastros/pedidos/{id}/link`)."""
    with erros_edicao():
        linha = (
            db.execute(
                text("SELECT * FROM cadastro_criar_pedido_equipe(CAST(:d AS jsonb))"),
                {"d": dados.model_dump_json()},
            )
            .mappings()
            .one()
        )
    return s.PedidoEquipeCriado.model_validate(linha)


@router.post(
    "/pedidos/{id}/ler-documento/{documento}",
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 422: {}, 503: {}},
)
def ler_documento_pedido(
    id: UUID, documento: UUID, db: DbDep, identidade: IdentidadeDep
) -> s.DocumentoLido:
    """Leitura local do PDF, sem IA. Foto ou digitalização: 422 `sem_texto`; cifrado, corrompido
    ou acima do limite: 422 `documento_ilegivel`."""
    pedido = db.execute(
        text("""
            SELECT p.cnpj, d.tipo FROM pedido_documentos d
              JOIN pedidos_cadastro p ON (p.tenant_id, p.id) = (d.tenant_id, d.pedido_id)
             WHERE d.id = :d AND p.id = :p AND d.situacao = 'ok'
        """),
        {"d": documento, "p": id},
    ).one_or_none()
    if pedido is None:
        raise indisponivel()
    if pedido.tipo not in TIPOS_LEGIVEIS:
        raise HTTPException(422, detail="tipo_nao_lido")
    with erros_cadastro():
        try:
            lidos = equipe.ler_documento(db, documento, pedido.cnpj, identidade)
        except SemTexto:
            raise HTTPException(422, detail="sem_texto") from None
        except Ilegivel:
            raise HTTPException(422, detail="documento_ilegivel") from None
    if lidos is None:
        raise indisponivel()
    db.commit()  # a auditoria vale antes de o dado sair
    return s.DocumentoLido.model_validate({"campos": [lido._asdict() for lido in lidos]})


@router.delete(
    "/pedidos/{id}/documentos/{documento}",
    status_code=204,
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 409: {}},
)
def remover_documento(id: UUID, documento: UUID, db: DbDep) -> None:
    """Só em pedido `equipe`: arquivo errado sai e leva junto o bloqueio dele. 409 `par_liberado`
    se já valeu para um par liberado e não sobra cópia igual (mesmo tipo e conteúdo); 409
    `youse_aguarda_documentos` se a Youse vai retomar com a lista aprovada; 409
    `robo_em_execucao` com o robô rodando."""
    with erros_edicao():
        chave = db.execute(
            text("SELECT cadastro_remover_documento(:p, :d)"), {"p": id, "d": documento}
        ).scalar_one()
    db.commit()  # o arquivo só sai do armazenamento depois do banco
    try:
        caminho_da_chave(chave).unlink(missing_ok=True)
    except (OSError, ValueError):
        _log.warning("falha ao apagar arquivo do documento %s", documento)


@router.get(
    "/pedidos/{id}/divergencias",
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 503: {}},
)
def listar_divergencias(id: UUID, db: DbDep, identidade: IdentidadeDep) -> list[s.Divergencia]:
    """Compara documentos legíveis, ficha, pedido e os dados da Receita já gravados na ficha."""
    with erros_cadastro():
        itens = equipe.divergencias(db, id, identidade)
    if itens is None:
        raise indisponivel()
    db.commit()  # a auditoria da leitura vale antes de o dado sair
    return [d for d, _ in itens]


@router.post(
    "/pedidos/{id}/divergencias/{campo}/conferir",
    status_code=204,
    dependencies=[Depends(_edita_par)],
    responses={404: {}, 409: {}, 503: {}},
)
def conferir_divergencia(
    id: UUID, campo: Annotated[str, Path(max_length=40)], db: DbDep, identidade: IdentidadeDep
) -> None:
    """Vale para os valores vistos agora: se um deles mudar, a divergência reabre."""
    if campo not in s.CAMPOS_DIVERGENCIA:
        raise indisponivel()
    with erros_edicao():
        itens = equipe.divergencias(db, id, identidade)
        if itens is None:
            raise indisponivel()
        atual = next(((d, h) for d, h in itens if d.campo == campo), None)
        if atual is None:
            raise HTTPException(409, detail="sem_divergencia")
        db.execute(
            text("SELECT cadastro_conferir_divergencia(:id, :campo, :h)"),
            {"id": id, "campo": campo, "h": atual[1]},
        )


@router.get(
    "/pedidos/{id}/metlife/conferencia", response_model=ConferenciaMetlife, responses={404: {}}
)
def conferencia_metlife(
    id: UUID, db: DbDep, usuario: Annotated[UsuarioAtual, Depends(_edita_par)]
) -> JSONResponse:
    """Leitura sob a sessão/RLS existente; não abre navegador nem altera o pedido."""

    pedido = q.detalhe(db, id, pode_ver_aceite=True)

    if pedido is None:
        raise indisponivel()

    par = next((p for p in pedido.pares if p.seguradora == "metlife"), None)
    dados = (
        db.scalar(text("SELECT metlife_dados_conferencia(:p)"), {"p": par.id})
        if par is not None
        else None
    )
    try:
        resultado = conferir(pedido, usuario.tenant_id, Complemento.model_validate(dados or {}))

    except ValueError:
        raise indisponivel() from None

    return JSONResponse(resultado.model_dump(mode="json"), headers={"Cache-Control": "no-store"})
