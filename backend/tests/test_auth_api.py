"""Spec 005 pela API: login, sessão, convites, papéis, CSRF e 422 sem eco."""

import logging
import threading
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app import cli
from app.auth import seguranca
from app.auth.deps import DbDep, UsuarioAtualDep
from app.settings import get_settings
from tests.conftest import (
    SENHA,
    cadastrar_2fa,
    criar_inquilino,
    criar_sessao,
    criar_usuario,
    logar,
    novo_cliente,
)
from tests.test_auth_db import com_gestor

GESTORA = "gestora@exemplo.test"


class EspiaoHasher:
    """Conta as verificações Argon2 e os hashes usados (o real continua rodando)."""

    def __init__(self, real: Any) -> None:
        self.real = real
        self.hashes: list[str] = []

    def verify(self, senha_hash: str, senha: str) -> bool:
        self.hashes.append(senha_hash)
        resultado: bool = self.real.verify(senha_hash, senha)
        return resultado

    def hash(self, senha: str) -> str:
        resultado: str = self.real.hash(senha)
        return resultado


@pytest.fixture
def espiao(monkeypatch: pytest.MonkeyPatch) -> EspiaoHasher:
    e = EspiaoHasher(seguranca._hasher)
    monkeypatch.setattr(seguranca, "_hasher", e)
    return e


