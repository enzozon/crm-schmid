"""Leitura de código em uma caixa IMAP, com prazo absoluto de monotonic().

O processo pai, dono da credencial, usa AtendenteCodigo; o filho do navegador usa CanalCodigo. O
filho pede por um pipe próprio e recebe a resposta só pelo stdin.
"""

import imaplib
import io
import json
import math
import os
import re
import select
import socket
import ssl
import stat
import subprocess
from collections.abc import Buffer, Callable, Iterator, Sequence
from concurrent.futures import Future
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email import policy
from email.headerregistry import AddressHeader
from email.message import MIMEPart
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from functools import wraps
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from typing import Any, Self

# Sem este arquivo o leitor fica desligado, e quem chama segue como se ele não existisse.
CONFIGURACAO = Path.home() / ".config/secrets/crm-login-codigo.json"
PORTAIS = frozenset({"justos", "youse"})
TETO_S = 180.0  # da marcação à leitura, com as conexões
_MARCAR, _LER = b"M", b"L"
_CODIGO_DIGITAVEL = re.compile(r"[!-~](?:[ -~]{0,30}[!-~])?")
_MESES = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_TOKEN_AUTH = re.compile(r'"(?:[^"\\]|\\.)*"|[();=]|[^\s"();=]+')
_DOMINIO = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*"
_MAX_LITERAL = 1024 * 1024
_MAX_CABECALHO = 64 * 1024
_FOLGA_INTERNALDATE = timedelta(minutes=5)
_UID_FETCH = re.compile(rb"(?i)\bUID ([0-9]+)(?=[ )])")


class ErroCodigoEmail(RuntimeError):
    def __init__(self) -> None:
        super().__init__("login_codigo")


@dataclass(frozen=True, repr=False)
class _Config:
    servidor: str
    porta: int
    usuario: str
    senha: str
    authserv_id: str
    remetente: str
    dominio: str
    padrao: re.Pattern[str]


def _texto_ascii(valor: object) -> str:
    if not isinstance(valor, str) or not re.fullmatch(r"[ -~]+", valor):
        raise ErroCodigoEmail()
    return valor


def _configurar(caminho: Path, portal: str) -> _Config:
    fd = os.open(caminho, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding="utf-8") as arquivo:
        info = os.fstat(arquivo.fileno())
        modo = stat.S_IMODE(info.st_mode)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or modo & ~0o600:
            raise ErroCodigoEmail()
        dados = json.load(arquivo)
    portal_cfg = dados["portais"][portal]
    remetente = _texto_ascii(portal_cfg["remetente"])
    if not re.fullmatch(rf"[a-zA-Z0-9.!#$%&'*+/=?^`{{|}}~-]+@{_DOMINIO}", remetente, re.I):
        raise ErroCodigoEmail()
    authserv = _texto_ascii(dados["authserv_id"]).lower()
    servidor = _texto_ascii(dados["servidor"])
    porta = dados["porta"]
    if (
        type(porta) is not int
        or not 1 <= porta <= 65535
        or not re.fullmatch(_DOMINIO, authserv)
        or not re.fullmatch(r"[a-zA-Z0-9.:-]+", servidor)
    ):
        raise ErroCodigoEmail()
    return _Config(
        servidor,
        porta,
        _texto_ascii(dados["usuario"]),
        _texto_ascii(dados["senha"]),
        authserv,
        remetente,
        remetente.rsplit("@", 1)[1].lower(),
        re.compile(portal_cfg["padrao"]),
    )


def _restante(prazo: float) -> float:
    restante = prazo - monotonic()
    if not math.isfinite(restante) or restante <= 0:
        raise ErroCodigoEmail()
    return restante


class _Entrada(io.RawIOBase):
    def __init__(self, sock: ssl.SSLSocket, prazo: float) -> None:
        self.sock = sock
        self.prazo = prazo

    def readable(self) -> bool:
        return True

    def readinto(self, b: Any) -> int:
        self.sock.settimeout(_restante(self.prazo))
        return self.sock.recv_into(b)


