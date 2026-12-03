import os
import time
import asyncio
import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pymupdf as fitz
import httpx
import pytest
from celery.exceptions import Retry
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from pydantic import SecretStr
from app.db.session import engine as async_db_engine
from app.main import app
from app.workers.resume_tasks import process_resume_task
from app.models.job import JobSource
from app.services import job_discovery
from app.workers.discovery_tasks import discover_technology
from app.workers.matching_tasks import evaluate_candidate_matches
from app.workers.application_tasks import generate_application_reminders
from app.workers.notification_tasks import dispatch_pending_notifications
import app.workers.notification_tasks as notification_tasks


pytestmark = pytest.mark.skipif(
    os.getenv("RUN_POSTGRES_INTEGRATION") != "1",
    reason="set RUN_POSTGRES_INTEGRATION=1 to run against the configured PostgreSQL database",
)


def test_postgres_commit_visibility_and_profile_rollback_isolation():
    email = f"phase2-integration-{uuid4()}@example.com"
    engine = create_engine(settings.DATABASE_URL.replace("+asyncpg", "+psycopg"))
    client = TestClient(app)
    client.__enter__()
    try:
        registered = client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "SecurePass123!", "full_name": "Integration Candidate"},
        )
        assert registered.status_code == 201
        access_token = registered.json()["access_token"]
        auth = {"Authorization": f"Bearer {access_token}"}

        created = client.post(
            "/api/v1/profiles", json={"full_name": "Persisted Profile"}, headers=auth
        )
        assert created.status_code == 201
        profile_id = created.json()["id"]

        duplicate = client.post(
            "/api/v1/profiles", json={"full_name": "Duplicate Profile"}, headers=auth
        )
        assert duplicate.status_code == 409
        assert client.get(f"/api/v1/profiles/{profile_id}", headers=auth).status_code == 200

        with engine.connect() as connection:
            user_count = connection.execute(
                text("SELECT count(*) FROM users WHERE email = :email"), {"email": email}
            ).scalar_one()
            profile_count = connection.execute(
                text("SELECT count(*) FROM candidate_profiles WHERE user_id = (SELECT id FROM users WHERE email = :email)"),
                {"email": email},
            ).scalar_one()
            assert user_count == profile_count == 1
    finally:
        client.portal.call(async_db_engine.dispose)
        client.__exit__(None, None, None)
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM users WHERE email = :email"), {"email": email})
        engine.dispose()


def test_celery_resume_parsing_and_duplicate_task_are_persisted():
    email = f"phase3-celery-{uuid4()}@example.com"
    engine = create_engine(settings.DATABASE_URL.replace("+asyncpg", "+psycopg"))
    client = TestClient(app)
    client.__enter__()
    resume_id = None
    headers = {}
    try:
        registered = client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "SecurePass123!", "full_name": "Resume Worker Test"},
        )
        assert registered.status_code == 201
        access_token = registered.json()["access_token"]
        headers = {"Authorization": f"Bearer {access_token}"}
        document = fitz.open()
        document.new_page().insert_text((72, 72), "Jamie Candidate\njamie@example.com\nPython and Docker")
        pdf_bytes = document.tobytes()
        document.close()
        uploaded = client.post(
            "/api/v1/resumes",
            files={"file": ("candidate.pdf", pdf_bytes, "application/pdf")},
            headers=headers,
        )
        assert uploaded.status_code == 202
        resume_id = uploaded.json()["id"]

        deadline = time.monotonic() + 30
        current = None
        while time.monotonic() < deadline:
            current = client.get(f"/api/v1/resumes/{resume_id}/status", headers=headers)
            assert current.status_code == 200
            if current.json()["processing_status"] in {"completed", "failed"}:
                break
            time.sleep(0.25)
        assert current is not None and current.json()["processing_status"] == "completed"
        parsed = client.get(f"/api/v1/resumes/{resume_id}/parsed-data", headers=headers)
        assert parsed.status_code == 200
        assert parsed.json()["structured_data"]["email"]["value"] == "jamie@example.com"

        duplicate = process_resume_task.delay(resume_id)
        assert duplicate.get(timeout=15)["status"] == "completed"
        with engine.connect() as connection:
            count = connection.execute(
                text("SELECT count(*) FROM resume_parse_results WHERE resume_id = CAST(:resume_id AS uuid)"),
                {"resume_id": resume_id},
            ).scalar_one()
            assert count == 1
    finally:
        if resume_id:
            client.delete(f"/api/v1/resumes/{resume_id}", headers=headers)
        client.portal.call(async_db_engine.dispose)
        client.__exit__(None, None, None)
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM users WHERE email = :email"), {"email": email})
        engine.dispose()


