"""Importação de documentos já referenciados pelo pedido (spec 029)."""

import asyncio
import logging
import os
import re
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import Protocol, cast
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
from google.auth import exceptions
from google.oauth2 import service_account
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.cadastros.expurgo import MESES_ABANDONO
from app.cadastros.schemas import FalhaDocumentoLegado, ResultadoDriveLegados
from app.publico import documentos as docs

_LOG = logging.getLogger(__name__)
_ARQUIVOS = "https://www.googleapis.com/drive/v3/files"
_ESCOPO = "https://www.googleapis.com/auth/drive.readonly"
_GOOGLE_PDF = {
    "application/vnd.google-apps.document",
    "application/vnd.google-apps.spreadsheet",
    "application/vnd.google-apps.presentation",
    "application/vnd.google-apps.drawing",
}
PENDENTE = "baixado_em IS NULL AND (erro IS NULL OR erro = 'drive_fora')"
_TIPOS = {
    "cartao_cnpj",
    "contrato_social",
    "comprovante_bancario",
    "comprovante_endereco",
    "inscricao_municipal",
    "documentos_adicionais",
    "documento_socios",
}


class FalhaDrive(Exception):
    pass


class DriveDesligado(Exception):
    pass


class ClienteDrive(Protocol):
    def baixar(self, arquivo: str) -> bytes: ...


@dataclass(frozen=True)
class _RespostaAuth:
    status: int
    headers: httpx.Headers
    data: bytes


class DriveGoogle:
    def __init__(self, credenciais: service_account.Credentials, http: httpx.Client):
        self.credenciais = credenciais
        self.http = http

    def _requisicao_auth(
        self,
        url: str,
        method: str = "GET",
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        **kwargs: object,
    ) -> _RespostaAuth:
        try:
            resposta = self.http.request(method, url, content=body, headers=headers)
        except httpx.HTTPError:
            falha = exceptions.TransportError("drive_fora")  # type: ignore[no-untyped-call]
            raise falha from None
        return _RespostaAuth(resposta.status_code, resposta.headers, resposta.content)

    @staticmethod
    def _conferir(resposta: httpx.Response) -> None:
        if not resposta.is_success:
            raise FalhaDrive(
                {404: "indisponivel", 403: "sem_acesso"}.get(resposta.status_code, "drive_fora")
            )

    def baixar(self, arquivo: str) -> bytes:
        url = f"{_ARQUIVOS}/{arquivo}"
        cabecalhos: dict[str, str] = {}
        try:
            self.credenciais.before_request(self._requisicao_auth, "GET", url, cabecalhos)
            metadados = self.http.get(
                url,
                headers=cabecalhos,
                params={"fields": "mimeType,size", "supportsAllDrives": "true"},
            )
            self._conferir(metadados)
            dados = metadados.json()
            mime = dados["mimeType"]
            if mime in _GOOGLE_PDF:
                url += "/export"
                params = {"mimeType": "application/pdf"}
            elif mime.startswith("application/vnd.google-apps."):
                raise FalhaDrive("tipo_recusado")
            else:
                if int(dados.get("size", 0)) > docs.MAX_ARQUIVO:
                    raise FalhaDrive("grande_demais")
                params = {"alt": "media", "supportsAllDrives": "true"}

            with self.http.stream("GET", url, params=params, headers=cabecalhos) as resposta:
                if url.endswith("/export") and resposta.status_code == 403:
                    # O export tem um teto próprio e sinaliza exportSizeLimitExceeded com 403.
                    if b'"exportSizeLimitExceeded"' in next(resposta.iter_bytes(4096), b""):
                        raise FalhaDrive("grande_demais")
                self._conferir(resposta)
                corpo = bytearray()
                for pedaco in resposta.iter_bytes(64 * 1024):
                    if len(corpo) + len(pedaco) > docs.MAX_ARQUIVO:
                        raise FalhaDrive("grande_demais")
                    corpo.extend(pedaco)
                return bytes(corpo)
        except (
            httpx.HTTPError,
            exceptions.GoogleAuthError,
            ValueError,
            KeyError,
            AttributeError,
            TypeError,
        ):
            raise FalhaDrive("drive_fora") from None


def cliente_drive(http: httpx.Client) -> ClienteDrive:
    caminho = os.environ.get("DRIVE_CREDENCIAIS")
    if not caminho:
        raise DriveDesligado
    try:
        carregar = service_account.Credentials.from_service_account_file
        credenciais: service_account.Credentials = carregar(  # type: ignore[no-untyped-call]
            str(Path(caminho).expanduser()), scopes=[_ESCOPO]
        )
    except (OSError, ValueError, exceptions.GoogleAuthError):
        raise DriveDesligado from None
    return DriveGoogle(credenciais, http)