@pytest.fixture
def ambiente(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    """Troca variáveis de ambiente e recarrega Settings (cache limpo antes e depois)."""
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()


def convidar(gestor: TestClient, email: str, papel: str = "comercial") -> tuple[str, str]:
    r = gestor.post("/usuarios/convites", json={"email": email, "nome": "Fulana", "papel": papel})
    assert r.status_code == 201, r.text
    return r.json()["usuario_id"], r.json()["link"].split("#t=", 1)[1]


def aceitar(token: str) -> TestClient:
    c = novo_cliente()
    r = c.post("/auth/convites/aceitar", json={"token": token, "senha": SENHA})
    assert r.status_code == 202, r.text
    assert c.get("/auth/me").status_code == 401
    cadastrar_2fa(c)
    return c


def contar(owner_engine: Engine, sql: str, **params: Any) -> int:
    with owner_engine.connect() as conn:
        n: int = conn.execute(text(sql), params).scalar_one()
    return n


# --- CLI e login ---


def test_cli_cria_gestor_loga_e_recusa_segunda_vez(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": SENHA)
    assert cli.main(["criar-gestor", "--email", " Gestora@Exemplo.TEST ", "--nome", "G"]) == 0

    r = cliente.post("/auth/login", json={"email": GESTORA, "senha": SENHA})
    assert r.status_code == 202
    assert cliente.get("/auth/me").status_code == 401
    cadastrar_2fa(cliente)
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("crm_2fa=")
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
    assert "Domain" not in cookie
    assert cliente.get("/auth/me").json()["papel"] == "gestor"

    outro = ["criar-gestor", "--email", "outra@exemplo.test", "--nome", "Outra"]
    assert cli.main(outro) == 1
    assert SENHA not in capsys.readouterr().err


def test_cli_recusa_senha_curta(limpa_auth: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": "curta")
    assert cli.main(["criar-gestor", "--email", GESTORA, "--nome", "G"]) == 2


def test_login_falhas_sao_identicas_e_usam_argon2(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, espiao: EspiaoHasher
) -> None:
    criar_usuario(owner_engine, tenant, "ativa@exemplo.test")
    criar_usuario(owner_engine, tenant, "pendente@exemplo.test", senha=None)
    criar_usuario(owner_engine, tenant, "inativa@exemplo.test", ativo=False)
    casos = [
        ("ativa@exemplo.test", "senha-errada-1234"),
        ("ninguem@exemplo.test", SENHA),
        ("pendente@exemplo.test", SENHA),
        ("inativa@exemplo.test", SENHA),
    ]
    respostas = [cliente.post("/auth/login", json={"email": e, "senha": s}) for e, s in casos]
    assert {r.status_code for r in respostas} == {401}
    assert len({r.text for r in respostas}) == 1
    assert all("set-cookie" not in r.headers for r in respostas)
    # um Argon2 por tentativa, inclusive sem usuário (hash fictício)
    assert len(espiao.hashes) == 4
    assert espiao.hashes[1] == espiao.hashes[2] == espiao.hashes[3] == seguranca._hash_ficticio()


def test_sexta_falha_da_429_sem_argon2(
    cliente: TestClient, gestor: uuid.UUID, espiao: EspiaoHasher
) -> None:
    for _ in range(5):
        r = cliente.post("/auth/login", json={"email": GESTORA, "senha": "senha-errada-1234"})
        assert r.status_code == 401
    r = cliente.post("/auth/login", json={"email": " GESTORA@exemplo.test", "senha": SENHA})
    assert r.status_code == 429
    assert 1 <= int(r.headers["retry-after"]) <= 900
    assert len(espiao.hashes) == 5


def test_login_ok_limpa_tentativas_do_email(
    cliente: TestClient, gestor: uuid.UUID, owner_engine: Engine
) -> None:
    for _ in range(4):
        cliente.post("/auth/login", json={"email": GESTORA, "senha": "senha-errada-1234"})
    logar(cliente, GESTORA)
    assert contar(owner_engine, "SELECT count(*) FROM login_tentativas") == 0


def test_x_forwarded_for_so_com_proxy_confiavel(
    cliente: TestClient, gestor: uuid.UUID, owner_engine: Engine, ambiente: pytest.MonkeyPatch
) -> None:
    errado = {"email": GESTORA, "senha": "senha-errada-1234"}
    cliente.post("/auth/login", json=errado, headers={"X-Forwarded-For": "203.0.113.9"})
    ambiente.setenv("TRUSTED_PROXY", "testclient")  # o "socket" do TestClient
    get_settings.cache_clear()
    cliente.post("/auth/login", json=errado, headers={"X-Forwarded-For": "1.1.1.1, 203.0.113.9"})
    with owner_engine.connect() as conn:
        ips = conn.execute(text("SELECT ip FROM login_tentativas ORDER BY em")).scalars().all()
    assert ips == ["testclient", "203.0.113.9"]


def test_login_rotaciona_sessao(
    gestor_logado: TestClient, owner_engine: Engine, gestor: uuid.UUID
) -> None:
    antigo = gestor_logado.cookies["crm_sessao"]
    logar(gestor_logado, GESTORA)
    assert gestor_logado.cookies["crm_sessao"] != antigo
    assert contar(owner_engine, "SELECT count(*) FROM sessoes") == 1
    with novo_cliente() as velho:
        velho.cookies.set("crm_sessao", antigo)
        assert velho.get("/auth/me").status_code == 401


def test_cookie_fora_de_development(
    cliente: TestClient, gestor: uuid.UUID, ambiente: pytest.MonkeyPatch
) -> None:
    ambiente.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    r = cliente.post("/auth/login", json={"email": GESTORA, "senha": SENHA})
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-crm_2fa=")
    assert "Secure" in cookie and "HttpOnly" in cookie and "Path=/" in cookie
    assert "Domain" not in cookie


def test_logout_apaga_sessao_e_cookie(
    gestor_logado: TestClient, owner_engine: Engine, gestor: uuid.UUID
) -> None:
    token = gestor_logado.cookies["crm_sessao"]
    r = gestor_logado.post("/auth/logout")
    assert r.status_code == 204
    assert 'crm_sessao=""' in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]
    with novo_cliente() as c:
        c.cookies.set("crm_sessao", token)
        assert c.get("/auth/me").status_code == 401
    eventos = "SELECT array_agg(evento ORDER BY id) FROM auditoria_auth"
    with owner_engine.connect() as conn:
        assert conn.execute(text(eventos)).scalar_one() == ["mfa_adiado", "login_ok", "logout"]
        mascarado = conn.execute(text("SELECT email_mascarado FROM auditoria_auth")).first()
    assert mascarado is not None and mascarado[0] == "g***@e***.test"


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE sessoes SET ultimo_uso = now() - interval '13 hours'",
        "UPDATE sessoes SET expira_em_absoluto = now() - interval '1 second'",
    ],
)
def test_sessao_expirada_ou_adulterada_da_401(
    gestor_logado: TestClient, owner_engine: Engine, sql: str
) -> None:
    respostas = []
    with novo_cliente() as c:
        c.cookies.set("crm_sessao", gestor_logado.cookies["crm_sessao"] + "x")
        respostas.append(c.get("/auth/me"))
        c.cookies.set("crm_sessao", "inexistente")
        respostas.append(c.get("/auth/me"))
    with owner_engine.begin() as conn:
        conn.execute(text(sql))
    respostas.append(gestor_logado.get("/auth/me"))
    assert [r.status_code for r in respostas] == [401, 401, 401]
    assert len({r.text for r in respostas}) == 1


