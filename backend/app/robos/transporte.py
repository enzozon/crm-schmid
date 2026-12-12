"""Transporte de e-mail do robô MAPFRE (spec 025, regras 8, 9 e 12; D3).

O fluxo é sempre: criar rascunho (sem efeito externo) -> gravar a intenção no banco -> enviar o
rascunho. A busca em Enviados pelo Message-ID serve à idempotência e à reconciliação.

- TransporteFalso: guarda as mensagens em memória, com modos de falha. É o único usado em teste
  e fora de produção, e só aceita destinatário em domínio `.invalid`.
- TransporteDesligado: recusa tudo com `transporte_desligado`. É o padrão em produção enquanto o
  envio real não é homologado (nunca envia nada).
- TransporteGraph: Microsoft Graph na caixa da Hevelyn (permissões de aplicativo Mail.Send e
  Mail.ReadWrite, restritas à caixa pelo RBAC for Applications). Só liga com APP_ENV=production
  e MAPFRE_ENVIO_REAL=1, e com um provedor de token; nesta fase nenhum provedor existe, então
  `transporte_do_ambiente` nunca o devolve.

Nenhum método loga endereço, corpo ou anexo: só o motivo.
"""

import base64
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from email import message_from_bytes
from email.utils import getaddresses
from typing import Literal, Protocol

import httpx

Motivo = Literal[
    "transporte_desligado", "transporte_auth", "transporte_fora", "transporte_recusou"
]  # fmt: skip


class TransporteErro(Exception):
    def __init__(self, motivo: Motivo) -> None:
        super().__init__(motivo)
        self.motivo: Motivo = motivo


class Transporte(Protocol):
    def autenticar(self) -> None: ...

    def buscar_enviado(self, message_id: str) -> bool | None:
        """True = achado em Enviados; False = não achado; None = busca inconclusiva."""
        ...

    def criar_rascunho(self, eml: bytes) -> str: ...

    def apagar_rascunho(self, rascunho_id: str) -> None: ...

    def enviar_rascunho(self, rascunho_id: str) -> None: ...


class TransporteDesligado:
    def autenticar(self) -> None:
        raise TransporteErro("transporte_desligado")

    def buscar_enviado(self, message_id: str) -> bool | None:
        return None

    def criar_rascunho(self, eml: bytes) -> str:
        raise TransporteErro("transporte_desligado")

    def apagar_rascunho(self, rascunho_id: str) -> None:
        return None

    def enviar_rascunho(self, rascunho_id: str) -> None:
        raise TransporteErro("transporte_desligado")


ModoFalso = Literal[
    "ok",
    "timeout_antes",
    "timeout_depois_enviou",
    "timeout_depois_nao_enviou",
    "auth_revogado",
    "recusa_4xx",
    "busca_inconclusiva",
]


@dataclass
class TransporteFalso:
    """Caixa simulada em memória. `enviados` tem os .eml que "saíram", na ordem."""

    modo: ModoFalso = "ok"
    rascunhos: dict[str, bytes] = field(default_factory=dict)
    enviados: list[bytes] = field(default_factory=list)
    chamadas: list[str] = field(default_factory=list)

    def autenticar(self) -> None:
        self.chamadas.append("autenticar")
        if self.modo == "auth_revogado":
            raise TransporteErro("transporte_auth")

    def buscar_enviado(self, message_id: str) -> bool | None:
        self.chamadas.append("buscar_enviado")
        if self.modo == "busca_inconclusiva":
            return None
        return any(message_from_bytes(e)["Message-ID"] == message_id for e in self.enviados)

    def criar_rascunho(self, eml: bytes) -> str:
        self.chamadas.append("criar_rascunho")
        if self.modo == "auth_revogado":
            raise TransporteErro("transporte_auth")
        if self.modo == "timeout_antes":
            raise TransporteErro("transporte_fora")
        mensagem = message_from_bytes(eml)
        destinos = getaddresses(mensagem.get_all("To", []) + mensagem.get_all("Cc", []))
        # rede de segurança: a caixa falsa nunca aceita endereço que pareça real
        if not destinos or any(not e.lower().endswith(".invalid") for _, e in destinos):
            raise TransporteErro("transporte_recusou")
        rascunho = f"rascunho-{len(self.rascunhos) + 1}"
        self.rascunhos[rascunho] = eml
        return rascunho

    def apagar_rascunho(self, rascunho_id: str) -> None:
        self.chamadas.append("apagar_rascunho")
        self.rascunhos.pop(rascunho_id, None)

    def enviar_rascunho(self, rascunho_id: str) -> None:
        self.chamadas.append("enviar_rascunho")
        if self.modo == "recusa_4xx":
            raise TransporteErro("transporte_recusou")
        eml = self.rascunhos.pop(rascunho_id)
        if self.modo != "timeout_depois_nao_enviou":
            self.enviados.append(eml)
        if self.modo in ("timeout_depois_enviou", "timeout_depois_nao_enviou"):
            raise TimeoutError("sem resposta do provedor")


