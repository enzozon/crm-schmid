"""Pacote imutável com os mesmos bytes conferidos e cinco campos PJ do portal."""

import hashlib
import json
from dataclasses import dataclass, field
from io import BytesIO

from pypdf import PdfReader, PdfWriter

from metlife_bot.documentos import conferir_documentos

GRUPOS = (
    ("PJ_formulario_assinado", ("formulario_assinado",)),
    ("PJ_comprovante_bancario", ("comprovante_bancario",)),
    ("PJ_comprovante_endereco", ("comprovante_endereco",)),
    ("PJ_contrato_social", ("contrato_social", "ultima_alteracao")),
    ("PJ_declaracao", ("declaracao_sindical", "declaracao_sindicato", "comprovante_sindical")),
)


@dataclass(frozen=True)
class ArquivoEnvio:
    seletor: str
    campo: str
    nome: str
    conteudo: bytes = field(repr=False)


@dataclass(frozen=True)
class LoteEnvio:
    arquivos: tuple[ArquivoEnvio, ...] = field(repr=False)
    hash: str


def preparar_lote(snapshot, manifesto, requisitos, leitor, controle) -> LoteEnvio:
    snapshot, manifesto, requisitos = (
        snapshot.model_copy(deep=True),
        manifesto.model_copy(deep=True),
        requisitos.model_copy(deep=True),
    )
    cache = {}

    class Capturar:
        def ler(self, documento, limite):
            dados = leitor.ler(documento, limite)
            cache[documento.tipo] = dados
            return dados

    faltas = conferir_documentos(snapshot, manifesto, requisitos, Capturar(), controle)
    if faltas:
        raise ValueError("documentacao_pendente")
    arquivos = []
    for indice, (seletor, tipos) in enumerate(GRUPOS):
        partes = [cache[tipo] for tipo in tipos if tipo in cache]
        if not partes:
            raise ValueError("documento_ausente")
        if len(partes) == 1:
            conteudo = partes[0]
        else:
            if not requisitos.permitir_consolidacao:
                raise ValueError("consolidacao_nao_autorizada")
            writer = PdfWriter()
            for parte in partes:
                pdf = PdfReader(BytesIO(parte), strict=True)
                if any(k in pdf.trailer["/Root"] for k in ("/AcroForm", "/Perms")):
                    raise ValueError("consolidacao_pdf_com_campos_ou_assinatura")
                writer.append(pdf)
            buffer = BytesIO()
            writer.write(buffer)
            conteudo = buffer.getvalue()
        arquivos.append(
            ArquivoEnvio(seletor, f"file[{indice}]", seletor.removeprefix("PJ_") + ".pdf", conteudo)
        )
    if sum(len(a.conteudo) for a in arquivos) > requisitos.max_total_bytes:
        raise ValueError("tamanho_excedido")
    canonico = {
        "snapshot_hash": manifesto.snapshot_hash,
        "manifesto": manifesto.model_dump(mode="json"),
        "requisitos": requisitos.model_dump(mode="json"),
        "arquivos": [(a.campo, a.nome, hashlib.sha256(a.conteudo).hexdigest()) for a in arquivos],
    }
    raw = json.dumps(canonico, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return LoteEnvio(tuple(arquivos), hashlib.sha256(raw).hexdigest())
