"""Exercita os protocolos do transporte MAPFRE com servidores em memória."""

import imaplib
import smtplib
import ssl
from dataclasses import dataclass, field
from email import message_from_bytes

import pytest

from app.robos.transporte import (
    TransporteDesligado,
    TransporteErro,
    TransporteFalso,
    TransporteSmtp,
    transporte_do_ambiente,
)

type RespostaImap[T] = tuple[str, list[T]]

USUARIO = "suporte@example.invalid"
SENHA = "senha-ficticia"
MID = "<execucao@example.invalid>"
RASCUNHOS = '"Caixa de rascunhos"'
ENVIADOS = '"Itens enviados"'
EML = (
    f"From: Suporte <{USUARIO}>\r\n"
    "To: destino@example.invalid\r\n"
    "Cc: copia@example.invalid\r\n"
    f"Message-ID: {MID}\r\n"
    "\r\nCorpo ficticio\r\n"
).encode()


@dataclass
class CaixaFalsa:
    pastas: dict[str, dict[bytes, tuple[str, bytes]]] = field(
        default_factory=lambda: {RASCUNHOS: {}, ENVIADOS: {}}
    )
    enviados: list[bytes] = field(default_factory=list)
    especial: bool = True
    uidplus: bool = True
    login_rejeitado: str = ""
    erro_smtp: Exception | None = None
    codigo_recusa_cc: int = 0
    busca_falha: bool = False
    busca_sem_cabecalho: bool = False  # como a GoDaddy: SEARCH HEADER responde OK e vazio
    timeout_rascunho: bool = False
    falha_copia: bool = False
    smtp_aceitou_antes_do_timeout: bool = False


