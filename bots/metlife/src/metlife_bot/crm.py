"""Contratos propostos e adaptadores injetáveis; nenhuma conexão ao CRM é criada aqui."""

import hashlib
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from metlife_bot.documentos import TETO, ArquivoDocumento, ManifestoDocumentos
from metlife_bot.modelos import SnapshotMetlife
from metlife_bot.previa import Previa, preparar


class ContextoCRM(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)
    schema_version: Literal[1]
    seguradora: Literal["metlife"]
    status: Literal[
        "pendente",
        "solicitado",
        "documentacao_incompleta",
        "em_analise",
        "pronto_para_envio",
        "enviado",
        "envio_indeterminado",
        "concluido",
        "recusado",
        "cancelado",
    ]
    duplicado: bool = Field(strict=True)
    snapshot: SnapshotMetlife = Field(repr=False)
    manifesto: ManifestoDocumentos | None = Field(default=None, repr=False)


class LeituraCRM(Protocol):
    """O transporte futuro autentica a máquina e aplica permissões/RLS em cada operação."""

    def ler_contexto(self, tenant_id: UUID, par_id: UUID) -> ContextoCRM: ...
    def baixar_documento(self, tenant_id: UUID, pedido_id: UUID, documento_id: UUID) -> bytes: ...


def _ler(fonte: LeituraCRM, tenant_id: UUID, par_id: UUID) -> ContextoCRM:
    original = fonte.ler_contexto(tenant_id, par_id)
    try:
        contexto = ContextoCRM.model_validate(original.model_dump(mode="json"))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("contrato_crm_invalido") from None
    s = contexto.snapshot
    if (s.tenant_id, s.par_id) != (tenant_id, par_id):
        raise ValueError("identidade_crm_divergente")
    if contexto.duplicado:
        raise ValueError("cadastro_duplicado")
    if not s.aceite_metlife:
        raise ValueError("sem_aceite")
    if not s.versao.strip():
        raise ValueError("versao_ausente")
    if contexto.manifesto is not None:
        m = contexto.manifesto
        if (m.tenant_id, m.par_id, m.pedido_id, m.snapshot_hash) != (
            s.tenant_id,
            s.par_id,
            s.pedido_id,
            preparar(s).hash,
        ):
            raise ValueError("manifesto_crm_divergente")
    return contexto


def _reler(fonte, tenant_id, par_id, anterior):
    try:
        atual = _ler(fonte, tenant_id, par_id)
    except ValueError:
        raise ValueError("contexto_crm_alterado") from None
    if atual != anterior:
        raise ValueError("contexto_crm_alterado")


def preparar_crm(fonte: LeituraCRM, tenant_id: UUID, par_id: UUID) -> Previa:
    contexto = _ler(fonte, tenant_id, par_id)
    if contexto.status != "pronto_para_envio":
        raise ValueError("status_crm_invalido")
    previa = preparar(contexto.snapshot, tenant_id=tenant_id, par_id=par_id)
    _reler(fonte, tenant_id, par_id, contexto)
    return previa


class LeitorCRM:
    """LeitorDocumentos com manifesto autenticado, sem interpretar caminhos locais."""

    def __init__(self, fonte: LeituraCRM, tenant_id: UUID, par_id: UUID):
        self._fonte, self._tenant, self._par = fonte, tenant_id, par_id
        self._contexto = _ler(fonte, tenant_id, par_id)
        if self._contexto.status not in {
            "em_analise",
            "pronto_para_envio",
            "documentacao_incompleta",
        }:
            raise ValueError("status_crm_invalido")
        m = self._contexto.manifesto
        if m is None or len({d.id for d in m.documentos}) != len(m.documentos):
            raise ValueError("manifesto_crm_ausente_ou_duplicado")

    @property
    def contexto(self):
        return self._contexto.model_copy(deep=True)

    def ler(self, documento: ArquivoDocumento, limite: int) -> bytes:
        if not 0 < limite <= TETO:
            raise ValueError("limite_invalido")
        _reler(self._fonte, self._tenant, self._par, self._contexto)
        conhecidos = {d.id: d for d in self._contexto.manifesto.documentos}
        if documento.id not in conhecidos or conhecidos[documento.id] != documento:
            raise ValueError("documento_crm_divergente")
        # O argumento do chamador pode mudar durante a chamada externa.
        documento = conhecidos[documento.id].model_copy(deep=True)
        if documento.situacao != "ok" or documento.mime != "application/pdf":
            raise ValueError("documento_crm_nao_aprovado")
        if documento.tamanho > limite:
            raise ValueError("tamanho_excedido")
        try:
            doc_id = UUID(documento.id)
        except ValueError:
            raise ValueError("documento_crm_id_invalido") from None
        dados = self._fonte.baixar_documento(
            self._tenant, self._contexto.snapshot.pedido_id, doc_id
        )
        if not isinstance(dados, bytes):
            raise TypeError("documento_crm_bytes_obrigatorios")
        if (
            len(dados) > limite
            or len(dados) != documento.tamanho
            or hashlib.sha256(dados).hexdigest() != documento.sha256
        ):
            raise ValueError("integridade_crm_divergente")
        _reler(self._fonte, self._tenant, self._par, self._contexto)
        return dados


def mapear_campos_comuns(pedido: dict) -> dict[str, str]:
    """Só campos inequívocos. Retorna preenchimento parcial, nunca cadastro pronto."""
    mapa = {
        "razao_social": "PJ_razao_social",
        "cnpj": "PJ_cnpj",
        "susep": "PJ_codigo_susep",
        "nome_fantasia": "PJ_nome_fantasia",
        "inscricao_municipal": "PJ_ccm",
        "cep": "PJ_cep",
        "bairro": "PJ_bairro",
        "cidade": "PJ_cidade",
        "uf": "PJ_uf",
        "telefone": "PJ_telefone_1",
        "whatsapp": "PJ_celular",
        "email": "PJ_email",
    }
    campos = {
        destino: pedido[origem].strip()
        for origem, destino in mapa.items()
        if isinstance(pedido.get(origem), str) and pedido[origem].strip()
    }
    if "PJ_email" in campos:
        campos["PJ_email_confirmacao"] = campos["PJ_email"]
    return campos
