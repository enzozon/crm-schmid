import time
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import pytest
from google.oauth2.service_account import Credentials
from sqlalchemy import Engine, text

from app.cadastros import drive_legados as drive
from app.cli import main
from app.publico import documentos as docs
from tests.test_cadastro_db import Cad, _alembic, criar, dados, erro_chamar
from tests.test_cadastro_db import cad as cad
from tests.test_publico_documentos import interno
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


def rota(pedido: UUID) -> str:
    return f"/cadastros/pedidos/{pedido}/documentos-legados/baixar"


def test_drive_legados_armazenamento_deduplicacao_e_fk(
    cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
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
    monkeypatch.setattr(drive, "cliente_drive", lambda _http: falso)
    gestor = interno(cad.gestor)
    assert gestor.get(f"/cadastros/pedidos/{pedido}").json()["documentos_legados_pendentes"] == 3
    resposta = gestor.post(rota(pedido))
    assert resposta.status_code == 200, resposta.text
    assert resposta.json() == {"baixados": 1, "ja_existiam": 2, "falhas": []}
    assert sorted(falso.chamadas) == ["copia", "pdf"]
    detalhe = gestor.get(f"/cadastros/pedidos/{pedido}").json()
    assert detalhe["documentos_legados_pendentes"] == 0
    assert detalhe["documentos"][0]["tipo"] == "documento_socios"
    with owner_engine.begin() as conn:
        doc = conn.execute(
            text(
                "SELECT id, storage_chave, sha256, socio_id"
                " FROM pedido_documentos WHERE pedido_id = :p"
            ),
            {"p": pedido},
        ).one()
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
    assert gestor.post(rota(pedido)).json() == {"baixados": 0, "ja_existiam": 0, "falhas": []}
    assert sorted(falso.chamadas) == ["copia", "pdf"]


def test_drive_legados_falhas_e_retentativa(
    cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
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
    monkeypatch.setattr(drive, "cliente_drive", lambda _http: falso)
    gestor = interno(cad.gestor)
    resposta = gestor.post(rota(pedido)).json()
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
    assert gestor.post(rota(pedido)).json() == {"baixados": 0, "ja_existiam": 1, "falhas": []}
    assert falso.chamadas == ["offline"]


def test_drive_legados_retencao_importado_solicitado(
    cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pedido = pedido_legado(owner_engine, publico_engine, [("cartao_cnpj", URL + "pdf")])
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE pedidos_cadastro SET criado_em = now() - interval '7 months'"))
        conn.execute(text("UPDATE pedido_historico SET criado_em = now() - interval '7 months'"))
        conn.execute(text("UPDATE pedido_seguradoras SET status = 'solicitado'"))
    falso = DriveFalso({})
    monkeypatch.setattr(drive, "cliente_drive", lambda _http: falso)
    assert interno(cad.gestor).post(rota(pedido)).json() == {
        "baixados": 0,
        "ja_existiam": 0,
        "falhas": [{"tipo": "cartao_cnpj", "erro": "fora_da_retencao"}],
    }
    assert falso.chamadas == []


def test_drive_legados_permissao_rls_e_desligado(
    cad: Cad,
    owner_engine: Engine,
    publico_engine: Engine,
    app_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pedido = pedido_legado(owner_engine, publico_engine, [("cartao_cnpj", URL + "pdf")])
    monkeypatch.delenv("DRIVE_CREDENCIAIS", raising=False)
    assert interno(cad.com).post(rota(pedido)).status_code == 403
    assert interno(cad.adm).post(rota(pedido)).status_code == 403
    assert interno(cad.gestor2).post(rota(pedido)).status_code == 404
    assert interno(cad.gestor).post(rota(uuid4())).status_code == 404
    resposta = interno(cad.gestor).post(rota(pedido))
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "drive_desligado"}
    with owner_engine.connect() as conn:
        legado = conn.execute(
            text("SELECT id, baixado_em, erro FROM pedido_documentos_legados")
        ).one()
        assert legado.baixado_em is None and legado.erro is None
    sql = "SELECT cadastro_registrar_documento_legado(:id, 'indisponivel', NULL, NULL, NULL, NULL)"
    for pessoa in (cad.adm, cad.gestor2):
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
