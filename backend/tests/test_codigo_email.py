import json
import os
import re
import socket
import socketserver
import ssl
import subprocess
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from email.message import Message
from email.parser import BytesParser
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from types import SimpleNamespace
from typing import Self

import pytest

from app.cadastros import codigo_email
from app.cadastros.codigo_email import ErroCodigoEmail, LeitorCodigoEmail

REMETENTE = "portal@seguradora.example"
AUTH = "mx.example; dmarc=pass header.from=seguradora.example"
SENHA = "senha-ficticia-de-aplicativo"


class Caixa(socketserver.ThreadingTCPServer):
    daemon_threads = True
    messages: dict[int, tuple[str, tuple[str, ...], str, bool]]
    commands: list[str]
    tls: ssl.SSLContext
    modo: str = ""
    datas: dict[int, datetime]


class IMAP(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        assert isinstance(self.server, Caixa)
        caixa = self.server
        if caixa.modo == "tls_travado":
            sleep(1)
            return
        with caixa.tls.wrap_socket(self.request, server_side=True) as conn:
            self.serve(conn, caixa)

    def serve(self, conn: ssl.SSLSocket, caixa: Caixa) -> None:
        conn.sendall(b"* OK caixa simulada\r\n")
        with conn.makefile("rb") as entrada:
            for linha in entrada:
                tag, comando = linha.decode("ascii").strip().split(" ", 1)
                caixa.commands.append("LOGIN" if comando.startswith("LOGIN ") else comando)
                resposta = b""
                status = "OK"
                if comando == "CAPABILITY":
                    resposta = b"* CAPABILITY IMAP4rev1\r\n"
                elif comando.startswith("LOGIN "):
                    pass
                elif comando == "EXAMINE INBOX":
                    resposta = b"* 5 EXISTS\r\n* OK [UIDVALIDITY 7]\r\n* OK [UIDNEXT 20]\r\n"
                elif comando.startswith("UID SEARCH "):
                    if caixa.modo == "search_falhou":
                        status = "NO"
                    elif caixa.modo == "search_lento":
                        for byte in b"* SEARCH 20\r\n":
                            sleep(0.05)
                            conn.sendall(bytes([byte]))
                    else:
                        uids = sorted(caixa.messages)
                        if caixa.datas:
                            desde = datetime.strptime(comando.split()[5], "%d-%b-%Y").date()
                            uids = [uid for uid in uids if caixa.datas[uid].date() >= desde]
                        uids_texto = " ".join(map(str, uids))
                        resposta = f"* SEARCH {uids_texto}\r\n".encode()
                elif busca := re.fullmatch(r"UID FETCH (\d+) \((.*)\)", comando):
                    uid = int(busca[1])
                    remetente, autenticacoes, corpo, antigo = caixa.messages[uid]
                    if busca[2].startswith("UID INTERNALDATE BODY.PEEK[HEADER.FIELDS"):
                        cabecalhos = f"From: {remetente}\r\n"
                        cabecalhos += "".join(
                            f"Authentication-Results: {a}\r\n" for a in autenticacoes
                        )
                        dados = (cabecalhos + "\r\n").encode()
                        data = datetime.now(UTC) - (timedelta(days=1) if antigo else timedelta())
                        data = caixa.datas.get(uid, data)
                        data_imap = data.strftime("%d-%b-%Y %H:%M:%S %z")
                        campos = (
                            f'UID {uid} INTERNALDATE "{data_imap}" '
                            "BODY[HEADER.FIELDS (FROM AUTHENTICATION-RESULTS)]"
                        )
                    elif busca[2] == "UID BODY.PEEK[]":
                        tipo = "text/html" if caixa.modo == "so_html" else "text/plain"
                        dados = f"Content-Type: {tipo}; charset=utf-8\r\n\r\n{corpo}".encode()
                        campos = f"UID {uid} BODY[]"
                    else:
                        raise AssertionError(comando)
                    resposta = (
                        f"* 1 FETCH ({campos} {{{len(dados)}}}\r\n".encode() + dados + b")\r\n"
                    )
                    if caixa.modo == "fetch_nao_solicitado":
                        resposta = (
                            b"* 2 FETCH (FLAGS ())\r\n"
                            b"* 3 FETCH (BODY[] {3}\r\nabc UID 99)\r\n"
                            b"* 4 FETCH (UID 98 RFC822.SIZE 8)\r\n"
                            + resposta
                            + f"* 1 FETCH (UID {uid} FLAGS ())\r\n".encode()
                        )
                    elif caixa.modo == "fetch_duplicado":
                        resposta *= 2
                else:
                    raise AssertionError(comando)
                conn.sendall(resposta + f"{tag} {status} resposta simulada\r\n".encode())


@pytest.fixture(scope="module")
def tls(tmp_path_factory: pytest.TempPathFactory) -> tuple[ssl.SSLContext, ssl.SSLContext]:
    pasta = tmp_path_factory.mktemp("tls")
    chave, cert = pasta / "chave.pem", pasta / "cert.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(chave),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
    )
    servidor = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    servidor.load_cert_chain(cert, chave)
    cliente = ssl.create_default_context(cafile=str(cert))
    return servidor, cliente


