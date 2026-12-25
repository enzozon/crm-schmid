"""Canário diário da Zurich (spec 036, regra 10). Roda dentro do serviço, em dia útil.

1. Regras: um cadastro fictício completo precisa dar prévia pronta e um com o banco trocado
   precisa dar a pendência certa. A leitura dos documentos é simulada: nunca chama a Anthropic.
2. Página: só em produção, abre a entrada pública da Zurich e confere se os campos existem. Não
   preenche, não faz login, não toca em captcha e aborta tudo que não seja GET do próprio site.

Grava em robo_canario_execucoes, como os outros robôs. Regra quebrada cancela a fila e bloqueia o
preparo; página fora do ar só avisa. Nunca envia nada à Zurich.
"""

import json
import logging
from collections.abc import Callable
from datetime import date
from hashlib import sha256
from typing import Any
from uuid import UUID

from bot_zurich.modelos import Documento, Evidencia, Pendencia
from bot_zurich.preparo_crm import Trabalho, preparar_um
from bot_zurich.sonda import sondar_entrada
from playwright.sync_api import sync_playwright
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.robos.mapfre import pdf_ficticio

log = logging.getLogger(__name__)

Leitura = dict[str, dict[str, str]]
VERSAO = "0" * 64


def pedido_ficticio() -> dict[str, Any]:
    """Snapshot no formato de robo_snapshot, com tudo o que a Zurich exige."""
    return {
        "par": {"id": str(UUID(int=2)), "seguradora": "zurich"},
        "pedido": {
            "id": str(UUID(int=3)),
            "cnpj": "11222333000181",
            "razao_social": "Corretora Fictícia Ltda",
            "susep": "000000000",
            "email": "ficticio@example.com",
            "whatsapp": "27900000000",
            "cep": "29000000",
            "logradouro": "Rua Fictícia",
            "numero": "10",
            "bairro": "Centro",
            "cidade": "Cidade Fictícia",
            "uf": "ES",
            "inscricao_municipal": "IM-FICT",
            "simples": True,
            "multicalculo": ["Não"],
            "producao_ano": 1000,
            "producao_zurich": 100,
            "linha_negocio_zurich": "Automóvel",
            "pep": False,
            "patrimonio_liquido": 5000,
            "ranking_seguradoras": [
                {"seguradora": "Seguradora Fictícia A", "percentual": 60},
                {"seguradora": "Seguradora Fictícia B", "percentual": 40},
            ],
        },
        "bancario": {"banco_codigo": "341", "agencia": "0001", "conta": "12345", "digito": "6"},
        "socios": [
            {"responsavel": True, "nome": "Pessoa Fictícia", "cpf": "00000000000", "rg": "0"}
        ],
        "aceite": {"ciencia": True},
        "config": {
            "versao": 1,
            "valores_fixos": {
                "zurich": {
                    "dados": {
                        "solicitante_nome": "Assessoria Fictícia",
                        "solicitante_telefone": "2700000000",
                    }
                }
            },
        },
    }


def leitura_ficticia() -> Leitura:
    """O que a IA leria em cada anexo do pedido fictício, do jeito que sai no papel."""
    return {
        "contrato_social": {"patrimonio_liquido": "5000.00"},
        "comprovante_bancario": {
            "banco": "Banco Fictício",
            "banco_codigo": "341",
            "cnpj": "11.222.333/0001-81",
            "razao_social": "CORRETORA FICTÍCIA LTDA.",
            "agencia": "0001",
            "conta": "12345",
            "digito": "6",
        },
        "inscricao_municipal": {
            "cnpj": "11.222.333/0001-81",
            "inscricao_municipal": "IM-FICT",
            "domicilio_fiscal": "Cidade Fictícia",
            "im_emitida_em": date.today().isoformat(),
        },
    }


