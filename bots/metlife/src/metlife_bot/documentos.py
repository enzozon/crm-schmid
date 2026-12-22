"""Conferência documental sem rede, com identidade e integridade verificadas."""

import hashlib
import re
from collections import Counter
from io import BytesIO
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from metlife_bot.modelos import Pendencia, SnapshotMetlife
from metlife_bot.previa import preparar

TipoDocumento = Literal[
    "formulario_assinado",
    "comprovante_endereco",
    "comprovante_bancario",
    "contrato_social",
    "ultima_alteracao",
    "declaracao_sindical",
    "declaracao_sindicato",
    "comprovante_sindical",
]
TETO = 40 * 1024 * 1024


class ModeloDocumental(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, str_strip_whitespace=True)


class ArquivoDocumento(ModeloDocumental):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    tipo: TipoDocumento
    arquivo: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}\.pdf$", repr=False)
    mime: str
    tamanho: int = Field(gt=0, strict=True)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    situacao: Literal["ok", "quarentena", "recusado"]
    titular_cnpj: str | None = Field(default=None, repr=False)


class ManifestoDocumentos(ModeloDocumental):
    tenant_id: UUID
    par_id: UUID
    pedido_id: UUID
    snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    protocolo: str = Field(pattern=r"^[0-9]{4}\.[0-9]{2}\.[0-9]{8}$")
    original_pdf_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    documentos: list[ArquivoDocumento] = Field(max_length=30, repr=False)
    optou_contribuicao_sindical: bool | None = Field(default=None, strict=True)


class RequisitosDocumentais(ModeloDocumental):
    versao: str = Field(min_length=1)
    homologado: bool = Field(default=False, strict=True)
    max_total_bytes: int = Field(default=TETO, gt=0, le=TETO, strict=True)
    exigir_ultima_alteracao: bool = Field(default=True, strict=True)
    exigir_comprovante_sindical: bool = Field(default=False, strict=True)
    permitir_consolidacao: bool = Field(default=False, strict=True)


class LeitorDocumentos(Protocol):
    def ler(self, documento: ArquivoDocumento, limite: int) -> bytes: ...


class LeitorLocal:
    def __init__(self, raiz: Path):
        self.raiz = Path(raiz).resolve(strict=True)

    def ler(self, documento: ArquivoDocumento, limite: int) -> bytes:
        caminho = self.raiz / documento.arquivo
        if caminho.is_symlink() or caminho.resolve(strict=True).parent != self.raiz:
            raise ValueError("caminho_recusado")
        with caminho.open("rb") as arquivo:
            dados = arquivo.read(limite + 1)
        if len(dados) > limite:
            raise ValueError("tamanho_excedido")
        return dados


def vinculo(snapshot: SnapshotMetlife, manifesto: ManifestoDocumentos, diario):
    if (snapshot.tenant_id, snapshot.par_id, snapshot.pedido_id) != (
        manifesto.tenant_id,
        manifesto.par_id,
        manifesto.pedido_id,
    ):
        raise ValueError("identidade_divergente")
    if preparar(snapshot).hash != manifesto.snapshot_hash:
        raise ValueError("snapshot_divergente")
    op = diario.consultar(snapshot.tenant_id, snapshot.par_id)
    if op is None or op.situacao != "confirmado" or not op.pdf_sha256:
        raise ValueError("formulario_original_pendente")
    if (
        op.hash != manifesto.snapshot_hash
        or op.protocolo != manifesto.protocolo
        or op.pdf_sha256 != manifesto.original_pdf_sha256
    ):
        raise ValueError("formulario_original_divergente")
    return op