def _arquivo_id(url: str) -> str | None:
    try:
        partes = urlsplit(url)
    except ValueError:
        return None
    if partes.scheme != "https" or partes.netloc.lower() not in {
        "drive.google.com",
        "docs.google.com",
    }:
        return None
    caminho = re.search(r"/d/([A-Za-z0-9_-]+)(?:/|$)", partes.path)
    arquivo = caminho[1] if caminho else parse_qs(partes.query).get("id", [""])[0]
    return arquivo if re.fullmatch(r"[A-Za-z0-9_-]+", arquivo) else None


def pendentes(db: Session, pedido: UUID) -> int:
    total: int = db.execute(
        text(
            f"SELECT count(*) FROM pedido_documentos_legados WHERE pedido_id = :id AND {PENDENTE}"
        ),
        {"id": pedido},
    ).scalar_one()
    return total


def pedido_visivel(db: Session, pedido: UUID) -> bool:
    return (
        db.scalar(text("SELECT true FROM pedidos_cadastro WHERE id = :id"), {"id": pedido}) is True
    )


def _fora_da_retencao(db: Session, pedido: UUID) -> bool:
    # Mesmo corte e mesmos eventos de cadastro_expurgar_documentos (0022 + 0027).
    fora: bool = db.execute(
        text("""
            SELECT NOT EXISTS (
                SELECT 1 FROM pedido_seguradoras s
                 WHERE s.tenant_id = c.tenant_id AND s.pedido_id = c.id
                   AND s.status NOT IN ('solicitado', 'pendente', 'documentacao_incompleta')
            ) AND greatest(
                c.criado_em,
                (SELECT max(h.criado_em) FROM pedido_historico h JOIN pedido_seguradoras s
                   ON s.tenant_id = h.tenant_id AND s.id = h.par_id
                 WHERE s.tenant_id = c.tenant_id AND s.pedido_id = c.id),
                (SELECT max(d.criado_em) FROM pedido_documentos d
                 WHERE d.tenant_id = c.tenant_id AND d.pedido_id = c.id)
            ) < clock_timestamp() - make_interval(months => :meses)
            FROM pedidos_cadastro c WHERE c.id = :id
        """),
        {"id": pedido, "meses": MESES_ABANDONO},
    ).scalar_one()
    return fora


def _registrar(
    db: Session,
    legado: UUID,
    *,
    erro: str | None = None,
    sha: bytes | None = None,
    recebido: docs.Recebido | None = None,
    chave: str | None = None,
) -> str:
    resultado: str = db.execute(
        text(
            "SELECT cadastro_registrar_documento_legado(:id, :erro, :chave, :mime, :tamanho, :sha)"
        ),
        {
            "id": legado,
            "erro": erro,
            "chave": chave,
            "mime": recebido.mime if recebido else None,
            "tamanho": recebido.tamanho if recebido else None,
            "sha": recebido.sha256 if recebido else sha,
        },
    ).scalar_one()
    return resultado


async def _corpo(conteudo: bytes) -> AsyncIterator[bytes]:
    yield conteudo


def _guardar(
    db: Session,
    legado: UUID,
    tenant: str,
    conteudo: bytes,
    publicados: list[Path],
) -> tuple[str, bytes]:
    if len(conteudo) > docs.MAX_ARQUIVO:
        raise FalhaDrive("grande_demais")
    if docs.mime_real(conteudo[:8]) is None:
        raise FalhaDrive("tipo_recusado")
    try:
        recebido = asyncio.run(docs.receber(_corpo(conteudo), tenant))
        try:
            chave = f"{tenant}/{recebido.nome}"
            # O savepoint desfaz a linha e o marcador se o rename falhar.
            with db.begin_nested():
                resultado = _registrar(db, legado, recebido=recebido, chave=chave)
                if resultado == "baixados":
                    docs.publicar(recebido, tenant)
                    publicados.append(docs.caminho_da_chave(chave))
            return resultado, recebido.sha256
        finally:
            recebido.quarentena.unlink(missing_ok=True)
    except (OSError, docs.SemEspaco):
        raise FalhaDrive("drive_fora") from None


