"""Preparação documental na fila do CRM; nenhum navegador ou efeito na Zurich."""
import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Any, Protocol
from uuid import UUID

from .crm import preparar, socio_responsavel
from .extracao import falha_passageira
from .modelos import Cadastro, Documento, Evidencia, Pendencia
from .validacao import OBRIGATORIOS, separar_evidencias, validar, validar_antes_da_ia
from .worker import fingerprint


log = logging.getLogger(__name__)

ESPERAS_RETENTATIVA = (10.0, 30.0)  # por execução, como na Excelsior e na Suhai


@dataclass(frozen=True)
class Trabalho:
    id: UUID
    tenant_id: UUID
    par_id: UUID
    dono: UUID
    inicio: datetime = field(default_factory=lambda: datetime.now(UTC), compare=False)
    socio_responsavel: int | None = None


class CRM(Protocol):
    def reivindicar(self) -> Trabalho | None: ...
    def bater(self) -> None: ...
    def canario_falhou(self, trabalho: Trabalho) -> bool: ...
    def ler(self, trabalho: Trabalho) -> tuple[dict[str, Any], str]: ...
    def baixar(self, tenant: UUID, pedido: UUID, documento: UUID) -> bytes: ...
    def versao(self, trabalho: Trabalho) -> str: ...
    def concluir(
        self, trabalho: Trabalho, situacao: str, motivo: str | None,
        previa: list[dict[str, Any]] | None, hash_: str | None, config_versao: int | None,
        pendencias: list[Pendencia],
    ) -> bool: ...


Extrair = Callable[[UUID, Documento], dict[str, Evidencia]]
# Somente evidências documentais com fonte própria; nunca capital_social. O código do banco fica
# fora: preenchido pelo comprovante, seria comparado com ele mesmo.
AUTO = {
    "contrato_social": {"patrimonio_liquido"},
    "comprovante_bancario": {
        "banco", "agencia", "agencia_digito", "conta", "digito",
    },
    "inscricao_municipal": {"inscricao_municipal", "domicilio_fiscal"},
}
DA_IA = frozenset().union(*AUTO.values())
MASCARAS_CRM = {"responsavel_cpf": "socio_cpf", "responsavel_rg": "socio_rg"}


def montar_previa(c: Cadastro, docs: list[Documento]) -> list[dict[str, Any]]:
    previa: list[dict[str, Any]] = [
        {"etapa": "documental", "campo": MASCARAS_CRM.get(k, k), "valor": v}
        for k, v in sorted(c.dados.items())
        if k in OBRIGATORIOS | {"complemento", "multicalculo", "pep", "codigo_natureza_servico"}
    ]
    previa.extend([
        {"etapa": "documental", "campo": "faixa", "valor": "2"},
        {"etapa": "documental", "campo": "conflito", "valor": "Não"},
        {"etapa": "documental", "campo": "fingerprint_zurich", "valor": fingerprint(c, docs)},
        {"etapa": "documental", "campo": "portal_homologado", "valor": False},
    ])
    previa.extend({
        "etapa": "documentos", "campo": "anexo", "valor": d.sha256,
        "nome": d.tipo, "mime": d.mime, "tamanho": len(d.conteudo),
    } for d in docs)
    return previa


def _extrair(
    crm: CRM, trabalho: Trabalho, documento: Documento, extrair: Extrair, esperas: Iterator[float],
) -> dict[str, Evidencia]:
    """Refaz só a leitura que falhou por rede ou serviço; as já feitas não são pagas de novo."""
    while True:
        crm.bater()
        try:
            return extrair(trabalho.tenant_id, documento)
        except Exception as erro:
            espera = next(esperas, None) if falha_passageira(erro) else None
            if espera is None:
                raise
            log.info("robô zurich: %s na leitura, refazendo", type(erro).__name__)
            time.sleep(espera)


def preparar_um(crm: CRM, extrair: Extrair, hoje: date) -> str | None:
    trabalho = crm.reivindicar()
    if trabalho is None:
        return None
    if crm.canario_falhou(trabalho):
        ok = crm.concluir(trabalho, "bloqueado", "canario_falhou", None, None, None, [])
        return "bloqueado" if ok else "lease_perdida"
    previa = None
    hash_ = None
    config_versao = None
    pendencias: list[Pendencia] = []
    situacao = "revisao_manual"
    motivo: str | None = "dados_invalidos"
    crm.bater()
    try:
        snap, hash_ = crm.ler(trabalho)
        responsavel = socio_responsavel(snap)
        if responsavel:
            trabalho = replace(trabalho, socio_responsavel=responsavel[0])
        config = snap["config"]
        config_versao = int(config["versao"])
        complemento = (config["valores_fixos"] or {}).get("zurich") or {}
        c, docs = preparar(
            trabalho.tenant_id, trabalho.par_id, snap, hash_, complemento, crm.baixar, {},
        )
        # O que a leitura não resolve encerra aqui: sem enviar documento nem gastar com a IA.
        pendencias = [
            p for p in validar_antes_da_ia(c, docs)
            if p.codigo != "campo_ausente" or p.campo not in DA_IA
        ]
        if not pendencias:
            motivo = "extracao_indisponivel"
            esperas = iter(ESPERAS_RETENTATIVA)
            for d in docs:
                d.evidencias = separar_evidencias(_extrair(crm, trabalho, d, extrair, esperas))
                for campo in AUTO[d.tipo]:
                    e = d.evidencias.get(campo)
                    if e and e.confianca >= 0.9 and not c.dados.get(campo, "").strip():
                        c.dados[campo] = e.valor
            pendencias = validar(c, docs, hoje)
        motivo = "validacao_documental"
        if not pendencias:
            motivo = "dados_mudaram"
            if crm.versao(trabalho) == hash_:
                previa = montar_previa(c, docs)
                situacao, motivo = "previa_pronta", None
    except Exception as erro:
        log.warning("robô zurich: falha no preparo (%s)", type(erro).__name__)
        # Erros do SDK, paths e conteúdo de documentos nunca viram mensagens no CRM.
        previa = None
    ok = crm.concluir(
        trabalho, situacao, motivo, previa,
        hash_ if previa else None, config_versao if previa else None,
        pendencias,
    )
    return situacao if ok else "lease_perdida"