def test_job_discovery_upsert_history_and_authenticated_pagination(monkeypatch):
    email = f"phase4-integration-{uuid4()}@example.com"
    source_id = uuid4()
    engine = create_engine(settings.DATABASE_URL.replace("+asyncpg", "+psycopg"))
    client = TestClient(app)
    client.__enter__()
    try:
        registered = client.post("/api/v1/auth/register", json={"email": email, "password": "SecurePass123!", "full_name": "Jobs Test"})
        assert registered.status_code == 201
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO job_sources (id, name, source_type, base_url, category, enabled, config_metadata)
                VALUES (:id, :name, 'json_feed', 'https://jobs.example/feed.json', 'technology', true, CAST('{}' AS json))
            """), {"id": source_id, "name": f"Integration source {source_id}"})

        records = [
            job_discovery._normalize({"id": "eng-1", "title": "Backend Engineer", "company": "Example Corp", "description": "Python role", "workplace_code": "REMOTE"}, JobSource(id=source_id, name="Example Corp", source_type="json_feed", base_url="https://jobs.example/feed.json", category="technology", enabled=True, config_metadata={}), "https://jobs.example/jobs/eng-1"),
            job_discovery._normalize({"id": "eng-2", "title": "Platform Engineer", "company": "Example Corp", "description": "Platform role"}, JobSource(id=source_id, name="Example Corp", source_type="json_feed", base_url="https://jobs.example/feed.json", category="technology", enabled=True, config_metadata={}), "https://jobs.example/jobs/eng-2"),
        ]
        fail_source = {"enabled": False}
        async def fake_fetch(_source, _client):
            if fail_source["enabled"]:
                raise httpx.ConnectError("test-only upstream failure")
            return records
        monkeypatch.setattr(job_discovery, "fetch_source", fake_fetch)

        async def discover_twice():
            async_engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
            sessions = async_sessionmaker(async_engine, expire_on_commit=False)
            try:
                async with sessions() as db:
                    first = await job_discovery.run_discovery(db, source_id)
                    assert first.status == "succeeded" and first.created_count == 2
                records[0] = job_discovery._normalize({"id": "eng-1", "title": "Backend Engineer", "company": "Example Corp", "description": "Updated requirements", "workplace_code": "REMOTE"}, JobSource(id=source_id, name="Example Corp", source_type="json_feed", base_url="https://jobs.example/feed.json", category="technology", enabled=True, config_metadata={}), "https://jobs.example/jobs/eng-1")
                async with sessions() as db:
                    second = await job_discovery.run_discovery(db, source_id)
                    assert second.status == "succeeded" and second.created_count == 0 and second.updated_count == 1
            finally:
                await async_engine.dispose()
        asyncio.run(discover_twice())
        task_result = discover_technology.run()
        assert task_result and task_result[0]["status"] == "succeeded"
        fail_source["enabled"] = True
        retry_request = {}
        def record_retry(*, exc, countdown):
            retry_request.update(error=exc, countdown=countdown)
            raise Retry("retry queued", None)
        monkeypatch.setattr(discover_technology, "retry", record_retry)
        with pytest.raises(Retry):
            discover_technology.run()
        assert retry_request["countdown"] == 10
        fail_source["enabled"] = False

        page = client.get("/api/v1/jobs?category=technology&page=1&page_size=1", headers=headers)
        assert page.status_code == 200
        assert page.json()["total"] == 2 and len(page.json()["items"]) == 1
        filtered = client.get("/api/v1/jobs?q=Updated+requirements", headers=headers)
        assert filtered.status_code == 200 and filtered.json()["total"] == 1
        job_id = page.json()["items"][0]["id"]
        detail = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
        assert detail.status_code == 200 and detail.json()["source_url"].startswith("https://jobs.example/")
        with engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM job_history WHERE job_id IN (SELECT id FROM jobs WHERE source_id = :id)"), {"id": source_id}).scalar_one() == 1
            assert connection.execute(text("SELECT count(*) FROM jobs WHERE source_id = :id"), {"id": source_id}).scalar_one() == 2
    finally:
        client.portal.call(async_db_engine.dispose)
        client.__exit__(None, None, None)
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM jobs WHERE source_id = :id"), {"id": source_id})
            connection.execute(text("DELETE FROM job_sources WHERE id = :id"), {"id": source_id})
            connection.execute(text("DELETE FROM users WHERE email = :email"), {"email": email})
        engine.dispose()


def test_matching_persistence_is_idempotent_and_candidate_scoped():
    email = f"phase5-integration-{uuid4()}@example.com"
    other_email = f"phase5-other-{uuid4()}@example.com"
    source_id, job_id = uuid4(), uuid4()
    engine = create_engine(settings.DATABASE_URL.replace("+asyncpg", "+psycopg"))
    client = TestClient(app)
    client.__enter__()
    try:
        assert client.get("/api/v1/matches").status_code == 401
        registered = client.post("/api/v1/auth/register", json={"email": email, "password": "SecurePass123!", "full_name": "Matching Candidate"})
        assert registered.status_code == 201
        user_id = registered.json()["user"]["id"]
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO job_sources (id, name, source_type, base_url, category, enabled, config_metadata)
                VALUES (:id, :name, 'json_feed', 'https://jobs.example/feed.json', 'technology', true, CAST('{}' AS json))
            """), {"id": source_id, "name": f"Match source {source_id}"})
            connection.execute(text("""
                INSERT INTO jobs (id, title, organization, source_id, external_job_id, source_url, category,
                    content_fingerprint, required_skills, preferred_skills, education_requirements,
                    experience_requirements, source_metadata)
                VALUES (:id, 'Backend Engineer', 'Example Corp', :source_id, 'match-1',
                    'https://jobs.example/match-1', 'technology', :fingerprint,
                    CAST('["Python"]' AS json), CAST('["Docker"]' AS json),
                    CAST(:education AS json), CAST(:experience AS json), CAST('{}' AS json))
            """), {"id": job_id, "source_id": source_id, "fingerprint": "c" * 64,
                   "education": '{"required_degree":"B.Tech","min_cgpa":7.5}',
                   "experience": '{"minimum_years":2}'})
            connection.execute(text("""
                INSERT INTO candidate_profiles (id, user_id, full_name, degree, cgpa, skills, experience_years)
                VALUES (:id, CAST(:user_id AS uuid), 'Matching Candidate', 'B.Tech', '7.5',
                    CAST('["Python"]' AS json), 2)
            """), {"id": uuid4(), "user_id": user_id})

        evaluation = client.post("/api/v1/matches/evaluate", headers=headers, json={"job_id": str(job_id)})
        assert evaluation.status_code == 200
        assert evaluation.json() == {"evaluated_count": 1, "skipped_count": 0, "total_requested": 1}
        repeated = client.post("/api/v1/matches/evaluate", headers=headers, json={"job_id": str(job_id)})
        assert repeated.json() == {"evaluated_count": 0, "skipped_count": 1, "total_requested": 1}
        with engine.begin() as connection:
            connection.execute(text("UPDATE candidate_profiles SET skills = CAST(:skills AS json) WHERE user_id = CAST(:user_id AS uuid)"),
                               {"skills": '["Python", "Docker"]', "user_id": user_id})
        worker_result = evaluate_candidate_matches.delay(user_id).get(timeout=20)
        assert worker_result == {"evaluated": 1, "skipped": 0}
        listed = client.get("/api/v1/matches?eligibility=ELIGIBLE", headers=headers)
        assert listed.status_code == 200 and listed.json()["total"] == 1
        match = listed.json()["items"][0]
        assert match["match_score"] == 100.0
        assert match["eligibility_status"] == "ELIGIBLE"
        assert match["score_components"] and match["criteria"]
        feedback = client.post(f"/api/v1/matches/{match['id']}/feedback", headers=headers, json={"status": "interested"})
        assert feedback.status_code == 200 and feedback.json()["candidate_review_status"] == "interested"
        second = client.post("/api/v1/auth/register", json={"email": other_email, "password": "SecurePass123!", "full_name": "Other Candidate"})
        other_headers = {"Authorization": f"Bearer {second.json()['access_token']}"}
        assert client.get(f"/api/v1/matches/{match['id']}", headers=other_headers).status_code == 404
        assert client.get(f"/api/v1/matches?candidate_id={user_id}", headers=other_headers).status_code == 403
        assert client.get("/api/v1/matches/summary", headers=headers).json()["eligible"] == 1
        with engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM candidate_job_matches WHERE job_id = :id"), {"id": job_id}).scalar_one() == 1
            assert connection.execute(text("SELECT count(*) FROM eligibility_evaluations e JOIN candidate_job_matches m ON m.id=e.match_id WHERE m.job_id=:id"), {"id": job_id}).scalar_one() == 2
            assert connection.execute(text("SELECT count(*) FROM match_score_breakdowns b JOIN eligibility_evaluations e ON e.id=b.evaluation_id JOIN candidate_job_matches m ON m.id=e.match_id WHERE m.job_id=:id"), {"id": job_id}).scalar_one() > 0
    finally:
        client.portal.call(async_db_engine.dispose)
        client.__exit__(None, None, None)
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job_id})
            connection.execute(text("DELETE FROM job_sources WHERE id = :id"), {"id": source_id})
            connection.execute(text("DELETE FROM users WHERE email = :email"), {"email": email})
            connection.execute(text("DELETE FROM users WHERE email = :email"), {"email": other_email})
        engine.dispose()


