"""Contrato HTTP da spec 015 e política de domínio dos convites."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.auth.deps import nome_cookie
from app.settings import get_settings
from tests.conftest import criar_sessao, criar_usuario
from tests.test_painel_gestor_db import auditados, auditar
from tests.test_painel_gestor_db import cenario as cenario  # noqa: F401
from tests.test_portal_db import Mundo
from tests.test_portal_db import mundo as mundo  # noqa: F401

ROTAS = ("/painel/resumo", "/painel/acessos-por-dia", "/painel/ultimo-acesso", "/auditoria")


@pytest.mark.parametrize("papel", [None, "comercial", "administrativo"])
def test_painel_exige_gestor(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, papel: str | None
) -> None:
    if papel:
        usuario = criar_usuario(owner_engine, tenant, f"{papel}@exemplo.test", papel)
        cliente.cookies.set(nome_cookie(), criar_sessao(owner_engine, tenant, usuario))
    for rota in ROTAS:
        assert cliente.get(rota).status_code == (403 if papel else 401)


def test_corretor_nao_acessa_painel(cliente: TestClient, mundo: Mundo) -> None:
    cliente.cookies.set(nome_cookie(), mundo.tokens["a"])
    for rota in ROTAS:
        assert cliente.get(rota).status_code == 403


def test_painel_exclui_desativado_e_corretor_do_portal(
    cliente: TestClient, owner_engine: Engine, mundo: Mundo
) -> None:
    desativado = criar_usuario(
        owner_engine, mundo.tenant, "desativado@exemplo.test", "comercial", ativo=False
    )
    pendente = criar_usuario(
        owner_engine, mundo.tenant, "pendente@exemplo.test", "comercial", senha=None
    )
    with owner_engine.begin() as conn:
        auditar(conn, mundo.tenant, mundo.gestor.id, "login_ok", 1)
        auditar(conn, mundo.tenant, desativado, "login_ok", 1)
        auditar(conn, mundo.tenant, mundo.usuarios["a"], "login_ok", 1)
    cliente.cookies.set(nome_cookie(), mundo.gestor.token)

    ultimos = cliente.get("/painel/ultimo-acesso")
    assert ultimos.status_code == 200
    ids = {item["usuario_id"] for item in ultimos.json()}
    assert ids == {
        str(mundo.gestor.id),
        str(mundo.administrativo.id),
        str(mundo.comercial.id),
        str(pendente),
    }

    resumo = cliente.get("/painel/resumo", params={"dias": 30})
    assert resumo.status_code == 200
    assert resumo.json()["usuarios_ativos"] == 1
    assert resumo.json()["usuarios_ativos"] <= len(ids)


@pytest.mark.parametrize(
    "rota",
    [
        "/painel/resumo?dias=15",
        "/painel/acessos-por-dia?dias=0",
        "/auditoria?de=2025-01-01&ate=2026-02-05",
        "/auditoria?de=2026-02-05&ate=2026-02-01",
        "/auditoria?evento=inventado",
        "/auditoria?usuario_id=invalido",
        "/auditoria?pagina=0",
        "/auditoria?pagina=99999999999",
    ],
)
def test_filtros_invalidos(cliente: TestClient, cenario: dict[str, Any], rota: str) -> None:
    cliente.cookies.set(nome_cookie(), cenario["gestor"])
    assert cliente.get(rota).status_code == 422


def test_painel_e_auditoria_isolam_inquilinos(
    cliente: TestClient, cenario: dict[str, Any], gestor: uuid.UUID
) -> None:
    cliente.cookies.set(nome_cookie(), cenario["gestor"])
    for dias, esperado in [(7, (3, 2, 1, 0, 2)), (30, (4, 2, 1, 1, 3))]:
        resposta = cliente.get("/painel/resumo", params={"dias": dias})
        assert resposta.status_code == 200
        assert resposta.json() == dict(
            zip(
                (
                    "acessos",
                    "usuarios_ativos",
                    "convites_pendentes",
                    "convites_criados",
                    "eventos_seguranca",
                ),
                esperado,
                strict=True,
            )
        )
    acessos = cliente.get("/painel/acessos-por-dia").json()
    assert len(acessos) == 30
    assert sum(linha["acessos"] for linha in acessos) == 4
    ultimos = cliente.get("/painel/ultimo-acesso").json()
    ids = {str(gestor), str(cenario["comercial_id"])}
    assert {linha["usuario_id"] for linha in ultimos} == ids
    auditoria = cliente.get("/auditoria", params={"evento": "login_ok"}).json()["itens"]
    assert len(auditoria) == 4
    assert {linha["usuario_id"] for linha in auditoria} == ids
    assert all(linha["email_mascarado"] == "f***@exemplo.test" for linha in auditoria)
    cliente.cookies.set(nome_cookie(), cenario["gestor_b"])
    outra = cliente.get("/auditoria").json()["itens"]
    assert len(outra) == 2
    assert all(linha["usuario_id"] not in ids for linha in outra)
    assert cliente.get("/painel/resumo").json()["acessos"] == 1


def test_auditoria_paginacao_e_periodo(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    with owner_engine.begin() as conn:
        for i in range(51):
            auditar(conn, tenant, gestor, "login_ok", i / 100)
    cliente.cookies.set(nome_cookie(), criar_sessao(owner_engine, tenant, gestor))
    primeira = cliente.get("/auditoria").json()
    segunda = cliente.get("/auditoria?pagina=2").json()
    assert primeira["pagina"] == 1 and primeira["tem_proxima"] is True
    assert len(primeira["itens"]) == 50
    assert segunda["pagina"] == 2 and segunda["tem_proxima"] is False
    assert len(segunda["itens"]) == 1
    datas = [linha["em"] for linha in primeira["itens"] + segunda["itens"]]
    assert datas == sorted(set(datas), reverse=True)
    agora = datetime.now(UTC)
    resposta = cliente.get(
        "/auditoria",
        params={
            "de": (agora - timedelta(days=1)).date().isoformat(),
            "ate": (agora + timedelta(days=1)).date().isoformat(),
            "usuario_id": str(gestor),
        },
    )
    assert resposta.status_code == 200
    assert resposta.json()["tem_proxima"] is True


@pytest.mark.parametrize("papel", ["gestor", "administrativo", "comercial"])
def test_dominio_interno_no_convite_e_reemissao(
    cliente: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    gestor: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
    papel: str,
) -> None:
    cliente.cookies.set(nome_cookie(), criar_sessao(owner_engine, tenant, gestor))
    monkeypatch.setattr(get_settings(), "dominio_email_interno", "")
    corpo = {"nome": "Fictício", "papel": papel, "email": "pessoa@sub.interno.test"}
    anterior = cliente.post("/usuarios/convites", json=corpo)
    assert anterior.status_code == 201
    rota = f"/usuarios/{anterior.json()['usuario_id']}/convite"
    assert cliente.post(rota).status_code == 201

    monkeypatch.setattr(get_settings(), "dominio_email_interno", " INTERNO.TEST ")
    recusada = cliente.post("/usuarios/convites", json={**corpo, "email": "fora@sub.interno.test"})
    assert recusada.status_code == 422
    assert recusada.json() == {
        "detail": {"codigo": "dominio_nao_permitido", "dominio": "interno.test"}
    }
    reemissao = cliente.post(rota)
    assert reemissao.status_code == 422 and reemissao.json() == recusada.json()
    assert auditados(owner_engine, tenant, "convite_criado") == 1
    assert auditados(owner_engine, tenant, "convite_reemitido") == 1
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM convites WHERE tenant_id = :t AND usado_em IS NULL"),
                {"t": tenant},
            ).scalar_one()
            == 1
        )

    aceita = cliente.post("/usuarios/convites", json={**corpo, "email": "Pessoa@INTERNO.TEST"})
    assert aceita.status_code == 201
    assert cliente.post(f"/usuarios/{aceita.json()['usuario_id']}/convite").status_code == 201


def test_convite_corretor_aceita_dominio_externo(
    cliente: TestClient, mundo: Mundo, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "dominio_email_interno", "interno.test")
    cliente.cookies.set(nome_cookie(), mundo.gestor.token)
    resposta = cliente.post(
        "/usuarios/convites-corretor",
        json={
            "nome": "Fictício",
            "email": "pessoa@externo.test",
            "corretor_id": str(mundo.corretores["a"]),
        },
    )
    assert resposta.status_code == 201
    assert cliente.post(f"/usuarios/{resposta.json()['usuario_id']}/convite").status_code == 201
    # o evento gravado pelo convite de corretor é um filtro aceito pela auditoria
    auditoria = cliente.get("/auditoria", params={"evento": "convite_criado:gestor"})
    assert auditoria.status_code == 200
    assert [i["evento"] for i in auditoria.json()["itens"]] == ["convite_criado:gestor"]
    assert cliente.get("/painel/resumo").json()["convites_criados"] == 1


def test_auditoria_periodo_maximo_inclusivo(
    cliente: TestClient, owner_engine: Engine, tenant: uuid.UUID, gestor: uuid.UUID
) -> None:
    # Mesmo limite da tela: até 366 dias corridos com início e fim incluídos.
    cliente.cookies.set(nome_cookie(), criar_sessao(owner_engine, tenant, gestor))
    inicio = datetime(2024, 1, 1).date()
    for dias, status in ((366, 200), (367, 422)):
        ate = inicio + timedelta(days=dias - 1)
        resposta = cliente.get("/auditoria", params={"de": inicio.isoformat(), "ate": str(ate)})
        assert resposta.status_code == status, dias
