from fastapi.testclient import TestClient

from app.main import app


def test_health() -> None:
    # sem lifespan: a conferência dos papéis no banco é coberta em test_crm_auth.py
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
