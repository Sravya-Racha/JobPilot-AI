from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.application import ApplicationCreate, DraftUpdate
from app.services.application_lifecycle import TRANSITIONS, fingerprint, transition
from app.services.application_adapters import ManualApplicationAdapter


def test_application_lifecycle_restricts_transitions_and_records_prior_status():
    application = SimpleNamespace(status="SAVED", updated_at=None)
    previous = transition(application, "DRAFT", uuid4(), "prepared")
    assert previous == "SAVED"
    assert application.status == "DRAFT"
    assert application.updated_at.tzinfo is not None
    with pytest.raises(ValueError, match="Cannot transition"):
        transition(application, "SUBMITTED", uuid4(), "unsupported")


def test_all_statuses_have_explicit_transition_rules():
    expected = {"SAVED", "DRAFT", "PENDING_REVIEW", "APPROVED", "SUBMITTED", "UNDER_REVIEW", "ASSESSMENT", "INTERVIEW", "OFFER", "REJECTED", "WITHDRAWN", "EXPIRED"}
    assert set(TRANSITIONS) == expected
    assert "SUBMITTED" not in TRANSITIONS["APPROVED"]
    assert not TRANSITIONS["REJECTED"]
    for source, destinations in TRANSITIONS.items():
        for destination in destinations:
            application = SimpleNamespace(status=source, updated_at=None)
            assert transition(application, destination, uuid4(), "integration transition") == source
            assert application.status == destination


def test_application_schemas_validate_ids_and_bound_draft_size():
    with pytest.raises(Exception):
        ApplicationCreate(job_id="not-a-uuid")
    with pytest.raises(Exception):
        DraftUpdate(answers={str(i): "x" for i in range(101)})
    assert ApplicationCreate(job_id=uuid4(), allow_duplicate=True).allow_duplicate is True


def test_payload_fingerprint_changes_with_application_content():
    app = SimpleNamespace(id=uuid4(), user_id=uuid4(), job_id=uuid4(), selected_resume_id=None, application_url="https://jobs.example/app")
    draft = SimpleNamespace(id=uuid4(), version=1, answers={"name": {"value": "A", "source": "candidate_profile"}}, cover_letter=None, customized_resume_reference=None)
    job = SimpleNamespace(application_url="https://jobs.example/app", source_url="https://jobs.example/job")
    original = fingerprint(app, draft, job)
    draft.answers["name"]["value"] = "B"
    assert fingerprint(app, draft, job) != original


def test_manual_adapter_never_claims_submission():
    handoff = ManualApplicationAdapter().manual_handoff("https://official.example/apply", "a" * 64)
    assert handoff.official_url == "https://official.example/apply"
    assert handoff.submission_confirmed is False


def test_application_api_requires_authentication_and_routes_are_registered():
    paths = {route.path for route in app.routes}
    for suffix in ("", "/{application_id}", "/{application_id}/draft", "/{application_id}/review", "/{application_id}/approve", "/{application_id}/submit", "/{application_id}/status", "/{application_id}/history"):
        assert f"/api/v1/applications{suffix}" in paths
    with TestClient(app) as client:
        assert client.get("/api/v1/applications").status_code == 401
