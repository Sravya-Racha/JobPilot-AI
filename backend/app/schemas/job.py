from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator


class JobSourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    source_type: str
    base_url: str
    category: str
    enabled: bool
    config_metadata: dict[str, Any]
    last_successful_discovery: datetime | None
    last_error: str | None


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    organization: str
    description: str | None
    job_type: str | None
    employment_type: str | None
    location: str | None
    workplace_type: str | None
    required_skills: list[str]
    preferred_skills: list[str]
    experience_requirements: dict[str, Any] | None
    education_requirements: dict[str, Any] | None
    salary_min: Decimal | None
    salary_max: Decimal | None
    application_url: str | None
    source_id: UUID
    external_job_id: str
    source_url: str
    publication_date: datetime | None
    application_deadline: datetime | None
    discovered_at: datetime
    status: str
    category: str
    source_metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class GovernmentRecruitmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    recruiting_body: str | None
    examination_name: str | None
    advertisement_number: str | None
    vacancy_count: int | None
    age_limit: dict[str, Any] | None
    category_relaxations: dict[str, Any] | None
    qualification_requirements: list[Any] | None
    application_start_date: datetime | None
    application_deadline: datetime | None
    official_notification_url: str | None
    official_document_url: str | None
    examination_dates: list[Any] | None
    selection_process: list[Any] | None
    evidence: dict[str, Any]
    review_required: bool


class JobDetailRead(JobRead):
    government_details: GovernmentRecruitmentRead | None = None


class JobPage(BaseModel):
    items: list[JobRead]
    page: int
    page_size: int
    total: int


class DiscoveryRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    source_id: UUID
    status: str
    trigger: str
    started_at: datetime
    finished_at: datetime | None
    discovered_count: int
    created_count: int
    updated_count: int
    error_message: str | None


class JobSourceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    source_type: Literal["greenhouse", "lever", "json_feed", "government_json"]
    base_url: AnyHttpUrl
    category: Literal["technology", "government"]
    enabled: bool = False
    config_metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("config_metadata")
    @classmethod
    def limit_config(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(str(value)) > 8000:
            raise ValueError("Source configuration is too large")
        if any(k.lower() in {"password", "token", "secret", "api_key", "authorization"} for k in value):
            raise ValueError("Credentials must not be stored in source metadata")
        return value
