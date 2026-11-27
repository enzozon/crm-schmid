import json
from pathlib import Path

from app.main import app


def test_openapi_snapshot() -> None:
    snapshot = Path(__file__).resolve().parents[1] / "openapi.json"

    assert json.loads(snapshot.read_text(encoding="utf-8")) == app.openapi(), (
        "Execute uv run python -m scripts.export_openapi para atualizar openapi.json"
    )
