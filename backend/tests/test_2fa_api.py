"""Aceite da spec 013 com as conexões reais dos três papéis do banco."""

import base64
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import Engine, Row, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import cli
from app.auth import mfa, rotas_2fa
from app.auth.deps import UsuarioAtual, nome_cookie, nome_cookie_desafio
from app.main import app
from app.settings import get_settings
from tests.conftest import (
    SENHA,
    cadastrar_2fa,
    codigo_totp,
    criar_inquilino,
    criar_usuario,
    novo_cliente,
)
from tests.test_auth_api import GESTORA, convidar
from tests.test_carteira_db import inserir_corretor


def iniciar(cliente: TestClient, email: str) -> dict[str, object]:
    r = cliente.post("/auth/login", json={"email": email, "senha": SENHA})
    assert r.status_code == 202, r.text
    return dict(r.json())


def verificar(cliente: TestClient, codigo: str, tipo: str = "totp") -> int:
    resposta = cliente.post("/auth/2fa/verificar", json={"tipo": tipo, "codigo": codigo})
    return int(resposta.status_code)


@pytest.mark.parametrize("papel", ["gestor", "administrativo", "comercial", "corretor"])
def test_desafio_nao_autoriza(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, papel: str
) -> None:
    corretor = None
    if papel == "corretor":
        responsavel = criar_usuario(owner_engine, tenant, "responsavel@exemplo.test")
        with owner_engine.begin() as conn:
            corretor = inserir_corretor(
                conn, tenant, responsavel, "100000001", etapa="ativo", susep="SUSEP-FICT"
            )
    email = "parcial@exemplo.test"
    criar_usuario(owner_engine, tenant, email, papel, corretor_id=corretor, carencia=False)
    assert iniciar(cliente, email)["carencia_ate"] is None
    for rota in ("/auth/me", "/usuarios", "/portal/producao"):
        assert cliente.get(rota).status_code == 401
    assert cliente.post("/auth/2fa/adiar").status_code == 409
    cadastrar_2fa(cliente)
    assert cliente.get("/auth/me").json()["papel"] == papel


def test_sessao_exige_prova_da_etapa(cliente: TestClient, gestor: uuid.UUID) -> None:
    iniciar(cliente, GESTORA)
    assert verificar(cliente, "000000") == 409
    assert (
        cliente.post("/auth/2fa/cadastro/confirmar", json={"codigo": "000000"}).status_code == 409
    )
    assert nome_cookie() not in cliente.cookies
    cadastro = cliente.post("/auth/2fa/cadastro/iniciar")
    assert cadastro.status_code == 200
    assert (
        cliente.post("/auth/2fa/cadastro/confirmar", json={"codigo": "invalido"}).status_code == 401
    )
    assert nome_cookie() not in cliente.cookies
    assert cliente.get("/auth/me").status_code == 401
    cadastrar_2fa(cliente)
    assert cliente.post("/auth/logout").status_code == 204
    assert iniciar(cliente, GESTORA)["etapa"] == "verificar"
    assert cliente.post("/auth/2fa/adiar").status_code == 409
    assert verificar(cliente, "invalido") == 401
    assert nome_cookie() not in cliente.cookies
    assert cliente.get("/auth/me").status_code == 401


def test_cifra_repeticao_e_recuperacao_concorrente(
    cliente: TestClient,
    owner_engine: Engine,
    gestor: uuid.UUID,
    caplog: pytest.LogCaptureFixture,
) -> None:
    iniciar(cliente, GESTORA)
    cadastro = cliente.post("/auth/2fa/cadastro/iniciar")
    assert cadastro.status_code == 200
    segredo = cadastro.json()["chave_manual"]
    codigo_usado = codigo_totp(segredo, 1)
    confirmacao = cliente.post("/auth/2fa/cadastro/confirmar", json={"codigo": codigo_usado})
    assert confirmacao.status_code == 200
    codigos = confirmacao.json()["codigos_recuperacao"]
    assert len(set(codigos)) == 10
    with owner_engine.connect() as conn:
        cifra = conn.execute(text("SELECT cifra FROM auth_totp")).scalar_one()
        hashes = set(conn.execute(text("SELECT codigo_hash FROM auth_recuperacao")).scalars())
    assert segredo.encode() not in cifra
    assert hashes == {mfa.hash_codigo(c) for c in codigos}
    with novo_cliente() as a, novo_cliente() as b:
        for c in (a, b):
            assert iniciar(c, GESTORA)["etapa"] == "verificar"
        assert verificar(a, codigo_usado) == 401
        with ThreadPoolExecutor(max_workers=2) as pool:
            resultados = list(pool.map(lambda c: verificar(c, codigos[0], "recuperacao"), (a, b)))
        assert sorted(resultados) == [204, 401]
        assert sorted(c.get("/auth/me").status_code for c in (a, b)) == [200, 401]
    assert segredo not in caplog.text and all(c not in caplog.text for c in codigos)
    invalido = cliente.post("/auth/2fa/verificar", json={"tipo": segredo, "codigo": codigos[0]})
    assert invalido.status_code == 422
    assert segredo not in invalido.text and codigos[0] not in invalido.text