def baixar_pedido(
    db: Session,
    pedido: UUID,
    drive: ClienteDrive,
    *,
    ids: Sequence[UUID] | None = None,
) -> ResultadoDriveLegados:
    resultado = ResultadoDriveLegados(baixados=0, ja_existiam=0, falhas=[])
    publicados: list[Path] = []
    try:
        # Mesma trava do upload do portal, também compartilhada com o lote.
        tenant = (
            db.execute(
                text("""
                SELECT tenant_id, pg_advisory_xact_lock(
                    hashtextextended(format('cadastro:%s:%s', tenant_id, cnpj), 0))
                FROM pedidos_cadastro WHERE id = :id
            """),
                {"id": pedido},
            )
            .one()
            .tenant_id
        )
        linhas = db.execute(
            text("""
                SELECT l.id, l.tipo, l.url, l.baixado_em, l.erro, d.sha256
                FROM pedido_documentos_legados l
                LEFT JOIN pedido_documentos d ON d.tenant_id = l.tenant_id AND d.id = l.documento_id
                WHERE l.pedido_id = :id ORDER BY l.criado_em, l.id
            """),
            {"id": pedido},
        ).all()
        arquivos = [(_arquivo_id(linha.url), linha) for linha in linhas]
        conhecidos: dict[str, tuple[str | None, bytes | None]] = {
            arquivo: (None, cast(bytes | None, linha.sha256))
            for arquivo, linha in arquivos
            if arquivo and linha.baixado_em is not None
        }
        for arquivo, linha in arquivos:
            if (
                arquivo
                and linha.tipo in _TIPOS
                and linha.erro
                and linha.erro not in {"drive_fora", "fora_da_retencao"}
            ):
                conhecidos.setdefault(arquivo, (linha.erro, None))
        fora = _fora_da_retencao(db, pedido)
        for arquivo, linha in arquivos:
            if linha.baixado_em or linha.erro not in (None, "drive_fora"):
                continue
            if ids is not None and linha.id not in ids:
                continue
            try:
                if fora:
                    raise FalhaDrive("fora_da_retencao")
                if linha.tipo not in _TIPOS:
                    raise FalhaDrive("tipo_recusado")
                if not arquivo:
                    raise FalhaDrive("indisponivel")
                if arquivo in conhecidos:
                    erro, sha = conhecidos[arquivo]
                    if erro:
                        raise FalhaDrive(erro)
                    _registrar(db, linha.id, sha=sha)
                    resultado.ja_existiam += 1
                else:
                    try:
                        estado, sha = _guardar(
                            db, linha.id, str(tenant), drive.baixar(arquivo), publicados
                        )
                    except FalhaDrive as falha:
                        conhecidos[arquivo] = (str(falha), None)
                        raise
                    conhecidos[arquivo] = (None, sha)
                    if estado == "baixados":
                        resultado.baixados += 1
                    else:
                        resultado.ja_existiam += 1
            except FalhaDrive as falha:
                erro = str(falha)
                _registrar(db, linha.id, erro=erro)
                resultado.falhas.append(FalhaDocumentoLegado(tipo=linha.tipo, erro=erro))
                _LOG.warning("Documento legado %s: %s", linha.id, erro)
    except BaseException:
        for publicado in publicados:
            publicado.unlink(missing_ok=True)
        raise
    # Um commit sem resposta pode já ter sido concluído. Nesse caso o expurgo
    # reconcilia os arquivos com o banco e preserva os vinculados a documentos.
    db.commit()
    return resultado


class _DriveComPausa:
    def __init__(self, drive: ClienteDrive, pausa: float):
        self.drive = drive
        self.pausa = pausa
        self.proximo = 0.0

    def baixar(self, arquivo: str) -> bytes:
        time.sleep(max(0, self.proximo - time.monotonic()))
        try:
            return self.drive.baixar(arquivo)
        finally:
            self.proximo = time.monotonic() + self.pausa


def baixar_lote(
    engine: Engine, drive: ClienteDrive, limite: int, pausa: float
) -> ResultadoDriveLegados:
    resultado = ResultadoDriveLegados(baixados=0, ja_existiam=0, falhas=[])
    drive = _DriveComPausa(drive, pausa)
    with Session(engine) as db:
        linhas = db.execute(
            text(f"""
                SELECT pedido_id, id FROM pedido_documentos_legados WHERE {PENDENTE}
                ORDER BY pedido_id, id LIMIT :limite
            """),
            {"limite": limite},
        ).all()
        for pedido, grupo in groupby(linhas, key=lambda linha: linha.pedido_id):
            parcial = baixar_pedido(db, pedido, drive, ids=[linha.id for linha in grupo])
            resultado.baixados += parcial.baixados
            resultado.ja_existiam += parcial.ja_existiam
            resultado.falhas.extend(parcial.falhas)
    return resultado
