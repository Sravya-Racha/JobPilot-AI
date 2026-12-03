import asyncio
from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace
import uuid

import pymupdf as fitz
from docx import Document
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.dependencies.auth import require_active_user
from app.api.routes import resumes as resume_routes
from app.core.config import settings
from app.models.resume import Resume, ResumeParseResult
from app.models.user import User
from app.schemas.resume import ExtractedValue
from app.services.resume_extraction import LocalRuleBasedExtractor
from app.services.resume_parsers import (
    PARSER_VERSION,
    DocumentParsingError,
    ParsedDocument,
    parse_docx,
    parse_pdf,
)
from app.services.resume_storage import LocalPrivateStorage
from app.workers.resume_tasks import _process_resume
from conftest import MemorySession


PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def make_pdf(text: str = "Taylor Candidate\ntaylor@example.com\nPython and FastAPI") -> bytes:
    document = fitz.open()
    page = document.new_page()
    if text:
        page.insert_text((72, 72), text)
    payload = document.tobytes()
    document.close()
    return payload


def make_docx(text: str = "Taylor Candidate\ntaylor@example.com\nDocker") -> bytes:
    document = Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    output = BytesIO()
    document.save(output)
    return output.getvalue()


@pytest.fixture
def resume_api(tmp_path, monkeypatch):
    session = MemorySession()
    user = User(
        id=uuid.uuid4(), email="resume-candidate@example.com", password_hash="test",
        full_name="Resume Candidate", role="candidate", is_active=True, is_verified=False,
    )
    session.add(user)
    session.pending.clear()
    identity = {"user": user}
    storage = LocalPrivateStorage(tmp_path / "private-resumes")

    async def override_get_db():
        yield session

    async def current_user():
        return identity["user"]

    monkeypatch.setattr(
        resume_routes,
        "process_resume_task",
        SimpleNamespace(delay=lambda resume_id: SimpleNamespace(id=f"task-{resume_id}")),
    )
    monkeypatch.setattr(resume_routes, "resume_storage", storage)
    from app.db.session import get_db
    from app.main import app

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_active_user] = current_user
    with TestClient(app) as client:
        yield client, session, identity, user, storage
    app.dependency_overrides.clear()


def test_pdf_upload_is_private_and_queued(resume_api):
    client, session, _, user, storage = resume_api
    response = client.post(
        "/api/v1/resumes",
        files={"file": ("candidate.pdf", make_pdf(), PDF_MIME)},
    )
    assert response.status_code == 202
    data = response.json()
    resume = session.tables[Resume.__tablename__][uuid.UUID(data["id"])]
    assert resume.user_id == user.id
    assert data["processing_status"] == "pending"
    assert data["task_id"].startswith("task-")
    assert resume.storage_key != resume.original_filename
    assert len(resume.sha256) == 64
    stored_path = storage.root / resume.storage_key
    assert stored_path.exists()
    assert stored_path.stat().st_mode & 0o077 == 0
    assert asyncio.run(storage.read(resume.storage_key)).startswith(b"%PDF-")


def test_docx_upload_and_multiple_versions(resume_api):
    client, session, _, _, _ = resume_api
    first = client.post("/api/v1/resumes", files={"file": ("resume.docx", make_docx(), DOCX_MIME)})
    second = client.post("/api/v1/resumes", files={"file": ("resume.docx", make_docx("Different version"), DOCX_MIME)})
    assert first.status_code == second.status_code == 202
    assert first.json()["id"] != second.json()["id"]
    assert len(session.tables[Resume.__tablename__]) == 2
    assert len(client.get("/api/v1/resumes").json()) == 2


def test_resume_fields_only_enter_matching_facts_after_candidate_confirmation(resume_api, monkeypatch):
    client, session, _, user, _ = resume_api
    resume = Resume(user_id=user.id, original_filename="candidate.pdf", storage_key="a" * 64,
                    file_format="pdf", file_size=12, sha256="b" * 64, processing_status="completed")
    session.add(resume)
    parsed = ResumeParseResult(resume_id=resume.id, parser_version=PARSER_VERSION, processing_status="completed",
                               structured_data={"technical_skills": [{"value": "Python"}]})
    session.add(parsed)
    from app.workers import matching_tasks
    monkeypatch.setattr(matching_tasks, "evaluate_candidate_matches", SimpleNamespace(delay=lambda _user_id: None))
    response = client.put(f"/api/v1/resumes/{resume.id}/parsed-data/confirm", json={"skills": ["Python"], "education": [{"degree": "B.Tech"}]})
    assert response.status_code == 200
    assert parsed.confirmed_data["skills"] == ["Python"]
    assert parsed.confirmed_data["confirmed_by_candidate"] is True
    assert parsed.confirmed_at is not None


