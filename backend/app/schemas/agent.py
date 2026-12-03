from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from app.schemas.profile import CandidateProfileCreate
from app.schemas.matching import ResumeConfirmedData


class ProfileChangeProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str | None = Field(default=None, min_length=1, max_length=160)
    degree: str | None = Field(default=None, max_length=120)
    branch: str | None = Field(default=None, max_length=120)
    university: str | None = Field(default=None, max_length=200)
    graduation_year: int | None = Field(default=None, ge=1950, le=2100)
    cgpa: str | None = Field(default=None, max_length=20)
    summary: str | None = Field(default=None, max_length=10000)
    location: str | None = Field(default=None, max_length=300)
    skills: list[str] | None = Field(default=None, max_length=200)
    projects: list[str] | None = Field(default=None, max_length=100)
    internships: list[str] | None = Field(default=None, max_length=100)
    work_experience: list[str] | None = Field(default=None, max_length=100)
    certifications: list[str] | None = Field(default=None, max_length=100)
    preferred_job_types: list[str] | None = Field(default=None, max_length=30)
    preferred_locations: list[str] | None = Field(default=None, max_length=50)
    salary_expectation_min: float | None = Field(default=None, ge=0, le=100_000_000)
    salary_expectation_max: float | None = Field(default=None, ge=0, le=100_000_000)
    experience_years: float | None = Field(default=None, ge=0, le=100)
    date_of_birth: str | None = None
    nationality: str | None = Field(default=None, max_length=100)
    category: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def validate_profile_fields(self):
        if not self.model_fields_set:
            raise ValueError("provide at least one proposed profile field")
        if "full_name" in self.model_fields_set and (self.full_name is None or not self.full_name.strip()):
            raise ValueError("full_name cannot be blank")
        values = self.model_dump(mode="python", exclude_unset=True)
        try:
            CandidateProfileCreate.model_validate({"full_name": values.pop("full_name", None) or "Candidate", **values})
        except Exception as exc:
            raise ValueError("proposed profile fields failed validation") from exc
        return self


class AgentWorkflowCreate(BaseModel):
    task: str = Field(min_length=3, max_length=4000)
    job_ids: list[UUID] = Field(default_factory=list, max_length=10)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)
    profile_changes: ProfileChangeProposal | None = None
    confirmed_resume_changes: ResumeConfirmedData | None = None

    @field_validator("task")
    @classmethod
    def clean_task(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("task must not be blank")
        return value

    @model_validator(mode="after")
    def validate_change_proposals(self):
        if self.confirmed_resume_changes is not None and not self.confirmed_resume_changes.model_fields_set:
            raise ValueError("provide at least one proposed confirmed resume field")
        if self.profile_changes is not None and self.confirmed_resume_changes is not None:
            raise ValueError("submit one profile or confirmed resume proposal per workflow")
        return self


class AgentWorkflowRead(BaseModel):
    id: UUID
    status: str
    intent: str | None
    current_node: str | None
    error_code: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class AgentWorkflowEventRead(BaseModel):
    id: UUID
    node: str
    status: str
    summary: str
    evidence: list[dict[str, Any]]
    created_at: datetime


class AgentApprovalRead(BaseModel):
    id: UUID
    approval_type: str
    status: str
    request_summary: str
    proposal_data: dict[str, Any] | None
    decision_notes: str | None
    reviewed_by: UUID | None
    created_at: datetime
    reviewed_at: datetime | None


class AgentWorkflowDetail(AgentWorkflowRead):
    output: dict[str, Any] | None
    events: list[AgentWorkflowEventRead]
    approvals: list[AgentApprovalRead]


class AgentWorkflowPage(BaseModel):
    items: list[AgentWorkflowRead]
    page: int
    page_size: int
    total: int


class AgentApprovalDecision(BaseModel):
    approval_id: UUID
    decision: Literal["approve", "reject"]
    notes: str | None = Field(default=None, max_length=500)


class AgentPlan(BaseModel):
    intent: Literal[
        "profile", "resume", "discovery", "eligibility", "matching",
        "application_preparation", "sensitive_profile_change", "resume_modification",
        "future_submission_authorization", "general",
    ]


class AgentSynthesis(BaseModel):
    summary: str = Field(min_length=1, max_length=1000)
    action_summaries: list[str] = Field(default_factory=list, max_length=12)


class AgentCancelRead(BaseModel):
    id: UUID
    status: str
    message: str
