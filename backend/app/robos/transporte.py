"""Transporte de e-mail do robô MAPFRE (spec 025, regras 8, 9 e 12; Emenda 1).

O fluxo é sempre: criar rascunho (sem efeito externo) -> gravar a intenção no banco -> enviar o
rascunho. A busca em Enviados pelo Message-ID serve à idempotência e à reconciliação.

- TransporteFalso: guarda as mensagens em memória, com modos de falha. É o único usado em teste
  e fora de produção, e só aceita destinatário em domínio `.invalid`.
- TransporteDesligado: recusa tudo com `transporte_desligado`. É o padrão em produção enquanto o
  envio real não é homologado (nunca envia nada).
- TransporteSmtp: usa a caixa SMTP/IMAP da GoDaddy com TLS implícito. A seleção pelo ambiente
  exige produção, envio real habilitado e credenciais presentes.

Nenhum método loga endereço, corpo ou anexo: só o motivo.
"""

import imaplib
import logging
import os
import re
import smtplib
import ssl
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from email import message_from_bytes
from email.message import Message
from email.utils import getaddresses
from typing import Literal, Protocol

log = logging.getLogger(__name__)

Motivo = Literal[
    "transporte_desligado",
    "transporte_auth",
    "transporte_senha_nao_ascii",
    "transporte_fora",
    "transporte_recusou",
]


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


TIMEOUT_S = 30.0
RECENTES = 50
_ERROS_IMAP = (OSError, imaplib.IMAP4.error)
_LIST_IMAP = re.compile(rb'^\(([^)]*)\)\s+(?:"(?:[^"\\]|\\.)*"|NIL)\s+(.+)$', re.I)


def _aspas_imap(valor: str) -> str:
    if not valor.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in valor):
        raise TransporteErro("transporte_recusou")
    return '"' + valor.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _ok_imap[T](resposta: tuple[str, T]) -> T:
    status, dados = resposta
    if status != "OK":
        raise TransporteErro("transporte_fora")
    return dados