def test_bloqueio_persiste_entre_desafios(
    cliente: TestClient, owner_engine: Engine, gestor: uuid.UUID
) -> None:
    iniciar(cliente, GESTORA)
    cadastrar_2fa(cliente)
    with novo_cliente() as pendente:
        iniciar(pendente, GESTORA)
        for _ in range(4):
            assert verificar(pendente, "invalido") == 401
        assert verificar(pendente, "invalido") == 429
        iniciar(pendente, GESTORA)
        resposta = pendente.post("/auth/2fa/verificar", json={"tipo": "totp", "codigo": "invalido"})
        assert resposta.status_code == 429
        assert 1 <= int(resposta.headers["Retry-After"]) <= 900
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM auth_tentativas_2fa")).scalar_one() == 5


def test_reset_registra_ator_e_exige_cadastro(
    cliente: TestClient, owner_engine: Engine, gestor: uuid.UUID, tenant: uuid.UUID
) -> None:
    iniciar(cliente, GESTORA)
    segredo, _ = cadastrar_2fa(cliente, deslocamento=-1)
    alvo_id = criar_usuario(owner_engine, tenant, "alvo@exemplo.test")
    outro_tenant = criar_inquilino(owner_engine, "Outra corretora fictícia")
    outro_alvo = criar_usuario(owner_engine, outro_tenant, "outro-alvo@exemplo.test")
    prova = {"senha": SENHA, "codigo_totp": codigo_totp(segredo, 1)}
    assert cliente.post(f"/usuarios/{outro_alvo}/2fa/resetar", json=prova).status_code == 404
    with novo_cliente() as alvo:
        iniciar(alvo, "alvo@exemplo.test")
        _, antigos = cadastrar_2fa(alvo)
        assert alvo.post(f"/usuarios/{gestor}/2fa/resetar", json=prova).status_code == 403
        r = cliente.post(
            f"/usuarios/{alvo_id}/2fa/resetar",
            json={"senha": SENHA, "codigo_totp": codigo_totp(segredo, 1)},
        )
        assert r.status_code == 200, r.text
        assert all(c not in r.text for c in antigos)
        assert alvo.get("/auth/me").status_code == 401
        token = r.json()["link"].split("#t=")[1]
        aceite = alvo.post("/auth/convites/aceitar", json={"token": token, "senha": SENHA})
        assert aceite.status_code == 202 and aceite.json()["etapa"] == "cadastrar"
        assert aceite.json()["carencia_ate"] is None
        assert alvo.get("/auth/me").status_code == 401
    with owner_engine.connect() as conn:
        registro = conn.execute(
            text(
                "SELECT usuario_id, ator_usuario_id FROM auditoria_auth WHERE evento='mfa_resetado'"
            )
        ).one()
    assert tuple(registro) == (alvo_id, gestor)


def test_reset_operacional(cliente: TestClient, owner_engine: Engine, gestor: uuid.UUID) -> None:
    iniciar(cliente, GESTORA)
    cadastrar_2fa(cliente)
    assert cli.main(["resetar-2fa", "--email", GESTORA]) == 0
    assert cliente.get("/auth/me").status_code == 401
    assert iniciar(cliente, GESTORA)["carencia_ate"] is None
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT usuario_id FROM auditoria_auth WHERE evento = 'mfa_reset_operacional'")
            ).scalar_one()
            == gestor
        )


def test_convite_abandonado_exige_2fa(gestor_logado: TestClient) -> None:
    email = "convidada@exemplo.test"
    _, token = convidar(gestor_logado, email)
    with novo_cliente() as convidada:
        assert (
            convidada.post(
                "/auth/convites/aceitar", json={"token": token, "senha": SENHA}
            ).status_code
            == 202
        )
        assert convidada.get("/auth/me").status_code == 401
        assert (
            convidada.post(
                "/auth/2fa/cancelar", headers={"Origin": "https://outro.test"}
            ).status_code
            == 403
        )
        assert convidada.post("/auth/2fa/cancelar").status_code == 204
        assert iniciar(convidada, email)["carencia_ate"] is None


