"""Conferência do par com as regras de preparo e os metadados dos documentos."""

import logging
from collections.abc import Callable, Collection, Iterable
from typing import Any, Literal
from uuid import UUID

from bot_zurich.crm import DADOS_ASSESSORIA
from bot_zurich.crm import preparar as preparar_zurich
from bot_zurich.preparo_crm import DA_IA
from bot_zurich.validacao import validar_antes_da_ia
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.cadastros.leitura_pdf import TIPOS as TIPOS_LEGIVEIS
from app.publico.documentos import EXTENSAO_DO_MIME, MAX_ARQUIVO
from app.robos import bradesco_cadastro, excelsior, mapfre, mapfre_email, suhai, youse
from app.robos.campos import MOTIVOS_DOCUMENTAIS, descrever
from app.robos.catalogo import CATALOGO

logger = logging.getLogger(__name__)


class Falta(BaseModel):
    codigo: str
    rotulo: str
    onde: str


class Conferencia(BaseModel):
    pronto: bool
    faltas: list[Falta]


class DisparoRecusado(BaseModel):
    detail: Literal["falta_dado", "conferencia_indisponivel"]
    faltas: list[Falta] | None = None


class ConferenciaIndisponivel(Exception):
    pass


def _documentos(
    planos: Iterable[tuple[str, list[dict[str, Any]], bool, int]],
    erros: list[excelsior.Parada],
    mimes: Collection[str] = EXTENSAO_DO_MIME,
) -> None:
    for campo, docs, obrigatorio, limite in planos:
        if obrigatorio and not docs:
            erros.append(excelsior.Parada("revisao_manual", "documento_ausente", [campo]))
        for doc in docs:
            if doc["mime"] not in mimes:
                erros.append(excelsior.Parada("revisao_manual", "arquivo_invalido", [campo]))
            # Quando o robô junta arquivos, o teto do PDF resultante é conferido pelo robô.
            teto = limite if len(docs) == 1 else MAX_ARQUIVO
            if not 0 < doc["tamanho"] <= teto:
                erros.append(excelsior.Parada("revisao_manual", "anexo_grande", [campo]))


def _documentos_associados(
    snap: dict[str, Any],
    docs: list[dict[str, Any]],
    seguradora: str,
    erros: list[excelsior.Parada],
) -> None:
    if seguradora == "bradesco":
        por: dict[tuple[str, str | None], list[dict[str, Any]]] = {}
        for doc in docs:
            por.setdefault((doc["tipo"], doc["socio_id"]), []).append(doc)
        _documentos(
            (
                (
                    f"socio_{n}.{tipo.crm.removeprefix('socio_')}" if n else tipo.crm,
                    arquivos or [],
                    True,
                    tipo.limite,
                )
                for tipo, n, arquivos in bradesco_cadastro.plano_anexos(snap, por)
            ),
            erros,
            bradesco_cadastro.MIMES,
        )
    else:
        socio = suhai.responsavel(snap) or {}
        por_tipo: dict[str, list[dict[str, Any]]] = {}
        for doc in docs:
            if not doc["tipo"].startswith("socio_") or doc["socio_id"] == socio.get("id"):
                por_tipo.setdefault(doc["tipo"], []).append(doc)
        _documentos(
            (
                (nome, arquivos, obrigatorio, MAX_ARQUIVO)
                for _, nome, arquivos, obrigatorio in suhai.plano_anexos(snap["pedido"], por_tipo)
            ),
            erros,
        )


def _validar_mapfre(
    snap: dict[str, Any], docs: list[dict[str, Any]], erros: list[excelsior.Parada]
) -> None:
    for validar in (mapfre_email._acesso, mapfre_email.dados_corretora, mapfre_email.linhas_ficha):
        try:
            validar(snap)
        except mapfre_email.Recusa as recusa:
            erros.append(excelsior.Parada("revisao_manual", recusa.motivo, recusa.campos))
    grupos = [(tipo, [d for d in docs if d["tipo"] == tipo]) for tipo in mapfre_email.DOCUMENTOS]
    _documentos(
        ((tipo, grupo, True, MAX_ARQUIVO) for tipo, grupo in grupos),
        erros,
        mapfre_email.IMAGENS | {mapfre_email.PDF},
    )
    fixos = (snap.get("config") or {}).get("valores_fixos") or {}
    tamanho_certo = sum(
        grupo[0]["tamanho"]
        for _, grupo in grupos
        if len(grupo) == 1 and grupo[0]["mime"] == mapfre_email.PDF
    )
    try:
        mapfre_email.conferir_tamanho_anexos(fixos, tamanho_certo)
    except mapfre_email.Recusa as recusa:
        erros.append(excelsior.Parada("revisao_manual", recusa.motivo, recusa.campos))