@pytest.fixture
def servidor(monkeypatch: pytest.MonkeyPatch) -> CaixaFalsa:
    dados = CaixaFalsa()

    class ImapFalso:
        def __init__(
            self, host: str, porta: int, *, ssl_context: ssl.SSLContext, timeout: float
        ) -> None:
            assert (host, porta, timeout) == ("imap.secureserver.net", 993, 30)
            assert ssl_context.check_hostname and ssl_context.verify_mode == ssl.CERT_REQUIRED
            self.capabilities = ("IMAP4REV1",)
            self.autenticado = False
            self.pasta = ""
            self.readonly = False

        def login(self, usuario: str, senha: str) -> RespostaImap[bytes]:
            assert (usuario, senha) == (f'"{USUARIO}"', SENHA)
            if dados.login_rejeitado == "imap":
                raise imaplib.IMAP4.error("credencial recusada")
            self.autenticado = True
            return "OK", [b"LOGIN"]

        def capability(self) -> RespostaImap[bytes]:
            return "OK", [
                b"IMAP4rev1 UIDPLUS" if self.autenticado and dados.uidplus else b"IMAP4rev1"
            ]

        def logout(self) -> None:
            pass

        def list(self) -> RespostaImap[bytes]:
            if not dados.especial:
                return "OK", [b'() "/" Drafts', b'() "/" Sent']
            return "OK", [
                rb'(\HasNoChildren \Drafts) "/" ' + RASCUNHOS.encode(),
                rb'(\Sent) "/" ' + ENVIADOS.encode(),
            ]

        def append(self, pasta: str, flags: str, data: None, eml: bytes) -> RespostaImap[bytes]:
            if flags == r"(\Draft)" and dados.timeout_rascunho:
                raise TimeoutError("timeout IMAP")
            if flags == r"(\Seen)" and dados.falha_copia:
                return "NO", [b"APPEND"]
            mensagens = dados.pastas[pasta]
            mensagens[str(len(mensagens) + 1).encode()] = flags, eml
            return "OK", [b"APPEND"]

        def select(self, pasta: str, readonly: bool = False) -> RespostaImap[bytes]:
            self.pasta = pasta
            self.readonly = readonly
            return "OK", [str(len(dados.pastas[pasta])).encode()]

        def uid(self, comando: str, *args: str) -> RespostaImap[object]:
            mensagens = dados.pastas[self.pasta]
            if comando == "SEARCH":
                if dados.busca_falha:
                    raise TimeoutError("timeout IMAP")
                if args == ("UNDELETED",):
                    return "OK", [
                        b" ".join(u for u, (f, _) in mensagens.items() if r"\Deleted" not in f)
                    ]
                assert args[:3] == ("UNDELETED", "HEADER", "Message-ID")
                if dados.busca_sem_cabecalho:
                    return "OK", [b""]
                return "OK", [
                    b" ".join(
                        uid
                        for uid, (flags, eml) in mensagens.items()
                        if r"\Deleted" not in flags
                        and args[3] == f'"{message_from_bytes(eml)["Message-ID"]}"'
                    )
                ]
            uid = args[0].encode()
            if comando == "FETCH":
                if args[1:] == ("(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])",):
                    linhas = mensagens[uid][1].split(b"\r\n")
                    mid = next(x for x in linhas if x.startswith(b"Message-ID:"))
                    return "OK", [(b"1 (BODY[] {1}", mid + b"\r\n\r\n"), b")"]
                assert args[1:] == ("(BODY.PEEK[])",)
                return "OK", [(b"1 (BODY[] {1}", mensagens[uid][1]), b")"]
            assert not self.readonly
            if comando == "STORE":
                assert args[1:] == ("+FLAGS.SILENT", r"(\Deleted)")
                for item in uid.split(b","):
                    mensagens[item] = r"(\Deleted)", mensagens[item][1]
                return "OK", []
            assert comando == "EXPUNGE" and self.autenticado and dados.uidplus
            for item in uid.split(b","):
                assert mensagens[item][0] == r"(\Deleted)"
                del mensagens[item]
            return "OK", []

    class SmtpFalso:
        def __init__(
            self, host: str, porta: int, *, context: ssl.SSLContext, timeout: float
        ) -> None:
            assert (host, porta, timeout) == ("smtpout.secureserver.net", 465, 30)
            assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
            self.autenticado = False

        def login(self, usuario: str, senha: str) -> None:
            assert (usuario, senha) == (USUARIO, SENHA)
            if dados.login_rejeitado == "smtp":
                raise smtplib.SMTPAuthenticationError(535, b"credencial recusada")
            self.autenticado = True

        def has_extn(self, extensao: str) -> bool:
            return extensao == "size"

        def mail(self, remetente: str, opcoes: list[str]) -> tuple[int, bytes]:
            assert self.autenticado
            assert remetente == USUARIO
            assert opcoes == [f"size={len(EML)}"]
            self.destinos: list[str] = []
            return 250, b"MAIL"

        def rcpt(self, destino: str) -> tuple[int, bytes]:
            self.destinos.append(destino)
            if destino == "copia@example.invalid" and dados.codigo_recusa_cc:
                return dados.codigo_recusa_cc, b"RCPT recusado"
            return 250, b"RCPT"

        def data(self, eml: bytes) -> tuple[int, bytes]:
            assert self.destinos == ["destino@example.invalid", "copia@example.invalid"]
            if dados.erro_smtp is None or dados.smtp_aceitou_antes_do_timeout:
                dados.enviados.append(eml)
            if dados.erro_smtp:
                raise dados.erro_smtp
            return 250, b"DATA"

        def close(self) -> None:
            pass

    monkeypatch.setattr(imaplib, "IMAP4_SSL", ImapFalso)
    monkeypatch.setattr(smtplib, "SMTP_SSL", SmtpFalso)
    return dados


@pytest.mark.parametrize("especial", [True, False])
def test_envio_persiste_rascunho_e_copia(servidor: CaixaFalsa, especial: bool) -> None:
    servidor.especial = especial
    rascunhos, enviados = RASCUNHOS, ENVIADOS
    if not especial:
        rascunhos, enviados = "Drafts", "Sent"
        servidor.pastas = {rascunhos: {}, enviados: {}}
    transporte = TransporteSmtp(USUARIO, SENHA)
    transporte.autenticar()
    assert transporte.buscar_enviado(MID) is None
    assert transporte.criar_rascunho(EML) == MID
    assert list(servidor.pastas[rascunhos].values()) == [(r"(\Draft)", EML)]
    assert servidor.enviados == []
    TransporteSmtp(USUARIO, SENHA).enviar_rascunho(MID)
    assert servidor.enviados == [EML]
    assert servidor.pastas[rascunhos] == {}
    assert list(servidor.pastas[enviados].values()) == [(r"(\Seen)", EML)]
    assert transporte.buscar_enviado(MID) is True
    servidor.busca_falha = True
    assert transporte.buscar_enviado(MID) is None


