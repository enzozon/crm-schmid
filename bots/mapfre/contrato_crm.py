"""Preparação do pedido com dados fornecidos por um adaptador autenticado do CRM."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Protocol
from uuid import UUID

from bot_mapfre import ANEXOS, PRONTO, Anexo, PedidoMapfre, montar_email


@dataclass(frozen=True)
class SocioMapfre:
    nome: str
    cpf: str
    email: str
    telefone: str


@dataclass(frozen=True)
class DocumentoCRM:
    id: UUID
    nome: str
    mime: str
    tamanho: int
    sha256: str
    situacao: str


@dataclass(frozen=True)
class ParCRM:
    tenant_id: UUID
    par_id: UUID
    pedido_id: UUID
    seguradora: str
    status: str
    versao: str
    razao_social: str
    cnpj: str
    susep: str
    socio: SocioMapfre | None
    documentos: tuple[DocumentoCRM, ...]
    aceite_mapfre: bool
    duplicado: bool


@dataclass(frozen=True)
class PedidoPreparado:
    pedido: PedidoMapfre
    tenant_id: UUID
    versao: str

    @property
    def chave_idempotencia(self) -> str:
        return f"mapfre:{self.tenant_id}:{self.pedido.par_id}"


class LeituraCRM(Protocol):
    """O adaptador aplica autenticação, tenant e permissões em cada operação."""

    def consultar_par(self, tenant_id: UUID, par_id: UUID) -> ParCRM: ...

    def baixar_documento(self, tenant_id: UUID, pedido_id: UUID, documento_id: UUID) -> bytes: ...


def preparar_pedido(crm: LeituraCRM, tenant_id: UUID, par_id: UUID) -> PedidoPreparado:
    snapshot = crm.consultar_par(tenant_id, par_id)
    if (snapshot.tenant_id, snapshot.par_id, snapshot.seguradora) != (tenant_id, par_id, "mapfre"):
        raise ValueError("Identidade do par MAPFRE divergente.")
    if snapshot.status != PRONTO or not snapshot.versao:
        raise ValueError("O par precisa estar pronto e possuir uma versão.")
    if snapshot.duplicado or not snapshot.aceite_mapfre:
        raise ValueError("O par precisa de revisão de duplicidade ou autorização MAPFRE.")
    if snapshot.socio is None:
        raise ValueError("Dados do sócio para o MAPFRE Negócios pendentes.")
    documentos = snapshot.documentos
    if len(documentos) != 4 or {d.nome for d in documentos} != set(ANEXOS):
        raise ValueError("São necessários os quatro documentos MAPFRE.")
    if any(d.situacao != "ok" or d.mime != "application/pdf" for d in documentos):
        raise ValueError("Documentos precisam estar aprovados e em PDF.")
    anexos = []
    for documento in documentos:
        arquivo = crm.baixar_documento(tenant_id, snapshot.pedido_id, documento.id)
        if len(arquivo) != documento.tamanho or sha256(arquivo).hexdigest() != documento.sha256:
            raise ValueError(f"Integridade do documento divergente: {documento.nome}.")
        anexos.append(Anexo(documento.nome, arquivo))
    socio = snapshot.socio
    pedido = PedidoMapfre(
        par_id,
        snapshot.razao_social,
        snapshot.cnpj,
        snapshot.susep,
        socio.nome,
        socio.cpf,
        socio.email,
        socio.telefone,
        tuple(anexos),
    )
    montar_email(pedido)  # Validação compartilhada dos campos e da leitura de todos os PDFs.
    if crm.consultar_par(tenant_id, par_id) != snapshot:
        raise ValueError("O cadastro mudou durante a preparação. Recarregue o pedido.")
    return PedidoPreparado(pedido, tenant_id, snapshot.versao)