class _IMAP(imaplib.IMAP4_SSL):
    def __init__(self, config: _Config, prazo: float) -> None:
        self.prazo = prazo
        self._contexto = ssl.create_default_context()
        super().__init__(config.servidor, config.porta, ssl_context=self._contexto)

    def open(self, host: str = "", port: int | None = 993, timeout: float | None = None) -> None:
        self.debug = 0
        self.host, self.port = host, port if port is not None else 993
        self.sock = self._conectar(host, self.port)
        self.file = io.BufferedReader(_Entrada(self.sock, self.prazo))

    def _conectar(self, host: str, port: int) -> ssl.SSLSocket:
        # A resolução do sistema pode bloquear sem timeout próprio. Só o DNS roda na thread.
        enderecos: Future[Sequence[tuple[int, int, int, str, tuple[Any, ...]]]] = Future()

        def resolver() -> None:
            try:
                enderecos.set_result(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
            except Exception as erro:
                enderecos.set_exception(erro)

        _restante(self.prazo)
        Thread(target=resolver, daemon=True).start()
        for familia, tipo, protocolo, _, endereco in enderecos.result(_restante(self.prazo)):
            with socket.socket(familia, tipo, protocolo) as tcp:
                tcp.settimeout(_restante(self.prazo))
                try:
                    tcp.connect(endereco)
                except OSError:
                    continue
                tcp.settimeout(_restante(self.prazo))
                return self._contexto.wrap_socket(tcp, server_hostname=host)
        raise ErroCodigoEmail()

    def send(self, data: Buffer) -> None:
        # Evita o evento de auditoria imaplib.send, que inclui a linha de LOGIN.
        self.sock.settimeout(_restante(self.prazo))
        self.sock.sendall(data)

    def _log(self, line: str) -> None:
        pass

    def read(self, size: int) -> bytes:
        if size > _MAX_LITERAL:
            raise ErroCodigoEmail()
        _restante(self.prazo)
        return super().read(size)

    def readline(self) -> bytes:
        _restante(self.prazo)
        return super().readline()


def _falha_segura[**P, R](funcao: Callable[P, R]) -> Callable[P, R]:
    @wraps(funcao)
    def executar(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return funcao(*args, **kwargs)
        except Exception:
            pass
        raise ErroCodigoEmail() from None

    return executar


def _imprimir_argumento(valor: str) -> str:
    return '"' + valor.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _numero(resposta: tuple[str, list[bytes | None]]) -> int:
    dados = resposta[1]
    if len(dados) != 1 or dados[0] is None or not re.fullmatch(rb"[1-9][0-9]*", dados[0]):
        raise ErroCodigoEmail()
    numero = int(dados[0])
    if numero > 0xFFFFFFFF:
        raise ErroCodigoEmail()
    return numero


def _resultados_auth(valor: str) -> list[list[str]]:
    partes: list[list[str]] = [[]]
    nivel = 0
    pos = 0
    while pos < len(valor):
        c = valor[pos]
        if nivel:
            if c == "\\":
                pos += 2
                continue
            nivel += (c == "(") - (c == ")")
            pos += 1
        elif c.isspace():
            pos += 1
        elif c == "(":
            nivel = 1
            pos += 1
        else:
            token = _TOKEN_AUTH.match(valor, pos)
            if token is None or c == ")":
                return []
            if c == ";":
                partes.append([])
            else:
                partes[-1].append(token[0].lower())
            pos = token.end()
    return [] if nivel else partes


def _autentico(valor: str, config: _Config) -> bool:
    partes = _resultados_auth(valor)
    if not partes or partes[0] not in ([config.authserv_id], [config.authserv_id, "1"]):
        return False
    for parte in partes[1:]:
        if len(parte) < 3 or parte[1:3] != ["=", "pass"]:
            continue
        metodo = parte[0].removesuffix("/1")
        propriedades = parte[3:]
        if len(propriedades) % 3:
            continue
        campos: dict[str, str] = {}
        for chave, igual, valor_campo in zip(
            propriedades[::3], propriedades[1::3], propriedades[2::3], strict=True
        ):
            if igual != "=" or chave in campos:
                break
            campos[chave] = valor_campo.strip('"')
        else:
            if metodo == "dmarc" and campos.get("header.from", config.dominio) == config.dominio:
                return True
            if metodo == "dkim" and campos.get("header.d") == config.dominio:
                return True
    return False


def _fetch(caixa: _IMAP, uid: int, campos: str) -> tuple[bytes, bytes] | None:
    status, dados = caixa.uid("FETCH", str(uid), campos)
    if status != "OK":
        raise ErroCodigoEmail()
    if dados == [None]:  # A mensagem pode ter sumido entre SEARCH e FETCH.
        return None
    resposta = None
    uid_pedido = str(uid).encode("ascii")
    partes = iter(dados)
    for parte in partes:
        if isinstance(parte, bytes):
            if re.fullmatch(
                rb"(?i)[0-9]+ \((?:UID [0-9]+ )?FLAGS \([^()]*\)(?: UID [0-9]+)?\)", parte
            ):
                continue
            uids = _UID_FETCH.findall(parte)
            if (
                len(uids) == 1
                and uids[0] != uid_pedido
                and re.fullmatch(rb"[0-9]+ \([^\r\n]*\)", parte)
            ):
                continue
        if not isinstance(parte, tuple):
            raise ErroCodigoEmail()
        inicio, literal = parte
        # imaplib entrega cada literal em uma tupla seguida pela cauda do FETCH.
        fim = next(partes, None)
        if not isinstance(fim, bytes) or not re.fullmatch(rb"(?: [^\r\n]*)?\)", fim):
            raise ErroCodigoEmail()
        meta = inicio + b" " + fim
        uids = _UID_FETCH.findall(meta)
        if len(uids) != 1:
            raise ErroCodigoEmail()
        if uids[0] == uid_pedido:
            if resposta is not None:
                raise ErroCodigoEmail()
            resposta = (meta, literal)
    return resposta


def _cabecalho_autentico(caixa: _IMAP, uid: int, depois_de: datetime, config: _Config) -> bool:
    dados = _fetch(
        caixa, uid, "(UID INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM AUTHENTICATION-RESULTS)])"
    )
    if dados is None:
        return False
    meta, literal = dados
    data = re.search(
        rb'(?i)\bINTERNALDATE "([ 0-9]{2}-[a-z]{3}-[0-9]{4} [0-9:]{8} [+-][0-9]{4})"', meta
    )
    if data is None:
        raise ErroCodigoEmail()
    dia, mes, resto = data[1].decode("ascii").split("-", 2)
    recebida = parsedate_to_datetime(f"{dia} {mes} {resto}")
    if recebida < depois_de - _FOLGA_INTERNALDATE or len(literal) > _MAX_CABECALHO:
        return False
    cabecalhos = BytesParser(policy=policy.default).parsebytes(literal, headersonly=True)
    for nome, valor in cabecalhos.raw_items():
        if nome.lower() == "authentication-results":
            if not _autentico(valor, config):
                return False
            break
    else:
        raise ErroCodigoEmail()
    try:
        remetentes = cabecalhos.get_all("From", [])
        if len(remetentes) != 1:
            return False
        de = remetentes[0]
        return (
            isinstance(de, AddressHeader)
            and not getattr(de, "defects", True)
            and len(de.addresses) == 1
            and de.addresses[0].addr_spec == config.remetente
        )
    except Exception:
        return False


def _textos(parte: MIMEPart) -> Iterator[str]:
    if parte.get_content_disposition() == "attachment":
        return
    if parte.get_content_maintype() == "multipart":
        for filha in parte.iter_parts():
            yield from _textos(filha)
    elif parte.get_content_type() == "text/plain":
        texto = parte.get_content()
        if isinstance(texto, str):
            yield texto


def _extrair(literal: bytes, padrao: re.Pattern[str]) -> str:
    mensagem = BytesParser(policy=policy.default).parsebytes(literal)
    codigo = None
    for texto in _textos(mensagem):
        for candidato in padrao.finditer(texto):
            valor = candidato["codigo"] if "codigo" in padrao.groupindex else candidato[0]
            if codigo is not None or not valor:
                raise ErroCodigoEmail()
            codigo = valor
    if codigo is None:
        raise ErroCodigoEmail()
    return codigo


@dataclass(frozen=True)
class MarcaEmail:
    uidnext: int
    uidvalidity: int
    instante: datetime


class LeitorCodigoEmail:
    """Instância por tentativa, com um único prazo para a marcação e a leitura."""

    @_falha_segura
    def __init__(self, caminho: Path, portal: str, prazo: float) -> None:
        self._prazo = prazo
        self._marca: MarcaEmail | None = None
        self._config = _configurar(caminho, portal)

    @contextmanager
    def _caixa(self) -> Iterator[_IMAP]:
        caixa = _IMAP(self._config, self._prazo)
        try:
            caixa.login(_imprimir_argumento(self._config.usuario), self._config.senha)
            if caixa.select("INBOX", readonly=True)[0] != "OK":
                raise ErroCodigoEmail()
            yield caixa
        finally:
            caixa.shutdown()

    @_falha_segura
    def marcar(self) -> MarcaEmail:
        """Executar imediatamente antes do envio do formulário."""
        with self._caixa() as caixa:
            self._marca = MarcaEmail(
                _numero(caixa.response("UIDNEXT")),
                _numero(caixa.response("UIDVALIDITY")),
                datetime.now(UTC).replace(microsecond=0),
            )
            return self._marca

    @_falha_segura
    def ler(self, marca: MarcaEmail) -> str:
        if marca is not self._marca:
            raise ErroCodigoEmail()
        self._marca = None
        with self._caixa() as caixa:
            if _numero(caixa.response("UIDVALIDITY")) != marca.uidvalidity:
                raise ErroCodigoEmail()
            data = marca.instante - timedelta(days=1)
            dia = f"{data.day:02}-{_MESES[data.month - 1]}-{data.year}"
            remetente = _imprimir_argumento(self._config.remetente)
            while True:
                status, dados = caixa.uid(
                    "SEARCH", f"UID {marca.uidnext}:* SINCE {dia} FROM {remetente}"
                )
                if status != "OK" or len(dados) != 1 or dados[0] is None:
                    raise ErroCodigoEmail()
                uids = {_numero(("UID", [uid])) for uid in dados[0].split()}
                autentico = None
                for uid in sorted(uids):
                    if uid < marca.uidnext:
                        continue
                    candidato = _cabecalho_autentico(caixa, uid, marca.instante, self._config)
                    _restante(self._prazo)
                    if candidato:
                        if autentico is not None:
                            raise ErroCodigoEmail()
                        autentico = uid
                if autentico is not None:
                    corpo = _fetch(caixa, autentico, "(UID BODY.PEEK[])")
                    if corpo is None:
                        raise ErroCodigoEmail()
                    codigo = _extrair(corpo[1], self._config.padrao)
                    _restante(self._prazo)
                    return codigo
                sleep(min(1, _restante(self._prazo)))


def ligado() -> bool:
    return os.path.exists(CONFIGURACAO)


class AtendenteCodigo:
    """Lado do pai: atende um filho, uma vez. Desligado, o filho sobe com o stdin fechado.

    O código sai daqui só para o stdin do filho: nunca vai a argumento, ambiente ou arquivo."""

    def __init__(self, portal: str | None, limite: float) -> None:
        self.argumentos: list[str] = []
        self.stdin = subprocess.DEVNULL
        self.fds: tuple[int, ...] = ()
        self._portal = portal
        self._limite = limite
        self._abertos: set[int] = set()
        if portal not in PORTAIS or not ligado():
            return
        self.stdin, self._respostas = os.pipe()
        self._pedidos, pedido = os.pipe()
        self._abertos = {self.stdin, self._respostas, self._pedidos, pedido}
        self.fds = (pedido,)
        self.argumentos = ["--codigo-fd", str(pedido)]

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._fechar(*self._abertos)

    def _fechar(self, *fds: int) -> None:
        for fd in fds:
            self._abertos.discard(fd)
            os.close(fd)

    def _pedido(self) -> bytes:
        """Vazio quando o filho saiu ou o limite passou."""
        espera = max(0.0, self._limite - monotonic())
        prontos, _, _ = select.select(
            [self._pedidos], [], [], None if math.isinf(espera) else espera
        )
        return os.read(self._pedidos, 1) if prontos else b""

    def _responder(self, texto: str) -> None:
        with suppress(BrokenPipeError):  # o filho saiu
            os.write(self._respostas, f"{texto}\n".encode("ascii"))

    def atender(self) -> None:
        """Chamar logo depois de abrir o filho; volta quando ele não precisa mais do leitor."""
        if not self._abertos or self._portal is None:
            return
        self._fechar(self.stdin, *self.fds)  # as pontas do filho: sem elas o fim dele aparece
        leitor: LeitorCodigoEmail | None = None
        marca: MarcaEmail | None = None
        try:
            while pedido := self._pedido():
                codigo = ""
                with suppress(ErroCodigoEmail):
                    if pedido == _MARCAR and leitor is None:
                        prazo = min(monotonic() + TETO_S, self._limite)
                        leitor = LeitorCodigoEmail(CONFIGURACAO, self._portal, prazo)
                        marca = leitor.marcar()
                    elif pedido == _LER and leitor is not None and marca is not None:
                        lido = leitor.ler(marca)
                        codigo = lido if _CODIGO_DIGITAVEL.fullmatch(lido) else ""
                self._responder(codigo)
                if pedido != _MARCAR:
                    return
        finally:
            self._fechar(*self._abertos)  # solta o filho que ainda espera resposta


class CanalCodigo:
    """Lado do filho. Resposta vazia é falha: quem chama para com login_codigo."""

    def __init__(self, pedidos: int) -> None:
        os.set_inheritable(pedidos, False)
        self._pedidos = pedidos
        # Um processo que o navegador abra não pode herdar o stdin e consumir o código.
        self._respostas = os.fdopen(os.dup(0), "rb")
        nulo = os.open(os.devnull, os.O_RDONLY)
        os.dup2(nulo, 0)
        os.close(nulo)

    def _pedir(self, pedido: bytes) -> str:
        try:
            os.write(self._pedidos, pedido)
            return self._respostas.readline(64).decode("ascii").removesuffix("\n")
        except (OSError, ValueError):
            return ""

    def marcar(self) -> None:
        """Imediatamente antes do envio do login. Sem marca, só a leitura falha."""
        self._pedir(_MARCAR)

    def ler(self) -> str:
        return self._pedir(_LER)


# O canal deste processo, se ele for um filho com login reservado e o leitor estiver ligado.
canal: CanalCodigo | None = None


def abrir_canal(pedidos: int | None) -> None:
    global canal
    canal = None if pedidos is None else CanalCodigo(pedidos)
