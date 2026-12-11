"""Spec 017e (F2b1): rotas /publico, CORS do portal, IP confiável, Turnstile, limites e 503.

Só dados fictícios (CNPJ gerado, utm genérico). Nada sai para a rede: siteverify e consulta de
CNPJ são substituídos.
"""

import json
import logging
import os
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from starlette.requests import Request

from app.base_corretores import receita, susep
from app.main import CorsPorCaminho, app
from app.publico import cnpj as consulta_cnpj
from app.publico import rotas, seguranca
from app.publico.config import get_publico_settings
from app.publico.db import get_publico_engine, make_publico_engine
from tests.conftest import criar_inquilino, db_url

PORTAL = os.environ["PORTAL_ORIGIN"]
CNPJ = "11222333000181"  # dígitos válidos, fictício
CNPJ_DV_ERRADO = "11222333000182"


@pytest.fixture(autouse=True)
def zera_estado() -> Iterator[None]:
    for limite in rotas.LIMITES.values():
        limite.limpar()
    consulta_cnpj._cache.clear()
    yield
    get_publico_settings.cache_clear()


@pytest.fixture
def portal() -> TestClient:
    return TestClient(app, headers={"Origin": PORTAL})


@pytest.fixture
def com_banco(publico_engine: Engine, limpa_auth: None) -> None:
    if get_publico_engine() is None:
        pytest.skip("PUBLICO_DATABASE_URL não definida")


@pytest.fixture
def tenant_portal(owner_engine: Engine, com_banco: None) -> uuid.UUID:
    tenant = criar_inquilino(owner_engine, "Portal")
    with owner_engine.begin() as conn:
        conn.execute(text("INSERT INTO portal_inquilino (tenant_id) VALUES (:t)"), {"t": tenant})
        conn.execute(
            text(
                "INSERT INTO seguradora_config (tenant_id, seguradora, valores_fixos, requisitos)"
                " VALUES (:t, 'bradesco', CAST(:v AS jsonb), CAST(:r AS jsonb))"
            ),
            {
                "t": tenant,
                "v": json.dumps({"segredo_interno": "x"}),
                "r": json.dumps({"campos": ["email"], "documentos": ["contrato_social"]}),
            },
        )
    return tenant


def _contagem(owner_engine: Engine) -> list[tuple[str, str | None, int]]:
    with owner_engine.connect() as conn:
        return [
            (r.tipo, r.utm_source, r.total)
            for r in conn.execute(
                text("SELECT tipo, utm_source, total FROM eventos_portal ORDER BY tipo, utm_source")
            )
        ]


# --- requisitos ---


def test_requisitos_sem_valores_fixos(portal: TestClient, tenant_portal: uuid.UUID) -> None:
    r = portal.get("/publico/requisitos")
    assert r.status_code == 200
    assert [i["seguradora"] for i in r.json()] == ["bradesco"]
    assert "segredo_interno" not in r.text
    assert portal.get("/publico/requisitos?seguradoras=excelsior").json() == []
    assert portal.get("/publico/requisitos?seguradoras=x%27y").status_code == 422


def test_requisitos_503_sem_tenant_configurado(portal: TestClient, com_banco: None) -> None:
    assert portal.get("/publico/requisitos").status_code == 503


