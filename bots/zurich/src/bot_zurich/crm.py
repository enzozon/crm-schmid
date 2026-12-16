"""Adaptador de leitura: mesma identidade tenant/par dos workers do CRM.

O chamador fornece snapshot já autenticado e hash de robo_dados_sha256.
Não há endpoint de máquina fictício nem leitura arbitrária de caminhos.
"""
from collections.abc import Callable
from hashlib import sha256
from typing import Any
from uuid import UUID

from .modelos import Cadastro, Documento, Evidencia, TipoDocumento

Carregar = Callable[[UUID, UUID, UUID], bytes]
TIPOS: dict[str, TipoDocumento] = {
    "contrato_social": "contrato_social",
    "comprovante_bancario": "comprovante_bancario",
    "inscricao_municipal": "inscricao_municipal",
}


def preparar(
    tenant_id: UUID,
    par_id: UUID,
    snapshot: dict[str, Any],
    versao: str,
    complemento: dict[str, Any],
    carregar: Carregar,
    evidencias: dict[str, dict[str, Evidencia]],
) -> tuple[Cadastro, list[Documento]]:
    par, pedido = snapshot["par"], snapshot["pedido"]
    if (snapshot.get("aceite") or {}).get("ciencia") is not True:
        raise ValueError("sem_aceite_crm")
    if par["seguradora"] != "zurich" or UUID(par["id"]) != par_id:
        raise ValueError("identidade_divergente")
    # Alguns snapshots incluem tenant; quando presente, deve coincidir.
    for item in (par, pedido):
        if "tenant_id" in item and UUID(item["tenant_id"]) != tenant_id:
            raise ValueError("tenant_divergente")
    dados = {k: str(v) for k, v in pedido.items() if v is not None and isinstance(v, str)}
    bancario = snapshot.get("bancario") or {}
    dados.update({k: str(v) for k, v in bancario.items() if v is not None})
    dados["celular"] = pedido.get("whatsapp") or pedido.get("celular") or ""
    socios = snapshot.get("socios", [])
    # O CRM marca o responsável por booleano; ele também pode ser sócio com SUSEP.
    responsaveis = [s for s in socios if s.get("responsavel") is True]
    if socios and all("responsavel" not in s for s in socios):
        # Compatibilidade com snapshots anteriores ao campo explícito.
        responsaveis = [s for s in socios if s["tipo"] == "responsavel_tecnico"]
    if len(responsaveis) == 1:
        for campo in ("nome", "cpf", "rg"):
            valor = responsaveis[0].get(campo)
            if valor:
                dados[f"responsavel_{campo}"] = str(valor)
    for campo, valor in complemento.get("dados", {}).items():
        if campo in dados and dados[campo] and dados[campo] != valor:
            raise ValueError("complemento_divergente")
        dados[campo] = valor
    c = Cadastro(
        tenant_id=tenant_id, par_id=par_id, pedido_id=UUID(pedido["id"]), versao=versao,
        cnpj=pedido["cnpj"], dados=dados, ranking=complemento["ranking"],
        aceite=complemento.get("aceite", False),
    )
    docs = []
    for meta in snapshot.get("documentos", []):
        tipo = TIPOS.get(meta["tipo"])
        if tipo is None:
            continue
        if meta["situacao"] != "ok":
            raise ValueError("documento_nao_liberado")
        conteudo = carregar(tenant_id, c.pedido_id, UUID(meta["id"]))
        if len(conteudo) != meta["tamanho"] or sha256(conteudo).hexdigest() != meta["sha256"]:
            raise ValueError("integridade_documento")
        docs.append(Documento(
            id=UUID(meta["id"]), tipo=tipo, mime=meta["mime"], conteudo=conteudo,
            sha256=meta["sha256"], evidencias=evidencias.get(meta["id"], {}),
        ))
    return c, docs