GRAPH = "https://graph.microsoft.com/v1.0"
TIMEOUT_S = 30.0


class TransporteGraph:
    """Microsoft Graph (D3). Só liga em produção com MAPFRE_ENVIO_REAL=1; o token vem de fora
    (certificado do app, na fase de envio real) e nunca é logado nem gravado."""

    def __init__(
        self,
        caixa: str,
        token: Callable[[], str],
        app_env: str,
        envio_real: bool,
        cliente: httpx.Client | None = None,
    ) -> None:
        if app_env != "production" or not envio_real:
            raise TransporteErro("transporte_desligado")
        self.base = f"{GRAPH}/users/{caixa}"
        self.token = token
        self.cliente = cliente or httpx.Client(timeout=TIMEOUT_S)

    def _pedir(
        self,
        metodo: str,
        caminho: str,
        params: dict[str, str] | None = None,
        content: bytes | None = None,
        tipo: str | None = None,
    ) -> httpx.Response:
        cabecalhos = {"Authorization": f"Bearer {self.token()}"}
        if tipo:
            cabecalhos["Content-Type"] = tipo
        try:
            resposta = self.cliente.request(
                metodo, self.base + caminho, params=params, content=content, headers=cabecalhos
            )
        except httpx.TransportError:
            raise TransporteErro("transporte_fora") from None
        if resposta.status_code in (401, 403):
            raise TransporteErro("transporte_auth")
        if resposta.status_code >= 500 or resposta.status_code == 429:
            raise TransporteErro("transporte_fora")
        if resposta.status_code >= 400:
            raise TransporteErro("transporte_recusou")
        return resposta

    def autenticar(self) -> None:
        self._pedir("GET", "/mailFolders/sentitems/messages", params={"$top": "1", "$select": "id"})

    def buscar_enviado(self, message_id: str) -> bool | None:
        try:
            resposta = self._pedir(
                "GET",
                "/mailFolders/sentitems/messages",
                params={
                    "$filter": f"internetMessageId eq '{message_id}'",
                    "$select": "id",
                },
            )
        except TransporteErro:
            return None
        return bool(resposta.json().get("value"))

    def criar_rascunho(self, eml: bytes) -> str:
        # MIME em base64 com Content-Type text/plain (Create message, formato MIME)
        resposta = self._pedir(
            "POST",
            "/messages",
            content=base64.b64encode(eml),
            tipo="text/plain",
        )
        return str(resposta.json()["id"])

    def apagar_rascunho(self, rascunho_id: str) -> None:
        self._pedir("DELETE", f"/messages/{rascunho_id}")

    def enviar_rascunho(self, rascunho_id: str) -> None:
        self._pedir("POST", f"/messages/{rascunho_id}/send")


def transporte_do_ambiente(app_env: str) -> Transporte:
    """MAPFRE_TRANSPORTE = falso (padrão fora de produção) ou graph.

    Em produção, sem o envio real homologado, devolve sempre o desligado: o worker prepara as
    prévias, mas nenhum e-mail sai.
    """
    escolha = os.environ.get("MAPFRE_TRANSPORTE", "falso")
    if app_env != "production":
        return TransporteFalso() if escolha == "falso" else TransporteDesligado()
    # shortcut: sem provedor de token (certificado do app) ainda; a fase de envio real cria o
    # provedor e devolve TransporteGraph aqui quando MAPFRE_ENVIO_REAL=1
    return TransporteDesligado()