def _validar_zurich(
    snap: dict[str, Any], docs: list[dict[str, Any]], erros: list[excelsior.Parada]
) -> None:
    def sem_download(tenant: UUID, pedido: UUID, documento: UUID) -> bytes:
        raise RuntimeError("leitura_de_arquivo_na_conferencia")

    pedido = snap["pedido"]
    fixos = (snap.get("config") or {}).get("valores_fixos") or {}
    aceite = (snap.get("aceite") or {}).get("ciencia") is True
    # A montagem exige ciência para carregar documentos. A consulta usa só a montagem
    # dos dados e passa o aceite real à validação, junto com os metadados do banco.
    cadastro, _ = preparar_zurich(
        UUID(pedido["tenant_id"]),
        UUID(snap["par"]["id"]),
        snap | {"documentos": [], "aceite": {"ciencia": True}},
        "conferencia",
        fixos.get("zurich") or {},
        sem_download,
        {},
    )
    cadastro.aceite = aceite
    # Com a lista vazia, o próprio validador indica quais tipos documentais exige.
    # Substitui a ausência de bytes pelos metadados correspondentes, sem simular arquivos.
    for pendencia in validar_antes_da_ia(cadastro, []):
        codigo, campo = pendencia.codigo, pendencia.campo
        if codigo == "campo_ausente" and campo in DA_IA:
            continue
        if codigo == "documento_ausente":
            arquivos = [d for d in docs if d["tipo"] == campo]
            _documentos([(campo, arquivos, True, MAX_ARQUIVO)], erros)
            if len(arquivos) > 1:
                erros.append(excelsior.Parada("revisao_manual", "documento_duplicado", [campo]))
        else:
            erros.append(excelsior.Parada("revisao_manual", codigo, [campo]))


_CONFERIR_ANTES: dict[str, Callable[[dict[str, Any], str, list[excelsior.Parada]], None]] = {
    "excelsior": excelsior.conferir_antes,
    "suhai": suhai.conferir_antes,
    "mapfre": mapfre.conferir_antes,
    "bradesco": bradesco_cadastro.conferir_antes,
    "youse": youse.conferir_antes,
}