def test_upload_rejects_bad_extension_mime_signature_and_empty_file(resume_api):
    client, *_ = resume_api
    assert client.post(
        "/api/v1/resumes", files={"file": ("resume.txt", b"text", "text/plain")}
    ).status_code == 415
    assert client.post(
        "/api/v1/resumes", files={"file": ("resume.pdf", b"%PDF-1.7", "text/plain")}
    ).status_code == 415
    assert client.post(
        "/api/v1/resumes", files={"file": ("resume.pdf", b"PK\x03\x04invalid", PDF_MIME)}
    ).status_code == 400
    assert client.post(
        "/api/v1/resumes", files={"file": ("resume.pdf", b"", PDF_MIME)}
    ).status_code == 400


def test_oversized_upload_returns_413_and_cleans_partial_file(resume_api, monkeypatch):
    client, _, _, _, storage = resume_api
    monkeypatch.setattr(settings, "RESUME_MAX_UPLOAD_SIZE_BYTES", 32)
    response = client.post(
        "/api/v1/resumes", files={"file": ("large.pdf", make_pdf(), PDF_MIME)}
    )
    assert response.status_code == 413
    assert list(storage.root.iterdir()) == []


def test_docx_bad_zip_package_is_rejected(resume_api):
    client, *_ = resume_api
    response = client.post(
        "/api/v1/resumes", files={"file": ("broken.docx", b"PK\x03\x04broken", DOCX_MIME)}
    )
    assert response.status_code == 400


def test_resume_metadata_download_ownership_and_delete_cleanup(resume_api):
    client, session, identity, owner, storage = resume_api
    uploaded = client.post(
        "/api/v1/resumes", files={"file": ("my resume.pdf", make_pdf(), PDF_MIME)}
    )
    resume_id = uuid.UUID(uploaded.json()["id"])
    resume = session.tables[Resume.__tablename__][resume_id]
    assert client.get(f"/api/v1/resumes/{resume_id}").status_code == 200
    downloaded = client.get(f"/api/v1/resumes/{resume_id}/download")
    assert downloaded.status_code == 200
    assert downloaded.content.startswith(b"%PDF-")
    assert "attachment" in downloaded.headers["content-disposition"]

    other_user = User(
        id=uuid.uuid4(), email="other@example.com", password_hash="test", full_name="Other",
        role="candidate", is_active=True, is_verified=False,
    )
    identity["user"] = other_user
    assert client.get(f"/api/v1/resumes/{resume_id}").status_code == 404
    assert client.get(f"/api/v1/resumes/{resume_id}/download").status_code == 404
    assert client.delete(f"/api/v1/resumes/{resume_id}").status_code == 404

    identity["user"] = owner
    storage_path = storage.root / resume.storage_key
    assert client.delete(f"/api/v1/resumes/{resume_id}").status_code == 204
    assert not storage_path.exists()
    assert resume_id not in session.tables[Resume.__tablename__]


def test_pdf_docx_empty_corrupt_encrypted_and_scanned_parsing():
    pdf = parse_pdf(make_pdf())
    assert "Taylor Candidate" in pdf.text
    assert pdf.page_count == 1
    parsed_docx = parse_docx(make_docx())
    assert "Taylor Candidate" in parsed_docx.text
    assert parsed_docx.page_count is None

    with pytest.raises(DocumentParsingError, match="invalid or corrupt"):
        parse_pdf(b"%PDF-this is corrupt")
    with pytest.raises(DocumentParsingError) as empty_error:
        parse_pdf(make_pdf(""))
    assert empty_error.value.code == "empty_document"

    encrypted = fitz.open()
    encrypted.new_page().insert_text((72, 72), "Private text")
    encrypted_pdf = encrypted.tobytes(
        encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner-secret", user_pw="reader-secret"
    )
    encrypted.close()
    with pytest.raises(DocumentParsingError) as encrypted_error:
        parse_pdf(encrypted_pdf)
    assert encrypted_error.value.code == "encrypted_pdf"

    pixel = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 2, 2), False)
    pixel.clear_with(255)
    scanned = fitz.open()
    page = scanned.new_page()
    page.insert_image(page.rect, pixmap=pixel)
    scanned_pdf = scanned.tobytes()
    scanned.close()
    with pytest.raises(DocumentParsingError) as scanned_error:
        parse_pdf(scanned_pdf)
    assert scanned_error.value.code == "ocr_required"
    assert "OCR is required" in str(scanned_error.value)


