"""Public-feed discovery adapters and evidence-preserving normalization."""
import hashlib
import ipaddress
import json
import logging
import re
import time
import asyncio
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse, urlunparse
from urllib.robotparser import RobotFileParser

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.job import DiscoveryRun, GovernmentRecruitment, Job, JobHistory, JobSource

logger = logging.getLogger(__name__)
MAX_PAGES = 30
USER_AGENT = "JobPilotAI-JobDiscovery/1.0 (+https://jobpilot-ai.local; public feed client)"
_ROBOTS_CACHE: dict[str, tuple[float, RobotFileParser | None]] = {}


class SourceError(Exception):
    pass


class FeedNotModified(Exception):
    pass


def _validate_source_url(url: str) -> None:
    """Reject URL forms that could target local services or carry credentials."""
    parts = urlparse(url)
    host = (parts.hostname or "").rstrip(".").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password:
        raise SourceError("Discovery source URL must be HTTPS without embedded credentials")
    if host in {"localhost", "testserver"} or host.endswith((".localhost", ".local", ".internal")):
        raise SourceError("Discovery source URL must target a public host")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise SourceError("Discovery source URL must target a public host")


def _fingerprint(data: dict[str, Any]) -> str:
    keys = ("title", "organization", "description", "job_type", "employment_type", "location", "workplace_type",
            "required_skills", "preferred_skills", "experience_requirements", "education_requirements",
            "salary_min", "salary_max", "application_url", "publication_date", "application_deadline", "status")
    canonical = {k: data.get(k) for k in keys}
    official = (data.get("source_metadata") or {}).get("official_feed_record")
    if isinstance(official, dict):
        canonical["government_requirements"] = {
            key: official.get(key) for key in (
                "advertisement_number", "vacancy_count", "age_limit", "category_relaxations",
                "qualification_requirements", "application_start_date", "application_deadline",
                "official_notification_url", "official_document_url", "examination_dates", "selection_process",
            )
        }
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def _date(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000 if value > 10_000_000_000 else value, tz=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def _skills(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return list(dict.fromkeys(str(x).strip() for x in raw if str(x).strip()))[:100]
    return []


def _normalize(item: dict[str, Any], source: JobSource, url: str) -> dict[str, Any] | None:
    title = item.get("title") or item.get("name") or item.get("position")
    organization = item.get("company") or item.get("organization") or item.get("company_name") or source.name
    if not isinstance(title, str) or not title.strip():
        return None
    external_id = item.get("id") or item.get("requisition_id") or item.get("external_job_id")
    if external_id is None:
        # A feed item without a stable identifier is retained distinctly by content URL/hash.
        external_id = item.get("url") or hashlib.sha256(json.dumps(item, sort_keys=True, default=str).encode()).hexdigest()
    categories = item.get("categories") if isinstance(item.get("categories"), dict) else {}
    location = item.get("location") or categories.get("location")
    if isinstance(location, dict):
        location = location.get("name") or location.get("city")
    workplace = item.get("workplace_type") or item.get("remote")
    if isinstance(workplace, bool):
        workplace = "remote" if workplace else None
    source_url = item.get("absolute_url") or item.get("hostedUrl") or item.get("url") or url
    application_url = item.get("application_url") or item.get("apply_url") or source_url
    description = item.get("content") or item.get("description") or item.get("text")
    if isinstance(description, dict):
        description = description.get("description")
    result = {
        "title": title.strip()[:300], "organization": str(organization).strip()[:300],
        "description": str(description) if description else None,
        "job_type": item.get("job_type"), "employment_type": item.get("employment_type") or categories.get("commitment"),
        "location": str(location).strip()[:300] if location else None,
        "workplace_type": ("on-site" if str(workplace).lower() == "onsite" else str(workplace).lower()) if str(workplace).lower() in {"remote", "hybrid", "on-site", "onsite"} else None,
        "required_skills": _skills(item.get("required_skills")), "preferred_skills": _skills(item.get("preferred_skills")),
        "experience_requirements": item.get("experience_requirements"), "education_requirements": item.get("education_requirements"),
        "salary_min": item.get("salary_min"), "salary_max": item.get("salary_max"),
        "application_url": str(application_url) if application_url else None, "external_job_id": str(external_id)[:500],
        "source_url": str(source_url)[:2000], "publication_date": _date(item.get("publication_date") or item.get("created_at") or item.get("updated_at") or item.get("datePosted")),
        "application_deadline": _date(item.get("application_deadline") or item.get("deadline")),
        "status": str(item.get("status") or "open")[:30], "category": source.category,
        "source_metadata": {"retrieved_at": datetime.now(timezone.utc).isoformat(), "source_type": source.source_type},
    }
    recognized = {"id", "requisition_id", "external_job_id", "title", "name", "position", "company", "organization", "company_name", "location", "workplace_type", "remote", "categories", "job_type", "employment_type", "required_skills", "preferred_skills", "experience_requirements", "education_requirements", "salary_min", "salary_max", "application_url", "apply_url", "absolute_url", "hostedUrl", "url", "content", "description", "text", "publication_date", "created_at", "updated_at", "datePosted", "application_deadline", "deadline"}
    extras = {key: value for key, value in item.items() if key not in recognized and not any(secret in key.lower() for secret in ("password", "token", "secret", "authorization", "api_key"))}
    if len(json.dumps(extras, default=str).encode("utf-8")) <= 50_000:
        result["source_metadata"]["source_specific_fields"] = extras
    for key in ("recruiting_body", "examination_name", "advertisement_number", "vacancy_count", "age_limit", "category_relaxations", "qualification_requirements", "application_start_date", "application_deadline", "official_notification_url", "official_document_url", "examination_dates", "selection_process"):
        if item.get(key) is not None:
            result["source_metadata"][key] = item[key]
    if source.category == "government":
        result["source_metadata"]["official_feed_record"] = item
    result["content_fingerprint"] = _fingerprint(result)
    return result


async def _read_json(client: httpx.AsyncClient, url: str, source: JobSource | None = None) -> Any:
    _validate_source_url(url)
    parts = urlparse(url)
    origin = urlunparse((parts.scheme, parts.netloc, "/robots.txt", "", "", ""))
    cached = _ROBOTS_CACHE.get(origin)
    if cached is None or cached[0] < time.monotonic():
        robots_response = await client.get(origin)
        parser = None
        if robots_response.status_code == 404:
            parser = RobotFileParser()
            parser.parse([])
        elif robots_response.status_code < 400:
            parser = RobotFileParser()
            parser.set_url(origin)
            parser.parse(robots_response.text.splitlines())
        _ROBOTS_CACHE[origin] = (time.monotonic() + 3600, parser)
        cached = _ROBOTS_CACHE[origin]
    parser = cached[1]
    if parser is None or not parser.can_fetch(USER_AGENT, url):
        raise SourceError("Source robots policy does not permit this request")
    validators = (source.config_metadata or {}).get("http_validators", {}) if source else {}
    validator = validators.get(url, {})
    request_headers = {}
    if validator.get("etag"):
        request_headers["If-None-Match"] = validator["etag"]
    if validator.get("last_modified"):
        request_headers["If-Modified-Since"] = validator["last_modified"]
    response = await client.get(url, headers=request_headers)
    if response.status_code == 304:
        raise FeedNotModified()
    response.raise_for_status()
    if source and (response.headers.get("etag") or response.headers.get("last-modified")):
        source.config_metadata = {
            **(source.config_metadata or {}),
            "http_validators": {
                **validators,
                url: {"etag": response.headers.get("etag"), "last_modified": response.headers.get("last-modified")},
            },
        }
    return response.json()


async def _fetch_greenhouse(source: JobSource, client: httpx.AsyncClient) -> list[dict[str, Any]]:
    config = source.config_metadata or {}
    board = config.get("board_token")
    if not board or not re.fullmatch(r"[\w-]{1,120}", str(board)):
        raise SourceError("Greenhouse source requires a valid board_token")
    url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"
    try:
        payload = await _read_json(client, url, source)
    except FeedNotModified:
        return []
    items = payload.get("jobs", []) if isinstance(payload, dict) else []
    return [row for raw in items if isinstance(raw, dict) and (row := _normalize(raw, source, source.base_url))]


async def _fetch_lever(source: JobSource, client: httpx.AsyncClient) -> list[dict[str, Any]]:
    site = (source.config_metadata or {}).get("site")
    if not site or not re.fullmatch(r"[\w.-]{1,120}", str(site)):
        raise SourceError("Lever source requires a valid site")
    try:
        payload = await _read_json(client, f"https://api.lever.co/v0/postings/{site}?mode=json", source)
    except FeedNotModified:
        return []
    items = payload if isinstance(payload, list) else []
    return [row for raw in items if isinstance(raw, dict) and (row := _normalize(raw, source, source.base_url))]


async def _fetch_json_feed(source: JobSource, client: httpx.AsyncClient) -> list[dict[str, Any]]:
    config = source.config_metadata or {}
    parsed = urlparse(source.base_url)
    url = source.base_url
    items: list[Any] = []
    for _ in range(MAX_PAGES):
        if items:
            interval = config.get("request_interval_seconds", 1.0)
            await asyncio.sleep(min(max(float(interval), 1.0), 30.0))
        try:
            payload = await _read_json(client, url, source)
        except FeedNotModified:
            if not items:
                return []
            break
        if isinstance(payload, list):
            items.extend(payload)
            break
        if not isinstance(payload, dict):
            raise SourceError("Feed returned an unsupported JSON structure")
        rows = payload.get(config.get("items_key", "items"), [])
        if not isinstance(rows, list):
            raise SourceError("Feed items field must be a list")
        items.extend(rows)
        next_url = payload.get(config.get("next_key", "next"))
        if not next_url:
            break
        next_parsed = urlparse(str(next_url))
        if next_parsed.netloc != parsed.netloc or next_parsed.scheme != "https":
            raise SourceError("Feed pagination URL must remain on the configured HTTPS host")
        url = str(next_url)
    return [row for raw in items if isinstance(raw, dict) and (row := _normalize(raw, source, source.base_url))]


SOURCE_ADAPTERS = {
    "greenhouse": _fetch_greenhouse,
    "lever": _fetch_lever,
    "json_feed": _fetch_json_feed,
    "government_json": _fetch_json_feed,
}


async def fetch_source(source: JobSource, client: httpx.AsyncClient) -> list[dict[str, Any]]:
    _validate_source_url(source.base_url)
    adapter = SOURCE_ADAPTERS.get(source.source_type)
    if adapter is None:
        raise SourceError("Unsupported source adapter")
    return await adapter(source, client)


def _gov_details(raw: dict[str, Any]) -> dict[str, Any]:
    # Values are copied only when explicitly provided by the official feed; no eligibility is inferred.
    evidence = {}
    keys = ("advertisement_number", "vacancy_count", "age_limit", "category_relaxations", "qualification_requirements", "application_start_date", "application_deadline", "official_notification_url", "official_document_url", "examination_dates", "selection_process")
    for key in keys:
        if raw.get(key) is not None:
            evidence[key] = {"value": raw[key], "source_url": raw.get("official_notification_url") or raw.get("url")}
    return {
        "recruiting_body": raw.get("recruiting_body") or raw.get("organization"),
        "examination_name": raw.get("examination_name"), "advertisement_number": raw.get("advertisement_number"),
        "vacancy_count": raw.get("vacancy_count"), "age_limit": raw.get("age_limit"),
        "category_relaxations": raw.get("category_relaxations"), "qualification_requirements": raw.get("qualification_requirements"),
        "application_start_date": _date(raw.get("application_start_date")), "application_deadline": _date(raw.get("application_deadline") or raw.get("deadline")),
        "official_notification_url": raw.get("official_notification_url") or raw.get("url"),
        "official_document_url": raw.get("official_document_url"), "examination_dates": raw.get("examination_dates"),
        "selection_process": raw.get("selection_process"), "evidence": evidence,
        "review_required": any(raw.get(k) is None for k in ("advertisement_number", "qualification_requirements", "application_deadline")),
    }


async def run_discovery(db: AsyncSession, source_id: Any, trigger: str = "manual") -> DiscoveryRun:
    source = await db.get(JobSource, source_id)
    if source is None:
        raise SourceError("Discovery source not found")
    run = DiscoveryRun(source_id=source.id, status="running", trigger=trigger)
    db.add(run)
    await db.flush()
    try:
        timeout = httpx.Timeout(20, connect=5)
        async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=False) as client:
            records = await fetch_source(source, client)
        for record in records:
            run.discovered_count += 1
            existing = (await db.execute(select(Job).where(Job.source_id == source.id, Job.external_job_id == record["external_job_id"]).with_for_update())).scalar_one_or_none()
            if existing is None:
                existing = Job(source_id=source.id, **record)
                db.add(existing)
                await db.flush()
                run.created_count += 1
            elif existing.content_fingerprint != record["content_fingerprint"]:
                db.add(JobHistory(job_id=existing.id, content_fingerprint=existing.content_fingerprint,
                                  snapshot={k: getattr(existing, k) for k in ("title", "organization", "description", "location", "application_url", "application_deadline", "source_metadata")}))
                for key, val in record.items():
                    setattr(existing, key, val)
                run.updated_count += 1
            if source.category == "government":
                detail = (await db.execute(select(GovernmentRecruitment).where(GovernmentRecruitment.job_id == existing.id))).scalar_one_or_none()
                values = _gov_details(record["source_metadata"].get("official_feed_record", record))
                # Normalized raw evidence is also retained in source_metadata by adapter for traceability.
                if detail is None:
                    db.add(GovernmentRecruitment(job_id=existing.id, **values))
                else:
                    for key, val in values.items():
                        setattr(detail, key, val)
        run.status = "succeeded"
        source.last_successful_discovery = datetime.now(timezone.utc)
        source.last_error = None
    except (httpx.HTTPError, ValueError, SourceError) as exc:
        run.status = "failed"
        run.error_message = f"Source discovery failed ({type(exc).__name__})"[:500]
        source.last_error = run.error_message
        logger.warning("Discovery failed for source %s: %s", source.id, type(exc).__name__)
    run.finished_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(run)
    return run
