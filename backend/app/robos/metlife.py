"""Conferência parcial dos dados reais do CRM, sem acesso ao portal MetLife."""

import hashlib
import json
from typing import Literal
from uuid import UUID

from metlife_bot.crm import mapear_campos_comuns
from metlife_bot.modelos import Documento, Pendencia, SnapshotMetlife
from metlife_bot.validacao import validar
from pydantic import BaseModel

from app.cadastros.schemas import Pedido

# Campos obrigatórios observados no formulário PJ. Valores e semântica serão homologados.
REQUISITOS = (
    "PJ_razao_social",
    "PJ_cnpj",
    "PJ_orgao_emissor",
    "PJ_pais_emissor",
    "PJ_data_emissao",
    "PJ_seguradoras",
    "PJ_ramos",
    "PJ_tempo_susep",
    "PJ_rendimento",
    "PJ_faturamento",
    "PJ_endereco",
    "PJ_bairro",
    "PJ_cidade",
    "PJ_uf",
    "PJ_cep",
    "PJ_telefone_1",
    "PJ_celular",
    "PJ_email",
    "PJ_email_confirmacao",
    "PJ_corretora_endereco",
    "PJ_corretora_bairro",
    "PJ_corretora_cidade",
    "PJ_corretora_uf",
    "PJ_corretora_cep",
    "PJ_nome_completo",
    "PJ_banco",
    "PJ_numero_banco",
    "PJ_agencia",
    "PJ_conta_corrente",
)


class ConferenciaMetlife(BaseModel):
    homologacao: Literal["pendente"] = "pendente"
    envio_real_habilitado: Literal[False] = False
    versao_fonte: str
    campos_mapeados: list[str]
    pendencias: list[Pendencia]
    bloqueios: list[str]


def conferir(pedido: Pedido, tenant_id: UUID) -> ConferenciaMetlife:
    pares = [p for p in pedido.pares if p.seguradora == "metlife"]
    if len(pares) != 1:
        raise ValueError("par_metlife_ausente")
    par = pares[0]
    # Uma impressão da fonte, nunca o hash de prévia aprovada do bot.
    bruto = json.dumps(
        pedido.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    versao = hashlib.sha256(bruto.encode()).hexdigest()
    aceite = pedido.aceite is not None and "metlife" in pedido.aceite.seguradoras_ciencia
    snapshot = SnapshotMetlife(
        schema_version=1,
        tenant_id=tenant_id,
        pedido_id=pedido.id,
        par_id=par.id,
        versao=versao,
        aceite_metlife=aceite,
        dados_pj=mapear_campos_comuns(pedido.model_dump()),
        controladores=[],  # O resumo dos sócios não informa qualificação/PEP/CPF.
        documentos=[
            Documento(id=str(d.id), sha256=d.sha256, situacao=d.situacao)
            for d in pedido.documentos or []
        ],
        config={"requisitos": list(REQUISITOS), "homologacao_metlife": False},
    )
    bloqueios = ["homologacao_pendente", "documentacao_e_assinaturas_pendentes"]
    for situacao in ("quarentena", "recusado"):
        if any(d.situacao == situacao for d in pedido.documentos or []):
            bloqueios.append(f"documento_{situacao}")
    if not aceite:
        bloqueios.append("sem_aceite")
    if pedido.duplicado_de is not None:
        bloqueios.append("cadastro_duplicado")
    if par.status not in {"em_analise", "pronto_para_envio", "documentacao_incompleta"}:
        bloqueios.append("status_crm_invalido")
    return ConferenciaMetlife(
        versao_fonte=versao,
        campos_mapeados=sorted(snapshot.dados_pj),
        pendencias=validar(snapshot),
        bloqueios=bloqueios,
    )