def test_renovacao_nao_recua_nem_passa_do_absoluto(
    gestor_logado: TestClient, owner_engine: Engine
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE sessoes SET ultimo_uso = now() + interval '1 hour',"
                " expira_em_absoluto = now() + interval '30 minutes'"
            )
        )
    assert gestor_logado.get("/auth/me").status_code == 200
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT ultimo_uso = expira_em_absoluto FROM sessoes")).scalar()


# --- convites ---


def test_convite_preview_aceite_e_reaceite(gestor_logado: TestClient, owner_engine: Engine) -> None:
    r = gestor_logado.post(
        "/usuarios/convites",
        json={"email": " Comercial@Exemplo.test", "nome": "Ciro", "papel": "comercial"},
    )
    assert r.status_code == 201
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    corpo = r.json()
    assert corpo["link"].startswith(f"{get_settings().frontend_origin}/convite#t=")
    token = corpo["link"].split("#t=", 1)[1]
    assert "?" not in corpo["link"]

    with novo_cliente() as anonimo:
        preview = anonimo.post("/auth/convites/preview", json={"token": token})
        assert preview.json() == {"nome": "Ciro"}
        assert preview.headers["cache-control"] == "no-store"
    novo = aceitar(token)
    me = novo.get("/auth/me").json()
    assert (me["email"], me["papel"]) == ("comercial@exemplo.test", "comercial")
    with novo_cliente() as anonimo:
        r2 = anonimo.post("/auth/convites/aceitar", json={"token": token, "senha": SENHA})
        assert r2.status_code == 404
        assert anonimo.post("/auth/convites/preview", json={"token": token}).status_code == 404
    resposta = novo_cliente().post(
        "/auth/login", json={"email": "comercial@exemplo.test", "senha": SENHA}
    )
    assert resposta.status_code == 202 and resposta.json()["etapa"] == "verificar"


def test_convite_email_existente_da_409(gestor_logado: TestClient) -> None:
    convidar(gestor_logado, "dup@exemplo.test")
    for email in ("dup@exemplo.test", "DUP@exemplo.test", GESTORA):
        r = gestor_logado.post(
            "/usuarios/convites", json={"email": email, "nome": "X", "papel": "comercial"}
        )
        assert r.status_code == 409


def test_convite_expirado_da_404(gestor_logado: TestClient, owner_engine: Engine) -> None:
    _, token = convidar(gestor_logado, "atrasado@exemplo.test")
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE convites SET expira_em = now() - interval '1 second'"))
    with novo_cliente() as c:
        assert c.post("/auth/convites/preview", json={"token": token}).status_code == 404
        r = c.post("/auth/convites/aceitar", json={"token": token, "senha": SENHA})
        assert r.status_code == 404