def conferir_snapshot(
    seguradora: str,
    snap: dict[str, Any],
    status: str,
    trava: str | None = None,
    *,
    ja_cadastrado: bool = False,
    retomar_anexos: bool = False,
) -> Conferencia:
    erros: list[excelsior.Parada] = []
    if seguradora in _CONFERIR_ANTES:
        _CONFERIR_ANTES[seguradora](snap, status, erros)
    else:
        if status != "pronto_para_envio":
            erros.append(excelsior.Parada("bloqueado", "status_invalido"))
        if not (snap.get("aceite") or {}).get("ciencia"):
            erros.append(excelsior.Parada("bloqueado", "sem_aceite", ["aceite"]))
        if seguradora not in ("zurich", "metlife"):
            erros.append(excelsior.Parada("bloqueado", "robo_indisponivel"))
    if trava:
        erros.append(excelsior.Parada("bloqueado", trava))
    if ja_cadastrado:
        erros.append(excelsior.Parada("bloqueado", "ja_cadastrado"))

    docs = snap["documentos"]
    if snap["pedido"].get("origem") == "equipe":
        pendentes = sorted(
            {
                d["tipo"]
                for d in docs
                if d["tipo"] in TIPOS_LEGIVEIS
                and d["mime"] == "application/pdf"
                and d["leitura"] is None
            }
        )
        if pendentes:
            erros.append(excelsior.Parada("bloqueado", "documento_pendente_leitura", pendentes))
    if seguradora == "suhai":
        suhai.montar_valores(snap, erros=erros)
    if seguradora == "bradesco":
        bradesco_cadastro.montar_valores(snap, erros=erros)
    if seguradora in ("suhai", "bradesco"):
        _documentos_associados(snap, docs, seguradora, erros)
    if seguradora == "mapfre":
        _validar_mapfre(snap, docs, erros)
    # A retomada usa os anexos da prévia aprovada e só complementa o cadastro existente.
    if seguradora == "youse" and not retomar_anexos:
        youse.montar_valores(snap, erros=erros)
        _documentos(
            (
                (tipo, [d for d in docs if d["tipo"] == tipo], True, MAX_ARQUIVO)
                for tipo in youse.DOCUMENTOS
            ),
            erros,
        )
    if seguradora == "zurich":
        _validar_zurich(snap, docs, erros)

    # O retrato zera a ciência sob qualquer trava: o `sem_aceite` derivado seria falso.
    if trava and trava != "sem_aceite":
        erros = [e for e in erros if e.motivo != "sem_aceite"]

    robo = "bradesco_cadastro" if seguradora == "bradesco" else seguradora
    faltas: dict[tuple[str, str], Falta] = {}
    for erro in erros:
        codigo = erro.motivo
        campos = erro.campos_com_erro(robo)
        if codigo == "sem_aceite":
            campos = descrever(robo, codigo, ["aceite"])
        for campo in campos:
            onde = f"pedido.{campo.campo}"
            if codigo in MOTIVOS_DOCUMENTAIS:
                onde = f"documentos.{campo.campo}"
            elif (
                codigo == "config_incompleta"
                or "configurações" in campo.como_corrigir
                or (robo == "zurich" and campo.campo in DADOS_ASSESSORIA)
                or (codigo == "ficha_campo_ausente" and campo.campo in mapfre_email.FIXOS)
            ):
                onde = f"configuracao.{campo.campo}"
            # a ficha repetiria o campo que `config_incompleta` (conferido antes) já mostra
            if codigo == "ficha_campo_ausente" and ("config_incompleta", onde) in faltas:
                continue
            faltas[codigo, onde] = Falta(codigo=codigo, rotulo=campo.rotulo, onde=onde)
        if not campos:
            guia = CATALOGO.get(f"{robo}.{codigo}") or CATALOGO.get(codigo)
            onde = "configuracao" if codigo == "config_incompleta" else "pedido"
            if codigo == "anexos_grandes":
                onde = "documentos"
            faltas[codigo, onde] = Falta(
                codigo=codigo,
                rotulo=guia.titulo if guia else codigo.replace("_", " ").capitalize(),
                onde=onde,
            )
    return Conferencia(pronto=not faltas, faltas=list(faltas.values()))


def conferir_par(
    db: Session, par: UUID, seguradora: str | None = None, *, travar: bool = False
) -> Conferencia:
    robo = "bradesco_cadastro" if seguradora == "bradesco" else seguradora or "desconhecido"
    try:
        with db.begin_nested():
            retrato = db.execute(
                text("SELECT cadastro_ler_conferencia_robo(app_current_tenant(), :par, :travar)"),
                {"par": par, "travar": travar},
            ).scalar_one()
        snap = retrato["dados"]
        atual = snap["par"]["seguradora"]
        if seguradora is not None and seguradora != atual:
            raise ValueError("seguradora_divergente")
        robo = "bradesco_cadastro" if atual == "bradesco" else atual
        return conferir_snapshot(
            atual,
            snap,
            retrato["status"],
            retrato["trava"],
            ja_cadastrado=retrato["ja_cadastrado"],
            retomar_anexos=retrato["retomar_anexos"],
        )
    except Exception as erro:
        if isinstance(erro, DBAPIError) and getattr(erro.orig, "sqlstate", None) in (
            "P0002",
            "42501",
        ):
            raise
        logger.warning(
            "conferencia_indisponivel tipo=%s robo=%s par_id=%s",
            type(erro).__name__,
            robo,
            str(par),
        )
        raise ConferenciaIndisponivel from None
