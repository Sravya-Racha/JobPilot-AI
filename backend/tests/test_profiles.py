import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies.auth import require_active_user
from app.api.routes.profiles import candidate_role
from app.api.routes import profiles as profile_routes
from app.db.session import get_db
from app.main import app
from app.models.candidate_profile import CandidateProfile
from app.models.user import User
from conftest import MemorySession


@pytest.fixture
def api(monkeypatch):
    session = MemorySession()
    candidate = User(
        id=uuid.uuid4(), email="candidate@example.test", password_hash="test-hash",
        full_name="Candidate", role="candidate", is_active=True, is_verified=False,
    )
    admin = User(
        id=uuid.uuid4(), email="admin@example.test", password_hash="test-hash",
        full_name="Admin", role="admin", is_active=True, is_verified=True,
    )
    session.add(candidate)
    session.add(admin)
    session.pending.clear()
    active_identity = {"user": candidate}

    async def current_user():
        return active_identity["user"]

    async def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(profile_routes, "_queue_matching", lambda _user_id: None)
    app.dependency_overrides[require_active_user] = current_user
    app.dependency_overrides[candidate_role] = current_user
    with TestClient(app) as client:
        yield client, session, active_identity, candidate, admin
    app.dependency_overrides.clear()


def test_profile_crud_lifecycle(api):
    http, session, _, _, _ = api
    created = http.post(
        "/api/v1/profiles",
        json={"full_name": "  Ada Lovelace ", "cgpa": "9.75", "graduation_year": 2024},
    )
    assert created.status_code == 201
    profile = created.json()
    profile_id = profile["id"]
    assert profile["full_name"] == "Ada Lovelace"
    assert profile["cgpa"] == "9.75"
    assert profile["skills"] is None
    assert "created_at" in profile and "updated_at" in profile

    fetched = http.get(f"/api/v1/profiles/{profile_id}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == profile_id

    updated = http.put(
        f"/api/v1/profiles/{profile_id}",
        json={"full_name": "Ada Byron", "degree": "Mathematics", "cgpa": "10"},
    )
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Ada Byron"
    assert updated.json()["degree"] == "Mathematics"
    assert updated.json()["graduation_year"] is None

    deleted = http.delete(f"/api/v1/profiles/{profile_id}")
    assert deleted.status_code == 204
    assert http.get(f"/api/v1/profiles/{profile_id}").status_code == 404
    assert session.rollback_count == 0


def test_matching_fields_are_validated_and_returned(api):
    http, *_ = api
    created = http.post("/api/v1/profiles", json={
        "full_name": "Profile Candidate", "skills": ["Python", " Docker ", "Python"],
        "preferred_job_types": ["full-time"], "preferred_locations": ["Remote", "Bengaluru"],
        "experience_years": 2.5, "date_of_birth": "1998-04-12", "category": "SC",
        "nationality": "India", "salary_expectation_min": 500000, "salary_expectation_max": 1000000,
    })
    assert created.status_code == 201
    payload = created.json()
    assert payload["skills"] == ["Python", "Docker"]
    assert payload["category"] == "SC"
    assert payload["experience_years"] == "2.5"
    assert http.post("/api/v1/profiles", json={"full_name": "Bad", "salary_expectation_min": 10, "salary_expectation_max": 5}).status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"full_name": "   "},
        {"full_name": "Valid", "cgpa": "10.1"},
        {"full_name": "Valid", "cgpa": "abc"},
        {"full_name": "Valid", "graduation_year": 1949},
        {"full_name": "Valid", "graduation_year": 2101},
    ],
)
def test_invalid_profile_payloads_return_422(api, payload):
    http, _, *_ = api
    assert http.post("/api/v1/profiles", json=payload).status_code == 422


def test_invalid_uuid_and_missing_profile_errors(api):
    http, _, *_ = api
    assert http.get("/api/v1/profiles/not-a-uuid").status_code == 422
    missing_id = uuid.uuid4()
    assert http.get(f"/api/v1/profiles/{missing_id}").status_code == 404
    assert http.put(
        f"/api/v1/profiles/{missing_id}", json={"full_name": "Nobody"}
    ).status_code == 404
    assert http.delete(f"/api/v1/profiles/{missing_id}").status_code == 404


def test_profile_database_write_failure_rolls_back_and_is_sanitized(api):
    http, session, *_ = api
    session.fail_commit = True
    response = http.post("/api/v1/profiles", json={"full_name": "Candidate"})
    assert response.status_code == 503
    assert "database details" not in response.text
    assert session.rollback_count == 1
    assert session.tables[CandidateProfile.__tablename__] == {}


def test_candidates_cannot_read_or_change_another_candidates_profile(api):
    http, session, active, candidate, other = api
    profile = CandidateProfile(user_id=other.id, full_name="Private profile")
    profile.id = uuid.uuid4()
    profile.created_at = datetime.now(timezone.utc)
    profile.updated_at = profile.created_at
    session.add(profile)
    session.pending.clear()
    assert http.get(f"/api/v1/profiles/{profile.id}").status_code == 404
    assert http.put(
        f"/api/v1/profiles/{profile.id}", json={"full_name": "Intrusion"}
    ).status_code == 404
    assert http.delete(f"/api/v1/profiles/{profile.id}").status_code == 404
    assert session.tables[CandidateProfile.__tablename__][profile.id].full_name == "Private profile"


def test_candidates_list_only_their_profiles_and_admins_can_list_all(api):
    http, session, active, candidate, admin = api
    profile = CandidateProfile(user_id=uuid.uuid4(), full_name="Other candidate profile")
    profile.id = uuid.uuid4()
    profile.created_at = datetime.now(timezone.utc)
    profile.updated_at = profile.created_at
    session.add(profile)
    session.pending.clear()
    candidate_list = http.get("/api/v1/profiles")
    assert candidate_list.status_code == 200
    assert candidate_list.json() == []
    owned = CandidateProfile(user_id=candidate.id, full_name="Owned profile")
    owned.id = uuid.uuid4()
    owned.created_at = datetime.now(timezone.utc)
    owned.updated_at = owned.created_at
    session.add(owned)
    session.pending.clear()
    candidate_list = http.get("/api/v1/profiles")
    assert candidate_list.status_code == 200
    assert [row["id"] for row in candidate_list.json()] == [str(owned.id)]
    active["user"] = admin
    assert len(http.get("/api/v1/profiles").json()) == 2
    assert http.get(f"/api/v1/profiles/{profile.id}").status_code == 200