def test_reemitir_invalida_o_anterior_e_so_para_pendente(gestor_logado: TestClient) -> None:
    usuario_id, antigo = convidar(gestor_logado, "re@exemplo.test")
    r = gestor_logado.post(f"/usuarios/{usuario_id}/convite")
    assert r.status_code == 201
    novo = r.json()["link"].split("#t=", 1)[1]
    with novo_cliente() as c:
        assert c.post("/auth/convites/preview", json={"token": antigo}).status_code == 404
    aceitar(novo)
    assert gestor_logado.post(f"/usuarios/{usuario_id}/convite").status_code == 409
    assert gestor_logado.post(f"/usuarios/{uuid.uuid4()}/convite").status_code == 404


def test_inativo_nao_aceita_convite_nem_e_redefinido(gestor_logado: TestClient) -> None:
    usuario_id, token = convidar(gestor_logado, "in@exemplo.test")
    assert gestor_logado.patch(f"/usuarios/{usuario_id}", json={"ativo": False}).status_code == 200
    with novo_cliente() as c:
        r = c.post("/auth/convites/aceitar", json={"token": token, "senha": SENHA})
        assert r.status_code == 404
    assert gestor_logado.post(f"/usuarios/{usuario_id}/redefinir-acesso").status_code == 409
    assert gestor_logado.post(f"/usuarios/{usuario_id}/convite").status_code == 409


# --- papéis, inquilino e revogação ---


@pytest.mark.parametrize("papel", ["comercial", "administrativo"])
def test_nao_gestor_recebe_403_e_anonimo_401(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, papel: str
) -> None:
    with novo_cliente() as anonimo:
        assert anonimo.get("/usuarios").status_code == 401
        assert anonimo.get("/auth/me").status_code == 401
    criar_usuario(owner_engine, tenant, f"{papel}@exemplo.test", papel)
    logar(cliente, f"{papel}@exemplo.test")
    assert cliente.get("/auth/me").json()["papel"] == papel
    assert cliente.get("/usuarios").status_code == 403
    r = cliente.post(
        "/usuarios/convites", json={"email": "x@exemplo.test", "nome": "X", "papel": "comercial"}
    )
    assert r.status_code == 403


def test_transacao_tem_tenant_usuario_e_papel(
    gestor_logado: TestClient, gestor: uuid.UUID, tenant: uuid.UUID
) -> None:
    sonda = FastAPI()

    @sonda.get("/sonda")
    def ver(usuario: UsuarioAtualDep, db: DbDep) -> dict[str, str]:
        linha = db.execute(
            text(
                "SELECT current_setting('app.tenant') AS tenant,"
                " current_setting('app.usuario') AS usuario,"
                " current_setting('app.papel') AS papel"
            )
        ).one()
        return {"t": linha.tenant, "u": linha.usuario, "p": linha.papel}

    with TestClient(sonda) as c:
        c.cookies.set("crm_sessao", gestor_logado.cookies["crm_sessao"])
        assert c.get("/sonda").json() == {"t": str(tenant), "u": str(gestor), "p": "gestor"}


def test_gestor_de_a_nao_ve_usuarios_de_b(gestor_logado: TestClient, owner_engine: Engine) -> None:
    outro = criar_inquilino(owner_engine, "Outra corretora")
    criar_usuario(owner_engine, outro, "gestor-b@exemplo.test", "gestor")
    criar_usuario(owner_engine, outro, "comercial-b@exemplo.test")
    emails = [u["email"] for u in gestor_logado.get("/usuarios").json()]
    assert emails == [GESTORA]
    with owner_engine.connect() as conn:
        id_b = conn.execute(
            text("SELECT id FROM usuarios WHERE email = 'comercial-b@exemplo.test'")
        ).scalar_one()
    assert gestor_logado.patch(f"/usuarios/{id_b}", json={"ativo": False}).status_code == 404