def test_envio_quando_o_servidor_nao_busca_por_cabecalho(servidor: CaixaFalsa) -> None:
    servidor.busca_sem_cabecalho = True
    outra = EML.replace(MID.encode(), b"<outra@example.invalid>")
    servidor.pastas[RASCUNHOS][b"1"] = r"(\Draft)", outra
    transporte = TransporteSmtp(USUARIO, SENHA)
    transporte.enviar_rascunho(transporte.criar_rascunho(EML))
    assert servidor.enviados == [EML]
    assert list(servidor.pastas[RASCUNHOS].values()) == [(r"(\Draft)", outra)]
    servidor.pastas[ENVIADOS][b"10"] = "", EML.replace(MID.encode(), "<não@ascii>".encode())
    assert transporte.buscar_enviado(MID) is True
    assert transporte.buscar_enviado("<nunca@example.invalid>") is None


@pytest.mark.parametrize("protocolo", ["smtp", "imap"])
def test_login_recusado(servidor: CaixaFalsa, protocolo: str) -> None:
    servidor.login_rejeitado = protocolo
    with pytest.raises(TransporteErro, match="transporte_auth"):
        TransporteSmtp(USUARIO, SENHA).autenticar()


@pytest.mark.parametrize(
    ("erro", "motivo"),
    [
        (smtplib.SMTPDataError(450, b"temporario"), "transporte_fora"),
        (smtplib.SMTPDataError(552, b"tamanho"), "transporte_recusou"),
        (TimeoutError("timeout SMTP"), "transporte_fora"),
    ],
)
def test_erro_no_envio(servidor: CaixaFalsa, erro: Exception, motivo: str) -> None:
    servidor.erro_smtp = erro
    transporte = TransporteSmtp(USUARIO, SENHA)
    assert transporte.criar_rascunho(EML) == MID
    with pytest.raises(TransporteErro, match=motivo):
        transporte.enviar_rascunho(MID)
    assert servidor.enviados == []
    assert servidor.pastas[RASCUNHOS]
    assert not servidor.pastas[ENVIADOS]


@pytest.mark.parametrize(
    ("codigo", "motivo"), [(450, "transporte_fora"), (550, "transporte_recusou")]
)
def test_recusa_de_cc_antes_de_data(servidor: CaixaFalsa, codigo: int, motivo: str) -> None:
    servidor.codigo_recusa_cc = codigo
    transporte = TransporteSmtp(USUARIO, SENHA)
    transporte.criar_rascunho(EML)
    with pytest.raises(TransporteErro, match=motivo):
        transporte.enviar_rascunho(MID)
    assert servidor.enviados == []
    assert not servidor.pastas[ENVIADOS]
    assert servidor.pastas[RASCUNHOS]


def test_timeout_apos_aceite_sem_resposta(servidor: CaixaFalsa) -> None:
    servidor.smtp_aceitou_antes_do_timeout = True
    servidor.erro_smtp = TimeoutError("timeout SMTP")
    transporte = TransporteSmtp(USUARIO, SENHA)
    transporte.criar_rascunho(EML)
    with pytest.raises(TransporteErro, match="transporte_fora"):
        transporte.enviar_rascunho(MID)
    assert servidor.enviados == [EML]
    assert transporte.buscar_enviado(MID) is None


def test_timeout_no_rascunho(servidor: CaixaFalsa) -> None:
    servidor.timeout_rascunho = True
    with pytest.raises(TransporteErro, match="transporte_fora"):
        TransporteSmtp(USUARIO, SENHA).criar_rascunho(EML)


def test_falha_so_na_copia(servidor: CaixaFalsa, caplog: pytest.LogCaptureFixture) -> None:
    servidor.falha_copia = True
    transporte = TransporteSmtp(USUARIO, SENHA)
    transporte.criar_rascunho(EML)
    transporte.enviar_rascunho(MID)
    assert servidor.enviados == [EML]
    assert not servidor.pastas[RASCUNHOS]
    assert transporte.buscar_enviado(MID) is None
    assert "falha ao copiar mensagem para Enviados" in caplog.text
    for dado in (USUARIO, SENHA, MID, "destino@", "Corpo ficticio"):
        assert dado not in caplog.text


def test_recusa_remetente_diferente(servidor: CaixaFalsa) -> None:
    transporte = TransporteSmtp(USUARIO, SENHA)
    eml = EML.replace(USUARIO.encode(), b"outra@example.invalid")
    with pytest.raises(TransporteErro, match="transporte_recusou"):
        transporte.criar_rascunho(eml)
    assert not servidor.pastas[RASCUNHOS]
    servidor.pastas[RASCUNHOS][b"1"] = r"(\Draft)", eml
    with pytest.raises(TransporteErro, match="transporte_recusou"):
        transporte.enviar_rascunho(MID)
    assert servidor.enviados == []


