import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("app_env", "status"), [("development", 200), ("staging", 404), ("production", 404)]
)
def test_rotas_de_documentacao(app_env: str, status: int) -> None:
    resultado = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys

from fastapi.testclient import TestClient
from app.main import app

# O lifespan depende do banco. As rotas de documentação não dependem dele.
client = TestClient(app)
for path in ("/docs", "/redoc", "/openapi.json"):
    response = client.get(path)
    assert response.status_code == int(sys.argv[1]), (path, response.status_code)
""",
            str(status),
        ],
        cwd=BACKEND,
        env={**os.environ, "APP_ENV": app_env},
        capture_output=True,
        text=True,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stderr


def test_carga_de_demonstracao_recusa_producao() -> None:
    resultado = subprocess.run(
        [sys.executable, "scripts/demo_base_corretores.py", "--help"],
        cwd=BACKEND,
        env={**os.environ, "APP_ENV": "production"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert resultado.returncode == 1
    assert "A carga de demonstração é proibida em produção" in resultado.stderr