def test_structured_extraction_validates_evidence_and_does_not_guess():
    text = """Alex Morgan
alex.morgan@example.com
Phone: +1 415 555 0100
Location: San Francisco
Professional Summary:
Software engineer building accessible web products.
Technical Skills:
Python, React, Docker
Education:
Bachelor of Science in Computer Science
Example University
Graduated 2022
CGPA: 3.8
Projects:
Built a scheduling dashboard for student volunteers.
"""
    extracted = LocalRuleBasedExtractor().extract(text)
    assert extracted.full_name.value == "Alex Morgan"
    assert extracted.email.value == "alex.morgan@example.com"
    assert extracted.phone.value == "+1 415 555 0100"
    assert extracted.location.value == "San Francisco"
    assert extracted.professional_summary.status == "found"
    assert any(item.value == "Python" for item in extracted.programming_languages)
    assert extracted.education[0].university.value == "Example University"
    assert extracted.education[0].graduation_year.value == "2022"
    assert extracted.projects[0].evidence == extracted.projects[0].value
    assert extracted.certifications == []

    with pytest.raises(ValidationError):
        ExtractedValue(value="made up", status="found", confidence=0.5)
    with pytest.raises(ValidationError):
        ExtractedValue(value="not applicable", status="not_provided", confidence=0.5)


def test_parse_status_and_parsed_data_are_owner_scoped(resume_api):
    client, session, identity, _, _ = resume_api
    uploaded = client.post(
        "/api/v1/resumes", files={"file": ("resume.pdf", make_pdf(), PDF_MIME)}
    )
    resume_id = uuid.UUID(uploaded.json()["id"])
    assert client.get(f"/api/v1/resumes/{resume_id}/status").json()["processing_status"] == "pending"
    assert client.get(f"/api/v1/resumes/{resume_id}/parsed-data").status_code == 409

    resume = session.tables[Resume.__tablename__][resume_id]
    resume.processing_status = "completed"
    structured = LocalRuleBasedExtractor().extract("Jamie Doe\njamie@example.com")
    parsed = ResumeParseResult(
        resume_id=resume.id,
        extracted_text="Jamie Doe\njamie@example.com",
        structured_data=structured.model_dump(mode="json"),
        parser_version=PARSER_VERSION,
        processing_status="completed",
    )
    parsed.id = uuid.uuid4()
    parsed.created_at = datetime.now(timezone.utc)
    session.add(parsed)
    session.pending.clear()
    result = client.get(f"/api/v1/resumes/{resume_id}/parsed-data")
    assert result.status_code == 200
    assert result.json()["structured_data"]["email"]["value"] == "jamie@example.com"

    identity["user"] = User(
        id=uuid.uuid4(), email="unauthorized@example.com", password_hash="test",
        full_name="Unauthorized", role="candidate", is_active=True, is_verified=False,
    )
    assert client.get(f"/api/v1/resumes/{resume_id}/parsed-data").status_code == 404


def test_task_processing_is_idempotent_and_persists_parse_result():
    session = MemorySession()
    user_id = uuid.uuid4()
    resume = Resume(
        user_id=user_id,
        original_filename="resume.pdf",
        storage_key="a" * 64 + ".pdf",
        file_format="pdf",
        file_size=100,
        sha256="b" * 64,
        processing_status="pending",
    )
    session.add(resume)
    session.pending.clear()

    class TestStorage:
        async def read(self, key):
            return b"test document"

    parser_calls = []

    def parser(content, file_format):
        parser_calls.append((content, file_format))
        return ParsedDocument("Morgan Candidate\nmorgan@example.com\nPython", 1, {"title": "Test"})

    async def run_twice():
        first = await _process_resume(
            resume.id, "task-one", session_factory=lambda: session, storage=TestStorage(), parser=parser
        )
        second = await _process_resume(
            resume.id, "task-two", session_factory=lambda: session, storage=TestStorage(), parser=parser
        )
        return first, second

    first, second = asyncio.run(run_twice())
    assert first["status"] == second["status"] == "completed"
    assert parser_calls == [(b"test document", "pdf")]
    results = list(session.tables[ResumeParseResult.__tablename__].values())
    assert len(results) == 1
    assert results[0].processing_status == "completed"
    assert results[0].structured_data["email"]["value"] == "morgan@example.com"
