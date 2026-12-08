"""Spec 012 (#16): logs JSON, request id, mascaramento, 500/422 sem eco. Só marcadores fictícios."""

import asyncio
import io
import json
import logging
import os
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import APIRouter, BackgroundTasks
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from starlette.requests import Request

from app import main as app_main
from app.auth.rotas import AceitarConviteIn, LoginIn
from app.logs import FALHA, JsonMascarado, configurar_logs, mascarar, mascarar_valor
from app.main import app, validacao_sem_eco
from app.settings import get_settings

BACKEND = Path(__file__).resolve().parents[1]
CPF = "12345678909"  # válido, fictício
CPF_PONTUADO = "123.456.789-09"
CNPJ = "11222333000181"  # válido, fictício
EMAIL = "fulano@exemplo.test"
TELEFONE = "11987654321"
TOKEN = "tok-ficticio-123"
MARCADORES = (CPF, CPF_PONTUADO, CNPJ, EMAIL, TOKEN, "987654321")


def sem_marcadores(texto: str) -> None:
    for marcador in MARCADORES:
        assert marcador not in texto, marcador


class Captura:
    def __init__(self) -> None:
        self.stream = io.StringIO()

    @property
    def texto(self) -> str:
        return self.stream.getvalue()

    def linhas(self) -> list[dict[str, Any]]:
        return [json.loads(linha) for linha in self.texto.splitlines() if linha.strip()]


@pytest.fixture
def logs(monkeypatch: pytest.MonkeyPatch) -> Iterator[Captura]:
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    captura = Captura()
    configurar_logs("development", stream=captura.stream)
    yield captura
    configurar_logs(get_settings().app_env)


def emitir(captura: Captura, *args: Any, **kwargs: Any) -> dict[str, Any]:
    logging.getLogger("app.teste").info(*args, **kwargs)
    return captura.linhas()[-1]


# --- mascaramento (regra 5) ---


def test_cpf_e_email_em_args(logs: Captura) -> None:
    linha = emitir(logs, "cpf %s email %s", CPF_PONTUADO, EMAIL)
    sem_marcadores(logs.texto)
    assert linha["msg"] == "cpf ***.***.***-09 email f***@e***.test"
    assert set(linha) >= {"ts", "nivel", "logger", "msg", "request_id"}


def test_args_mapeados_dict_e_modelos(logs: Captura) -> None:
    emitir(logs, "%(dados)s", {"dados": {"cpf": CPF, "authorization": f"Bearer {TOKEN}"}})
    emitir(logs, "login %r", LoginIn(email=EMAIL, senha=TOKEN + "-xyz"))
    emitir(logs, "aceite %s", AceitarConviteIn(token=TOKEN, senha=TOKEN + "-xyz"))
    emitir(logs, "texto %s", f"senha={TOKEN} cookie: crm_sessao={TOKEN}; Bearer {TOKEN}")
    sem_marcadores(logs.texto)
    assert "[omitido]" in logs.texto


def test_extra_com_segredos_e_nomes(logs: Captura) -> None:
    linha = emitir(
        logs,
        "evento",
        extra={
            "authorization": f"Bearer {TOKEN}",
            "cookie": "crm_sessao=abc123def",
            "nome_segurado": "Fulano Fictício",
            "telefone": TELEFONE,
            "documento": CNPJ,
            "apolice": "12345678909",
        },
    )
    assert linha["authorization"] == linha["cookie"] == linha["nome_segurado"] == "[omitido]"
    assert linha["telefone"] == "(**) *****-4321"
    assert linha["documento"] == "**.***.***/****-81"
    assert linha["apolice"] == "12345678909"  # contexto: apólice não é dado pessoal
    assert "abc123def" not in logs.texto and TOKEN not in logs.texto


def test_args_mapeados_usam_chave_antes_de_interpolar(logs: Captura) -> None:
    linha = emitir(
        logs,
        "%(email)s %(nome)s %(senha)s %(telefone)s %(status)d",
        {
            "email": EMAIL,
            "nome": "Nome Fictício",
            "senha": TOKEN,
            "telefone": 27991001000,
            "status": 200,
        },
    )
    assert linha["msg"] == "f***@e***.test [omitido] [omitido] (**) *****-1000 200"
    sem_marcadores(logs.texto)


