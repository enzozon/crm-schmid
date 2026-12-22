"""Conferência conectada MetLife; dados inteiramente fictícios."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.deps import UsuarioAtual, usuario_atual
from app.cadastros import consultas, schemas
from app.cadastros.rotas import router
from app.db import sessao_db
from app.robos.metlife import conferir


def pedido() -> schemas.Pedido:
    agora = datetime.now(UTC)
    par = schemas.ParDetalhado.model_construct(
        id=uuid4(),
        pedido_id=uuid4(),
        seguradora="metlife",
        status="pronto_para_envio",
        atualizado_em=agora,
    )
    return schemas.Pedido.model_construct(
        id=par.pedido_id,
        pares=[par],
        duplicado_de=None,
        aceite=schemas.Aceite(
            id=uuid4(),
            termo_versao="1",
            itens=[],
            texto_sha256="0" * 64,
            seguradoras_ciencia=["metlife"],
            aceito_em=agora,
        ),
        documentos=[],
        razao_social="Corretora Ficticia",
        cnpj="11222333000181",
        email="teste@exemplo.invalid",
        telefone="1100000000",
        socios=[],
    )


def test_conferencia_usa_bot_sem_inventar_controladores_ou_liberar_envio() -> None:
    p = pedido()
    r = conferir(p, uuid4())
    assert r.envio_real_habilitado is False
    assert r.homologacao == "pendente"
    assert "PJ_cnpj" in r.campos_mapeados
    assert any(x.campo == "controladores" for x in r.pendencias)
    saida = r.model_dump_json()
    assert p.email is not None
    assert p.cnpj not in saida and p.email not in saida
    assert "homologacao_pendente" in r.bloqueios


def test_aceite_e_status_duplicado_sao_do_crm() -> None:
    p = pedido()
    p.aceite = None
    p.duplicado_de = uuid4()
    p.pares[0].status = "cancelado"
    r = conferir(p, uuid4())
    assert {"sem_aceite", "cadastro_duplicado", "status_crm_invalido"} <= set(r.bloqueios)
    assert any(x.codigo == "sem_aceite" for x in r.pendencias)


def test_versao_muda_com_edicao_do_pedido() -> None:
    p = pedido()
    antes = conferir(p, uuid4())
    p.email = "outro@exemplo.invalid"
    depois = conferir(p, uuid4())
    assert antes.versao_fonte != depois.versao_fonte


@pytest.mark.parametrize(
    "papel,status",
    [("gestor", 200), ("administrativo", 200), ("comercial", 403), ("corretor", 403)],
)
def test_rota_reaproveita_autenticacao_e_consulta_rls(
    monkeypatch: pytest.MonkeyPatch, papel: str, status: int
) -> None:
    p = pedido()
    usuario = UsuarioAtual(uuid4(), uuid4(), "Ficticio", "teste@exemplo.invalid", papel)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usuario_atual] = lambda: usuario
    app.dependency_overrides[sessao_db] = lambda: SimpleNamespace(scalar=lambda *_: None)
    chamadas: list[tuple[UUID, bool]] = []

    def detalhe(db: Any, id: UUID, *, pode_ver_aceite: bool) -> schemas.Pedido:
        chamadas.append((id, pode_ver_aceite))
        return p

    monkeypatch.setattr(consultas, "detalhe", detalhe)
    with TestClient(app) as client:
        r = client.get(f"/cadastros/pedidos/{p.id}/metlife/conferencia")
    assert r.status_code == status, r.text
    assert chamadas == ([(p.id, True)] if status == 200 else [])


def test_rota_nao_revela_pedido_invisivel(monkeypatch: pytest.MonkeyPatch) -> None:
    usuario = UsuarioAtual(uuid4(), uuid4(), "Ficticio", "teste@exemplo.invalid", "gestor")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usuario_atual] = lambda: usuario
    app.dependency_overrides[sessao_db] = lambda: object()
    monkeypatch.setattr(consultas, "detalhe", lambda *a, **k: None)
    with TestClient(app) as client:
        r = client.get(f"/cadastros/pedidos/{uuid4()}/metlife/conferencia")
    assert r.status_code == 404
    assert r.json() == {"detail": "Sem permissão"}


def test_sem_par_metlife() -> None:
    p = pedido()
    p.pares[0].seguradora = "zurich"
    with pytest.raises(ValueError, match="par_metlife_ausente"):
        conferir(p, uuid4())


def test_rota_exige_sessao() -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[sessao_db] = lambda: object()
    with TestClient(app) as client:
        assert client.get(f"/cadastros/pedidos/{uuid4()}/metlife/conferencia").status_code == 401


@pytest.mark.parametrize("situacao", ["quarentena", "recusado"])
def test_documentos_bloqueiam_por_situacao(situacao: str) -> None:
    p = pedido()
    p.documentos = [
        schemas.Documento.model_construct(
            id=uuid4(),
            sha256="0" * 64,
            situacao=situacao,
        )
    ]
    r = conferir(p, uuid4())
    assert f"documento_{situacao}" in r.bloqueios
