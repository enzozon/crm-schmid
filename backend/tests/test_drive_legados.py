import asyncio
import time
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from google.oauth2.service_account import Credentials
from playwright.async_api import APIRequestContext
from playwright.async_api import Error as PlaywrightError
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.cadastros import drive_legados as drive
from app.cli import main
from app.publico import documentos as docs
from tests.test_cadastro_db import Cad, _alembic, criar, dados, erro_chamar, sqlstate
from tests.test_cadastro_db import cad as cad
from tests.test_robo_migracoes import _estado

PDF = b"%PDF-1.4\n% ficticio\n%%EOF\n"
URL = "https://drive.google.com/open?id="


@dataclass
class DriveFalso:
    arquivos: dict[str, bytes | str]
    chamadas: list[str] = field(default_factory=list)

    def baixar(self, arquivo: str) -> bytes:
        self.chamadas.append(arquivo)
        corpo = self.arquivos[arquivo]
        if isinstance(corpo, str):
            raise drive.FalhaDrive(corpo)
        return corpo


def pedido_legado(
    owner: Engine,
    publico: Engine,
    links: list[tuple[str, str]],
) -> UUID:
    protocolo = criar(publico, dados(seguradoras=("excelsior",)))
    with owner.begin() as conn:
        pedido = conn.execute(
            text("SELECT id, tenant_id FROM pedidos_cadastro WHERE protocolo = :p"),
            {"p": protocolo},
        ).one()
        for tipo, url in links:
            conn.execute(
                text("""
                    INSERT INTO pedido_documentos_legados (tenant_id, pedido_id, tipo, url)
                    VALUES (:t, :p, :tipo, :url)
                """),
                {"t": pedido.tenant_id, "p": pedido.id, "tipo": tipo, "url": url},
            )
    pedido_id: UUID = pedido.id
    return pedido_id


def baixar(owner: Engine, pedido: UUID, cliente: drive.ClienteDrive) -> dict[str, Any]:
    with Session(owner) as db:
        return asdict(drive.baixar_pedido(db, pedido, cliente))