def test_extras_mascaram_chaves_dinamicas_e_inteiros(logs: Captura) -> None:
    linha = emitir(
        logs,
        "evento",
        extra={
            EMAIL: {int(CPF): [int(CPF), int(CNPJ), int(TELEFONE), 42, True]},
            "status": 200,
            "duracao_ms": int(TELEFONE),
        },
    )
    assert linha["f***@e***.test"] == {
        "***.***.***-09": ["***.***.***-09", "**.***.***/****-81", "(**) *****-4321", 42, True]
    }
    assert type(linha["status"]) is int and linha["status"] == 200
    assert type(linha["duracao_ms"]) is int and linha["duracao_ms"] == int(TELEFONE)
    sem_marcadores(json.dumps(linha["f***@e***.test"]))


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        (CPF_PONTUADO, "***.***.***-09"),
        (CPF, "***.***.***-09"),
        ("11.222.333/0001-81", "**.***.***/****-81"),
        (CNPJ, "**.***.***/****-81"),
        ("fulano+tag@exemplo.test", "f***@e***.test"),
        ("+55 (11) 98765-4321", "(**) *****-4321"),
        ("(11) 3456-7890", "(**) *****-7890"),
        ("27 99100 1000", "(**) *****-1000"),
        ("+55 27 99100 1000", "(**) *****-1000"),
        ("5511987654321", "(**) *****-4321"),
        (TELEFONE, "(**) *****-4321"),
        ("/cnpj/11222333000181?token=tok-ficticio", "/cnpj/**.***.***/****-81"),
        ("/corretores/123%2E456%2E789-09", "/corretores/***.***.***-09"),
        ("Authorization: Bearer abc.def", "Authorization: [omitido]"),
        ("senha=minha senha secreta", "senha=[omitido]"),
        ("Authorization: Bearer abc def", "Authorization: [omitido]"),
        ("Bearer abc def", "Bearer [omitido]"),
        ("Cookie: a=1; sessao=xyz", "Cookie: [omitido]"),
        ('{"cookie": "a=1; sessao=xyz", "status": 200}', '{"cookie": "[omitido]", "status": 200}'),
    ],
)
def test_mascaras(entrada: str, esperado: str) -> None:
    assert mascarar(entrada) == esperado


@pytest.mark.parametrize(
    "neutro",
    ["apólice 10000000001", "proposta 123", "ok? sim", "lote 2026-12-01", "id 42", "0123456789"],
)
def test_negativos_nao_mascarados(neutro: str) -> None:
    """11 dígitos que não são CPF nem celular (apólice) e textos comuns ficam como estão."""
    assert mascarar(neutro) == neutro


def test_mascarar_valor_aninhado() -> None:
    saida = mascarar_valor({"dados": [{"senha": "x", "email": EMAIL}], "nome": "Fulano"})
    assert saida == {
        "dados": [{"senha": "[omitido]", "email": "f***@e***.test"}],
        "nome": "[omitido]",
    }


def test_falha_no_mascaramento_nao_derruba(logs: Captura, monkeypatch: pytest.MonkeyPatch) -> None:
    class ReprQuebrado:
        def __repr__(self) -> str:
            raise RuntimeError(EMAIL)

    registro = logging.makeLogRecord({"msg": "objeto %s", "args": (ReprQuebrado(),)})
    assert json.loads(JsonMascarado().format(registro))["msg"] == FALHA
    monkeypatch.setattr("app.logs.mascarar", lambda _t: 1 / 0)
    r = TestClient(app).get("/health")
    assert r.status_code == 200
    linhas = logs.linhas()
    assert linhas[-1]["msg"] == FALHA and linhas[-1]["request_id"] == r.headers["X-Request-ID"]
    sem_marcadores(logs.texto)


# --- níveis e origens ruidosas (regras 3 e 10) ---


def test_niveis_por_ambiente(logs: Captura, monkeypatch: pytest.MonkeyPatch) -> None:
    configurar_logs("production", stream=logs.stream)
    assert logging.getLogger().level == logging.INFO
    for nome in ("httpx", "httpcore", "sqlalchemy.engine"):
        assert logging.getLogger(nome).level == logging.WARNING
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    configurar_logs("production", stream=logs.stream)
    assert logging.getLogger().level == logging.DEBUG
    assert logging.getLogger("httpx").level == logging.WARNING