def test_application_lifecycle_persistence_duplicate_and_soft_delete():
    email = f"phase7-integration-{uuid4()}@example.com"
    other_email = f"phase7-other-{uuid4()}@example.com"
    source_id, job_id = uuid4(), uuid4()
    engine = create_engine(settings.DATABASE_URL.replace("+asyncpg", "+psycopg"))
    client = TestClient(app)
    client.__enter__()
    try:
        registered = client.post("/api/v1/auth/register", json={"email": email, "password": "SecurePass123!", "full_name": "Application Test"})
        assert registered.status_code == 201
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO job_sources (id, name, source_type, base_url, category, enabled, config_metadata)
                VALUES (:id, :name, 'json_feed', 'https://jobs.example/feed.json', 'technology', true, CAST('{}' AS json))
            """), {"id": source_id, "name": f"Application source {source_id}"})
            connection.execute(text("""
                INSERT INTO jobs (id, title, organization, source_id, external_job_id, source_url, application_url,
                    category, content_fingerprint, application_deadline, required_skills, preferred_skills, source_metadata, status)
                VALUES (:id, 'Application Engineer', 'Example Corp', :source_id, 'phase7-1',
                    'https://jobs.example/job', 'https://jobs.example/apply', 'technology', :fingerprint,
                    :deadline, CAST('[]' AS json), CAST('[]' AS json), CAST('{}' AS json), 'open')
            """), {"id": job_id, "source_id": source_id, "fingerprint": "d" * 64,
                   "deadline": datetime.now(timezone.utc) + timedelta(days=5)})

        created = client.post("/api/v1/applications", headers=headers, json={"job_id": str(job_id)})
        assert created.status_code == 201
        app_id = created.json()["id"]
        assert created.json()["status"] == "SAVED"
        assert created.json()["application_url"] == "https://jobs.example/apply"
        assert client.post("/api/v1/applications", headers=headers, json={"job_id": str(job_id)}).status_code == 409
        assert client.post("/api/v1/applications", headers=headers, json={"job_id": str(job_id), "allow_duplicate": True}).status_code == 201
        assert generate_application_reminders.apply().get() == {"generated_count": 4}
        assert generate_application_reminders.apply().get() == {"generated_count": 0}
        assert client.get(f"/api/v1/applications/{app_id}", headers=headers).status_code == 200
        prepared = client.post(f"/api/v1/applications/{app_id}/draft", headers=headers)
        assert prepared.status_code == 201
        assert prepared.json()["latest_draft"]["answers"]["email"]["source"] == "account"
        review = client.post(f"/api/v1/applications/{app_id}/review", headers=headers)
        assert review.status_code == 200 and review.json()["payload_fingerprint"]
        approved = client.post(f"/api/v1/applications/{app_id}/approve", headers=headers)
        assert approved.status_code == 200 and approved.json()["status"] == "APPROVED"
        assert client.post(f"/api/v1/applications/{app_id}/submit", headers=headers).status_code == 409
        current_draft = approved.json()["latest_draft"]
        edited = client.put(f"/api/v1/applications/{app_id}/draft", headers=headers, json={
            "answers": current_draft["answers"], "cover_letter": current_draft["cover_letter"] + " Candidate edit."
        })
        assert edited.status_code == 200 and edited.json()["status"] == "DRAFT"
        assert edited.json()["latest_draft"]["answers"]["cover_letter"]["source"] == "candidate_edit"
        review = client.post(f"/api/v1/applications/{app_id}/review", headers=headers)
        assert review.status_code == 200
        with engine.begin() as connection:
            connection.execute(text("UPDATE application_approvals SET expires_at = now() - interval '1 minute' WHERE id = :id"), {"id": review.json()["approval_id"]})
        assert client.post(f"/api/v1/applications/{app_id}/approve", headers=headers).status_code == 409
        other = client.post("/api/v1/auth/register", json={"email": other_email, "password": "SecurePass123!", "full_name": "Other Candidate"})
        other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
        assert client.get(f"/api/v1/applications/{app_id}", headers=other_headers).status_code == 404
        assert client.delete(f"/api/v1/applications/{app_id}", headers=headers).status_code == 204
        assert client.get(f"/api/v1/applications/{app_id}", headers=headers).status_code == 404
        with engine.connect() as connection:
            row = connection.execute(text("SELECT status, deleted_at FROM job_applications WHERE id = :id"), {"id": app_id}).one()
            event_count = connection.execute(text("SELECT count(*) FROM application_events WHERE application_id = :id"), {"id": app_id}).scalar_one()
            assert row.status == "PENDING_REVIEW" and row.deleted_at is not None and event_count == 9
    finally:
        client.portal.call(async_db_engine.dispose)
        client.__exit__(None, None, None)
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM users WHERE email = :email"), {"email": email})
            connection.execute(text("DELETE FROM users WHERE email = :email"), {"email": other_email})
            connection.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job_id})
            connection.execute(text("DELETE FROM job_sources WHERE id = :id"), {"id": source_id})
        engine.dispose()


def test_notification_preferences_isolation_read_state_and_signed_webhook(monkeypatch):
    email = f"phase8-notify-{uuid4()}@example.com"
    other_email = f"phase8-other-{uuid4()}@example.com"
    notification_id, second_notification_id, delivery_id = uuid4(), uuid4(), uuid4()
    engine = create_engine(settings.DATABASE_URL.replace("+asyncpg", "+psycopg"))
    client = TestClient(app)
    client.__enter__()
    try:
        registered = client.post("/api/v1/auth/register", json={"email": email, "password": "SecurePass123!", "full_name": "Notifications Test"})
        other = client.post("/api/v1/auth/register", json={"email": other_email, "password": "SecurePass123!", "full_name": "Other Notifications Test"})
        assert registered.status_code == other.status_code == 201
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
        user_id = registered.json()["user"]["id"]
        assert client.get("/api/v1/notifications/preferences", headers=headers).json()["email_enabled"] is True
        saved = client.put("/api/v1/notifications/preferences", headers=headers, json={
            "email_enabled": True, "whatsapp_enabled": False, "in_app_enabled": True,
            "category_preferences": {"job_recommendation": False}, "quiet_hours_start": "22:00:00",
            "quiet_hours_end": "07:00:00", "timezone": "Asia/Kolkata"})
        assert saved.status_code == 200 and saved.json()["timezone"] == "Asia/Kolkata"
        assert client.post("/api/v1/notifications/whatsapp/opt-in", headers=headers, json={"phone_number": "4155552671", "consent": True}).status_code == 422
        opted_in = client.post("/api/v1/notifications/whatsapp/opt-in", headers=headers, json={"phone_number": "+14155552671", "consent": True})
        assert opted_in.status_code == 200 and opted_in.json()["whatsapp_opted_in"] is True
        opted_out = client.post("/api/v1/notifications/whatsapp/opt-out", headers=headers)
        assert opted_out.status_code == 200 and not opted_out.json()["whatsapp_opted_in"] and opted_out.json()["whatsapp_phone"] is None
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO notifications (id, user_id, notification_type, title, message, priority, dedupe_key)
                    VALUES (:id, CAST(:user_id AS uuid), 'application_update', 'Application changed', 'Status update', 'urgent', 'test-notification-1'),
                           (:second_id, CAST(:user_id AS uuid), 'application_update', 'Application reminder', 'Deadline update', 'urgent', 'test-notification-2')
            """), {"id": notification_id, "second_id": second_notification_id, "user_id": user_id})
            connection.execute(text("""
                INSERT INTO notification_deliveries (id, notification_id, channel, delivery_status, provider_reference)
                VALUES (:id, :notification_id, 'whatsapp', 'sent', 'wamid.phase8-test')
            """), {"id": delivery_id, "notification_id": notification_id})
            email_delivery_id, opted_out_delivery_id = uuid4(), uuid4()
            connection.execute(text("""
                INSERT INTO notification_deliveries (id, notification_id, channel, delivery_status)
                VALUES (:email_id, :second_id, 'email', 'queued'), (:wa_id, :second_id, 'whatsapp', 'queued')
            """), {"email_id": email_delivery_id, "wa_id": opted_out_delivery_id, "second_id": second_notification_id})
        monkeypatch.setattr(settings, "EMAIL_BACKEND", "log")
        monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", None)
        monkeypatch.setattr(settings, "WHATSAPP_ACCESS_TOKEN", None)
        monkeypatch.setattr(settings, "WHATSAPP_TEMPLATE_NAME", None)
        initial_delivery_ids = [str(email_delivery_id), str(opted_out_delivery_id)]
        assert dispatch_pending_notifications.apply(args=(initial_delivery_ids,)).get() == {"sent": 0, "skipped": 2, "retrying": 0, "failed": 0}
        retry_notification_id, retry_delivery_id = uuid4(), uuid4()
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO notifications (id, user_id, notification_type, title, message, priority, dedupe_key) VALUES (:id, CAST(:user_id AS uuid), 'application_update', 'Retry test', 'Retry body', 'urgent', 'retry-test')"), {"id": retry_notification_id, "user_id": user_id})
            connection.execute(text("INSERT INTO notification_deliveries (id, notification_id, channel, delivery_status) VALUES (:id, :notification_id, 'email', 'queued')"), {"id": retry_delivery_id, "notification_id": retry_notification_id})
        class FailingEmailProvider:
            def send(self, recipient, subject, body): raise RuntimeError("mock provider outage")
        monkeypatch.setattr(notification_tasks, "email_provider", lambda: FailingEmailProvider())
        assert dispatch_pending_notifications.apply(args=([str(retry_delivery_id)],)).get() == {"sent": 0, "skipped": 0, "retrying": 1, "failed": 0}
        with engine.connect() as connection:
            retry = connection.execute(text("SELECT retry_count, delivery_status, next_attempt_at FROM notification_deliveries WHERE id=:id"), {"id": retry_delivery_id}).one()
            assert retry.retry_count == 1 and retry.delivery_status == "queued" and retry.next_attempt_at is not None
        page = client.get("/api/v1/notifications?page=1&page_size=10", headers=headers)
        assert page.status_code == 200 and page.json()["total"] == 4
        assert client.get("/api/v1/notifications/unread-count", headers=other_headers).json()["unread_count"] == 1
        assert client.post(f"/api/v1/notifications/{notification_id}/read", headers=other_headers).status_code == 404
        read = client.post(f"/api/v1/notifications/{notification_id}/read", headers=headers)
        assert read.status_code == 200 and read.json()["read_at"] is not None
        assert client.get("/api/v1/notifications/unread-count", headers=headers).json()["unread_count"] == 3
        assert client.post("/api/v1/notifications/read-all", headers=headers).status_code == 204
        assert client.get("/api/v1/notifications/unread-count", headers=headers).json()["unread_count"] == 0
        secret = "phase8-test-webhook-secret"
        monkeypatch.setattr(settings, "WHATSAPP_APP_SECRET", SecretStr(secret))
        body = b'{"entry":[{"changes":[{"value":{"statuses":[{"id":"wamid.phase8-test","status":"delivered"}]}}]}]}'
        signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        webhook = client.post("/api/v1/notifications/webhooks/whatsapp", content=body, headers={"X-Hub-Signature-256": f"sha256={signature}"})
        assert webhook.status_code == 204
        with engine.connect() as connection:
            assert connection.execute(text("SELECT delivery_status FROM notification_deliveries WHERE id = :id"), {"id": delivery_id}).scalar_one() == "delivered"
    finally:
        client.portal.call(async_db_engine.dispose)
        client.__exit__(None, None, None)
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM users WHERE email = :email"), {"email": email})
            connection.execute(text("DELETE FROM users WHERE email = :email"), {"email": other_email})
        engine.dispose()