@pytest.mark.parametrize(
    "acao",
    [
        ("patch", {"ativo": False}),
        ("patch", {"papel": "administrativo"}),
        ("post", "redefinir-acesso"),
    ],
)
def test_desativar_rebaixar_ou_redefinir_revoga_sessoes(
    gestor_logado: TestClient, owner_engine: Engine, tenant: uuid.UUID, acao: tuple[str, Any]
) -> None:
    alvo = criar_usuario(owner_engine, tenant, "alvo@exemplo.test")
    sessao = logar(novo_cliente(), "alvo@exemplo.test")
    assert sessao.get("/auth/me").status_code == 200
    metodo, arg = acao
    if metodo == "patch":
        assert gestor_logado.patch(f"/usuarios/{alvo}", json=arg).status_code == 200
    else:
        r = gestor_logado.post(f"/usuarios/{alvo}/{arg}")
        assert r.status_code == 201 and "#t=" in r.json()["link"]
        falha = sessao.post("/auth/login", json={"email": "alvo@exemplo.test", "senha": SENHA})
        assert falha.status_code == 401  # voltou a pendente, sem senha
    assert sessao.get("/auth/me").status_code == 401


def test_patch_nome_nao_revoga_e_lista_estado(
    gestor_logado: TestClient, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    alvo = criar_usuario(owner_engine, tenant, "nome@exemplo.test")
    sessao = logar(novo_cliente(), "nome@exemplo.test")
    r = gestor_logado.patch(f"/usuarios/{alvo}", json={"nome": "Novo Nome"})
    assert r.json()["nome"] == "Novo Nome"
    assert sessao.get("/auth/me").status_code == 200
    convidar(gestor_logado, "pend@exemplo.test")
    estados = {u["email"]: u["pendente"] for u in gestor_logado.get("/usuarios").json()}
    assert estados == {GESTORA: False, "nome@exemplo.test": False, "pend@exemplo.test": True}


def test_patch_nome_so_espacos_da_422(
    gestor_logado: TestClient, owner_engine: Engine, tenant: uuid.UUID
) -> None:
    alvo = criar_usuario(owner_engine, tenant, "espaco@exemplo.test")
    assert gestor_logado.patch(f"/usuarios/{alvo}", json={"nome": "   "}).status_code == 422
    r = gestor_logado.post(
        "/usuarios/convites", json={"nome": " ", "email": "x@exemplo.test", "papel": "comercial"}
    )
    assert r.status_code == 422


@pytest.mark.parametrize("corpo", [{"ativo": False}, {"papel": "comercial"}])
def test_ultimo_gestor_da_409(gestor_logado: TestClient, gestor: uuid.UUID, corpo: Any) -> None:
    assert gestor_logado.patch(f"/usuarios/{gestor}", json=corpo).status_code == 409
    assert gestor_logado.post(f"/usuarios/{gestor}/redefinir-acesso").status_code == 409
    assert gestor_logado.get("/auth/me").status_code == 200


@pytest.mark.parametrize("corpo", [{"ativo": False}, {"papel": "comercial"}])
def test_dois_ultimos_gestores_em_paralelo_pela_api(
    gestor_logado: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    gestor: uuid.UUID,
    corpo: Any,
) -> None:
    outro = criar_usuario(owner_engine, tenant, "gestor2@exemplo.test", "gestor")
    clientes = {gestor: gestor_logado, outro: logar(novo_cliente(), "gestor2@exemplo.test")}
    barreira = threading.Barrier(2)
    status: dict[uuid.UUID, int] = {}

    def a_si_mesmo(usuario: uuid.UUID) -> None:
        barreira.wait(5)
        status[usuario] = clientes[usuario].patch(f"/usuarios/{usuario}", json=corpo).status_code

    threads = [threading.Thread(target=a_si_mesmo, args=(u,)) for u in clientes]
    for t in threads:
        t.start()
    for t in threads:
        t.join(15)
    assert sorted(status.values()) == [200, 409]
    restantes = contar(
        owner_engine,
        "SELECT count(*) FROM usuarios WHERE papel = 'gestor' AND ativo AND senha_hash IS NOT NULL",
    )
    assert restantes == 1


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT auth_redefinir_acesso(:u, '\\x01', null)",
        "SELECT auth_alterar_usuario(:u, null, 'comercial', null, null)",
        "SELECT auth_alterar_usuario(:u, null, null, false, null)",
    ],
)
def test_credencial_muda_entre_senha_e_sessao_nao_cria_sessao(
    cliente: TestClient,
    owner_engine: Engine,
    auth_engine: Engine,
    tenant: uuid.UUID,
    gestor: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
    sql: str,
) -> None:
    alvo = criar_usuario(owner_engine, tenant, "alvo@exemplo.test", "gestor")
    real = seguranca.verificar_senha
    token = criar_sessao(owner_engine, tenant, gestor)

    def gestor_age_no_meio(senha_hash: str | None, senha: str) -> bool:
        ok = real(senha_hash, senha)
        with auth_engine.begin() as conn:  # outra transação, confirmada antes da sessão
            com_gestor(conn, tenant, token)
            conn.execute(text(sql), {"u": alvo})
        return ok

    monkeypatch.setattr(seguranca, "verificar_senha", gestor_age_no_meio)
    r = cliente.post("/auth/login", json={"email": "alvo@exemplo.test", "senha": SENHA})
    assert r.status_code == 401
    assert r.json()["detail"] == "E-mail ou senha inválidos"
    assert contar(owner_engine, "SELECT count(*) FROM sessoes WHERE usuario_id = :u", u=alvo) == 0