def test_drive_legados_armazenamento_deduplicacao_e_fk(
    cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
) -> None:
    pedido = pedido_legado(
        owner_engine,
        publico_engine,
        [
            ("documento_socios", URL + "pdf"),
            ("documento_socios", "https://docs.google.com/document/d/pdf/edit"),
            ("documento_socios", URL + "copia"),
        ],
    )
    falso = DriveFalso({"pdf": PDF, "copia": PDF})
    assert baixar(owner_engine, pedido, falso) == {"baixados": 1, "ja_existiam": 2, "falhas": []}
    assert sorted(falso.chamadas) == ["copia", "pdf"]
    with owner_engine.begin() as conn:
        doc = conn.execute(
            text(
                "SELECT id, storage_chave, sha256, socio_id, tipo"
                " FROM pedido_documentos WHERE pedido_id = :p"
            ),
            {"p": pedido},
        ).one()
        assert doc.tipo == "documento_socios"
        arquivo = docs.caminho_da_chave(doc.storage_chave)
        assert arquivo.read_bytes() == PDF and arquivo.stat().st_mode & 0o777 == 0o600
        assert doc.sha256 == sha256(PDF).digest() and doc.socio_id is None
        assert (
            conn.execute(
                text(
                    "SELECT DISTINCT documento_id FROM pedido_documentos_legados"
                    " WHERE baixado_em IS NOT NULL"
                )
            ).scalar_one()
            == doc.id
        )
        conn.execute(text("DELETE FROM pedido_documentos WHERE id = :id"), {"id": doc.id})
        assert conn.execute(
            text(
                "SELECT DISTINCT documento_id, baixado_em IS NOT NULL"
                " FROM pedido_documentos_legados"
            )
        ).one() == (None, True)
    assert baixar(owner_engine, pedido, falso) == {"baixados": 0, "ja_existiam": 0, "falhas": []}
    assert sorted(falso.chamadas) == ["copia", "pdf"]
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO pedido_documentos_legados (tenant_id, pedido_id, tipo, url)
                SELECT tenant_id, id, 'cartao_cnpj', :url FROM pedidos_cadastro WHERE id = :p
            """),
            {"p": pedido, "url": URL + "pdf"},
        )
    falso.chamadas.clear()
    assert baixar(owner_engine, pedido, falso) == {"baixados": 1, "ja_existiam": 0, "falhas": []}
    assert falso.chamadas == ["pdf"]


def test_drive_legados_rejeita_registro_sem_documento_e_sem_chave(
    cad: Cad, owner_engine: Engine, publico_engine: Engine
) -> None:
    pedido_legado(owner_engine, publico_engine, [("cartao_cnpj", URL + "pdf")])
    with owner_engine.begin() as conn:
        legado = conn.scalar(text("SELECT id FROM pedido_documentos_legados"))
        with pytest.raises(DBAPIError, match="documento_legado_invalido") as falha:
            with conn.begin_nested():
                conn.execute(
                    text("""
                        SELECT cadastro_registrar_documento_legado(
                            :id, NULL, NULL, NULL, NULL, :sha)
                    """),
                    {"id": legado, "sha": sha256(PDF).digest()},
                )
        assert sqlstate(falha.value) == "22023"
        assert conn.execute(
            text("SELECT baixado_em, documento_id, erro FROM pedido_documentos_legados")
        ).one() == (None, None, None)


def test_drive_legados_falhas_e_retentativa(
    cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    arquivos: dict[str, bytes | str] = {
        "inacessivel": "sem_acesso",
        "apagado": "indisponivel",
        "offline": "drive_fora",
        "grande": b"x" * (docs.MAX_ARQUIVO + 1),
        "texto": b"<html>ficticio</html>",
        "valido": PDF,
    }
    pedido = pedido_legado(
        owner_engine,
        publico_engine,
        [("contrato_social", URL + id_) for id_ in arquivos]
        + [("contrato_social", "https://drive.invalid/open?id=externo")],
    )
    falso = DriveFalso(arquivos)
    resposta = baixar(owner_engine, pedido, falso)
    assert resposta["baixados"] == 1
    assert sorted(f["erro"] for f in resposta["falhas"]) == [
        "drive_fora",
        "grande_demais",
        "indisponivel",
        "indisponivel",
        "sem_acesso",
        "tipo_recusado",
    ]
    assert sorted(falso.chamadas) == sorted(arquivos)
    assert "drive.google.com" not in caplog.text and "offline" not in caplog.text
    falso.chamadas.clear()
    falso.arquivos["offline"] = PDF
    assert baixar(owner_engine, pedido, falso) == {"baixados": 0, "ja_existiam": 1, "falhas": []}
    assert falso.chamadas == ["offline"]


def test_drive_legados_retencao_importado_solicitado(
    cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
) -> None:
    pedido = pedido_legado(owner_engine, publico_engine, [("cartao_cnpj", URL + "pdf")])
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE pedidos_cadastro SET criado_em = now() - interval '7 months'"))
        conn.execute(text("UPDATE pedido_historico SET criado_em = now() - interval '7 months'"))
        conn.execute(text("UPDATE pedido_seguradoras SET status = 'solicitado'"))
    falso = DriveFalso({})
    assert baixar(owner_engine, pedido, falso) == {
        "baixados": 0,
        "ja_existiam": 0,
        "falhas": [{"tipo": "cartao_cnpj", "erro": "fora_da_retencao"}],
    }
    assert falso.chamadas == []


def test_drive_legados_rls_registro(
    cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    app_engine: Engine,
) -> None:
    pedido_legado(owner_engine, publico_engine, [("cartao_cnpj", URL + "pdf")])
    with owner_engine.connect() as conn:
        legado = conn.execute(
            text("SELECT id, baixado_em, erro FROM pedido_documentos_legados")
        ).one()
        assert legado.baixado_em is None and legado.erro is None
    sql = "SELECT cadastro_registrar_documento_legado(:id, 'indisponivel', NULL, NULL, NULL, NULL)"
    for pessoa in (cad.gestor, cad.gestor2):
        assert erro_chamar(app_engine, pessoa, sql, id=legado.id) == "42501"


def test_drive_legados_lote_limite_e_pausa(
    cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pedido_legado(
        owner_engine, publico_engine, [("cartao_cnpj", URL + id_) for id_ in ("a", "b", "c")]
    )
    falso = DriveFalso({id_: PDF + id_.encode() for id_ in ("a", "b", "c")})
    monkeypatch.setattr(drive, "cliente_drive", lambda _http: falso)
    pausas: list[float] = []
    monkeypatch.setattr(time, "monotonic", lambda: 10)
    monkeypatch.setattr(time, "sleep", pausas.append)
    assert main(["documentos-legados", "baixar", "--limite", "2", "--pausa", "0.5"]) == 0
    assert len(falso.chamadas) == 2 and pausas == [0, 0.5]
    assert main(["documentos-legados", "baixar", "--limite", "2"]) == 0
    assert sorted(falso.chamadas) == ["a", "b", "c"]


@dataclass
class RespostaNavegadorFalsa:
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)
    conteudo: bytes = PDF
    url: str = "https://drive.google.com/drive/my-drive"
    descartada: bool = False

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    async def body(self) -> bytes:
        return self.conteudo

    async def dispose(self) -> None:
        self.descartada = True


@dataclass
class RequestNavegadorFalso:
    resposta: RespostaNavegadorFalsa
    chamadas: list[tuple[str, dict[str, str] | None]] = field(default_factory=list)
    download: RespostaNavegadorFalsa | None = None

    async def get(
        self, url: str, *, timeout: int, params: dict[str, str] | None = None
    ) -> RespostaNavegadorFalsa:
        self.chamadas.append((url, params))
        if params is not None and self.download is not None:
            return self.download
        return self.resposta


@pytest.mark.parametrize(
    ("status", "headers", "corpo", "erro"),
    [
        (200, {"content-type": "text/html; charset=UTF-8"}, b"<html>", "sem_acesso"),
        (404, {"content-type": "text/html"}, b"<html>", "indisponivel"),
        (200, {"content-type": "application/pdf"}, PDF, None),
        (200, {}, b"x" * (docs.MAX_ARQUIVO + 1), "grande_demais"),
        (200, {"content-length": str(docs.MAX_ARQUIVO + 1)}, PDF, "grande_demais"),
        (503, {}, b"", "drive_fora"),
    ],
)
def test_drive_navegador_download(
    status: int, headers: dict[str, str], corpo: bytes, erro: str | None
) -> None:
    resposta = RespostaNavegadorFalsa(status, headers, corpo)
    request = RequestNavegadorFalso(resposta)
    with asyncio.Runner() as runner:
        cliente = drive.DriveNavegador(cast(APIRequestContext, request), runner)
        if erro:
            with pytest.raises(drive.FalhaDrive, match=erro):
                cliente.baixar("ficticio")
        else:
            assert cliente.baixar("ficticio") == PDF
    assert resposta.descartada
    assert request.chamadas == [
        ("https://drive.google.com/uc", {"export": "download", "id": "ficticio"})
    ]


def test_drive_navegador_erro_de_rede_sem_url() -> None:
    class RequestComErro:
        async def get(self, url: str, **kwargs: object) -> None:
            raise PlaywrightError(f"Falha em {url}")

    with asyncio.Runner() as runner:
        cliente = drive.DriveNavegador(cast(APIRequestContext, RequestComErro()), runner)
        with pytest.raises(drive.FalhaDrive, match="^drive_fora$") as falha:
            cliente.baixar("ficticio")
    assert falha.value.__suppress_context__


@pytest.mark.parametrize(
    ("host", "erro"),
    [
        ("drive.google.com", None),
        ("drive.usercontent.google.com", None),
        ("docs.google.com", None),
        ("drive.google.com.invalid", "sem_acesso"),
    ],
)
def test_drive_navegador_confere_host_final(host: str, erro: str | None) -> None:
    resposta = RespostaNavegadorFalsa(url=f"https://{host}/ficticio")
    with asyncio.Runner() as runner:
        request = RequestNavegadorFalso(resposta)
        cliente = drive.DriveNavegador(cast(APIRequestContext, request), runner)
        if erro:
            with pytest.raises(drive.FalhaDrive, match=f"^{erro}$"):
                cliente.baixar("ficticio")
        else:
            assert cliente.baixar("ficticio") == PDF
    assert resposta.descartada


@pytest.mark.parametrize("sessao", ["ativa", "ausente", "expirada_no_download"])
def test_drive_legados_cli_navegador(
    tmp_path: Path,
    cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    sessao: str,
) -> None:
    from app.cadastros import listas

    trava = tmp_path / "chrome.trava"
    monkeypatch.setattr(listas, "_TRAVA_CHROME", trava)
    login = "https://accounts.google.com/"
    links = [("cartao_cnpj", URL + "pdf")]
    if sessao == "expirada_no_download":
        links.append(("cartao_cnpj", URL + "pdf2"))
    pedido = pedido_legado(owner_engine, publico_engine, links)
    url = login if sessao == "ausente" else "https://drive.google.com/drive/my-drive"
    resposta = RespostaNavegadorFalsa(url=url)
    download = RespostaNavegadorFalsa(url=login) if sessao == "expirada_no_download" else None
    request = RequestNavegadorFalso(resposta, download=download)

    conectar = AsyncMock(return_value=SimpleNamespace(contexts=[SimpleNamespace(request=request)]))
    parar = AsyncMock()
    iniciar = AsyncMock(
        return_value=SimpleNamespace(
            chromium=SimpleNamespace(connect_over_cdp=conectar), stop=parar
        )
    )
    monkeypatch.setattr(drive, "_garantir_chrome", lambda: None)
    monkeypatch.setattr(drive, "async_playwright", lambda: SimpleNamespace(start=iniciar))
    monkeypatch.delenv("DRIVE_CREDENCIAIS", raising=False)
    sucesso = sessao == "ativa"
    assert main(["documentos-legados", "baixar", "--navegador"]) == (0 if sucesso else 2)
    assert capsys.readouterr().err == ("" if sucesso else "navegador_sem_login\n")
    assert trava.is_file()
    assert resposta.descartada
    if download:
        assert download.descartada
    assert request.chamadas[0] == ("https://drive.google.com/drive/my-drive", None)
    assert len(request.chamadas) == (1 if sessao == "ausente" else 2)
    conectar.assert_awaited_once_with("http://127.0.0.1:9224", timeout=15000)
    parar.assert_awaited_once()
    with owner_engine.connect() as conn:
        registros = conn.execute(
            text("SELECT baixado_em, erro FROM pedido_documentos_legados WHERE pedido_id = :p"),
            {"p": pedido},
        ).all()
        assert len(registros) == len(links)
        assert all((r.baixado_em is not None) == sucesso and r.erro is None for r in registros)


class CredencialFalsa:
    def before_request(self, request: Any, method: str, url: str, headers: dict[str, str]) -> None:
        headers["Authorization"] = "Bearer ficticio"


@pytest.mark.parametrize(
    ("mime", "sufixo", "consulta"),
    [
        ("application/pdf", "/ficticio", ("alt", "media")),
        (
            "application/vnd.google-apps.document",
            "/ficticio/export",
            ("mimeType", "application/pdf"),
        ),
        (
            "application/vnd.google-apps.spreadsheet",
            "/ficticio/export",
            ("mimeType", "application/pdf"),
        ),
    ],
)
def test_drive_google_download_e_export(mime: str, sufixo: str, consulta: tuple[str, str]) -> None:
    def responder(req: httpx.Request) -> httpx.Response:
        assert req.headers["Authorization"] == "Bearer ficticio"
        if req.url.params.get("fields"):
            return httpx.Response(200, json={"mimeType": mime})
        assert req.url.path.endswith(sufixo) and req.url.params.get(consulta[0]) == consulta[1]
        return httpx.Response(200, content=PDF)

    with httpx.Client(transport=httpx.MockTransport(responder)) as http:
        assert (
            drive.DriveGoogle(cast(Credentials, CredencialFalsa()), http).baixar("ficticio") == PDF
        )


@pytest.mark.parametrize(
    ("status", "erro"),
    [(403, "sem_acesso"), (404, "indisponivel"), (500, "drive_fora"), (0, "drive_fora")],
)
def test_drive_google_mapeia_falhas(status: int, erro: str) -> None:
    def responder(req: httpx.Request) -> httpx.Response:
        if not status:
            raise httpx.ReadTimeout("ficticio", request=req)
        return httpx.Response(status)

    with (
        httpx.Client(transport=httpx.MockTransport(responder)) as http,
        pytest.raises(drive.FalhaDrive, match=erro),
    ):
        drive.DriveGoogle(cast(Credentials, CredencialFalsa()), http).baixar("ficticio")


def test_drive_google_aplica_teto_ao_corpo_sem_tamanho_nos_metadados() -> None:
    def responder(req: httpx.Request) -> httpx.Response:
        if req.url.params.get("fields"):
            return httpx.Response(200, json={"mimeType": "application/pdf"})
        return httpx.Response(200, content=b"x" * (docs.MAX_ARQUIVO + 1))

    with (
        httpx.Client(transport=httpx.MockTransport(responder)) as http,
        pytest.raises(drive.FalhaDrive, match="grande_demais"),
    ):
        drive.DriveGoogle(cast(Credentials, CredencialFalsa()), http).baixar("ficticio")


def test_migracao_drive_legados_reversivel(owner_engine: Engine) -> None:
    antes = _estado(owner_engine)
    sql = text("""
        SELECT count(*) FROM information_schema.columns
        WHERE table_name = 'pedido_documentos_legados'
          AND column_name IN ('baixado_em', 'documento_id', 'erro')
    """)
    try:
        desce = _alembic("downgrade", "0055")
        assert desce.returncode == 0, desce.stderr
        with owner_engine.connect() as conn:
            assert conn.scalar(sql) == 0
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    with owner_engine.connect() as conn:
        assert conn.scalar(sql) == 3
    assert _estado(owner_engine) == antes


def test_drive_navegador_respeita_trava_chrome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.cadastros import listas

    trava = tmp_path / "chrome.trava"
    original = listas.trava_chrome
    with original(arquivo=trava):
        monkeypatch.setattr(listas, "trava_chrome", lambda: original(espera=0, arquivo=trava))
        with (
            pytest.raises(drive.FalhaDrive, match="chrome_ocupado"),
            drive.cliente_drive_navegador(),
        ):
            pass
