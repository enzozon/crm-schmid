"""Adaptador de leitura: mesma identidade tenant/par dos workers do CRM.

O chamador fornece snapshot já autenticado e hash de robo_dados_sha256.
Não há endpoint de máquina fictício nem leitura arbitrária de caminhos.
"""
from collections.abc import Callable
from contextlib import suppress
from decimal import Decimal
from typing import Any
from uuid import UUID

from .modelos import Cadastro, Documento, Evidencia, TipoDocumento

Carregar = Callable[[UUID, UUID, UUID], bytes]
TIPOS: dict[str, TipoDocumento] = {
    "contrato_social": "contrato_social",
    "comprovante_bancario": "comprovante_bancario",
    "inscricao_municipal": "inscricao_municipal",
}
# A configuração vale para todas as corretoras do tenant: dela só sai o que é da assessoria.
# Qualquer outra chave é ignorada; dado da corretora vem do pedido ou vira pendência.
# Código da Natureza da prestação de serviços (Lei 116/2003): igual para todas as corretoras.
CODIGO_NATUREZA_SERVICO = "10.01"
DADOS_ASSESSORIA = ("solicitante_nome", "solicitante_telefone")


def dados_do_formulario(pedido: dict[str, Any]) -> dict[str, str]:
    """Respostas do portal que não são texto no snapshot (número, sim/não e lista)."""
    dados: dict[str, str] = {}
    for campo, coluna in (
        ("producao_mercado", "producao_ano"), ("producao_zurich", "producao_zurich"),
        ("patrimonio_liquido", "patrimonio_liquido"),
    ):
        if pedido.get(coluna) is not None:
            dados[campo] = format(Decimal(str(pedido[coluna])), "f")
    # Decisão de produto (#355): dispensa judicial é sempre "Não".
    dados["dispensa_judicial"] = "Não"
    # #368: o regime vem da resposta; pedido antigo com simples=true e sem resposta é Simples.
    # simples=false sozinho não diz qual é o regime (presumido ou real): fica como pendência.
    regime = pedido.get("regime_tributario") or ("Simples Nacional" if pedido.get("simples") is True else "")
    if regime:
        dados["tributacao"] = str(regime)
    respostas = [str(r).strip() for r in pedido.get("multicalculo") or [] if str(r).strip()]
    nomes = [r for r in respostas if r.casefold() not in {"não", "nao"}]
    if respostas:
        dados["utiliza_multicalculo"] = "Sim" if nomes else "Não"
    if nomes:
        dados["multicalculo"] = ", ".join(nomes)
    return dados


def socio_responsavel(snapshot: dict[str, Any]) -> tuple[int, dict[str, Any]] | None:
    socios = snapshot.get("socios", [])
    responsaveis = [(n, s) for n, s in enumerate(socios, 1) if s.get("responsavel") is True]
    if socios and all("responsavel" not in s for s in socios):
        # Compatibilidade com snapshots anteriores ao campo explícito.
        responsaveis = [(n, s) for n, s in enumerate(socios, 1) if s["tipo"] == "responsavel_tecnico"]
    return responsaveis[0] if len(responsaveis) == 1 else None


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
    dados.update(dados_do_formulario(pedido))
    # #368: o produto é a linha de negócio que a corretora escolheu no formulário
    if pedido.get("linha_negocio_zurich"):
        dados["produto"] = str(pedido["linha_negocio_zurich"])
    # #368: natureza do serviço fixa (Lei 116/2003); PEP vem da resposta do formulário.
    # No portal da Zurich os dois só habilitam depois do pré-cadastro aprovado: ficam prontos aqui.
    dados["codigo_natureza_servico"] = CODIGO_NATUREZA_SERVICO
    if pedido.get("pep") is not None:
        dados["pep"] = "Sim" if pedido["pep"] else "Não"
    dados["celular"] = pedido.get("whatsapp") or pedido.get("celular") or ""
    responsavel = socio_responsavel(snapshot)
    if responsavel:
        for campo in ("nome", "cpf", "rg"):
            valor = responsavel[1].get(campo)
            if valor:
                dados[f"responsavel_{campo}"] = str(valor)
    assessoria = complemento.get("dados") or {}
    dados.update({k: str(assessoria[k]) for k in DADOS_ASSESSORIA if assessoria.get(k)})
    c = Cadastro(
        tenant_id=tenant_id, par_id=par_id, pedido_id=UUID(pedido["id"]), versao=versao,
        cnpj=pedido["cnpj"], dados=dados,
        ranking=None if pedido.get("ranking_seguradoras") is None else [
            {k: str(r[k]) for k in ("seguradora", "percentual") if r.get(k) is not None}
            for r in pedido["ranking_seguradoras"]
        ],
        aceite=True,  # a Ciência da Zurich no pedido, conferida acima
    )
    docs = []
    for meta in snapshot.get("documentos", []):
        tipo = TIPOS.get(meta["tipo"])
        if tipo is None:
            continue
        # Arquivo não liberado, sumido, trocado ou acima do limite segue vazio: a validação confere
        # o SHA-256 e diz qual é (integridade), antes de qualquer leitura pela IA.
        conteudo = b""
        if meta["situacao"] == "ok":
            with suppress(OSError, ValueError):
                conteudo = carregar(tenant_id, c.pedido_id, UUID(meta["id"]))
        docs.append(Documento(
            id=UUID(meta["id"]), tipo=tipo, mime=meta["mime"], conteudo=conteudo,
            sha256=meta["sha256"], evidencias=evidencias.get(meta["id"], {}),
        ))
    return c, docs

