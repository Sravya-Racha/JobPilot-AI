import asyncio
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest

from app.models.job import JobSource
from app.schemas.job import JobSourceCreate
from app.services import job_discovery as discovery


def source(source_type="greenhouse", category="technology", config=None):
    return JobSource(id=uuid.uuid4(), name="Example Careers", source_type=source_type,
                     base_url="https://careers.example.com", category=category, enabled=True,
                     config_metadata=config or {})


def test_normalization_keeps_unknown_fields_unknown_and_fingerprints_stable():
    src = source()
    row = discovery._normalize({"id": 42, "title": "Backend Engineer", "company": "Acme",
                                "location": {"name": "Remote"}, "content": "Build systems", "workplace_code": "REMOTE_US"}, src,
                               "https://boards.greenhouse.io/acme/jobs/42")
    assert row["external_job_id"] == "42"
    assert row["title"] == "Backend Engineer"
    assert row["salary_min"] is None
    assert row["application_deadline"] is None
    assert row["content_fingerprint"] == discovery._fingerprint(row)
    assert row["source_url"].startswith("https://")
    assert row["source_metadata"]["source_specific_fields"]["workplace_code"] == "REMOTE_US"


def test_greenhouse_adapter_uses_configured_board_and_normalizes(monkeypatch):
    async def fake_read(client, url, source=None):
        assert url == "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"
        return {"jobs": [{"id": 7, "title": "Engineer", "absolute_url": "https://acme/jobs/7"}]}
    monkeypatch.setattr(discovery, "_read_json", fake_read)
    records = asyncio.run(discovery.fetch_source(source(config={"board_token": "acme"}), object()))
    assert records[0]["external_job_id"] == "7"
    assert records[0]["application_url"] == "https://acme/jobs/7"


def test_missing_adapter_configuration_rejected():
    with pytest.raises(discovery.SourceError, match="board_token"):
        asyncio.run(discovery.fetch_source(source(config={}), object()))


def test_json_adapter_paginates_and_rejects_cross_host_next_link(monkeypatch):
    src = source(source_type="json_feed")
    responses = {
        src.base_url: {"items": [{"id": 1, "title": "One"}], "next": "https://careers.example.com/page/2"},
        "https://careers.example.com/page/2": {"items": [{"id": 2, "title": "Two"}]},
    }
    async def fake_read(_client, url, _source=None):
        return responses[url]
    async def no_delay(_seconds):
        return None
    monkeypatch.setattr(discovery, "_read_json", fake_read)
    monkeypatch.setattr(discovery.asyncio, "sleep", no_delay)
    found = asyncio.run(discovery.fetch_source(src, object()))
    assert [row["external_job_id"] for row in found] == ["1", "2"]
    responses[src.base_url] = {"items": [{"id": 1, "title": "One"}], "next": "https://elsewhere.example/page/2"}
    with pytest.raises(discovery.SourceError, match="configured HTTPS host"):
        asyncio.run(discovery.fetch_source(src, object()))


def test_government_fields_are_evidence_backed_and_missing_deadline_flags_review():
    details = discovery._gov_details({"recruiting_body": "UPSC", "advertisement_number": "12/2026",
                                      "official_notification_url": "https://upsc.gov.in/notice.pdf"})
    assert details["advertisement_number"] == "12/2026"
    assert details["evidence"]["advertisement_number"]["source_url"] == "https://upsc.gov.in/notice.pdf"
    assert details["application_deadline"] is None
    assert details["review_required"] is True


def test_invalid_or_missing_source_job_is_not_fabricated():
    assert discovery._normalize({"id": 1, "company": "Acme"}, source(), "https://example.com") is None
    assert discovery._date("not a date") is None


def test_source_configuration_rejects_credentials():
    with pytest.raises(ValueError, match="Credentials"):
        JobSourceCreate(name="Example", source_type="json_feed", base_url="https://example.com/jobs.json",
                        category="technology", config_metadata={"api_key": "secret"})


@pytest.mark.parametrize("url", [
    "https://127.0.0.1/feed.json",
    "https://10.0.0.8/feed.json",
    "https://169.254.169.254/latest/meta-data",
    "https://user:password@jobs.example/feed.json",
    "https://metadata.internal/feed.json",
])
def test_source_fetch_rejects_non_public_url_targets(url):
    src = source(source_type="json_feed")
    src.base_url = url
    with pytest.raises(discovery.SourceError):
        asyncio.run(discovery.fetch_source(src, object()))


def test_robots_policy_blocks_disallowed_feed(monkeypatch):
    class Response:
        status_code = 200
        text = "User-agent: *\nDisallow: /v1/"
    class Client:
        async def get(self, url):
            return Response()
    discovery._ROBOTS_CACHE.clear()
    with pytest.raises(discovery.SourceError, match="robots"):
        asyncio.run(discovery._read_json(Client(), "https://jobs.example/v1/listings"))


def test_conditional_feed_request_uses_validators_and_skips_unchanged_content():
    src = source(source_type="json_feed")
    src.base_url = "https://jobs.example/feed.json"
    src.config_metadata = {"http_validators": {"https://jobs.example/feed.json": {"etag": '"v1"', "last_modified": None}}}
    class Response:
        status_code = 304
        headers = {}
        text = ""
    class Client:
        async def get(self, url, headers=None):
            if url.endswith("robots.txt"):
                return type("Robots", (), {"status_code": 404, "headers": {}, "text": ""})()
            assert headers == {"If-None-Match": '"v1"'}
            return Response()
    discovery._ROBOTS_CACHE.clear()
    assert asyncio.run(discovery.fetch_source(src, Client())) == []


def test_discovery_source_management_requires_admin(api):
    client, _ = api
    payload = {"name": "Public feed", "source_type": "json_feed", "base_url": "https://jobs.example/feed.json", "category": "technology"}
    assert client.post("/api/v1/jobs/sources", json=payload).status_code == 401
    registered = client.post("/api/v1/auth/register", json={"email": "jobs@example.com", "password": "SecurePass123!", "full_name": "Candidate"})
    token = registered.json()["access_token"]
    response = client.post("/api/v1/jobs/sources", json=payload, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403


def test_job_id_validation_is_safe(api):
    client, _ = api
    registered = client.post("/api/v1/auth/register", json={"email": "jobs2@example.com", "password": "SecurePass123!", "full_name": "Candidate"})
    token = registered.json()["access_token"]
    response = client.get("/api/v1/jobs/not-a-uuid", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 422
