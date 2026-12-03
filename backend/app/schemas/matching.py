from datetime import datetime
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.job import JobDetailRead

EligibilityStatus = Literal["ELIGIBLE", "INELIGIBLE", "NEEDS_REVIEW"]
ReviewStatus = Literal["new", "reviewed", "interested", "not_interested"]


class ConfirmedEducation(BaseModel):
    degree: str | None = Field(default=None, max_length=160)
    branch: str | None = Field(default=None, max_length=160)
    university: str | None = Field(default=None, max_length=200)
    graduation_year: int | None = Field(default=None, ge=1950, le=2100)
    cgpa: str | None = Field(default=None, max_length=20)

    @field_validator("cgpa")
    @classmethod
    def validate_cgpa(cls, value: str | None) -> str | None:
        if value is None:
            return value
        normalized = value.strip()
        if not re.fullmatch(r"(?:\d{1,2})(?:\.\d{1,2})?", normalized) or not 0 <= float(normalized) <= 10:
            raise ValueError("confirmed CGPA must use a 0 to 10 scale")
        return normalized


class ResumeConfirmedData(BaseModel):
    skills: list[str] | None = Field(default=None, max_length=200)
    education: list[ConfirmedEducation] | None = Field(default=None, max_length=30)
    projects: list[str] | None = Field(default=None, max_length=100)
    internships: list[str] | None = Field(default=None, max_length=100)
    work_experience: list[str] | None = Field(default=None, max_length=100)
    certifications: list[str] | None = Field(default=None, max_length=100)
    experience_years: float | None = Field(default=None, ge=0, le=100)
    location: str | None = Field(default=None, max_length=300)
    professional_summary: str | None = Field(default=None, max_length=5000)


class MatchEvaluationRequest(BaseModel):
    job_id: UUID | None = None
    candidate_id: UUID | None = None
    max_jobs: int = Field(default=100, ge=1, le=500)

    @model_validator(mode="after")
    def one_job_or_batch(self):
        if self.job_id is not None and self.max_jobs != 100:
            raise ValueError("max_jobs is only used for batch evaluation")
        return self


class MatchFeedbackRequest(BaseModel):
    status: Literal["reviewed", "interested", "not_interested"]


class ScoreComponentRead(BaseModel):
    dimension: str
    weight: float
    score: float | None
    weighted_score: float | None
    explanation: str
    data_available: bool


class CriterionRead(BaseModel):
    criterion: str
    mandatory: bool = True
    status: Literal["met", "failed", "unknown", "not_applicable"]
    explanation: str
    required_value: Any = None
    candidate_value: Any = None
    job_evidence: dict[str, Any] = Field(default_factory=dict)
    candidate_evidence: dict[str, Any] = Field(default_factory=dict)


class MatchRead(BaseModel):
    id: UUID
    job: JobDetailRead
    eligibility_status: EligibilityStatus
    match_score: float | None
    matched_skills: list[str]
    missing_skills: list[str]
    explanations: list[CriterionRead]
    score_components: list[ScoreComponentRead]
    candidate_review_status: ReviewStatus
    evaluated_at: datetime
    engine_version: str
    evaluation_id: UUID
    rule_version: str
    criteria: list[CriterionRead]


class MatchPage(BaseModel):
    items: list[MatchRead]
    page: int
    page_size: int
    total: int


class MatchSummary(BaseModel):
    total: int
    eligible: int
    ineligible: int
    needs_review: int
    average_score: float | None


class MatchEvaluationResult(BaseModel):
    evaluated_count: int
    skipped_count: int
    total_requested: int
