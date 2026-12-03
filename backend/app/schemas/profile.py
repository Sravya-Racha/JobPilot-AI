import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class CandidateProfileCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)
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
    salary_expectation_min: Decimal | None = Field(default=None, ge=0, le=100_000_000)
    salary_expectation_max: Decimal | None = Field(default=None, ge=0, le=100_000_000)
    experience_years: Decimal | None = Field(default=None, ge=0, le=100)
    date_of_birth: date | None = None
    nationality: str | None = Field(default=None, max_length=100)
    category: str | None = Field(default=None, max_length=40)

    @field_validator("full_name", "degree", "branch", "university", "location")
    @classmethod
    def strip_and_reject_blank(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("cgpa")
    @classmethod
    def validate_cgpa(cls, value: str | None) -> str | None:
        if value is None:
            return value
        normalized = value.strip()
        if not re.fullmatch(r"(?:\d{1,2})(?:\.\d{1,2})?", normalized):
            raise ValueError("must be a number between 0 and 10")
        if not 0 <= float(normalized) <= 10:
            raise ValueError("must be between 0 and 10")
        return normalized

    @field_validator("skills", "projects", "internships", "work_experience", "certifications", "preferred_job_types", "preferred_locations")
    @classmethod
    def clean_list(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = list(dict.fromkeys(item.strip() for item in value if item.strip()))
        if any(len(item) > 1000 for item in cleaned):
            raise ValueError("list items must not exceed 1000 characters")
        return cleaned

    @field_validator("nationality", "category")
    @classmethod
    def clean_optional_labels(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            return None
        return normalized

    @model_validator(mode="after")
    def validate_expectations(self):
        if self.salary_expectation_min is not None and self.salary_expectation_max is not None and self.salary_expectation_min > self.salary_expectation_max:
            raise ValueError("salary_expectation_min must not exceed salary_expectation_max")
        if self.date_of_birth and self.date_of_birth >= date.today():
            raise ValueError("date_of_birth must be in the past")
        return self


class CandidateProfileUpdate(CandidateProfileCreate):
    """Full replacement payload for PUT /profiles/{profile_id}."""


class CandidateProfileRead(BaseModel):
    id: uuid.UUID
    full_name: str
    degree: str | None
    branch: str | None
    university: str | None
    graduation_year: int | None
    cgpa: str | None
    summary: str | None
    location: str | None
    skills: list[str] | None
    projects: list[str] | None
    internships: list[str] | None
    work_experience: list[str] | None
    certifications: list[str] | None
    preferred_job_types: list[str] | None
    preferred_locations: list[str] | None
    salary_expectation_min: Decimal | None
    salary_expectation_max: Decimal | None
    experience_years: Decimal | None
    date_of_birth: date | None
    nationality: str | None
    category: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