class CRMFicticio:
    """Fila de um pedido só, em memória; guarda o desfecho e quais anexos a IA "leu"."""

    def __init__(
        self, snapshot: dict[str, Any], leitura: Leitura, arquivos: dict[str, bytes] | None = None
    ) -> None:
        pdf = pdf_ficticio()
        self.arquivos = arquivos if arquivos is not None else dict.fromkeys(leitura, pdf)
        self.leitura = leitura
        self.lidos: list[str] = []
        self.situacao: str | None = None
        self.motivo: str | None = None
        self.previa: list[dict[str, Any]] | None = None
        self.pendencias: list[Pendencia] = []
        self.ids = {UUID(int=10 + n): tipo for n, tipo in enumerate(self.arquivos)}
        self.snapshot = snapshot | {
            "documentos": [
                {
                    "id": str(id_),
                    "tipo": tipo,
                    "situacao": "ok",
                    "mime": "application/pdf",
                    "tamanho": len(self.arquivos[tipo]),
                    "sha256": sha256(self.arquivos[tipo]).hexdigest(),
                }
                for id_, tipo in self.ids.items()
            ]
        }

    def reivindicar(self) -> Trabalho | None:
        return Trabalho(UUID(int=4), UUID(int=1), UUID(int=2), UUID(int=5))

    def bater(self) -> None: ...

    def canario_falhou(self, trabalho: Trabalho) -> bool:
        return False

    def ler(self, trabalho: Trabalho) -> tuple[dict[str, Any], str]:
        return self.snapshot, VERSAO

    def baixar(self, tenant: UUID, pedido: UUID, documento: UUID) -> bytes:
        return self.arquivos[self.ids[documento]]

    def versao(self, trabalho: Trabalho) -> str:
        return VERSAO

    def concluir(
        self,
        trabalho: Trabalho,
        situacao: str,
        motivo: str | None,
        previa: list[dict[str, Any]] | None,
        hash_: str | None,
        config_versao: int | None,
        pendencias: list[Pendencia],
    ) -> bool:
        self.situacao, self.motivo, self.previa = situacao, motivo, previa
        self.pendencias = pendencias
        return True

    def extrair(self, tenant: UUID, documento: Documento) -> dict[str, Evidencia]:
        self.lidos.append(documento.tipo)
        return {
            campo: Evidencia(valor=valor, trecho="Trecho fictício", confianca=1)
            for campo, valor in self.leitura[documento.tipo].items()
        }

    def preparar(self) -> list[tuple[str, str]]:
        preparar_um(self, self.extrair, date.today())
        return [(p.codigo, p.campo) for p in self.pendencias]


def conferir_regras() -> list[str]:
    """Nomes dos casos que não deram o resultado esperado."""
    falhos = []
    completo = CRMFicticio(pedido_ficticio(), leitura_ficticia())
    if completo.preparar() or completo.situacao != "previa_pronta":
        falhos.append("cadastro_completo")
    leitura = leitura_ficticia()
    leitura["comprovante_bancario"]["banco_codigo"] = "001"
    divergente = CRMFicticio(pedido_ficticio(), leitura)
    esperado = [("documento_divergente", "comprovante_bancario.banco_codigo")]
    if divergente.preparar() != esperado or divergente.situacao != "revisao_manual":
        falhos.append("cadastro_divergente")
    return falhos


def conferir_pagina() -> None:
    """Levanta se a entrada pública mudou. Sem digitar nada; a sonda só deixa passar GET."""
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(headless=True)
        try:
            contexto = navegador.new_context(service_workers="block", accept_downloads=False)
            sondar_entrada(contexto.new_page())
        finally:
            navegador.close()


def verificar_canario(engine: Engine, pagina: Callable[[], None] | None) -> bool:
    """Uma verificação, gravada por tenant com a Zurich configurada. Sem pagina: só regras."""
    falhos = conferir_regras()
    pagina_ok, erro = True, None
    if pagina is None:
        erro = "página não conferida fora de produção"
    else:
        try:
            pagina()
        except Exception as falha:  # noqa: BLE001 — expect() levanta AssertionError; só o tipo sai
            pagina_ok, erro = False, f"entrada da Zurich não confere ({type(falha).__name__})"
    ok = pagina_ok and not falhos
    with Session(engine) as db, db.begin():
        if pagina_ok or falhos:
            db.execute(
                text(
                    "SELECT robo_registrar_canario(tenant_id, seguradora, :sit, :e1, :fx,"
                    " :falhos, :e) FROM seguradora_config WHERE seguradora = 'zurich'"
                ),
                {
                    "sit": "ok" if ok else "falha",
                    "e1": pagina_ok,
                    "fx": not falhos,
                    "falhos": falhos,
                    "e": erro,
                },
            )
        else:
            # robo_registrar_canario cancelaria a fila, mas o preparo documental não usa o site:
            # a falha só da página é gravada direto e serve de aviso.
            db.execute(
                text(
                    "INSERT INTO robo_canario_execucoes"
                    " (tenant_id, seguradora, situacao, etapa1_ok, fixtures_ok, erro_resumo)"
                    " SELECT tenant_id, seguradora, 'falha', false, true, CAST(:e AS text)"
                    " FROM seguradora_config WHERE seguradora = 'zurich'"
                ),
                {"e": erro},
            )
    log.info("robô zurich: canário %s", json.dumps({"ok": ok, "regras": falhos, "erro": erro}))
    return ok