def ler_conferido(documento: ArquivoDocumento, leitor: LeitorDocumentos, limite: int) -> bytes:
    if documento.situacao != "ok":
        raise ValueError("documento_nao_aprovado")
    if documento.mime != "application/pdf":
        raise ValueError("mime_recusado")
    if documento.tamanho > limite:
        raise ValueError("tamanho_excedido")
    dados = leitor.ler(documento, limite)
    if len(dados) != documento.tamanho or hashlib.sha256(dados).hexdigest() != documento.sha256:
        raise ValueError("integridade_divergente")
    try:
        pdf = PdfReader(BytesIO(dados), strict=True)
        if pdf.is_encrypted or len(pdf.pages) < 1:
            raise ValueError("pdf_invalido")
        # Percorrer páginas detecta referências quebradas, sem extrair dados pessoais.
        for pagina in pdf.pages:
            _ = pagina.mediabox
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError):
        raise ValueError("pdf_invalido") from None
    return dados


def formulario_assinado(manifesto: ManifestoDocumentos) -> ArquivoDocumento:
    documentos = [d for d in manifesto.documentos if d.tipo == "formulario_assinado"]
    if len(documentos) != 1:
        raise ValueError("formulario_assinado_ausente_ou_duplicado")
    return documentos[0]


def conferir_documentos(snapshot, manifesto, requisitos, leitor, controle) -> list[Pendencia]:
    snapshot, manifesto, requisitos = (
        snapshot.model_copy(deep=True),
        manifesto.model_copy(deep=True),
        requisitos.model_copy(deep=True),
    )
    faltas = []

    def falta(campo, codigo):
        faltas.append(Pendencia(campo=campo, codigo=codigo))

    try:
        vinculo(snapshot, manifesto, controle.diario)
    except ValueError as exc:
        # Só códigos próprios; exceções do snapshot não entram no relatório.
        codigo = (
            str(exc)
            if str(exc)
            in {
                "identidade_divergente",
                "snapshot_divergente",
                "formulario_original_pendente",
                "formulario_original_divergente",
            }
            else "snapshot_invalido"
        )
        return [Pendencia(campo="manifesto", codigo=codigo)]
    if not requisitos.homologado:
        falta("requisitos", "requisitos_nao_homologados")
    necessarios = {
        "formulario_assinado",
        "comprovante_endereco",
        "comprovante_bancario",
        "contrato_social",
        "declaracao_sindical",
    }
    if requisitos.exigir_ultima_alteracao:
        necessarios.add("ultima_alteracao")
    if manifesto.optou_contribuicao_sindical is None:
        falta("opcao_sindical", "opcao_sindical_ausente")
    elif manifesto.optou_contribuicao_sindical:
        necessarios.add("declaracao_sindicato")
        if requisitos.exigir_comprovante_sindical:
            necessarios.add("comprovante_sindical")
    tipos = Counter(d.tipo for d in manifesto.documentos)
    ids = [d.id for d in manifesto.documentos]
    if len(ids) != len(set(ids)):
        falta("documentos", "documento_duplicado")
    for tipo in sorted(necessarios):
        if not tipos[tipo]:
            falta(tipo, "documento_ausente")
    for tipo, quantidade in tipos.items():
        if quantidade > 1:
            falta(tipo, "documento_duplicado")
    if sum(d.tamanho for d in manifesto.documentos) > requisitos.max_total_bytes:
        falta("documentos", "tamanho_excedido")
    for doc in manifesto.documentos:
        try:
            ler_conferido(doc, leitor, requisitos.max_total_bytes)
        except OSError:
            falta(doc.tipo, "arquivo_indisponivel")
        except ValueError as exc:
            codigo = (
                str(exc)
                if str(exc)
                in {
                    "tamanho_excedido",
                    "documento_nao_aprovado",
                    "mime_recusado",
                    "integridade_divergente",
                    "pdf_invalido",
                    "caminho_recusado",
                }
                else "arquivo_invalido"
            )
            falta(doc.tipo, codigo)
        if doc.tipo == "comprovante_bancario":
            cnpj = re.sub(r"[^0-9]", "", doc.titular_cnpj or "")
            if len(cnpj) != 14 or cnpj != re.sub(r"[^0-9]", "", snapshot.dados_pj["PJ_cnpj"]):
                falta(doc.tipo, "titular_divergente")
    if not controle.valida(snapshot, manifesto):
        falta("formulario_assinado", "assinatura_pendente")
    return faltas