def test_debug_nao_solta_payload_de_httpx_nem_sqlalchemy(
    logs: Captura, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    configurar_logs("development", stream=logs.stream)
    for nome in ("httpx", "httpcore", "sqlalchemy.engine", "sqlalchemy.pool"):
        logging.getLogger(nome).setLevel(logging.DEBUG)  # alguém forçou DEBUG na origem
    transporte = httpx.MockTransport(lambda _r: httpx.Response(200, json={"cpf": CPF}))
    with httpx.Client(transport=transporte) as cliente:
        cliente.get(f"https://api.exemplo.test/cnpj/{CNPJ}?token={TOKEN}")
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        conn.execute(text("SELECT :c"), {"c": CPF}).all()
    engine.dispose()
    logging.getLogger("httpx").warning("falhou %s", f"https://x.test/cnpj/{CNPJ}?token={TOKEN}")
    linhas = logs.linhas()  # toda linha é JSON único
    assert [linha["logger"] for linha in linhas] == ["httpx"]
    sem_marcadores(logs.texto)


# --- request id, acesso e 500 (regras 1, 2 e 7) ---

rotas_teste = APIRouter()


@rotas_teste.get("/_teste/erro")
def _erro() -> None:
    raise ValueError(f"falhou para {EMAIL} cpf {CPF}")


@rotas_teste.get("/_teste/integridade")
def _integridade() -> None:
    try:
        raise RuntimeError(f'DETAIL: Key (email)=({EMAIL}) já existe; INSERT ... "{CPF}"')
    except RuntimeError as orig:
        raise IntegrityError(f"INSERT INTO x VALUES ('{CPF}')", {"c": CPF}, orig) from orig


@rotas_teste.get("/_teste/fundo")
def _fundo(tarefas: BackgroundTasks) -> dict[str, str]:
    def falha() -> None:
        raise ValueError(EMAIL)

    tarefas.add_task(falha)
    return {"ok": "sim"}


@rotas_teste.get("/_teste/stream")
def _stream() -> StreamingResponse:
    def gerar() -> Iterator[bytes]:
        yield b"inicio"
        raise ValueError(CPF)

    return StreamingResponse(gerar())


@pytest.fixture
def com_rotas_teste() -> Iterator[TestClient]:
    antes = list(app.router.routes)
    app.include_router(rotas_teste)
    try:
        yield TestClient(app)
    finally:
        app.router.routes[:] = antes


def _por_logger(captura: Captura, nome: str) -> list[dict[str, Any]]:
    return [linha for linha in captura.linhas() if linha["logger"] == nome]


def test_500_generico_um_log_e_request_id(logs: Captura, com_rotas_teste: TestClient) -> None:
    r = com_rotas_teste.get("/_teste/erro")
    assert r.status_code == 500
    rid = r.headers["X-Request-ID"]
    assert r.json() == {"detail": "Erro interno", "request_id": rid}
    sem_marcadores(r.text)
    assert "ValueError" not in r.text and "Traceback" not in r.text
    erros = _por_logger(logs, "app.erro")
    assert len(erros) == 1 and erros[0]["request_id"] == rid
    assert erros[0]["excecao"].startswith("ValueError") and "_erro" in erros[0]["excecao"]
    acesso = _por_logger(logs, "app.acesso")[-1]
    assert acesso["request_id"] == rid and acesso["status"] == 500
    assert acesso["rota"] == "/_teste/erro"
    assert all(
        linha["logger"] not in ("uvicorn.error", "uvicorn.access") for linha in logs.linhas()
    )
    sem_marcadores(logs.texto)


def test_excecao_do_driver_sem_detail_nem_sql(logs: Captura, com_rotas_teste: TestClient) -> None:
    assert com_rotas_teste.get("/_teste/integridade").status_code == 500
    erro = _por_logger(logs, "app.erro")[0]["excecao"]
    assert erro.startswith("IntegrityError") and "Causada por: RuntimeError" in erro
    assert "DETAIL" not in erro and "INSERT" not in erro
    sem_marcadores(logs.texto)


def test_excecao_em_middleware_fundo_e_stream(
    logs: Captura, com_rotas_teste: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def quebra(_token: str) -> str:
        raise RuntimeError(EMAIL)

    monkeypatch.setattr(app_main, "papel_da_sessao", quebra)
    com_rotas_teste.cookies.set("crm_sessao", TOKEN)
    com_rotas_teste.cookies.set("__Host-crm_sessao", TOKEN)
    r = com_rotas_teste.get("/corretores")
    assert r.status_code == 500 and r.json()["detail"] == "Erro interno"
    com_rotas_teste.cookies.clear()
    assert com_rotas_teste.get("/_teste/fundo").status_code == 200
    stream = com_rotas_teste.get("/_teste/stream")
    assert stream.status_code == 200  # cabeçalho já saiu: só loga
    assert len(_por_logger(logs, "app.erro")) == 3
    assert [linha["status"] for linha in _por_logger(logs, "app.acesso")] == [500, 200, 200]
    sem_marcadores(logs.texto + r.text + stream.text)


def test_request_id_sempre_interno(logs: Captura) -> None:
    cliente = TestClient(app)
    alheio = str(uuid.uuid4())
    respostas = [
        cliente.get("/health"),
        cliente.get("/health", headers={"X-Request-ID": alheio}),
        cliente.get("/health", headers=[("X-Request-ID", CPF), ("X-Request-ID", alheio)]),
        cliente.get("/health", headers={"X-Request-ID": "x" * 10_000}),
    ]
    ids = [r.headers["X-Request-ID"] for r in respostas]
    assert len(set(ids)) == 4 and alheio not in ids
    assert all(uuid.UUID(i).version == 4 for i in ids)
    assert [linha["request_id"] for linha in _por_logger(logs, "app.acesso")] == ids
    sem_marcadores(logs.texto)


def test_request_id_concorrente(logs: Captura) -> None:
    async def rodar() -> list[httpx.Response]:
        transporte = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transporte, base_url="http://t") as cliente:
            return await asyncio.gather(*(cliente.get("/health") for _ in range(20)))

    respostas = asyncio.run(rodar())
    ids = {r.headers["X-Request-ID"] for r in respostas}
    assert len(ids) == 20
    assert {linha["request_id"] for linha in _por_logger(logs, "app.acesso")} == ids


def test_cors_expoe_request_id() -> None:
    origem = get_settings().frontend_origin
    if not origem:
        pytest.skip("FRONTEND_ORIGIN não definida")
    r = TestClient(app).get("/health", headers={"Origin": origem})
    assert "X-Request-ID" in r.headers["access-control-expose-headers"]


def test_acesso_com_rota_template_sem_query_nem_ip(logs: Captura) -> None:
    cliente = TestClient(app)
    cliente.get(f"/corretores?busca={CPF}")
    cliente.get(f"/corretores/{uuid.uuid4()}?token={TOKEN}")
    cliente.get("/nao/existe/123%2E456%2E789-09")
    rotas = [(linha["rota"], linha["metodo"]) for linha in _por_logger(logs, "app.acesso")]
    assert rotas == [
        ("/corretores", "GET"),
        ("/corretores/{corretor_id}", "GET"),
        ("<nao_mapeada>", "GET"),
    ]
    assert "testclient" not in logs.texto and "127.0.0.1" not in logs.texto
    sem_marcadores(logs.texto)


# --- 422 sem eco (regra 7) ---


def test_422_login_sem_eco(logs: Captura) -> None:
    origem = get_settings().frontend_origin
    if not origem:
        pytest.skip("FRONTEND_ORIGIN não definida")
    cliente = TestClient(app, headers={"Origin": origem, "X-Requested-With": "crm"})
    r = cliente.post("/auth/login", json={"email": EMAIL, "senha": "tok-fict", f"cpf_{CPF}": 1})
    assert r.status_code == 422
    sem_marcadores(r.text + logs.texto)
    assert "tok-fict" not in r.text + logs.texto
    assert all(set(e) == {"type", "loc", "msg"} for e in r.json()["detail"])


def test_422_aninhado_loc_e_msg_sem_eco() -> None:
    erro = RequestValidationError(
        [
            {"type": "missing", "loc": ("body", "itens", 0, CPF), "msg": "Field required"},
            {"type": "value_error", "loc": ("body", "email"), "msg": f"Value error, {EMAIL}"},
            {
                "type": "value_error",
                "loc": ("body", "nome"),
                "msg": "Value error, Fulano inválido",
                "input": "Fulano",
            },
            {"type": "value_error", "loc": ("body",), "msg": "Value error, SUSEP obrigatória"},
            {"type": "string_pattern_mismatch", "loc": ("query", "busca"), "msg": f"x {CPF}"},
        ]
    )
    interno = Request({"type": "http", "path": "/corretores", "query_string": b"", "headers": []})
    resposta = asyncio.run(validacao_sem_eco(interno, erro))
    corpo = json.loads(bytes(resposta.body))["detail"]
    assert [e["loc"] for e in corpo] == [
        ["body", "itens", 0, "campo_desconhecido"],
        ["body", "email"],
        ["body", "nome"],
        ["body"],
        ["query", "busca"],
    ]
    assert [e["msg"] for e in corpo] == [
        "Campo obrigatório",
        "Valor inválido",
        "Valor inválido",
        "Value error, SUSEP obrigatória",
        "Formato inválido",
    ]


# --- CLI e alembic (mesma política) ---

# Socket inexistente: falha na hora (TCP em porta fechada pode travar no WSL).
URL_FALHA = f"postgresql://{TOKEN}:{TOKEN}@/{CPF}?host=/nao-existe-crm&connect_timeout=2"


def _rodar(*cmd: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "MIGRATION_DATABASE_URL": URL_FALHA, "APP_ENV": "production"}
    return subprocess.run(cmd, cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60)


def test_cli_falha_sem_vazar_no_stderr() -> None:
    r = _rodar(sys.executable, "-m", "app.cli", "expurgar-auditoria")
    assert r.returncode == 1
    sem_marcadores(r.stderr + r.stdout)
    assert "OperationalError" in r.stderr and "Traceback" not in r.stderr
    for linha in r.stderr.splitlines():
        json.loads(linha)


def test_alembic_falha_sem_vazar_no_stderr() -> None:
    r = _rodar("alembic", "current")
    assert r.returncode != 0
    sem_marcadores(r.stderr + r.stdout)
    assert "OperationalError" in r.stderr


# --- servidor real (uvicorn) ---


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_uvicorn_real_sem_ip_nem_caminho_bruto() -> None:
    if not os.environ.get("DATABASE_URL") or not os.environ.get("AUTH_DATABASE_URL"):
        pytest.skip("DATABASE_URL/AUTH_DATABASE_URL não definidas")
    from tests.conftest import exige_crm_auth

    exige_crm_auth()
    porta = _porta_livre()
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(porta)],
        cwd=BACKEND,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        base = f"http://127.0.0.1:{porta}"
        for _ in range(100):
            try:
                httpx.get(f"{base}/health", timeout=1)
                break
            except httpx.TransportError:
                time.sleep(0.1)
        httpx.get(f"{base}/corretores?busca={CPF}&token={TOKEN}")
        httpx.get(f"{base}/nao/existe/123%2E456%2E789-09/{EMAIL}")
    finally:
        proc.terminate()
        saida, _ = proc.communicate(timeout=20)
    linhas = [json.loads(linha) for linha in saida.splitlines() if linha.strip()]
    acessos = [linha for linha in linhas if linha["logger"] == "app.acesso"]
    assert [a["rota"] for a in acessos] == ["/health", "/corretores", "<nao_mapeada>"]
    assert not any(linha["logger"] == "uvicorn.access" for linha in linhas)
    assert all(str(porta) not in json.dumps(a) for a in acessos)
    sem_marcadores(saida)


def test_query_com_espaco_codificado_removida_inteira() -> None:
    from app.logs import mascarar

    saida = mascarar("GET /busca?nome=Fulano%20Ficticio&cpf=52998224725 200")
    assert "Ficticio" not in saida
    assert "52998224725" not in saida
    assert "/busca" in saida