def test_cota_por_ip_bloqueia_outra_conta(
    cliente: TestClient, owner_engine: Engine, gestor: uuid.UUID, tenant: uuid.UUID
) -> None:
    outro = "outro@exemplo.test"
    criar_usuario(owner_engine, tenant, outro)
    iniciar(cliente, GESTORA)
    cadastrar_2fa(cliente)
    with novo_cliente() as primeiro, novo_cliente() as segundo:
        iniciar(primeiro, GESTORA)
        iniciar(segundo, outro)
        with owner_engine.begin() as conn:
            # Falhas recentes de outras contas no mesmo IP, cada conta abaixo da sua cota.
            for i in range(8):
                conta = conn.execute(
                    text(
                        "INSERT INTO usuarios(tenant_id, email, nome, papel)"
                        " VALUES (:t, :e, 'Fictícia', 'comercial') RETURNING id"
                    ),
                    {"t": tenant, "e": f"cota{i}@exemplo.test"},
                ).scalar_one()
                conn.execute(
                    text(
                        "INSERT INTO auth_tentativas_2fa (tenant_id, usuario_id, ip_chave)"
                        " SELECT :t, :u, :ip FROM generate_series(1, :n)"
                    ),
                    {
                        "t": tenant,
                        "u": conta,
                        "ip": mfa.chave_ip("testclient"),
                        "n": 4 if i < 7 else 1,
                    },
                )
        assert verificar(primeiro, "invalido") == 429
        assert segundo.post("/auth/2fa/cadastro/iniciar").status_code == 429


def test_carencia_tem_corte_no_banco(
    cliente: TestClient, owner_engine: Engine, gestor: uuid.UUID
) -> None:
    assert iniciar(cliente, GESTORA)["carencia_ate"] is not None
    assert cliente.post("/auth/2fa/adiar").status_code == 204
    assert cliente.get("/auth/me").json()["mfa_pendente"] is True
    assert iniciar(cliente, GESTORA)["carencia_ate"] is not None
    with owner_engine.begin() as conn:
        limite = conn.execute(
            text(
                "SELECT s.expira_em_absoluto <= u.mfa_carencia_ate FROM sessoes s"
                " JOIN usuarios u ON u.id = s.usuario_id WHERE u.id = :u"
            ),
            {"u": gestor},
        ).scalar_one()
        conn.execute(
            text("UPDATE usuarios SET mfa_carencia_ate = now() WHERE id = :u"), {"u": gestor}
        )
    assert limite is True
    assert cliente.get("/auth/me").status_code == 401
    assert cliente.post("/auth/2fa/adiar").status_code == 409


def test_troca_revoga_sessao_e_codigos_anteriores(cliente: TestClient, gestor: uuid.UUID) -> None:
    iniciar(cliente, GESTORA)
    _, antigos = cadastrar_2fa(cliente)
    outra_sessao = novo_cliente()
    iniciar(outra_sessao, GESTORA)
    assert verificar(outra_sessao, antigos[0], "recuperacao") == 204
    troca = cliente.post(
        "/auth/2fa/troca/iniciar",
        json={"tipo": "recuperacao", "codigo": antigos[1], "senha": SENHA},
    )
    assert troca.status_code == 202, troca.text
    assert outra_sessao.get("/auth/me").status_code == 200
    _, novos = cadastrar_2fa(cliente)
    assert outra_sessao.get("/auth/me").status_code == 401
    assert cliente.get("/auth/me").status_code == 200
    iniciar(outra_sessao, GESTORA)
    assert verificar(outra_sessao, antigos[2], "recuperacao") == 401
    assert verificar(outra_sessao, novos[0], "recuperacao") == 204


@pytest.mark.parametrize("campo", ["cifra", "chave_id"])
def test_material_indisponivel_impede_sessao(
    cliente: TestClient,
    owner_engine: Engine,
    gestor: uuid.UUID,
    caplog: pytest.LogCaptureFixture,
    campo: str,
) -> None:
    iniciar(cliente, GESTORA)
    segredo, codigos = cadastrar_2fa(cliente, deslocamento=-1)
    with owner_engine.begin() as conn:
        if campo == "cifra":
            conn.execute(
                text("UPDATE auth_totp SET cifra = :c"), {"c": b"cifra-ficticia-adulterada"}
            )
        else:
            conn.execute(text("UPDATE auth_totp SET chave_id = 'desconhecida'"))
    with novo_cliente() as outro:
        iniciar(outro, GESTORA)
        assert verificar(outro, codigo_totp(segredo, 1)) == 503
        assert verificar(outro, codigos[0], "recuperacao") == 503
        assert nome_cookie() not in outro.cookies
        assert outro.get("/auth/me").status_code == 401
    assert segredo not in caplog.text


