from datetime import datetime, timedelta, timezone
import uuid

import jwt
import pytest

from app.core.config import settings
from app.models.refresh_session import RefreshSession
from app.models.user import User


GOOD_PASSWORD = "SecurePass123!"


def register(client, email="candidate@example.com", **extra):
    return client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": GOOD_PASSWORD, "full_name": "Test Candidate", **extra},
    )


def test_successful_registration_normalizes_email_and_never_returns_secrets(api):
    client, session = api
    response = register(client, " Candidate@Example.com ", role="admin")
    assert response.status_code == 201
    body = response.json()
    user = next(iter(session.tables[User.__tablename__].values()))
    assert body["user"]["email"] == "candidate@example.com"
    assert body["user"]["role"] == "candidate"
    assert body["access_token"]
    assert "password" not in response.text and user.password_hash != GOOD_PASSWORD
    assert user.password_hash.startswith("$argon2id$")
    assert len(session.tables[RefreshSession.__tablename__]) == 1
    refresh_session = next(iter(session.tables[RefreshSession.__tablename__].values()))
    assert refresh_session.token_hash not in response.cookies.values()
    cookie = response.cookies.get("jobpilot_refresh")
    assert cookie and response.headers["set-cookie"].lower().find("httponly") >= 0
    assert "jobpilot_refresh" not in body


def test_duplicate_email_is_rejected(api):
    client, _ = api
    assert register(client).status_code == 201
    duplicate = register(client, "CANDIDATE@example.com")
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "An account with this email already exists"


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email", "password": GOOD_PASSWORD, "full_name": "Candidate"},
        {"email": "a@example.com", "password": "weak", "full_name": "Candidate"},
        {"email": "a@example.com", "password": "alllowercase123!", "full_name": "Candidate"},
    ],
)
def test_invalid_email_and_weak_password_are_rejected(api, payload):
    client, _ = api
    assert client.post("/api/v1/auth/register", json=payload).status_code == 422


def test_successful_login_and_generic_incorrect_password_error(api):
    client, _ = api
    assert register(client).status_code == 201
    response = client.post(
        "/api/v1/auth/login", json={"email": "CANDIDATE@example.com", "password": GOOD_PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["access_token"]
    assert client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {response.json()['access_token']}"}
    ).status_code == 200
    wrong = client.post(
        "/api/v1/auth/login", json={"email": "candidate@example.com", "password": "WrongPassword123!"}
    )
    unknown = client.post(
        "/api/v1/auth/login", json={"email": "unknown@example.com", "password": "WrongPassword123!"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Invalid email or password"}


def test_invalid_expired_and_missing_access_tokens_are_rejected(api):
    client, _ = api
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"}
    ).status_code == 401
    expired = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "iat": datetime.now(timezone.utc) - timedelta(minutes=5),
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
            "jti": str(uuid.uuid4()),
            "iss": "jobpilot-ai",
            "type": "access",
        },
        settings.SECRET_KEY.get_secret_value(),
        algorithm="HS256",
    )
    assert client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}
    ).status_code == 401


def test_profile_routes_reject_unauthenticated_access(api):
    client, _ = api
    assert client.get("/api/v1/profiles").status_code == 401
    assert client.get(f"/api/v1/profiles/{uuid.uuid4()}").status_code == 401
    assert client.post("/api/v1/profiles", json={"full_name": "Candidate"}).status_code == 401


def test_resume_routes_reject_unauthenticated_access(api):
    client, _ = api
    assert client.get("/api/v1/resumes").status_code == 401
    assert client.post(
        "/api/v1/resumes", files={"file": ("resume.pdf", b"%PDF-1.7", "application/pdf")}
    ).status_code == 401


def test_match_routes_reject_unauthenticated_access(api):
    client, _ = api
    assert client.get("/api/v1/matches").status_code == 401
    assert client.get("/api/v1/matches/summary").status_code == 401
    assert client.post("/api/v1/matches/evaluate", json={}).status_code == 401


def test_refresh_rotation_reuse_revokes_token_family(api):
    client, session = api
    assert register(client).status_code == 201
    old_token = client.cookies.get("jobpilot_refresh")
    rotated = client.post("/api/v1/auth/refresh")
    assert rotated.status_code == 200
    new_token = client.cookies.get("jobpilot_refresh")
    assert new_token and new_token != old_token
    assert len(session.tables[RefreshSession.__tablename__]) == 2
    replay = client.post("/api/v1/auth/refresh", cookies={"jobpilot_refresh": old_token})
    assert replay.status_code == 401
    active_sessions = [
        item for item in session.tables[RefreshSession.__tablename__].values()
        if item.revoked_at is None
    ]
    assert active_sessions == []
    assert client.post("/api/v1/auth/refresh", cookies={"jobpilot_refresh": new_token}).status_code == 401


def test_logout_revokes_refresh_session_and_clears_cookie(api):
    client, session = api
    assert register(client).status_code == 201
    token = client.cookies.get("jobpilot_refresh")
    response = client.post("/api/v1/auth/logout")
    assert response.status_code == 204
    stored = next(iter(session.tables[RefreshSession.__tablename__].values()))
    assert stored.revoked_at is not None
    assert client.post("/api/v1/auth/refresh", cookies={"jobpilot_refresh": token}).status_code == 401


def test_auth_database_failure_rolls_back_and_hides_database_detail(api):
    client, session = api
    session.fail_commit = True
    response = register(client)
    assert response.status_code == 503
    assert "database details" not in response.text
    assert session.rollback_count == 1
    assert session.tables[User.__tablename__] == {}
    assert session.tables[RefreshSession.__tablename__] == {}