@dataclass
class TransporteSmtp:
    usuario: str = field(repr=False)
    senha: str = field(repr=False)
    smtp_host: str = "smtpout.secureserver.net"
    smtp_porta: int = 465
    imap_host: str = "imap.secureserver.net"
    imap_porta: int = 993

    @contextmanager
    def _imap(self) -> Iterator[imaplib.IMAP4_SSL]:
        try:
            caixa = imaplib.IMAP4_SSL(
                self.imap_host,
                self.imap_porta,
                ssl_context=ssl.create_default_context(),
                timeout=TIMEOUT_S,
            )
            try:
                resposta = None
                try:
                    resposta = caixa.login(_aspas_imap(self.usuario), self.senha)
                except imaplib.IMAP4.abort:
                    raise
                except imaplib.IMAP4.error:
                    raise TransporteErro("transporte_auth") from None
                except UnicodeEncodeError:
                    pass  # fora do except: o erro original (com a senha) não fica encadeado
                if resposta is None:
                    raise TransporteErro("transporte_senha_nao_ascii")
                status, _ = resposta
                if status != "OK":
                    raise TransporteErro("transporte_auth")
                dados = _ok_imap(caixa.capability())
                if not dados or not isinstance(dados[-1], bytes):
                    raise TransporteErro("transporte_fora")
                caixa.capabilities = tuple(
                    dados[-1].decode("ascii", errors="replace").upper().split()
                )
                yield caixa
            finally:
                with suppress(*_ERROS_IMAP):
                    caixa.logout()
        except _ERROS_IMAP:
            raise TransporteErro("transporte_fora") from None

    @contextmanager
    def _smtp(self) -> Iterator[smtplib.SMTP_SSL]:
        try:
            smtp = smtplib.SMTP_SSL(
                self.smtp_host,
                self.smtp_porta,
                context=ssl.create_default_context(),
                timeout=TIMEOUT_S,
            )
            try:
                senha_ascii = True
                try:
                    smtp.login(self.usuario, self.senha)
                except (smtplib.SMTPAuthenticationError, smtplib.SMTPNotSupportedError):
                    raise TransporteErro("transporte_auth") from None
                except UnicodeEncodeError:
                    senha_ascii = False  # fora do except: não encadeia o erro com a senha
                if not senha_ascii:
                    raise TransporteErro("transporte_senha_nao_ascii")
                yield smtp
            finally:
                with suppress(OSError):
                    smtp.close()
        except smtplib.SMTPResponseException as erro:
            definitivo = 500 <= erro.smtp_code < 600
            raise TransporteErro(
                "transporte_recusou" if definitivo else "transporte_fora"
            ) from None
        except OSError:
            raise TransporteErro("transporte_fora") from None

    def autenticar(self) -> None:
        with self._imap(), self._smtp():
            pass

    def _pasta(self, caixa: imaplib.IMAP4_SSL, especial: bytes, padrao: str) -> str:
        for linha in _ok_imap(caixa.list()):
            if not isinstance(linha, bytes):
                continue
            partes = _LIST_IMAP.fullmatch(linha)
            if partes and especial in partes[1].lower().split():
                # LIST já devolve o nome no formato IMAP, inclusive as aspas quando necessárias.
                nome = partes[2]
                if not nome.isascii():
                    raise TransporteErro("transporte_fora")
                return nome.decode("ascii")
        return padrao

    def _buscar(self, caixa: imaplib.IMAP4_SSL, message_id: str) -> list[str]:
        if not message_id:
            raise TransporteErro("transporte_recusou")
        dados = _ok_imap(
            caixa.uid("SEARCH", "UNDELETED", "HEADER", "Message-ID", _aspas_imap(message_id))
        )
        if not dados or not isinstance(dados[0], bytes):
            raise TransporteErro("transporte_fora")
        uids = dados[0].split()
        if any(not uid.isdigit() for uid in uids):
            raise TransporteErro("transporte_fora")
        if not uids:
            return self._buscar_nos_cabecalhos(caixa, message_id)
        return [uid.decode("ascii") for uid in uids]

    def _buscar_nos_cabecalhos(self, caixa: imaplib.IMAP4_SSL, message_id: str) -> list[str]:
        """A GoDaddy responde OK e vazio ao SEARCH HEADER mesmo com a mensagem na pasta (#342)."""
        dados = _ok_imap(caixa.uid("SEARCH", "UNDELETED"))
        if not dados or not isinstance(dados[0], bytes):
            raise TransporteErro("transporte_fora")
        # shortcut: só as RECENTES últimas; aumentar se a caixa passar a ter mais tráfego
        for uid in sorted(dados[0].decode("ascii").split(), key=int, reverse=True)[:RECENTES]:
            partes = _ok_imap(caixa.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])"))
            cabecalho = next((p[1] for p in partes if isinstance(p, tuple)), b"")
            # str(): com byte fora do ASCII o valor vem como Header
            if str(message_from_bytes(cabecalho)["Message-ID"] or "").strip() == message_id:
                return [uid]
        return []

    def buscar_enviado(self, message_id: str) -> bool | None:
        try:
            with self._imap() as caixa:
                _ok_imap(caixa.select(self._pasta(caixa, b"\\sent", "Sent"), readonly=True))
                # A cópia em Enviados é gravada pelo robô após o aceite SMTP.
                uids = self._buscar(caixa, message_id)
                return True if uids else None
        except TransporteErro:
            return None

    def _conferir_remetente(self, mensagem: Message) -> None:
        remetentes = getaddresses(mensagem.get_all("From", []))
        if len(remetentes) != 1 or remetentes[0][1].lower() != self.usuario.lower():
            raise TransporteErro("transporte_recusou")

    def criar_rascunho(self, eml: bytes) -> str:
        mensagem = message_from_bytes(eml)
        self._conferir_remetente(mensagem)
        ids = mensagem.get_all("Message-ID", [])
        if len(ids) != 1 or not ids[0]:
            raise TransporteErro("transporte_recusou")
        _aspas_imap(ids[0])
        with self._imap() as caixa:
            pasta = self._pasta(caixa, b"\\drafts", "Drafts")
            _ok_imap(caixa.append(pasta, r"(\Draft)", None, eml))
        return ids[0]

    def _buscar_rascunhos(self, caixa: imaplib.IMAP4_SSL, rascunho_id: str) -> list[str]:
        _ok_imap(caixa.select(self._pasta(caixa, b"\\drafts", "Drafts")))
        return self._buscar(caixa, rascunho_id)

    def _apagar(self, caixa: imaplib.IMAP4_SSL, uids: list[str]) -> None:
        grupo = ",".join(uids)
        _ok_imap(caixa.uid("STORE", grupo, "+FLAGS.SILENT", r"(\Deleted)"))
        # Um EXPUNGE sem UID removeria também rascunhos marcados por outros clientes.
        if "UIDPLUS" in caixa.capabilities or "IMAP4REV2" in caixa.capabilities:
            _ok_imap(caixa.uid("EXPUNGE", grupo))

    def apagar_rascunho(self, rascunho_id: str) -> None:
        with self._imap() as caixa:
            uids = self._buscar_rascunhos(caixa, rascunho_id)
            if uids:
                self._apagar(caixa, uids)

    def enviar_rascunho(self, rascunho_id: str) -> None:
        with self._imap() as caixa:
            uids = self._buscar_rascunhos(caixa, rascunho_id)
            if not uids:
                raise TransporteErro("transporte_fora")
            dados = _ok_imap(caixa.uid("FETCH", uids[-1], "(BODY.PEEK[])"))
            eml = next((item[1] for item in dados if isinstance(item, tuple)), None)
            if not isinstance(eml, bytes):
                raise TransporteErro("transporte_fora")
            mensagem = message_from_bytes(eml)
            self._conferir_remetente(mensagem)
            if mensagem["Message-ID"] != rascunho_id:
                raise TransporteErro("transporte_recusou")
            destinos = getaddresses(mensagem.get_all("To", []) + mensagem.get_all("Cc", []))
            if not destinos or any(not endereco for _, endereco in destinos):
                raise TransporteErro("transporte_recusou")
            with self._smtp() as smtp:
                # Confirma todos os destinatários antes de DATA para evitar um envio parcial.
                opcoes = [f"size={len(eml)}"] if smtp.has_extn("size") else []
                codigo, resposta = smtp.mail(self.usuario, opcoes)
                if codigo != 250:
                    raise smtplib.SMTPResponseException(codigo, resposta)
                for _, endereco in destinos:
                    codigo, resposta = smtp.rcpt(endereco)
                    if codigo not in (250, 251, 252):
                        raise smtplib.SMTPResponseException(codigo, resposta)
                codigo, resposta = smtp.data(eml)
                if codigo != 250:
                    raise smtplib.SMTPResponseException(codigo, resposta)

            # O SMTP já aceitou a mensagem. Falhas no IMAP não podem levar a um novo envio.
            try:
                pasta = self._pasta(caixa, b"\\sent", "Sent")
                _ok_imap(caixa.append(pasta, r"(\Seen)", None, eml))
            except (TransporteErro, *_ERROS_IMAP):
                log.warning("robô mapfre: falha ao copiar mensagem para Enviados")
            try:
                self._apagar(caixa, uids)
            except (TransporteErro, *_ERROS_IMAP):
                log.warning("robô mapfre: falha ao apagar rascunho após envio")