@pytest.fixture
def caixa(tls: tuple[ssl.SSLContext, ssl.SSLContext]) -> Iterator[Caixa]:
    with Caixa(("127.0.0.1", 0), IMAP) as servidor:
        servidor.tls = tls[0]
        servidor.messages = {}
        servidor.datas = {}
        servidor.commands = []
        thread = Thread(target=servidor.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield servidor
        finally:
            servidor.shutdown()
            thread.join()


@pytest.fixture
def config(
    tmp_path: Path,
    caixa: Caixa,
    tls: tuple[ssl.SSLContext, ssl.SSLContext],
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    monkeypatch.setattr(ssl, "create_default_context", lambda: tls[1])
    caminho = tmp_path / "imap.json"
    caminho.write_text(
        json.dumps(
            {
                "servidor": "127.0.0.1",
                "porta": caixa.server_address[1],
                "usuario": "caixa@example",
                "senha": SENHA,
                "authserv_id": "mx.example",
                "portais": {
                    "teste": {"remetente": REMETENTE, "padrao": r"Código: (?P<codigo>\d{6})"}
                },
            }
        )
    )
    caminho.chmod(0o600)
    return caminho


def mensagem(
    auth: tuple[str, ...] = (AUTH,),
    corpo: str = "Código: 123456",
    remetente: str = REMETENTE,
    antigo: bool = False,
) -> tuple[str, tuple[str, ...], str, bool]:
    return remetente, auth, corpo, antigo


def test_filtra_e_so_leitura(caixa: Caixa, config: Path) -> None:
    caixa.messages = {
        19: mensagem(),
        20: mensagem(remetente="outro@example"),
        21: mensagem(antigo=True),
        22: mensagem(("mx.example; dmarc=fail", AUTH)),
        23: mensagem((AUTH, "forjado.example; dmarc=pass")),
    }
    leitor = LeitorCodigoEmail(config, "teste", monotonic() + 3)
    marca = leitor.marcar()
    assert caixa.commands[-1] == "EXAMINE INBOX"
    assert leitor.ler(marca) == "123456"
    assert [" ".join(cmd.split()[:2]) for cmd in caixa.commands] == [
        "CAPABILITY",
        "LOGIN",
        "EXAMINE INBOX",
        "CAPABILITY",
        "LOGIN",
        "EXAMINE INBOX",
        "UID SEARCH",
        "UID FETCH",
        "UID FETCH",
        "UID FETCH",
        "UID FETCH",
        "UID FETCH",
    ]
    assert "UID 20:* SINCE" in caixa.commands[6]
    assert all("BODY.PEEK[HEADER.FIELDS" in cmd for cmd in caixa.commands[7:11])
    assert caixa.commands[-1] == "UID FETCH 23 (UID BODY.PEEK[])"


@pytest.mark.parametrize(
    ("auth", "aceita"),
    [
        (("outro.example; dmarc=pass", AUTH), False),
        (("mx.example; dkim=pass header.d=seguradora.example",), True),
        (("mx.example; dkim=pass header.d=outra.example",), False),
        (("mx.example; dmarc=fail (foo; dmarc=pass)",), False),
        (('mx.example; dmarc=fail reason="foo; dmarc=pass"',), False),
    ],
)
def test_autenticacao(caixa: Caixa, config: Path, auth: tuple[str, ...], aceita: bool) -> None:
    # Um segundo e-mail autêntico encerraria a execução antes de baixar corpos.
    caixa.messages = {20: mensagem(auth), 21: mensagem()}
    leitor = LeitorCodigoEmail(config, "teste", monotonic() + 3)
    marca = leitor.marcar()
    if aceita:
        with pytest.raises(ErroCodigoEmail, match="^login_codigo$"):
            leitor.ler(marca)
        assert not any("BODY.PEEK[]" in cmd for cmd in caixa.commands)
    else:
        assert leitor.ler(marca) == "123456"
        assert caixa.commands[-1].startswith("UID FETCH 21 ")


@pytest.mark.parametrize(
    ("mensagens", "modo"),
    [
        ({20: mensagem((), remetente="outro@example"), 21: mensagem()}, ""),
        ({20: mensagem(), 21: mensagem()}, ""),
        ({20: mensagem()}, "search_falhou"),
        ({20: mensagem(corpo="sem código")}, ""),
        ({20: mensagem()}, "so_html"),
        ({20: mensagem(corpo="Código: 123456 e Código: 123456")}, ""),
    ],
)
def test_recusa(
    caixa: Caixa,
    config: Path,
    mensagens: dict[int, tuple[str, tuple[str, ...], str, bool]],
    modo: str,
) -> None:
    caixa.messages = mensagens
    caixa.modo = modo
    leitor = LeitorCodigoEmail(config, "teste", monotonic() + 3)
    with pytest.raises(ErroCodigoEmail, match="^login_codigo$") as erro:
        leitor.ler(leitor.marcar())
    assert erro.value.__context__ is None
    assert SENHA not in repr(leitor)


@pytest.mark.parametrize("modo", ["tls_travado", "search_lento", "dns_travado"])
def test_prazo_unico(
    caixa: Caixa, config: Path, modo: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    caixa.modo = modo
    if modo == "dns_travado":

        def resolver(*args: object, **kwargs: object) -> None:
            sleep(1)

        monkeypatch.setattr(socket, "getaddrinfo", resolver)
    inicio = monotonic()
    leitor = LeitorCodigoEmail(config, "teste", inicio + 0.25)
    with pytest.raises(ErroCodigoEmail, match="^login_codigo$"):
        leitor.ler(leitor.marcar())
    assert 0.20 <= monotonic() - inicio < 0.60


@pytest.mark.parametrize("modo", [0o640, 0o700, 0o1600])
def test_permissao_do_arquivo(config: Path, modo: int) -> None:
    config.chmod(modo)
    with pytest.raises(ErroCodigoEmail, match="^login_codigo$"):
        LeitorCodigoEmail(config, "teste", monotonic() + 3)


def test_recusa_outro_dono(config: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fstat = os.fstat

    def outro_dono(fd: int) -> SimpleNamespace:
        info = fstat(fd)
        return SimpleNamespace(st_mode=info.st_mode, st_uid=os.geteuid() + 1)

    with monkeypatch.context() as contexto:
        contexto.setattr(os, "fstat", outro_dono)
        with pytest.raises(ErroCodigoEmail, match="^login_codigo$"):
            LeitorCodigoEmail(config, "teste", monotonic() + 3)


@pytest.mark.parametrize("sufixo", [', "', ", a@["])
@pytest.mark.parametrize("auth", [(AUTH,), ("mx.example; dmarc=fail",)])
def test_from_malformado(caixa: Caixa, config: Path, sufixo: str, auth: tuple[str, ...]) -> None:
    caixa.messages = {20: mensagem(auth, remetente=REMETENTE + sufixo), 21: mensagem()}
    leitor = LeitorCodigoEmail(config, "teste", monotonic() + 3)
    assert leitor.ler(leitor.marcar()) == "123456"
    assert caixa.commands[-1] == "UID FETCH 21 (UID BODY.PEEK[])"


def test_cabecalho_grande(caixa: Caixa, config: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    caixa.messages = {
        20: mensagem(remetente=REMETENTE + ", " + "a" * (140 * 1024)),
        21: mensagem(),
    }
    parsebytes = BytesParser.parsebytes

    def conferir_tamanho(parser: BytesParser, literal: bytes, headersonly: bool = False) -> Message:
        assert len(literal) <= 64 * 1024
        return parsebytes(parser, literal, headersonly)

    monkeypatch.setattr(BytesParser, "parsebytes", conferir_tamanho)
    leitor = LeitorCodigoEmail(config, "teste", monotonic() + 3)
    assert leitor.ler(leitor.marcar()) == "123456"
    assert caixa.commands[-1] == "UID FETCH 21 (UID BODY.PEEK[])"


@pytest.fixture
def agora(monkeypatch: pytest.MonkeyPatch) -> datetime:
    class Relogio(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            assert tz is UTC
            return cls(2026, 1, 1, 1, tzinfo=tz)

    monkeypatch.setattr(codigo_email, "datetime", Relogio)
    return Relogio.now(UTC)


def test_since_no_fuso_do_servidor(caixa: Caixa, config: Path, agora: datetime) -> None:
    caixa.messages = {20: mensagem()}
    caixa.datas = {20: agora.astimezone(timezone(timedelta(hours=-3)))}
    leitor = LeitorCodigoEmail(config, "teste", monotonic() + 3)
    assert leitor.ler(leitor.marcar()) == "123456"
    assert "SINCE 31-Dec-2025" in caixa.commands[6]


@pytest.mark.parametrize("modo", ["fetch_nao_solicitado", "fetch_duplicado"])
def test_fetch_escolhe_uid_e_recusa_corpo_duplicado(caixa: Caixa, config: Path, modo: str) -> None:
    caixa.messages = {20: mensagem()}
    caixa.modo = modo
    leitor = LeitorCodigoEmail(config, "teste", monotonic() + 3)
    marca = leitor.marcar()
    if modo == "fetch_duplicado":
        with pytest.raises(ErroCodigoEmail, match="^login_codigo$"):
            leitor.ler(marca)
        assert not any("BODY.PEEK[]" in cmd for cmd in caixa.commands)
    else:
        assert leitor.ler(marca) == "123456"


def test_folga_do_internaldate_preserva_uidnext(
    caixa: Caixa, config: Path, agora: datetime
) -> None:
    caixa.messages = {19: mensagem(), 20: mensagem(), 21: mensagem()}
    caixa.datas = {
        19: agora,
        20: agora - timedelta(minutes=5, seconds=1),
        21: agora - timedelta(minutes=5),
    }
    leitor = LeitorCodigoEmail(config, "teste", monotonic() + 3)
    assert leitor.ler(leitor.marcar()) == "123456"
    assert not any(cmd.startswith("UID FETCH 19 ") for cmd in caixa.commands)
    assert caixa.commands[-1] == "UID FETCH 21 (UID BODY.PEEK[])"


def test_prazo_conferido_entre_candidatos(
    caixa: Caixa, config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    caixa.messages = {20: mensagem(("mx.example; dmarc=fail",)), 21: mensagem()}
    prazo = monotonic() + 3
    verificar_cabecalho = codigo_email._cabecalho_autentico

    verificados: list[int] = []

    def verificar_e_expirar(
        imap: codigo_email._IMAP, uid: int, depois_de: datetime, cfg: codigo_email._Config
    ) -> bool:
        verificados.append(uid)
        resultado = verificar_cabecalho(imap, uid, depois_de, cfg)
        monkeypatch.setattr(codigo_email, "monotonic", lambda: prazo)
        return resultado

    monkeypatch.setattr(codigo_email, "_cabecalho_autentico", verificar_e_expirar)
    leitor = LeitorCodigoEmail(config, "teste", prazo)
    marca = leitor.marcar()
    with pytest.raises(ErroCodigoEmail, match="^login_codigo$"):
        leitor.ler(marca)
    assert verificados == [20]