@pytest.mark.parametrize(
    "tabela",
    [
        "auth_totp",
        "auth_recuperacao",
        "auth_desafios_2fa",
        "auth_tentativas_2fa",
    ],
)
def test_material_2fa_com_rls_e_sem_acesso_direto(
    owner_engine: Engine, app_engine: Engine, auth_engine: Engine, tabela: str
) -> None:
    with owner_engine.connect() as conn:
        assert tuple(
            conn.execute(
                text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = :t"),
                {"t": tabela},
            ).one()
        ) == (True, True)
    for engine in (app_engine, auth_engine):
        with engine.begin() as conn, pytest.raises(DBAPIError) as erro:
            conn.execute(text(f"SELECT * FROM public.{tabela}"))
        assert getattr(erro.value.orig, "sqlstate", None) == "42501"


@pytest.mark.parametrize("etapa", ["verificar", "cadastrar"])
def test_inicio_da_troca_invalida_cookie_anterior(
    cliente: TestClient, owner_engine: Engine, gestor: uuid.UUID, tenant: uuid.UUID, etapa: str
) -> None:
    iniciar(cliente, GESTORA)
    _, codigos = cadastrar_2fa(cliente)
    email = GESTORA
    if etapa == "cadastrar":
        email = "outra@exemplo.test"
        criar_usuario(owner_engine, tenant, email)
    assert iniciar(cliente, email)["etapa"] == etapa
    anterior = cliente.cookies[nome_cookie_desafio()]
    troca = cliente.post(
        "/auth/2fa/troca/iniciar",
        json={"tipo": "recuperacao", "codigo": codigos[0], "senha": SENHA},
    )
    assert troca.status_code == 202, troca.text
    assert cliente.cookies[nome_cookie_desafio()] != anterior
    assert cliente.post("/auth/2fa/cadastro/iniciar").status_code == 200
    with novo_cliente() as antigo:
        antigo.cookies.set(nome_cookie_desafio(), anterior)
        if etapa == "verificar":
            assert verificar(antigo, codigos[1], "recuperacao") == 401
        else:
            assert antigo.post("/auth/2fa/cadastro/iniciar").status_code == 401
        assert nome_cookie() not in antigo.cookies


@pytest.mark.parametrize("logout", [False, True])
def test_troca_sem_confirmacao_preserva_fator(
    cliente: TestClient, gestor: uuid.UUID, logout: bool
) -> None:
    iniciar(cliente, GESTORA)
    segredo, codigos = cadastrar_2fa(cliente, deslocamento=-1)
    troca = cliente.post(
        "/auth/2fa/troca/iniciar",
        json={"tipo": "recuperacao", "codigo": codigos[0], "senha": SENHA},
    )
    assert troca.status_code == 202, troca.text
    pendente = cliente.post("/auth/2fa/cadastro/iniciar")
    assert pendente.status_code == 200
    if logout:
        desafio = cliente.cookies[nome_cookie_desafio()]
        assert cliente.post("/auth/logout").status_code == 204
        cliente.cookies.set(nome_cookie_desafio(), desafio)
        resposta = cliente.post(
            "/auth/2fa/cadastro/confirmar",
            json={"codigo": codigo_totp(pendente.json()["chave_manual"], 1)},
        )
        assert resposta.status_code == 401
        assert nome_cookie() not in resposta.cookies
        assert cliente.get("/auth/me").status_code == 401
    with novo_cliente() as outro:
        iniciar(outro, GESTORA)
        assert verificar(outro, codigos[0], "recuperacao") == 401
        assert verificar(outro, codigos[1], "recuperacao") == 204
        iniciar(outro, GESTORA)
        assert verificar(outro, codigo_totp(segredo, 1)) == 204


