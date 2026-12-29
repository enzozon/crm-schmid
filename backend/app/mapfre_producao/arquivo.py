"""Recebe um multipart limitado, com a planilha sempre em memória."""

import re
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.auth.deps import UsuarioAtual, exige_papel
from app.producao.mapfre_relatorio import MAX_ARQUIVO

GestorDep = Annotated[UsuarioAtual, Depends(exige_papel("gestor"))]
MAX_CORPO = MAX_ARQUIVO + 64 * 1024


def _grande() -> HTTPException:
    return HTTPException(413, "Arquivo acima do limite de 20 MB.")


class _MultipartMapfre(MultiPartParser):
    spool_max_size = MAX_ARQUIVO

    def __init__(self, request: Request) -> None:
        super().__init__(
            request.headers, _corpo(request), max_files=1, max_fields=3, max_part_size=128
        )
        self.bytes_arquivo = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        if self._current_part.file is not None:
            self.bytes_arquivo += end - start
            if self.bytes_arquivo > MAX_ARQUIVO:
                raise _grande()
        super().on_part_data(data, start, end)


async def _corpo(request: Request) -> AsyncGenerator[bytes, None]:
    tamanho = 0
    async for chunk in request.stream():
        tamanho += len(chunk)
        if tamanho > MAX_CORPO:
            raise _grande()
        yield chunk


@dataclass(frozen=True)
class ArquivoMapfre:
    dados: bytes
    nome: str
    mes: date | None
    sha256: str
    substitui: UUID | None


def _mes(valor: str) -> date | None:
    if not valor:
        return None
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}(?:-01)?", valor):
        try:
            return date.fromisoformat(valor if len(valor) == 10 else valor + "-01")
        except ValueError:
            pass
    raise HTTPException(422, "Informe o mês no formato AAAA-MM.")


async def _receber(request: Request, *, publicar: bool) -> ArquivoMapfre:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "multipart/form-data"
    ):
        raise HTTPException(422, "Envie uma planilha Excel em um formulário.")
    try:
        formulario = await _MultipartMapfre(request).parse()
    except MultiPartException:
        raise HTTPException(422, "Formulário de envio inválido.") from None

    try:
        campos = dict(formulario)
        permitidos = {"arquivo", "mes", "sha256", "substitui"} if publicar else {"arquivo", "mes"}
        arquivo = campos.pop("arquivo", None)
        if (
            not isinstance(arquivo, UploadFile)
            or len(formulario.multi_items()) != len(campos) + 1
            or campos.keys() - permitidos
        ):
            raise HTTPException(422, "Formulário de envio inválido.")
        mes = _mes(str(campos.get("mes", "")))
        sha = str(campos.get("sha256", ""))
        substitui = str(campos.get("substitui", ""))
        if publicar and (mes is None or not re.fullmatch(r"[0-9a-f]{64}", sha)):
            raise HTTPException(422, "Informe o mês e o SHA-256 da prévia.")
        try:
            anterior = UUID(substitui) if substitui else None
        except ValueError:
            raise HTTPException(422, "Identificador do relatório anterior inválido.") from None

        return ArquivoMapfre(await arquivo.read(), arquivo.filename or "", mes, sha, anterior)
    finally:
        await formulario.close()


async def receber_previa(request: Request, usuario: GestorDep) -> ArquivoMapfre:
    return await _receber(request, publicar=False)


async def receber_publicacao(request: Request, usuario: GestorDep) -> ArquivoMapfre:
    return await _receber(request, publicar=True)


def contrato_envio(*, publicar: bool) -> dict[str, object]:
    campos: dict[str, object] = {
        "arquivo": {"type": "string", "format": "binary"},
        "mes": {"type": "string", "description": "Mês no formato AAAA-MM"},
    }
    obrigatorios = ["arquivo"]
    if publicar:
        campos.update(sha256={"type": "string"}, substitui={"type": "string", "format": "uuid"})
        obrigatorios.extend(("mes", "sha256"))
    return {
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "properties": campos,
                        "required": obrigatorios,
                    }
                }
            },
        }
    }
