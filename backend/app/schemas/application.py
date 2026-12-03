from datetime import datetime
from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, HttpUrl

ApplicationStatus = Literal["SAVED", "DRAFT", "PENDING_REVIEW", "APPROVED", "SUBMITTED", "UNDER_REVIEW", "ASSESSMENT", "INTERVIEW", "OFFER", "REJECTED", "WITHDRAWN", "EXPIRED"]

class ApplicationCreate(BaseModel):
    job_id: UUID
    selected_resume_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=5000)
    allow_duplicate: bool = False

class ApplicationUpdate(BaseModel):
    selected_resume_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=5000)

class DraftUpdate(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict, max_length=100)
    cover_letter: str | None = Field(default=None, max_length=20000)

class StatusUpdate(BaseModel):
    status: ApplicationStatus
    evidence: dict[str, Any] = Field(default_factory=dict, max_length=30)

class ApplicationDraftRead(BaseModel):
    id: UUID
    version: int
    answers: dict[str, Any]
    customized_resume_reference: str | None
    cover_letter: str | None
    validation_status: str
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)

class ApplicationJobRead(BaseModel):
    id: UUID
    title: str
    organization: str
    location: str | None
    category: str
    application_deadline: datetime | None
    source_url: str
    model_config = ConfigDict(from_attributes=True)

class ApplicationRead(BaseModel):
    id: UUID
    user_id: UUID
    job_id: UUID
    selected_resume_id: UUID | None
    status: ApplicationStatus
    application_source: str
    application_url: str | None
    applied_at: datetime | None
    notes: str | None
    created_at: datetime
    updated_at: datetime
    latest_draft: ApplicationDraftRead | None = None
    job: ApplicationJobRead | None = None
    model_config = ConfigDict(from_attributes=True)

class ApplicationEventRead(BaseModel):
    id: UUID
    event_type: str
    previous_status: str | None
    new_status: str | None
    description: str
    actor_user_id: UUID | None
    evidence: dict[str, Any]
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

class ApplicationPage(BaseModel):
    items: list[ApplicationRead]
    total: int

class ReviewRead(BaseModel):
    approval_id: UUID
    payload_fingerprint: str
    expires_at: datetime

class SubmitRead(BaseModel):
    status: ApplicationStatus
    submission_confirmed: bool = False
    manual_submission_required: bool = True
    official_application_url: str | None
    message: str