def test_503_sem_url_do_banco(portal: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.publico.db.get_publico_engine", lambda: None)
    assert portal.get("/publico/requisitos").status_code == 503


def test_publico_sem_redirect_de_barra_final(portal: TestClient) -> None:
    """O redirect ecoaria o CNPJ e a query no Location; no CRM ele continua."""
    for caminho in (f"/publico/cnpj/{CNPJ}/?utm=x", "/publico/requisitos/", "/publico"):
        r = portal.get(caminho, follow_redirects=False)
        assert r.status_code == 404
        assert "location" not in r.headers
        assert CNPJ not in r.text
    crm = TestClient(app).get("/health/", follow_redirects=False)
    assert crm.status_code == 307 and crm.headers["location"].endswith("/health")


def _proibido(*_args: object, **_kw: object) -> Any:
    raise AssertionError("/publico consultou a engine interna")


def test_publico_com_cookie_nao_consulta_engine_interna(
    portal: TestClient, tenant_portal: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.auth.deps import nome_cookie

    monkeypatch.setattr("app.main.papel_da_sessao", _proibido)
    monkeypatch.setattr("app.auth.deps.get_engine", _proibido)
    monkeypatch.setattr("app.db.get_engine", _proibido)
    portal.cookies.set(nome_cookie(), "sessao-ficticia")
    assert portal.get("/publico/requisitos").status_code == 200
    assert portal.post("/publico/eventos", json={"tipo": "abriu_landing"}).status_code == 204
    assert portal.get("/publico/inexistente").status_code == 404


# --- eventos ---


def test_evento_soma_no_dia_sem_ip(
    portal: TestClient, owner_engine: Engine, tenant_portal: uuid.UUID
) -> None:
    for _ in range(2):
        r = portal.post(
            "/publico/eventos", json={"tipo": "abriu_landing", "utm_source": "instagram"}
        )
        assert r.status_code == 204
    portal.post("/publico/eventos", json={"tipo": "comecou_cadastro"})
    assert _contagem(owner_engine) == [
        ("abriu_landing", "instagram", 2),
        ("comecou_cadastro", None, 1),
    ]


def test_evento_utm_fora_da_lista_vira_outro(
    portal: TestClient, owner_engine: Engine, tenant_portal: uuid.UUID
) -> None:
    """Telefone, CPF ou e-mail colados na URL nunca são gravados (valores fictícios)."""
    for utm in ("11987654321", "12345678909", "fulano@exemplo.com", "ig", "Instagram"):
        r = portal.post("/publico/eventos", json={"tipo": "abriu_landing", "utm_source": utm})
        assert r.status_code == 204
    assert _contagem(owner_engine) == [("abriu_landing", "outro", 5)]


@pytest.mark.parametrize(
    ("corpo", "campo"),
    [
        ({"tipo": "outro"}, "tipo"),
        ({"tipo": "abriu_landing", "utm_source": ["x"]}, "utm_source"),
        ({"tipo": "abriu_landing", "ip": "203.0.113.1"}, "corpo"),
    ],
)
def test_evento_invalido_422_sem_eco(
    portal: TestClient, tenant_portal: uuid.UUID, corpo: dict[str, Any], campo: str
) -> None:
    r = portal.post("/publico/eventos", json=corpo)
    assert r.status_code == 422
    assert r.json() == {"detail": {"campo": campo}}  # contrato público, não o formato interno
    for valor in corpo.values():
        assert json.dumps(valor) not in r.text and str(valor) not in r.text


def test_evento_503_sem_tenant(portal: TestClient, com_banco: None) -> None:
    assert portal.post("/publico/eventos", json={"tipo": "abriu_landing"}).status_code == 503


def test_evento_exige_origem_do_portal(tenant_portal: uuid.UUID) -> None:
    for headers in ({}, {"Origin": "https://atacante.exemplo.test"}):
        r = TestClient(app, headers=headers).post(
            "/publico/eventos", json={"tipo": "abriu_landing"}
        )
        assert r.status_code == 403


def test_evento_corpo_grande_413(portal: TestClient, tenant_portal: uuid.UUID) -> None:
    corpo = json.dumps({"tipo": "abriu_landing", "utm_source": "a" * (rotas.CORPO_MAXIMO + 1)})
    r = portal.post("/publico/eventos", content=corpo, headers={"Content-Type": "application/json"})
    assert r.status_code == 413
    # JSON inválido acima do limite: 413 antes do parser (não 422)
    invalido = b"{" + b"x" * (rotas.CORPO_MAXIMO + 1)
    r = portal.post(
        "/publico/eventos", content=invalido, headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 413
    assert r.headers["cache-control"] == "no-store"

    def pedacos() -> Iterator[bytes]:  # sem Content-Length (chunked)
        yield b'{"tipo": "abriu_landing"}'

    r = portal.post(
        "/publico/eventos", content=pedacos(), headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 413


def test_evento_limite_por_ip_ignora_cf_connecting_ip_de_fora(
    portal: TestClient, tenant_portal: uuid.UUID
) -> None:
    """Socket não loopback (testclient): trocar o Cf-Connecting-IP não foge do limite."""
    status = [
        portal.post(
            "/publico/eventos",
            json={"tipo": "abriu_landing"},
            headers={"Cf-Connecting-IP": f"198.51.100.{i}"},
        ).status_code
        for i in range(31)
    ]
    assert status[:30] == [204] * 30
    assert status[30] == 429


def test_publico_evento_no_banco_mapeia_utm_e_recusa_tipo(
    publico_engine: Engine, owner_engine: Engine, tenant_portal: uuid.UUID
) -> None:
    with publico_engine.begin() as conn:
        conn.execute(text("SELECT publico_evento('abriu_landing', '119 8765-4321')"))
        conn.execute(text("SELECT publico_evento('abriu_landing', 'google')"))
    assert _contagem(owner_engine) == [
        ("abriu_landing", "google", 1),
        ("abriu_landing", "outro", 1),
    ]
    with pytest.raises(DBAPIError) as erro, publico_engine.begin() as conn:
        conn.execute(text("SELECT publico_evento('outro', NULL)"))
    orig: Any = erro.value.orig
    assert orig.sqlstate == "P0001"
    assert orig.diag.message_detail == "tipo"


def test_publico_evento_propaga_erro_transitorio(
    publico_engine: Engine, tenant_portal: uuid.UUID
) -> None:
    """Conflito de serialização sai como 40001 (não P0001 pedido_invalido): o app devolve 503."""
    evento = text("SELECT publico_evento('abriu_landing', 'direto')")
    with publico_engine.begin() as conn:
        conn.execute(evento)
    with pytest.raises(DBAPIError) as erro, publico_engine.connect() as a:
        a.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        a.execute(text("SELECT 1"))  # fixa o snapshot
        with publico_engine.begin() as b:
            b.execute(evento)
        a.execute(evento)
    orig: Any = erro.value.orig
    assert orig.sqlstate == "40001"
    with pytest.raises(HTTPException) as http:
        with rotas.erros_publico():
            raise erro.value
    assert http.value.status_code == 503
    assert http.value.headers == {"Retry-After": "1"}


# --- CORS ---


def test_cors_publico_so_para_o_portal_sem_credenciais() -> None:
    c = TestClient(app)
    pre = {
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    }
    ok = c.options("/publico/eventos", headers={"Origin": PORTAL, **pre})
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == PORTAL
    assert "access-control-allow-credentials" not in ok.headers
    outra = c.options("/publico/eventos", headers={"Origin": "https://outra.exemplo.test", **pre})
    assert "access-control-allow-origin" not in outra.headers
    # o portal não ganha CORS nas rotas do CRM
    crm = c.options("/cadastros/pares", headers={"Origin": PORTAL, **pre})
    assert "access-control-allow-origin" not in crm.headers


ORIGENS = (
    "https://tschmid.com.br",
    "https://www.tschmid.com.br",
    "https://hero.tschmid.com.br",
)


def test_producao_aceita_as_tres_origens_do_portal(
    tenant_portal: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    get_publico_settings.cache_clear()
    try:
        cors = TestClient(CorsPorCaminho(app))  # o middleware lê as origens ao ser montado
        pre = {"Access-Control-Request-Method": "POST"}
        for origem in ORIGENS:
            r = cors.options("/publico/eventos", headers={"Origin": origem, **pre})
            assert r.headers["access-control-allow-origin"] == origem
            post = TestClient(app, headers={"Origin": origem}).post(
                "/publico/eventos", json={"tipo": "abriu_landing"}
            )
            assert post.status_code == 204
        for origem in (PORTAL, "https://tschmid.com.br.exemplo.test", "http://tschmid.com.br"):
            r = cors.options("/publico/eventos", headers={"Origin": origem, **pre})
            assert "access-control-allow-origin" not in r.headers
            post = TestClient(app, headers={"Origin": origem}).post(
                "/publico/eventos", json={"tipo": "abriu_landing"}
            )
            assert post.status_code == 403
    finally:
        monkeypatch.undo()
        get_publico_settings.cache_clear()


def test_cors_publico_recusa_origem_do_crm() -> None:
    crm = os.environ.get("FRONTEND_ORIGIN")
    if not crm or crm == PORTAL:
        pytest.skip("FRONTEND_ORIGIN não definida")
    r = TestClient(app).options(
        "/publico/eventos", headers={"Origin": crm, "Access-Control-Request-Method": "POST"}
    )
    assert "access-control-allow-origin" not in r.headers


# --- IP confiável ---


def _req(host: str, headers: dict[str, str]) -> Request:
    escopo = {
        "type": "http",
        "client": (host, 1234),
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    }
    return Request(escopo)


@pytest.mark.parametrize(
    ("socket", "cabecalhos", "esperado"),
    [
        ("127.0.0.1", {"Cf-Connecting-IP": "203.0.113.7"}, "203.0.113.7"),
        ("::1", {"Cf-Connecting-IP": "2001:db8::1"}, "2001:db8::1"),
        ("127.0.0.1", {"Cf-Connecting-IP": "lixo"}, "127.0.0.1"),
        ("127.0.0.1", {"X-Forwarded-For": "203.0.113.7"}, "127.0.0.1"),
        ("198.51.100.4", {"Cf-Connecting-IP": "203.0.113.7"}, "198.51.100.4"),
    ],
)
def test_ip_publico(socket: str, cabecalhos: dict[str, str], esperado: str) -> None:
    assert seguranca.ip_publico(_req(socket, cabecalhos)) == esperado


# --- CNPJ e Turnstile ---


@pytest.fixture
def consulta(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    chamadas: list[str] = []

    def falsa(cnpj: str) -> consulta_cnpj.CnpjSaida:
        chamadas.append(cnpj)
        return consulta_cnpj.CnpjSaida(
            receita="ok", razao_social="Corretora Ficticia", susep="ausente"
        )

    monkeypatch.setattr(consulta_cnpj, "consultar", falsa)
    return chamadas


@pytest.fixture
def siteverify(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    resposta: dict[str, Any] = {"success": True, "hostname": "example.com", "action": ""}
    monkeypatch.setattr(seguranca, "_siteverify", lambda _dados: resposta)
    return resposta


TOKEN = {"X-Turnstile-Token": "token-ficticio"}


def test_cnpj_ok_com_turnstile(
    portal: TestClient, consulta: list[str], siteverify: dict[str, Any]
) -> None:
    r = portal.get(f"/publico/cnpj/{CNPJ}", headers=TOKEN)
    assert r.status_code == 200
    assert r.json()["razao_social"] == "Corretora Ficticia"
    assert CNPJ not in r.text
    assert consulta == [CNPJ]


def test_cnpj_sem_turnstile_ou_invalido_nao_consulta(
    portal: TestClient, consulta: list[str], siteverify: dict[str, Any]
) -> None:
    assert portal.get(f"/publico/cnpj/{CNPJ}").status_code == 403
    siteverify["success"] = False
    assert portal.get(f"/publico/cnpj/{CNPJ}", headers=TOKEN).status_code == 403
    assert consulta == []


def test_cnpj_digito_errado_422_sem_eco(portal: TestClient, consulta: list[str]) -> None:
    r = portal.get(f"/publico/cnpj/{CNPJ_DV_ERRADO}", headers=TOKEN)
    assert r.status_code == 422
    assert r.json() == {"detail": {"campo": "cnpj"}}
    assert portal.get("/publico/cnpj/123", headers=TOKEN).status_code == 422
    assert consulta == []


def test_cnpj_limite_por_cnpj_e_por_ip(
    portal: TestClient, consulta: list[str], siteverify: dict[str, Any]
) -> None:
    status = [portal.get(f"/publico/cnpj/{CNPJ}", headers=TOKEN).status_code for _ in range(6)]
    assert status == [200] * 5 + [429]
    outro = "11444777000161"
    status = [portal.get(f"/publico/cnpj/{outro}", headers=TOKEN).status_code for _ in range(5)]
    assert status[:4] == [200] * 4 and status[4] == 429  # 10 por IP no minuto


def test_turnstile_producao_sem_chave_503(
    portal: TestClient, consulta: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("TURNSTILE_SECRET_KEY", raising=False)
    get_publico_settings.cache_clear()
    assert portal.get(f"/publico/cnpj/{CNPJ}", headers=TOKEN).status_code == 503
    assert consulta == []


def test_turnstile_producao_confere_hostname_e_action(
    portal: TestClient,
    consulta: list[str],
    siteverify: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "segredo-ficticio")
    get_publico_settings.cache_clear()
    host = "tschmid.com.br"  # fixo em produção, mesmo com PORTAL_ORIGIN de dev definida
    siteverify.update(hostname=PORTAL.split("://")[1], action="cnpj")
    assert portal.get(f"/publico/cnpj/{CNPJ}", headers=TOKEN).status_code == 403
    siteverify.update(hostname="outro.exemplo.test", action="cnpj")
    assert portal.get(f"/publico/cnpj/{CNPJ}", headers=TOKEN).status_code == 403
    siteverify.update(hostname=host, action="login")
    assert portal.get(f"/publico/cnpj/{CNPJ}", headers=TOKEN).status_code == 403
    for estranho in ([host], {"h": host}, None, 1):  # fora do formato: recusa, não 500
        siteverify.update(hostname=estranho, action="cnpj")
        assert portal.get(f"/publico/cnpj/{CNPJ}", headers=TOKEN).status_code == 403
    for host in ("tschmid.com.br", "www.tschmid.com.br", "hero.tschmid.com.br"):
        siteverify.update(hostname=host, action="cnpj")
        assert portal.get(f"/publico/cnpj/{CNPJ}", headers=TOKEN).status_code == 200
    assert consulta == [CNPJ] * 3


def test_producao_ignora_portal_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("PORTAL_ORIGIN", "https://atacante.exemplo.test")
    get_publico_settings.cache_clear()
    assert get_publico_settings().origem == "https://tschmid.com.br"
    assert get_publico_settings().origens == ORIGENS
    monkeypatch.setenv("APP_ENV", "development")
    get_publico_settings.cache_clear()
    assert get_publico_settings().origem == "https://atacante.exemplo.test"  # só vale em dev


@pytest.mark.parametrize("corpo", [b"[]", b'"ok"', b"null", b"nao-json"])
def test_siteverify_fora_do_formato_503(
    portal: TestClient, consulta: list[str], monkeypatch: pytest.MonkeyPatch, corpo: bytes
) -> None:
    def post(_self: httpx.Client, url: str, **_kw: object) -> httpx.Response:
        return httpx.Response(200, content=corpo, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.Client, "post", post)  # o TestClient só faz GET aqui
    r = portal.get(f"/publico/cnpj/{CNPJ}", headers=TOKEN)
    assert (r.status_code, r.json()) == (503, {"detail": "verificacao_indisponivel"})
    assert consulta == []


def _cf(sucesso: bool, *codigos: str) -> bytes:
    return json.dumps({"success": sucesso, "error-codes": list(codigos)}).encode()


INDISPONIVEL = (503, "verificacao_indisponivel")
FALHOU = (403, "verificacao_falhou")


@pytest.mark.parametrize(
    ("status", "corpo", "esperado"),
    [
        (400, _cf(False, "invalid-input-secret"), INDISPONIVEL),
        (400, _cf(False, "missing-input-secret"), INDISPONIVEL),
        (400, _cf(False, "timeout-or-duplicate"), FALHOU),
        (200, _cf(False, "invalid-input-response"), FALHOU),
        (500, _cf(False), INDISPONIVEL),
        (400, b"<html>Bad Request</html>", INDISPONIVEL),
        # fora do 200 nunca aprova, mesmo com success:true
        (400, _cf(True), FALHOU),
        (403, _cf(True), INDISPONIVEL),
        (429, _cf(True), INDISPONIVEL),
        (204, b"", INDISPONIVEL),
    ],
)
def test_siteverify_status_e_error_codes(
    portal: TestClient,
    consulta: list[str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    status: int,
    corpo: bytes,
    esperado: tuple[int, str],
) -> None:
    """Só 200 dá veredito; 400 + JSON: token ruim = 403, segredo recusado = 503 com log;
    qualquer outro status ou corpo = 503 (fechado)."""

    def post(_self: httpx.Client, url: str, **_kw: object) -> httpx.Response:
        return httpx.Response(status, content=corpo, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.Client, "post", post)
    with caplog.at_level(logging.ERROR, logger="app.publico.seguranca"):
        r = portal.get(f"/publico/cnpj/{CNPJ}", headers=TOKEN)
    assert (r.status_code, r.json()) == (esperado[0], {"detail": esperado[1]})
    assert consulta == []
    if b"-input-secret" in corpo:
        assert "TURNSTILE_SECRET_KEY recusada" in caplog.text
    assert TOKEN["X-Turnstile-Token"] not in caplog.text
    assert "1x0000000000000000000000000000000AA" not in caplog.text


def test_turnstile_envia_segredo_token_e_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    enviados: list[dict[str, str]] = []

    def falso(dados: dict[str, str]) -> dict[str, Any]:
        enviados.append(dados)
        return {"success": True}

    monkeypatch.setattr(seguranca, "_siteverify", falso)
    seguranca.validar_turnstile(_req("127.0.0.1", TOKEN), "cnpj", "203.0.113.7")
    assert enviados == [
        {"secret": "1x0000000000000000000000000000000AA", "response": "token-ficticio",
         "remoteip": "203.0.113.7"}
    ]  # fmt: skip


# --- projeção e situações do CNPJ ---


def test_projecao_brasilapi_e_receitaws() -> None:
    p = consulta_cnpj._projetar(
        {"razao_social": "CORRETORA FICTICIA LTDA", "descricao_tipo_de_logradouro": "RUA",
         "logradouro": "DAS FLORES", "numero": "10", "complemento": "", "bairro": "CENTRO",
         "municipio": "VITORIA", "uf": "ES", "cep": "29000000", "email": "x@exemplo.com"}
    )  # fmt: skip
    end = p["endereco"]
    assert p["razao_social"] == "CORRETORA FICTICIA LTDA"
    assert end.logradouro == "RUA DAS FLORES" and end.cep == "29000000"
    assert end.complemento is None
    p = consulta_cnpj._projetar(
        {"nome": "OUTRA FICTICIA", "logradouro": "AV. BRASIL", "cep": "29.000-100", "uf": "ES"}
    )
    assert p["razao_social"] == "OUTRA FICTICIA" and p["endereco"].cep == "29000100"
    assert p["cnae_principal"] is None and p["telefones"] == [] and p["socios"] == []


# respostas fictícias no formato de cada fonte (nada sai para a rede)
BRASILAPI_COMPLETA = {
    "razao_social": "CORRETORA FICTICIA LTDA", "nome_fantasia": "FICTICIA SEGUROS",
    "descricao_situacao_cadastral": "ATIVA", "data_situacao_cadastral": "2005-11-03",
    "data_inicio_atividade": "2001-02-01", "natureza_juridica": "Sociedade Empresária Limitada",
    "porte": "MICRO EMPRESA", "capital_social": 10000.5, "cnae_fiscal": 6622300,
    "cnae_fiscal_descricao": "Corretores e agentes de seguros",
    "cnaes_secundarios": [{"codigo": 6630400, "descricao": "Gestão de fundos"},
                          {"codigo": 0, "descricao": ""}],
    "ddd_telefone_1": "2733334444", "ddd_telefone_2": "", "email": "Contato@Exemplo.test",
    "qsa": [{"nome_socio": "FULANO FICTICIO", "qualificacao_socio": "Sócio-Administrador",
             "cnpj_cpf_do_socio": "***000000**"}],
    "opcao_pelo_simples": True, "opcao_pelo_mei": False,
    "logradouro": "DAS FLORES", "municipio": "VITORIA", "uf": "ES",
}  # fmt: skip
RECEITAWS_COMPLETA = {
    "nome": "CORRETORA FICTICIA LTDA", "fantasia": "", "situacao": "BAIXADA",
    "data_situacao": "03/11/2005", "abertura": "01/02/2001",
    "natureza_juridica": "206-2 - Sociedade Empresária Limitada", "porte": "DEMAIS",
    "capital_social": "10000.50",
    "atividade_principal": [{"code": "66.22-3-00", "text": "Corretores e agentes de seguros"}],
    "atividades_secundarias": [{"code": "00.00-0-00", "text": "Não informada"}],
    "telefone": "(27) 3333-4444 / (27) 99999-8888", "email": "",
    "qsa": [{"nome": "FULANO FICTICIO", "qual": "49-Sócio-Administrador"}],
    "simples": {"optante": False}, "simei": {"optante": False},
}  # fmt: skip


def test_projecao_completa_brasilapi() -> None:
    p = consulta_cnpj._projetar(BRASILAPI_COMPLETA)
    assert p["nome_fantasia"] == "FICTICIA SEGUROS" and p["situacao_cadastral"] == "ATIVA"
    assert p["data_situacao_cadastral"] == date(2005, 11, 3)
    assert p["data_abertura"] == date(2001, 2, 1)
    assert p["natureza_juridica"] == "Sociedade Empresária Limitada"
    assert p["porte"] == "MICRO EMPRESA" and p["capital_social"] == 10000.5
    assert p["cnae_principal"] == consulta_cnpj.Cnae(
        codigo="6622-3/00", descricao="Corretores e agentes de seguros"
    )
    assert [c.codigo for c in p["cnaes_secundarios"]] == ["6630-4/00"]
    assert p["telefones"] == ["2733334444"] and p["email"] == "contato@exemplo.test"
    # do sócio só a qualificação (nome e documento mascarado da fonte não saem)
    assert p["socios"] == [consulta_cnpj.Socio(qualificacao="Sócio-Administrador")]
    assert (p["simples"], p["mei"]) == (True, False)


def test_cnae_inteiro_com_zero_a_esquerda() -> None:
    assert consulta_cnpj._cnae(111301, None) == consulta_cnpj.Cnae(
        codigo="0111-3/01", descricao=None
    )
    assert consulta_cnpj._cnae("01.11-3-01", "x") is not None
    assert consulta_cnpj._cnae(0, "") is None


@pytest.mark.parametrize("valor", [float("nan"), float("inf"), "-inf", "1e400", "NaN"])
def test_capital_nao_finito_vira_none(valor: object) -> None:
    assert consulta_cnpj._capital(valor) is None


def test_projecao_completa_receitaws() -> None:
    p = consulta_cnpj._projetar(RECEITAWS_COMPLETA)
    assert p["nome_fantasia"] is None and p["situacao_cadastral"] == "BAIXADA"
    assert p["data_situacao_cadastral"] == date(2005, 11, 3)
    assert p["data_abertura"] == date(2001, 2, 1)
    assert p["porte"] == "DEMAIS" and p["capital_social"] == 10000.5
    assert p["cnae_principal"] is not None and p["cnae_principal"].codigo == "6622-3/00"
    assert p["cnaes_secundarios"] == []
    assert p["telefones"] == ["2733334444", "27999998888"] and p["email"] is None
    assert p["socios"][0].qualificacao == "49-Sócio-Administrador"
    assert (p["simples"], p["mei"]) == (False, False)


def test_consulta_devolve_campos_da_receita_sem_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(consulta_cnpj, "_receita", lambda _c, _l: ("ok", BRASILAPI_COMPLETA))
    monkeypatch.setattr(consulta_cnpj, "_susep", lambda _c, _l: None)
    with caplog.at_level(logging.DEBUG):
        saida = consulta_cnpj.consultar(CNPJ)
    assert saida is not None and saida.email == "contato@exemplo.test"
    assert len(saida.socios) == 1 and saida.cnae_principal is not None
    assert "FULANO" not in saida.model_dump_json()
    for dado in ("contato@exemplo.test", "2733334444", "FULANO"):
        assert dado not in caplog.text


def test_consulta_distingue_susep_ausente_de_falha(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(consulta_cnpj, "_receita", lambda _c, _l: ("falha", None))
    monkeypatch.setattr(consulta_cnpj, "_susep", lambda _c, _l: None)
    assert consulta_cnpj.consultar(CNPJ) == consulta_cnpj.CnpjSaida(
        receita="falha", susep="ausente"
    )
    monkeypatch.setattr(consulta_cnpj, "_susep", lambda _c, _l: "falha")
    saida = consulta_cnpj.consultar(CNPJ)
    assert saida is not None and saida.susep == "falha"
    monkeypatch.setattr(consulta_cnpj, "_receita", lambda _c, _l: ("ok", {"razao_social": "F"}))
    monkeypatch.setattr(consulta_cnpj, "_susep", lambda _c, _l: ("123456", "ATIVO"))
    saida = consulta_cnpj.consultar(CNPJ)
    assert saida is not None
    assert (saida.susep, saida.susep_codigo, saida.susep_situacao) == ("ok", "123456", "ATIVO")


SUSEP_RESPOSTA = {
    "retorno": {
        "totalRegistros": 1,
        "registros": [
            {"corretorId": "00000000-0000-4000-8000-000000000001", "cpfCnpj": CNPJ,
             "protocolo": "900000001", "nome": "NOME FICTICIO",
             "situacao": "ATIVO", "recadastrado": True, "produtos": "X"}
        ],
    }
}  # fmt: skip


def test_susep_cache_so_projecao_minima(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(consulta_cnpj, "CACHE_SUSEP", tmp_path)
    monkeypatch.setattr(susep, "_buscar", lambda *_a: SUSEP_RESPOSTA)
    assert consulta_cnpj._susep(CNPJ, time.monotonic() + 5) == ("900000001", "ATIVO")
    [arquivo] = list(tmp_path.iterdir())
    assert CNPJ not in arquivo.name
    gravado = json.loads(arquivo.read_text())
    assert gravado.keys() == {"numero", "situacao", "ts"}  # validade: TTL_SUSEP
    assert (gravado["numero"], gravado["situacao"]) == ("900000001", "ATIVO")
    monkeypatch.setattr(susep, "_buscar", _proibido)  # segunda vez, só o cache
    assert consulta_cnpj._susep(CNPJ, time.monotonic() + 5) == ("900000001", "ATIVO")
    arquivo.write_text(json.dumps(SUSEP_RESPOSTA))  # formato antigo/cheio: ignorado
    assert consulta_cnpj._ler_cache(CNPJ) == "falha"


def test_falha_de_cache_nao_derruba_nem_loga_cnpj(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    bloqueio = tmp_path / "arquivo"
    bloqueio.write_text("")
    monkeypatch.setattr(consulta_cnpj, "CACHE_SUSEP", bloqueio / "cache")  # mkdir falha
    monkeypatch.setattr(susep, "_buscar", lambda *_a: SUSEP_RESPOSTA)
    monkeypatch.setattr(consulta_cnpj, "_receita", lambda _c, _l: ("ok", {"razao_social": "F"}))
    with caplog.at_level(logging.DEBUG):
        saida = consulta_cnpj.consultar(CNPJ)
    assert saida is not None and (saida.receita, saida.susep) == ("ok", "ok")
    assert CNPJ not in caplog.text


def test_erro_inesperado_na_susep_mantem_a_receita(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def explode(cnpj: str, _l: float) -> None:
        raise RuntimeError(cnpj)

    monkeypatch.setattr(consulta_cnpj, "_susep", explode)
    monkeypatch.setattr(consulta_cnpj, "_receita", lambda _c, _l: ("ok", {"razao_social": "F"}))
    with caplog.at_level(logging.DEBUG):
        saida = consulta_cnpj.consultar(CNPJ)
    assert saida is not None and (saida.receita, saida.razao_social) == ("ok", "F")
    assert saida.susep == "falha" and CNPJ not in caplog.text


def test_timeout_segura_a_vaga_ate_o_fim(monkeypatch: pytest.MonkeyPatch) -> None:
    """Estourado o orçamento a resposta sai, mas a vaga só volta quando o trabalho acaba."""
    solta = threading.Event()

    def lenta(_c: str, _l: float) -> tuple[str, None]:
        solta.wait(5)
        return "falha", None

    monkeypatch.setattr(consulta_cnpj, "ORCAMENTO", 0.1)
    monkeypatch.setattr(consulta_cnpj, "_receita", lenta)
    monkeypatch.setattr(consulta_cnpj, "_susep", lambda _c, _l: None)
    try:
        inicio = time.monotonic()
        for _ in range(2):
            saida = consulta_cnpj.consultar(CNPJ)
            assert saida is not None and saida.receita == "falha"
        assert time.monotonic() - inicio < 1
        assert consulta_cnpj.consultar(CNPJ) is None  # 2 consultas ainda em andamento: 503
    finally:
        solta.set()
    for _ in range(100):
        if consulta_cnpj._vagas.acquire(blocking=False):
            consulta_cnpj._vagas.release()
            break
        time.sleep(0.02)
    monkeypatch.setattr(consulta_cnpj, "_receita", lambda _c, _l: ("ok", {"razao_social": "F"}))
    saida = consulta_cnpj.consultar(CNPJ)
    assert saida is not None and saida.receita == "ok"


def test_consulta_pendurada_perde_a_vaga_no_prazo(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """#233: trabalho que nunca termina não prende a vaga para sempre."""
    solta = threading.Event()

    def pendura(_c: str, _l: float) -> tuple[str, None]:
        solta.wait(10)
        return "falha", None

    monkeypatch.setattr(consulta_cnpj, "ORCAMENTO", 0.05)
    monkeypatch.setattr(consulta_cnpj, "PRAZO_VAGA", 0.3)
    monkeypatch.setattr(consulta_cnpj, "_receita", pendura)
    monkeypatch.setattr(consulta_cnpj, "_susep", lambda _c, _l: None)
    try:
        with caplog.at_level(logging.WARNING):
            for _ in range(2):
                assert consulta_cnpj.consultar(CNPJ) is not None
            assert consulta_cnpj.consultar(CNPJ) is None  # vagas tomadas: 503
            time.sleep(0.5)
            monkeypatch.setattr(
                consulta_cnpj, "_receita", lambda _c, _l: ("ok", {"razao_social": "F"})
            )
            saida = consulta_cnpj.consultar(CNPJ)
        assert saida is not None and saida.receita == "ok"
        assert "vaga liberada" in caplog.text and CNPJ not in caplog.text
    finally:
        solta.set()


def test_cliente_corta_o_pedido_no_orcamento() -> None:
    """Timeout de cada GET = min(TIMEOUT_HTTP, o que resta); sem prazo, nem envia."""
    vistos: list[dict[str, float]] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        vistos.append(pedido.extensions["timeout"])
        return httpx.Response(200, json={})

    with consulta_cnpj._cliente(time.monotonic() + 1.5) as c:
        c._transport = httpx.MockTransport(responder)
        c.get("https://exemplo.invalid/")
    assert 0 < vistos[0]["read"] <= 1.5 < consulta_cnpj.TIMEOUT_HTTP
    with consulta_cnpj._cliente(time.monotonic() - 1) as c:
        c._transport = httpx.MockTransport(responder)
        with pytest.raises(consulta_cnpj._Estourou):
            c.get("https://exemplo.invalid/")
    assert len(vistos) == 1


def test_cliente_usa_ipv4() -> None:
    with consulta_cnpj._cliente(time.monotonic() + 1) as c:
        transporte = c._transport
        assert isinstance(transporte, httpx.HTTPTransport)
        assert transporte._pool._local_address == "0.0.0.0"


def test_log_do_httpx_nao_traz_o_cnpj(caplog: pytest.LogCaptureFixture) -> None:
    urls = [
        receita.BRASILAPI.format(CNPJ),
        receita.RECEITAWS.format(CNPJ),
        f"{susep.URL}?cpfCnpj={CNPJ}&page=1",
    ]
    with (
        caplog.at_level(logging.DEBUG, logger="httpx"),  # o app deixa o httpx em WARNING
        consulta_cnpj._cliente(time.monotonic() + 5) as c,
    ):
        c._transport = httpx.MockTransport(lambda _p: httpx.Response(200, json={}))
        for url in urls:
            c.get(url)
    assert caplog.text.count("[mascarado]") == len(urls)
    assert CNPJ not in caplog.text
    for url in urls:  # o filtro desta consulta, sem depender do de base_corretores.rotas
        reg = logging.LogRecord(
            "httpx", logging.INFO, "", 0, "%s %s", ("GET", httpx.URL(url)), None
        )
        assert consulta_cnpj._ocultar_cnpj(reg) and CNPJ not in reg.getMessage()


# --- papel da conexão ---


def test_engine_publico_recusa_crm_app() -> None:
    engine = make_publico_engine(db_url("DATABASE_URL"))
    try:
        with pytest.raises(RuntimeError, match="crm_publico"), engine.connect():
            pass
    finally:
        engine.dispose()


def test_engine_publico_aceita_crm_publico(com_banco: None) -> None:
    engine = make_publico_engine(db_url("PUBLICO_DATABASE_URL"))
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT current_user")).scalar_one() == "crm_publico"
    finally:
        engine.dispose()


def test_limite_cheio_recusa_chave_nova_sem_crescer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seguranca.Limite, "MAX_CHAVES", 3)
    limite = seguranca.Limite(maximo=5, janela=60)
    assert all(limite.permitir(f"ip{i}") for i in range(3))
    assert limite.permitir("ip3") is False  # cheio e nada expirado: falha fechada
    assert limite.permitir("ip0") is True  # chave já conhecida segue
    assert len(limite._marcas) == 3


def test_pedido_sem_captcha_nao_gasta_cota_global(
    portal: TestClient, consulta: list[str], siteverify: dict[str, Any]
) -> None:
    for _ in range(3):
        assert portal.get(f"/publico/cnpj/{CNPJ}").status_code == 403
    assert rotas.LIMITES["cnpj_global"]._marcas.get("*") is None