def test_reset_concorrente_recusa_verificacao(
    cliente: TestClient,
    owner_engine: Engine,
    gestor: uuid.UUID,
    tenant: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    iniciar(cliente, GESTORA)
    segredo, _ = cadastrar_2fa(cliente, deslocamento=-1)
    email = "alvo@exemplo.test"
    alvo_id = criar_usuario(owner_engine, tenant, email)
    verificando, resetado = Event(), Event()
    abrir_original = rotas_2fa.abrir

    def abrir(
        db: Session, ip: str, desafio_hash: bytes | None = None, sessao_hash: bytes | None = None
    ) -> Row[Any] | None:
        if desafio_hash is not None:
            verificando.set()
            assert resetado.wait(timeout=10)
        return abrir_original(db, ip, desafio_hash, sessao_hash)

    with novo_cliente() as alvo, ThreadPoolExecutor(max_workers=1) as pool:
        iniciar(alvo, email)
        _, codigos = cadastrar_2fa(alvo)
        assert alvo.post("/auth/logout").status_code == 204
        iniciar(alvo, email)
        monkeypatch.setattr(rotas_2fa, "abrir", abrir)
        verificacao = pool.submit(verificar, alvo, codigos[0], "recuperacao")
        try:
            assert verificando.wait(timeout=10)
            resposta = cliente.post(
                f"/usuarios/{alvo_id}/2fa/resetar",
                json={"senha": SENHA, "codigo_totp": codigo_totp(segredo, 1)},
            )
            assert resposta.status_code == 200, resposta.text
        finally:
            resetado.set()
        assert verificacao.result(timeout=10) == 401
        assert nome_cookie() not in alvo.cookies
        assert alvo.get("/auth/me").status_code == 401


@pytest.fixture
def configurar_chaveiro(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str, str], None]]:
    def configurar(ativa: str, chaves: str) -> None:
        config = get_settings().model_copy(
            update={"totp_encryption_key_id": ativa, "totp_encryption_keys": chaves}
        )
        monkeypatch.setattr(mfa, "get_settings", lambda: config)
        mfa._chaveiro.cache_clear()

    yield configurar
    mfa._chaveiro.cache_clear()


_CHAVE = "A" * 43


@pytest.mark.parametrize(
    "chaves",
    [
        f"teste:{_CHAVE}!!!!",
        f"teste:{_CHAVE}=",
        f"teste:{_CHAVE[:-1]}B",
        f"teste:{_CHAVE[:-1]}",
        f"teste:{_CHAVE},teste:{_CHAVE}",
        f"outra:{_CHAVE}",
    ],
)
def test_configuracao_invalida_impede_subida(
    chaves: str, configurar_chaveiro: Callable[[str, str], None]
) -> None:
    configurar_chaveiro("teste", chaves)
    with pytest.raises(mfa.ChaveIndisponivel), TestClient(app):
        pytest.fail("a aplicação aceitou o chaveiro inválido")


def test_rotacao_do_chaveiro(configurar_chaveiro: Callable[[str, str], None]) -> None:
    ids = (uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
    segredo = mfa.novo_segredo()
    configurar_chaveiro("teste", f"teste:{_CHAVE}")
    antigo = mfa.cifrar(segredo, *ids)
    nova_chave = base64.urlsafe_b64encode(bytes([255]) * 32).decode().rstrip("=")
    configurar_chaveiro("nova", f"teste:{_CHAVE},nova:{nova_chave}")
    novo = mfa.cifrar(segredo, *ids)
    assert novo.chave_id == "nova"
    assert mfa.decifrar(antigo, *ids) == segredo
    assert mfa.decifrar(novo, *ids) == segredo
    configurar_chaveiro("nova", f"nova:{nova_chave}")
    with pytest.raises(mfa.ChaveIndisponivel):
        mfa.decifrar(antigo, *ids)


def test_reautenticacao_correta_nao_conta_tentativa(
    cliente: TestClient, auth_engine: Engine, gestor: uuid.UUID, tenant: uuid.UUID
) -> None:
    """#62: acerto na reautenticação zera o contador do e-mail; erro continua contando."""
    usuario = UsuarioAtual(gestor, tenant, "Gestora", GESTORA, "gestor")
    with Session(auth_engine) as db:
        for _ in range(7):
            rotas_2fa.reautenticar(db, usuario, SENHA, "203.0.113.9")
    iniciar(cliente, GESTORA)  # login também não fica bloqueado
    with Session(auth_engine) as db:
        with pytest.raises(HTTPException) as falha:
            rotas_2fa.reautenticar(db, usuario, "senha-errada", "203.0.113.9")
        assert falha.value.status_code == 401
        rotas_2fa.reautenticar(db, usuario, SENHA, "203.0.113.9")
        status = []
        for _ in range(6):
            try:
                rotas_2fa.reautenticar(db, usuario, "senha-errada", "203.0.113.9")
            except HTTPException as erro:
                status.append(erro.status_code)
        assert status == [401] * 5 + [429]
        with pytest.raises(HTTPException) as bloqueio:
            rotas_2fa.reautenticar(db, usuario, SENHA, "203.0.113.9")
        assert bloqueio.value.status_code == 429