def transporte_do_ambiente(app_env: str) -> Transporte:
    """Ativa SMTP somente em produção com habilitação explícita e credenciais."""
    escolha = os.environ.get("MAPFRE_TRANSPORTE", "falso")
    if app_env != "production":
        return TransporteFalso() if escolha == "falso" else TransporteDesligado()
    usuario = os.environ.get("MAPFRE_SMTP_USUARIO", "")
    senha = os.environ.get("MAPFRE_SMTP_SENHA", "")
    if escolha != "smtp" or os.environ.get("MAPFRE_ENVIO_REAL") != "1" or not usuario or not senha:
        return TransporteDesligado()
    try:
        smtp_porta = int(os.environ.get("MAPFRE_SMTP_PORTA", "465"))
        imap_porta = int(os.environ.get("MAPFRE_IMAP_PORTA", "993"))
    except ValueError:
        return TransporteDesligado()
    if not (0 < smtp_porta <= 65535 and 0 < imap_porta <= 65535):
        return TransporteDesligado()
    return TransporteSmtp(
        usuario,
        senha,
        smtp_host=os.environ.get("MAPFRE_SMTP_HOST", "smtpout.secureserver.net"),
        smtp_porta=smtp_porta,
        imap_host=os.environ.get("MAPFRE_IMAP_HOST", "imap.secureserver.net"),
        imap_porta=imap_porta,
    )
