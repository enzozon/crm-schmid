"""Aceite da spec 013 com as conexões reais dos três papéis do banco."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app import cli
from app.auth import mfa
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


def test_cifra_adulterada_impede_sessao(
    cliente: TestClient, owner_engine: Engine, gestor: uuid.UUID, caplog: pytest.LogCaptureFixture
) -> None:
    iniciar(cliente, GESTORA)
    segredo, codigos = cadastrar_2fa(cliente, deslocamento=-1)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE auth_totp SET cifra = :c"), {"c": b"cifra-ficticia-adulterada"})
    with novo_cliente() as outro:
        iniciar(outro, GESTORA)
        assert verificar(outro, codigo_totp(segredo, 1)) == 503
        assert verificar(outro, codigos[0], "recuperacao") == 503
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
