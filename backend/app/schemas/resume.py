import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ExtractedValue(BaseModel):
    value: str | None = None
    status: Literal["found", "not_found", "not_provided"] = "not_found"
    confidence: float = Field(default=0, ge=0, le=1)
    evidence: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_evidence_state(self):
        if self.status == "found" and (not self.value or not self.evidence):
            raise ValueError("Found values require a value and source evidence")
        if self.status == "not_found" and self.value is not None:
            raise ValueError("A not_found value must not contain a value")
        if self.status == "not_provided" and self.value is not None:
            raise ValueError("A not_provided value must not contain a value")
        if self.status == "not_provided" and not self.evidence:
            raise ValueError("A not_provided value requires source evidence")
        return self


class ExtractedItem(BaseModel):
    value: str = Field(min_length=1, max_length=1000)
    confidence: float = Field(ge=0, le=1)
    evidence: str = Field(min_length=1, max_length=1000)


class EducationEntry(BaseModel):
    degree: ExtractedValue
    university: ExtractedValue
    branch: ExtractedValue
    graduation_year: ExtractedValue
    grade: ExtractedValue
    evidence: str = Field(min_length=1, max_length=1500)
    confidence: float = Field(ge=0, le=1)


class ResumeStructuredData(BaseModel):
    full_name: ExtractedValue
    email: ExtractedValue
    phone: ExtractedValue
    location: ExtractedValue
    professional_summary: ExtractedValue
    technical_skills: list[ExtractedItem] = Field(default_factory=list, max_length=100)
    programming_languages: list[ExtractedItem] = Field(default_factory=list, max_length=50)
    frameworks_and_tools: list[ExtractedItem] = Field(default_factory=list, max_length=100)
    education: list[EducationEntry] = Field(default_factory=list, max_length=30)
    work_experience: list[ExtractedItem] = Field(default_factory=list, max_length=50)
    internships: list[ExtractedItem] = Field(default_factory=list, max_length=30)
    projects: list[ExtractedItem] = Field(default_factory=list, max_length=50)
    certifications: list[ExtractedItem] = Field(default_factory=list, max_length=50)
    achievements: list[ExtractedItem] = Field(default_factory=list, max_length=50)


class ResumeRead(BaseModel):
    id: uuid.UUID
    original_filename: str
    file_format: Literal["pdf", "docx"]
    file_size: int
    sha256: str
    processing_status: Literal["pending", "processing", "completed", "failed"]
    uploaded_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ResumeUploadResponse(ResumeRead):
    task_id: str | None = None


class ResumeStatusRead(BaseModel):
    resume_id: uuid.UUID
    processing_status: Literal["pending", "processing", "completed", "failed"]
    uploaded_at: datetime
    updated_at: datetime
    error_code: str | None = None
    error_message: str | None = None
    parser_version: str | None = None


class ResumeParseResultRead(BaseModel):
    id: uuid.UUID
    resume_id: uuid.UUID
    extracted_text: str | None
    structured_data: ResumeStructuredData | None
    confirmed_data: dict[str, Any] | None = None
    confirmed_at: datetime | None = None
    parser_version: str
    processing_status: Literal["completed", "failed"]
    error_code: str | None
    error_message: str | None
    page_count: int | None
    document_metadata: dict[str, Any] | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