def test_apagar_rascunho_e_idempotente(servidor: CaixaFalsa) -> None:
    transporte = TransporteSmtp(USUARIO, SENHA)
    transporte.criar_rascunho(EML)
    transporte.apagar_rascunho(MID)
    transporte.apagar_rascunho(MID)
    assert not servidor.pastas[RASCUNHOS]
    assert servidor.enviados == []


def test_apagar_sem_uidplus_marca_apenas_o_rascunho(servidor: CaixaFalsa) -> None:
    servidor.uidplus = False
    transporte = TransporteSmtp(USUARIO, SENHA)
    mensagens = servidor.pastas[RASCUNHOS]
    outro = EML.replace(MID.encode(), b"<outro@example.invalid>")
    mensagens[b"1"] = r"(\Deleted)", outro
    mensagens[b"2"] = r"(\Draft)", EML
    transporte.apagar_rascunho(MID)
    assert mensagens == {b"1": (r"(\Deleted)", outro), b"2": (r"(\Deleted)", EML)}


def test_transporte_do_ambiente(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MAPFRE_TRANSPORTE", raising=False)
    assert isinstance(transporte_do_ambiente("test"), TransporteFalso)
    assert isinstance(transporte_do_ambiente("production"), TransporteDesligado)
    monkeypatch.setenv("MAPFRE_TRANSPORTE", "smtp")
    monkeypatch.setenv("MAPFRE_SMTP_USUARIO", USUARIO)
    monkeypatch.setenv("MAPFRE_SMTP_SENHA", SENHA)
    monkeypatch.setenv("MAPFRE_ENVIO_REAL", "0")
    assert isinstance(transporte_do_ambiente("production"), TransporteDesligado)
    monkeypatch.setenv("MAPFRE_ENVIO_REAL", "1")
    assert isinstance(transporte_do_ambiente("test"), TransporteDesligado)
    monkeypatch.setenv("MAPFRE_SMTP_HOST", "smtp.example.invalid")
    monkeypatch.setenv("MAPFRE_IMAP_HOST", "imap.example.invalid")
    monkeypatch.setenv("MAPFRE_SMTP_PORTA", "1465")
    monkeypatch.setenv("MAPFRE_IMAP_PORTA", "1993")
    assert transporte_do_ambiente("production") == TransporteSmtp(
        USUARIO, SENHA, "smtp.example.invalid", 1465, "imap.example.invalid", 1993
    )
    monkeypatch.delenv("MAPFRE_SMTP_SENHA")
    assert isinstance(transporte_do_ambiente("production"), TransporteDesligado)


SENHA_ACENTUADA = "senha-ação-ficticia"


@pytest.mark.parametrize("protocolo", ["imap", "smtp"])
def test_senha_nao_ascii_vira_motivo_sem_vazar_a_senha(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, protocolo: str
) -> None:
    class ImapComSenhaAscii:
        def __init__(self, *args: object, **kwargs: object) -> None:
            self.capabilities: tuple[str, ...] = ()

        def login(self, usuario: str, senha: str) -> RespostaImap[bytes]:
            senha.encode("ascii")  # imaplib faz isso e levanta UnicodeEncodeError
            return "OK", [b"LOGIN"]

        def logout(self) -> None:
            pass

    class SmtpComSenhaAscii:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def login(self, usuario: str, senha: str) -> None:
            senha.encode("ascii")  # smtplib faz isso e levanta UnicodeEncodeError

        def close(self) -> None:
            pass

    monkeypatch.setattr(imaplib, "IMAP4_SSL", ImapComSenhaAscii)
    monkeypatch.setattr(smtplib, "SMTP_SSL", SmtpComSenhaAscii)
    caplog.set_level("DEBUG")
    transporte = TransporteSmtp(USUARIO, SENHA_ACENTUADA)
    with pytest.raises(TransporteErro) as info:
        if protocolo == "imap":
            with transporte._imap():
                pass
        else:
            with transporte._smtp():
                pass
    assert info.value.motivo == "transporte_senha_nao_ascii"
    # a senha não aparece no erro, nem em nenhuma exceção encadeada, nem no log
    encadeado: BaseException | None = info.value
    while encadeado is not None:
        assert SENHA_ACENTUADA not in repr(encadeado)
        assert SENHA_ACENTUADA not in str(encadeado)
        encadeado = encadeado.__context__ or encadeado.__cause__
    assert SENHA_ACENTUADA not in caplog.text
    assert info.value.__suppress_context__ is True or info.value.__context__ is None
    # o canário grava o motivo, que precisa ter texto no catálogo
    from app.robos.catalogo import CATALOGO

    assert f"mapfre.{info.value.motivo}" in CATALOGO
