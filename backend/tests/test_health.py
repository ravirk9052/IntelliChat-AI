from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_root_health_check() -> None:
    """Verify the root /health endpoint returns service metadata."""
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["app"] == "IntelliChat AI"
    assert "timestamp" in payload


def test_v1_health_check() -> None:
    """Verify the versioned /api/v1/health endpoint returns service metadata."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["version"] == "0.1.0"
