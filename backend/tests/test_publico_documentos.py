"""Spec 017g (F2b3): upload público, link interno de 5 min auditado e expurgo (D9).

Só documentos fictícios gerados aqui; o storage vai para um CRM_RAIZ temporário e o
siteverify é substituído (nada sai para a rede).
"""

import hashlib
import os
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.cadastros import documentos as links
from app.cadastros.expurgo import expurgar
from app.main import app
from app.publico import documentos as docs
from tests.test_producao_api import entrar
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe
from tests.test_publico_pedido import TURNSTILE, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites

PDF = b"%PDF-1.4\n% documento ficticio de teste\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
EXECUTAVEL = b"MZ\x90\x00" + b"\x00" * 64


@pytest.fixture(autouse=True)
def raiz(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    monkeypatch.setattr(docs, "RESERVA_DISCO", 0)
    links.LINKS.limpar()
    return tmp_path / "uploads"


def criar(portal: TestClient, seguradoras: tuple[str, ...] = ("excelsior",)) -> str:
    resposta = portal.post("/publico/pedidos", json=pedido(seguradoras=seguradoras))
    assert resposta.status_code == 201, resposta.text
    return str(resposta.json()["token"])


def enviar(
    portal: TestClient,
    token: str,
    conteudo: bytes,
    extensao: str = "pdf",
    tipo: str = "contrato_social",
    **cabecalhos: str,
) -> Any:
    return portal.post(
        "/publico/documentos",
        params={"tipo": tipo, "extensao": extensao},
        content=conteudo,
        headers={"X-Completar-Token": token, "Content-Type": "application/octet-stream"}
        | cabecalhos,
    )


def arquivos(raiz: Path) -> list[Path]:
    return [p for p in raiz.rglob("*") if p.is_file()] if raiz.exists() else []


def linhas(owner_engine: Engine) -> list[Any]:
    with owner_engine.connect() as conn:
        return list(
            conn.execute(
                text(
                    "SELECT id, tenant_id, tipo, storage_chave, mime, tamanho, sha256, situacao"
                    " FROM pedido_documentos ORDER BY criado_em"
                )
            )
        )


# --- upload público ---


@pytest.mark.parametrize(
    ("conteudo", "extensao", "mime"),
    [(PDF, "pdf", "application/pdf"), (PNG, "png", "image/png"), (JPEG, "jpeg", "image/jpeg")],
)
def test_upload_grava_privado_com_mime_real_e_sha256(
    portal: TestClient,
    tenant: uuid.UUID,
    owner_engine: Engine,
    raiz: Path,
    conteudo: bytes,
    extensao: str,
    mime: str,
) -> None:
    resposta = enviar(portal, criar(portal), conteudo, extensao)
    assert resposta.status_code == 201, resposta.text
    assert resposta.headers["cache-control"] == "no-store"
    [linha] = linhas(owner_engine)
    assert str(linha.id) == resposta.json()["id"]
    assert (linha.mime, linha.tamanho, linha.situacao) == (mime, len(conteudo), "ok")
    assert bytes(linha.sha256) == hashlib.sha256(conteudo).digest()
    [arquivo] = arquivos(raiz)
    assert linha.storage_chave == f"{tenant}/{arquivo.name}"
    assert arquivo.read_bytes() == conteudo
    assert arquivo.stat().st_mode & 0o777 == 0o600
    for pasta in (raiz, arquivo.parent, arquivo.parent / docs.QUARENTENA):
        assert pasta.stat().st_mode & 0o777 == 0o700
    assert "." not in arquivo.name  # nome aleatório, sem extensão


@pytest.mark.parametrize(
    ("conteudo", "extensao"),
    [(PNG, "pdf"), (EXECUTAVEL, "pdf"), (PDF, "png"), (b"texto qualquer", "jpg"), (b"", "pdf")],
)
def test_pdf_disfarcado_ou_tipo_fora_da_lista_e_422_sem_gravar(
    portal: TestClient,
    tenant: uuid.UUID,
    owner_engine: Engine,
    raiz: Path,
    conteudo: bytes,
    extensao: str,
) -> None:
    resposta = enviar(portal, criar(portal), conteudo, extensao)
    assert resposta.status_code == 422
    assert resposta.json()["detail"] == {"campo": "arquivo"}
    assert linhas(owner_engine) == []
    assert arquivos(raiz) == []


def test_extensao_fora_da_lista_e_422(portal: TestClient, tenant: uuid.UUID) -> None:
    assert enviar(portal, criar(portal), PDF, "exe").status_code == 422


def test_acima_de_10_mb_e_413_sem_gravar(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, raiz: Path
) -> None:
    token = criar(portal)
    grande = PDF + b"\x00" * (docs.MAX_ARQUIVO + 1 - len(PDF))
    assert enviar(portal, token, grande).status_code == 413
    assert linhas(owner_engine) == [] and arquivos(raiz) == []
    # exatamente 10 MB passa
    assert enviar(portal, token, grande[:-1]).status_code == 201


async def _corpo_mentiroso(n: int) -> Any:
    yield PDF + b"\x00" * n


def test_corpo_maior_que_o_declarado_e_cortado_no_streaming(tenant: uuid.UUID, raiz: Path) -> None:
    """Content-Length não basta: a leitura conta o que chega."""
    import asyncio

    with pytest.raises(docs.ArquivoGrande):
        asyncio.run(docs.receber(_corpo_mentiroso(docs.MAX_ARQUIVO), str(tenant)))
    assert arquivos(raiz) == []


def test_sem_disco_e_503(
    portal: TestClient, tenant: uuid.UUID, raiz: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(docs, "RESERVA_DISCO", 1 << 60)
    resposta = enviar(portal, criar(portal), PDF)
    assert (resposta.status_code, resposta.json()["detail"]) == (503, "sem_espaco")
    assert arquivos(raiz) == []


def test_cota_do_tipo_e_tipo_fora_da_uniao(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, raiz: Path
) -> None:
    token = criar(portal)  # excelsior: contrato_social max 1
    assert enviar(portal, token, PDF).status_code == 201
    segundo = enviar(portal, token, PDF)
    assert (segundo.status_code, segundo.json()["detail"]) == (422, {"campo": "cota"})
    outro = enviar(portal, token, PDF, tipo="rg_socios")
    assert (outro.status_code, outro.json()["detail"]) == (422, {"campo": "tipo"})
    assert len(linhas(owner_engine)) == 1 and len(arquivos(raiz)) == 1
    # bradesco no mesmo pedido: vale o maior max (3)
    token_b = criar(portal, ("excelsior", "bradesco"))
    for _ in range(3):
        assert enviar(portal, token_b, PDF).status_code == 201
    assert enviar(portal, token_b, PDF).status_code == 422


def test_cota_em_bytes_do_pedido_no_banco(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, publico_engine: Engine
) -> None:
    token = criar(portal, ("excelsior", "bradesco"))
    from app.publico.pedido import hash_token

    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO pedido_documentos (tenant_id, pedido_id, tipo, storage_chave, mime,"
                " tamanho, sha256) SELECT tenant_id, id, 'contrato_social',"
                " 'x/' || gen_random_uuid(),"
                " 'application/pdf', 60 * 1024 * 1024 - 10, decode(repeat('aa', 32), 'hex')"
                " FROM pedidos_cadastro WHERE token_hash = :h"
            ),
            {"h": hash_token(token)},
        )
    resposta = enviar(portal, token, PDF)
    assert (resposta.status_code, resposta.json()["detail"]) == (422, {"campo": "cota"})


def test_token_e_turnstile(portal: TestClient, tenant: uuid.UUID, raiz: Path) -> None:
    assert enviar(portal, "x" * 43, PDF).json()["detail"] == {"campo": "token"}
    assert enviar(portal, "curto", PDF).status_code == 422
    token = criar(portal)
    sem_captcha = enviar(portal, token, PDF, **{"X-Turnstile-Token": "errado"})
    assert sem_captcha.status_code == 403
    sem_origem = TestClient(app, headers=TURNSTILE).post(
        "/publico/documentos", params={"tipo": "contrato_social", "extensao": "pdf"}, content=PDF
    )
    assert sem_origem.status_code == 403
    assert arquivos(raiz) == []


def test_token_revogado_nao_envia(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    token = criar(portal)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE pedidos_cadastro SET token_revogado_em = now()"))
    assert enviar(portal, token, PDF).json()["detail"] == {"campo": "token"}


def test_acl_das_funcoes_novas(owner_engine: Engine) -> None:
    funcoes = {
        "publico_documento_preparar(bytea,text)": (True, False),
        "publico_registrar_documento(bytea,text,text,text,bigint,bytea)": (True, False),
        "cadastro_documento_vaga(bytea,text,bigint,boolean)": (False, False),
        "cadastro_ler_documento(uuid)": (False, True),
        "cadastro_expurgar_documentos(integer)": (False, False),
    }
    with owner_engine.connect() as conn:
        for assinatura, (publico, app_) in funcoes.items():
            linha = conn.execute(
                text(
                    "SELECT has_function_privilege('crm_publico', :f, 'EXECUTE'),"
                    " has_function_privilege('crm_app', :f, 'EXECUTE'),"
                    " has_function_privilege('public', :f, 'EXECUTE')"
                ),
                {"f": f"public.{assinatura}"},
            ).one()
            assert tuple(linha) == (publico, app_, False), assinatura


# --- link interno (D4) ---


@pytest.fixture
def documento(portal: TestClient, tenant: uuid.UUID, owner_engine: Engine) -> str:
    resposta = enviar(portal, criar(portal), PDF)
    assert resposta.status_code == 201
    return str(resposta.json()["id"])


def interno(pessoa: Pessoa) -> TestClient:
    from tests.conftest import novo_cliente

    cliente = novo_cliente()
    entrar(cliente, pessoa)
    return cliente


def _auditorias(owner_engine: Engine) -> int:
    with owner_engine.connect() as conn:
        return int(
            conn.execute(
                text("SELECT count(*) FROM auditoria_cadastro WHERE acao = 'ler_documento'")
            ).scalar_one()
        )


def test_gestor_baixa_anexo_auditado_uma_vez(
    documento: str, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    gestor = interno(equipe["gestor"])
    link = gestor.post(f"/cadastros/documentos/{documento}/link")
    assert link.status_code == 200, link.text
    assert link.json()["expira_em_segundos"] == 300
    caminho = link.json()["caminho"]
    resposta = gestor.get(caminho)
    assert resposta.status_code == 200
    assert resposta.content == PDF
    assert resposta.headers["content-disposition"].startswith("attachment")
    assert resposta.headers["x-content-type-options"] == "nosniff"
    assert resposta.headers["cache-control"] == "no-store"
    assert _auditorias(owner_engine) == 1
    assert gestor.get(caminho).status_code == 404  # uso único
    assert _auditorias(owner_engine) == 1


def test_administrativo_baixa_e_comercial_403(documento: str, equipe: dict[str, Pessoa]) -> None:
    adm = interno(equipe["administrativo"])
    assert (
        adm.get(adm.post(f"/cadastros/documentos/{documento}/link").json()["caminho"]).status_code
        == 200
    )
    comercial = interno(equipe["comercial"])
    assert comercial.post(f"/cadastros/documentos/{documento}/link").status_code == 403
    gestor = interno(equipe["gestor"])
    caminho = gestor.post(f"/cadastros/documentos/{documento}/link").json()["caminho"]
    assert comercial.get(caminho).status_code == 403


def test_link_expirado_ou_de_outro_usuario_e_404(
    documento: str,
    equipe: dict[str, Pessoa],
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gestor = interno(equipe["gestor"])
    adm = interno(equipe["administrativo"])
    caminho = gestor.post(f"/cadastros/documentos/{documento}/link").json()["caminho"]
    assert adm.get(caminho).status_code == 404  # outro usuário (e o link morre)
    assert gestor.get(caminho).status_code == 404
    caminho = gestor.post(f"/cadastros/documentos/{documento}/link").json()["caminho"]
    agora = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: agora + links.VALIDADE + 1)
    assert gestor.get(caminho).status_code == 404
    assert _auditorias(owner_engine) == 0


def test_link_de_outro_tenant_e_404(documento: str, equipe: dict[str, Pessoa]) -> None:
    outro = interno(equipe["gestor_t2"])
    assert outro.post(f"/cadastros/documentos/{documento}/link").status_code == 404


# --- expurgo (regra 16, D9) ---


def _envelhecer(owner_engine: Engine, meses: int, status: str | None = None) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE pedidos_cadastro SET criado_em = now() - make_interval(months => :m)"),
            {"m": meses},
        )
        conn.execute(
            text("UPDATE pedido_documentos SET criado_em = now() - make_interval(months => :m)"),
            {"m": meses},
        )
        conn.execute(
            text("UPDATE pedido_historico SET criado_em = now() - make_interval(months => :m)"),
            {"m": meses},
        )
        if status:
            conn.execute(text("UPDATE pedido_seguradoras SET status = :s"), {"s": status})


def test_expurgo_abandonado_6_meses_idempotente(
    documento: str, owner_engine: Engine, raiz: Path
) -> None:
    _envelhecer(owner_engine, 5)
    assert expurgar(owner_engine) == (0, 0)
    assert len(arquivos(raiz)) == 1
    _envelhecer(owner_engine, 7)
    assert expurgar(owner_engine) == (1, 0)
    assert linhas(owner_engine) == [] and arquivos(raiz) == []
    assert expurgar(owner_engine) == (0, 0)


def test_expurgo_poupa_pedido_em_andamento_e_aplica_excluir_em(
    documento: str, owner_engine: Engine, raiz: Path
) -> None:
    _envelhecer(owner_engine, 7, status="em_analise")
    assert expurgar(owner_engine) == (0, 0)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE pedido_documentos SET excluir_em = now() - interval '1 day'"))
    assert expurgar(owner_engine) == (1, 0)
    assert arquivos(raiz) == []


def test_expurgo_reconcilia_orfaos_velhos(
    documento: str, tenant: uuid.UUID, owner_engine: Engine, raiz: Path
) -> None:
    pasta = raiz / str(tenant)
    velho, novo = pasta / str(uuid.uuid4()), pasta / str(uuid.uuid4())
    resto = pasta / docs.QUARENTENA / str(uuid.uuid4())
    for arquivo in (velho, novo, resto):
        arquivo.write_bytes(PDF)
    antes = time.time() - 2 * 3600
    os.utime(velho, (antes, antes))
    os.utime(resto, (antes, antes))
    assert expurgar(owner_engine) == (0, 2)
    assert not velho.exists() and not resto.exists() and novo.exists()
    assert len(linhas(owner_engine)) == 1  # o documento com linha fica


def test_preflight_libera_o_cabecalho_do_token() -> None:
    from tests.test_publico_pedido import PORTAL

    resposta = TestClient(app).options(
        "/publico/documentos",
        headers={
            "Origin": PORTAL,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-completar-token,x-turnstile-token",
        },
    )
    assert resposta.status_code == 200
    assert "x-completar-token" in resposta.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-credentials" not in resposta.headers
