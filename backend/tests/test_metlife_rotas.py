from pathlib import Path
from typing import Any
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


@pytest.mark.parametrize("sufixo", ["dados", "acoes/00000000-0000-4000-8000-000000000001/arquivo"])
def test_admin_nao_le_dados_nem_artefato(sufixo: str) -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[usuario_atual] = lambda: UsuarioAtual(
        uuid4(), uuid4(), "Ficticio", "ficticio@exemplo.invalid", "administrativo"
    )
    app.dependency_overrides[sessao_db] = lambda: object()
    with TestClient(app) as client:
        assert client.get(f"/cadastros/pares/{uuid4()}/metlife/{sufixo}").status_code == 403


def test_download_recusa_artefato_de_fonte_antiga(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib
    from types import SimpleNamespace

    from fastapi import HTTPException

    from app.robos import metlife_rotas

    par, job = uuid4(), uuid4()
    dados = b"X-Unsent: 1\r\n\r\nFicticio"
    (tmp_path / (str(job) + ".eml")).write_bytes(dados)

    class DB:
        def scalar(self, *args: Any, **kwargs: Any) -> str:
            return "b" * 64

        def execute(self, *args: Any, **kwargs: Any) -> Any:
            return SimpleNamespace(
                one_or_none=lambda: SimpleNamespace(
                    fonte="a" * 64,
                    resultado={
                        "arquivo_tipo": "eml",
                        "tamanho": len(dados),
                        "arquivo_sha256": hashlib.sha256(dados).hexdigest(),
                    },
                )
            )

    monkeypatch.setattr(metlife_rotas, "pasta_par", lambda *args: tmp_path)
    usuario = UsuarioAtual(uuid4(), uuid4(), "Ficticio", "ficticio@exemplo.invalid", "gestor")
    AnyDB: Any = DB()
    with pytest.raises(HTTPException) as erro:
        metlife_rotas.arquivo(par, job, AnyDB, usuario)
    assert (erro.value.status_code, erro.value.detail) == (409, "hash_divergente")
