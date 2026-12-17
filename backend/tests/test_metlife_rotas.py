from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.deps import UsuarioAtual, usuario_atual
from app.db import sessao_db
from app.robos.metlife_rotas import router


@pytest.mark.parametrize(
    "papel,status",
    [("gestor", 409), ("administrativo", 409), ("comercial", 403), ("corretor", 403)],
)
@pytest.mark.parametrize("acao", ["gerar", "enviar_documentos", "acompanhar"])
def test_acoes_externas_bloqueadas_sem_banco(papel: str, status: int, acao: str) -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usuario_atual] = lambda: UsuarioAtual(
        uuid4(), uuid4(), "Ficticio", "ficticio@exemplo.invalid", papel
    )
    app.dependency_overrides[sessao_db] = lambda: object()
    with TestClient(app) as client:
        r = client.post(
            f"/cadastros/pares/{uuid4()}/metlife/acoes",
            json={"acao": acao, "versao_fonte": "0" * 64},
        )
    assert r.status_code == status
    if status == 409:
        assert r.json() == {"detail": "homologacao_metlife_pendente"}


@pytest.mark.parametrize("sufixo", ["dados", f"acoes/{uuid4()}/arquivo"])
def test_admin_nao_le_dados_nem_artefato(sufixo: str) -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usuario_atual] = lambda: UsuarioAtual(
        uuid4(), uuid4(), "Ficticio", "ficticio@exemplo.invalid", "administrativo"
    )
    app.dependency_overrides[sessao_db] = lambda: object()
    with TestClient(app) as client:
        assert client.get(f"/cadastros/pares/{uuid4()}/metlife/{sufixo}").status_code == 403