def test_requisicao_autenticada_x_desativacao_sem_deadlock(
    gestor_logado: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Logout do alvo para depois de validar a sessão; o gestor desativa o alvo nesse meio."""
    alvo = criar_usuario(owner_engine, tenant, "alvo@exemplo.test")
    sessao = logar(novo_cliente(), "alvo@exemplo.test")
    pausado, seguir = threading.Event(), threading.Event()
    real = seguranca.hash_token

    def pausa(token: str) -> bytes:  # só a rota de logout chama seguranca.hash_token aqui
        pausado.set()
        seguir.wait(10)
        return real(token)

    monkeypatch.setattr(seguranca, "hash_token", pausa)
    status: dict[str, int] = {}

    def logout() -> None:
        status["logout"] = sessao.post("/auth/logout").status_code

    def desativar() -> None:
        status["desativar"] = gestor_logado.patch(
            f"/usuarios/{alvo}", json={"ativo": False}
        ).status_code

    t_logout = threading.Thread(target=logout)
    t_logout.start()
    assert pausado.wait(5)
    t_desativar = threading.Thread(target=desativar)
    t_desativar.start()
    t_desativar.join(3)  # a requisição pausada não segura lock que a desativação precise
    seguir.set()
    t_logout.join(10)
    assert not t_desativar.is_alive() and not t_logout.is_alive()
    assert status == {"desativar": 200, "logout": 204}
    monkeypatch.undo()
    assert sessao.get("/auth/me").status_code == 401


def test_papel_corretor_da_422(gestor_logado: TestClient, gestor: uuid.UUID) -> None:
    assert gestor_logado.patch(f"/usuarios/{gestor}", json={"papel": "corretor"}).status_code == 422
    r = gestor_logado.post(
        "/usuarios/convites", json={"email": "c@exemplo.test", "nome": "C", "papel": "corretor"}
    )
    assert r.status_code == 422


# --- CSRF e 422 ---


@pytest.mark.parametrize(
    "cabecalhos",
    [
        {"X-Requested-With": None},
        {"Origin": "https://malicioso.exemplo.test"},
        {"Origin": None},
        {"Origin": "null"},
    ],
)
@pytest.mark.parametrize("rota", ["/auth/login", "/auth/convites/aceitar", "/usuarios/convites"])
def test_csrf_recusa_metodo_nao_seguro(
    gestor_logado: TestClient, cabecalhos: dict[str, str | None], rota: str
) -> None:
    headers = dict(gestor_logado.headers)
    for nome, valor in cabecalhos.items():
        headers.pop(nome, None)
        headers.pop(nome.lower(), None)
        if valor is not None:
            headers[nome] = valor
    corpo = {"email": GESTORA, "senha": SENHA, "token": "x", "nome": "X", "papel": "comercial"}
    with TestClient(gestor_logado.app, headers=headers) as c:
        c.cookies.set("crm_sessao", gestor_logado.cookies["crm_sessao"])
        assert c.post(rota, json=corpo).status_code == 403
        assert c.patch(f"/usuarios/{uuid.uuid4()}", json={}).status_code == 403
        assert c.get("/auth/me").status_code == 200  # GET não exige os cabeçalhos


def test_cors_so_para_frontend_origin(cliente: TestClient) -> None:
    origem = get_settings().frontend_origin
    r = cliente.get("/health", headers={"Origin": origem or ""})
    assert r.headers["access-control-allow-origin"] == origem
    assert r.headers["access-control-allow-credentials"] == "true"
    assert set(r.headers["access-control-expose-headers"].split(", ")) == {
        "Retry-After",
        "Content-Disposition",
        "X-Request-ID",
    }
    r = cliente.get("/health", headers={"Origin": "https://malicioso.exemplo.test"})
    assert "access-control-allow-origin" not in r.headers


def test_422_nao_ecoa_senha(cliente: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    senha = "Curta#Unica9"[:11]
    for rota, corpo in [
        ("/auth/login", {"email": GESTORA, "senha": senha}),
        ("/auth/convites/aceitar", {"token": "tok", "senha": senha}),
    ]:
        r = cliente.post(rota, json=corpo)
        assert r.status_code == 422
        assert senha not in r.text and "input" not in r.json()["detail"][0]
    assert senha not in caplog.text


def test_cli_redefinir_senha_troca_derruba_sessoes_e_audita(
    cliente: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    usuario = criar_usuario(owner_engine, tenant, "redefinir@exemplo.test")
    assert (
        cliente.post(
            "/auth/login", json={"email": "redefinir@exemplo.test", "senha": SENHA}
        ).status_code
        != 401
    )
    nova = "nova-senha-redefinida-123"
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": nova)
    assert cli.main(["redefinir-senha", "--email", " Redefinir@Exemplo.TEST "]) == 0
    assert nova not in capsys.readouterr().err

    assert (
        contar(owner_engine, "SELECT count(*) FROM sessoes WHERE usuario_id = :u", u=usuario) == 0
    )
    sql = (
        "SELECT count(*) FROM auditoria_auth WHERE usuario_id = :u AND evento = 'acesso_redefinido'"
    )
    assert contar(owner_engine, sql, u=usuario) == 1
    antiga = cliente.post("/auth/login", json={"email": "redefinir@exemplo.test", "senha": SENHA})
    assert antiga.status_code == 401
    r = cliente.post("/auth/login", json={"email": "redefinir@exemplo.test", "senha": nova})
    assert r.status_code != 401


def test_cli_redefinir_senha_recusa_inativo_pendente_e_desconhecido(
    limpa_auth: None, owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    criar_usuario(owner_engine, tenant, "inativo@exemplo.test", ativo=False)
    criar_usuario(owner_engine, tenant, "pendente2@exemplo.test", senha=None)
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": "nova-senha-redefinida-123")
    for email in ("inativo@exemplo.test", "pendente2@exemplo.test", "ninguem@exemplo.test"):
        assert cli.main(["redefinir-senha", "--email", email]) == 1
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": "curta")
    assert cli.main(["redefinir-senha", "--email", "inativo@exemplo.test"]) == 2
