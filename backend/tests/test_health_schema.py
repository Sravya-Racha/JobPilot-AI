from fastapi.testclient import TestClient
import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.main import app


def test_health_response_contract_shape(api):
    client, _ = api
    # The legacy health route remains compatible while the dedicated probes serve deployment checks.
    assert set(client.get("/api/v1/health").json()) == {"status", "checks", "llm_provider"}


def test_liveness_probe_is_dependency_free():
    response = TestClient(app).get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


def test_production_cors_requires_exact_https_origins():
    with pytest.raises(ValidationError, match="exact HTTPS origins"):
        Settings(SECRET_KEY=SecretStr("x" * 32), APP_ENV="production", CORS_ORIGINS="*")
    settings = Settings(
        SECRET_KEY=SecretStr("x" * 32), APP_ENV="production", CORS_ORIGINS="https://app.example.com"
    )
    assert settings.refresh_cookie_secure is True
